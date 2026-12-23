"""Where the space goes: reads directory entries only, never file contents.

One native directory read returns name, allocated size, time and file ID of every entry,
so a whole drive is measured without opening a single file.
"""
from __future__ import annotations

import ctypes
import os
import struct
import threading
import time
import uuid
from array import array
from collections import deque
from itertools import accumulate, islice, repeat
from pathlib import Path

import numpy as np

from .filesystem import inside, safe_path
from .finder import _BLOCKED, _UNAVAILABLE, _protected_roots, _select_in_explorer

# The first six groups equal frontend/src/lib/fileTypes.js, checked by a test.
KINDS = {
    'doc': 'pdf doc docx xls xlsx ppt pptx txt csv md rtf odt ods odp wps et epub',
    'image': 'jpg jpeg png gif bmp webp tif tiff heic heif avif svg ico raw dng',
    'video': 'mp4 m4v mov mkv avi flv webm wmv mpg mpeg m2ts rmvb 3gp',
    'audio': 'mp3 wav flac m4a aac ogg opus wma aiff ape',
    'archive': 'zip rar 7z tar gz bz2 xz tgz zst cab',
    'code': 'c cpp h hpp cs java py js ts tsx jsx vue html css sql go rs php swift kt rb '
            'json xml yaml yml mjs sh ps1',
    'app': 'exe dll sys msi msix msixbundle msp msu appx appxbundle ocx drv mui cat inf pdb pyd '
           'nls winmd efi cpl scr mum manifest jar apk',
    'other': '',
}
KIND_IDS = tuple(KINDS)
_KIND_OF = {ext: i for i, exts in enumerate(KINDS.values()) for ext in exts.split()}
_OTHER = len(KIND_IDS) - 1
_K = len(KIND_IDS)
_EPOCH = 116444736000000000   # 1601 to 1970 in 100 ns steps
_ENTRY = struct.Struct('<I4x16xq8xqqIII28xq')   # FILE_ID_BOTH_DIR_INFO without the name
_WORKERS = 3
_BATCH = 24
_BIG = 1000                   # longest list of large files


def _kernel():
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    k.CreateFileW.restype = w.HANDLE
    k.GetFileInformationByHandleEx.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.GetFileInformationByHandleEx.restype = w.BOOL
    k.CloseHandle.argtypes = [w.HANDLE]
    return k


_K32 = _kernel() if os.name == 'nt' else None


def _extended(path):
    return path if path.startswith('\\\\') else '\\\\?\\' + path


def read_folder(path, buffer):
    """Yield (name, attributes, reparse tag, allocated, written, file id) of each entry."""
    if _K32 is None:
        yield from _read_portable(path)
        return
    # The reparse flag keeps a folder swapped for a junction from leading elsewhere.
    handle = _K32.CreateFileW(_extended(path), 1, 7, None, 3, 0x02000000 | 0x00200000, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        first = True
        while _K32.GetFileInformationByHandleEx(handle, 10, buffer, len(buffer)):
            first = False
            at = 0
            while True:
                step, written, _, allocated, attributes, length, tag, fid = _ENTRY.unpack_from(buffer, at)
                name = buffer[at + 104:at + 104 + length].decode('utf-16-le', 'surrogatepass')
                if name != '.' and name != '..':
                    yield name, attributes, tag, allocated, written, fid
                if not step:
                    break
                at += step
        error = ctypes.get_last_error()
        if error in (18, 2):    # no more files
            return
        if not first or error not in (1, 50, 87, 124):
            raise ctypes.WinError(error)
    finally:
        _K32.CloseHandle(handle)
    yield from _read_portable(path)    # file systems without IDs in directory entries


def _read_portable(path):
    with os.scandir(_extended(path) if os.name == 'nt' else path) as entries:
        for entry in entries:
            try:
                s = entry.stat(follow_symlinks=False)
                link = entry.is_symlink()
                attributes = getattr(s, 'st_file_attributes', 0) or (
                    0x400 if link else 0x10 if entry.is_dir(follow_symlinks=False) else 0)
                tag = getattr(s, 'st_reparse_tag', 0) or (0xA000000C if link else 0)
                yield entry.name, attributes, tag, s.st_size, s.st_mtime_ns // 100 + _EPOCH, 0
            except OSError:
                continue


def drives():
    """Local disks that hold a readable volume. Network drives are left alone."""
    if os.name != 'nt':
        return []
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    old = w.DWORD()
    k.SetThreadErrorMode(1, ctypes.byref(old))    # no "insert a disk" boxes for card readers
    found = []
    try:
        mask = k.GetLogicalDrives()
        for i in range(26):
            root = chr(65 + i) + ':\\'
            kind = k.GetDriveTypeW(root) if mask >> i & 1 else 0
            if kind not in (2, 3):
                continue
            total, free, mine = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
            if not k.GetDiskFreeSpaceExW(root, ctypes.byref(mine), ctypes.byref(total), ctypes.byref(free)):
                continue
            label, system = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
            k.GetVolumeInformationW(root, label, 261, None, None, None, system, 261)
            found.append(dict(path=root, letter=root[0], label=label.value or ('可移动磁盘' if kind == 2 else '本地磁盘'),
                              fs=system.value, removable=kind == 2, total=total.value, free=free.value,
                              used=total.value - free.value))
    finally:
        k.SetThreadErrorMode(old.value, None)
    return found


class StorageJob:
    """A folder tree in flat columns. A million files take some 50 MB, not a million objects."""

    def __init__(self, roots=(), everything=False, volumes=()):
        self.id = uuid.uuid4().hex if roots else ''
        self.roots = [str(r) for r in roots]
        self.everything = everything
        self.volumes = {v['path'].casefold(): v for v in volumes}
        self.status = 'running' if roots else 'idle'
        self.error = self.current = ''
        self.started = time.monotonic()
        self.elapsed = 0
        self.stop = threading.Event()
        self.turn = threading.Condition()
        self.thread = None
        self.links = self.denied = self.cloud = 0
        self.moved = set()
        self.cache = {}

        # Folders. Node 0 is the only root, or stands above several of them.
        self.names = []
        self.parent = array('i')
        self.child = array('i')        # newest child
        self.sibling = array('i')      # the child before it
        self.bytes = array('Q')        # allocated, the whole subtree by kind
        self.files = array('I')        # number of files, the whole subtree by kind
        self.folders = array('I')      # number of folders below
        self.first = array('Q')        # own files are contiguous
        self.count = array('I')
        self.blocked = set()
        # Files.
        self.text = bytearray()
        self.offset = array('Q', [0])
        self.size = array('Q')
        self.written = array('q')
        self.kind = array('B')
        self.owner = array('I')
        self.root_nodes = []
        self.pending = deque()
        self.active = 0
        self.seen = {}
        if roots:
            if len(self.roots) > 1 or everything:
                self._folder('', -1)
            for root in self.roots:
                node = self._folder(root, 0 if self.names else -1)
                self.root_nodes.append(node)
                self.pending.append((node, root, self.seen.setdefault(root[:2].casefold(), set())))

    def _folder(self, name, parent):
        node = len(self.names)
        self.names.append(name)
        self.parent.append(parent)
        self.child.append(-1)
        self.sibling.append(self.child[parent] if parent >= 0 else -1)
        if parent >= 0:
            self.child[parent] = node
        self.bytes.extend([0] * _K)
        self.files.extend([0] * _K)
        self.folders.append(0)
        self.first.append(0)
        self.count.append(0)
        return node

    # --- measuring ---------------------------------------------------------------

    def run(self):
        workers = [threading.Thread(target=self._work, name='storage', daemon=True) for _ in range(_WORKERS)]
        try:
            for t in workers:
                t.start()
            for t in workers:
                t.join()
        finally:
            with self.turn:
                self.seen = {}
                self.pending.clear()
                self.current = ''
                self.elapsed = time.monotonic() - self.started
                self.status = 'cancelled' if self.stop.is_set() else 'failed' if self.error else 'complete'
                self.cache.clear()

    def _work(self):
        buffer = ctypes.create_string_buffer(65536)
        try:
            while True:
                with self.turn:
                    while not self.pending and self.active and not self.stop.is_set() and not self.error:
                        self.turn.wait(.5)
                    if not self.pending or self.stop.is_set() or self.error:
                        self.turn.notify_all()
                        return
                    # A few folders at a time keep the threads out of each other's way.
                    batch = [self.pending.pop() for _ in range(min(_BATCH, max(1, len(self.pending) // _WORKERS)))]
                    self.active += len(batch)
                    self.current = batch[-1][1]
                for (node, path, seen), found in [(b, self._list(b[1], buffer)) for b in batch]:
                    self._record(node, path, seen, *found)
        except Exception as exc:
            with self.turn:
                self.error = self.error or str(exc) or '内存不足，请缩小分析范围'
                self.turn.notify_all()

    @staticmethod
    def _list(path, buffer):
        folders, names, sizes, dates, kinds, ids = [], [], [], [], bytearray(), []
        links = cloud = 0
        denied = False
        try:
            for name, attributes, tag, allocated, written, fid in read_folder(path, buffer):
                if attributes & 0x400 and tag & 0x20000000:    # link to another place
                    links += 1
                elif attributes & 0x10:
                    folders.append(name)
                else:
                    if attributes & (0x1000 | 0x400000):
                        cloud += 1
                    dot = name.rfind('.')
                    kinds.append(_KIND_OF.get(name[dot + 1:].lower(), _OTHER) if dot > 0 else _OTHER)
                    names.append(name.encode('utf-8', 'surrogatepass'))
                    sizes.append(allocated)
                    dates.append(written)
                    ids.append(fid)
        except OSError:
            denied = True
        return folders, names, sizes, dates, kinds, ids, links, cloud, denied

    def _record(self, node, path, seen, folders, names, sizes, dates, kinds, ids, links, cloud, denied):
        base = path if path.endswith(os.sep) else path + os.sep
        with self.turn:
            self.links += links
            self.cloud += cloud
            if denied:
                self.denied += 1
                self.blocked.add(node)
            new = set(ids)
            if len(new) != len(ids) or not seen.isdisjoint(new):
                # Further names of the same data (hard links) take no space of their own.
                for i, fid in enumerate(ids):
                    if fid and fid in seen:
                        sizes[i] = 0
                    seen.add(fid)
            else:
                seen |= new
            self.first[node] = len(self.size)
            self.count[node] = len(names)
            self.text += b''.join(names)
            self.offset.extend(islice(accumulate(map(len, names), initial=self.offset[-1]), 1, None))
            self.size.extend(sizes)
            self.written.extend(dates)
            self.kind.frombytes(kinds)
            self.owner.extend(repeat(node, len(names)))
            added = {}
            for kind, allocated in zip(kinds, sizes):
                n = added.get(kind)
                added[kind] = (n[0] + 1, n[1] + allocated) if n else (1, allocated)
            for name in folders:
                self.pending.append((self._folder(name, node), base + name, seen))
            up = node
            while up >= 0:
                for kind, (n, allocated) in added.items():
                    self.files[up * _K + kind] += n
                    self.bytes[up * _K + kind] += allocated
                self.folders[up] += len(folders)
                up = self.parent[up]
            self.active -= 1
            if folders or not self.active:
                self.turn.notify_all()

    # --- reading -----------------------------------------------------------------

    def total(self, node):
        return sum(self.bytes[node * _K:(node + 1) * _K])

    def path_of(self, node):
        parts = []
        while node >= 0:
            if self.names[node]:
                parts.append(self.names[node])
            node = self.parent[node]
        return os.path.join(*reversed(parts)) if parts else ''

    def name_of(self, index):
        return self.text[self.offset[index]:self.offset[index + 1]].decode('utf-8', 'surrogatepass')

    def children(self, node):
        found, at = [], self.child[node]
        while at >= 0:
            found.append(at)
            at = self.sibling[at]
        return found

    def _volume(self, path):
        return self.volumes.get(path.casefold()) if path else None

    def summary(self):
        with self.turn:
            nodes = [n for n in self.root_nodes if self._volume(self.names[n])]
            used = sum(self._volume(self.names[n])['used'] for n in nodes)
            exact = bool(nodes) and len(nodes) == len(self.root_nodes)
            percent = min(99, int(100 * sum(map(self.total, nodes)) / used)) if exact and used else None
            running = self.status == 'running'
            return dict(id=self.id, status=self.status, error=self.error, roots=self.roots, all=self.everything,
                        files=len(self.size), folders=self.folders[0] if self.names else 0,
                        links=self.links, denied=self.denied, cloud=self.cloud, current=self.current,
                        moved=len(self.moved), percent=percent if running else 100,
                        elapsed=round(time.monotonic() - self.started if running else self.elapsed, 1))

    def view(self, node, limit):
        with self.turn:
            if not 0 <= node < len(self.names):
                raise ValueError('分析结果已变化，请重新分析')
            key = ('rows', node)
            rows = self.cache.get(key)
            if rows is None:
                rows = [(self.total(c), 0, c) for c in self.children(node)]
                begin = self.first[node]
                rows += [(self.size[i], 1, i) for i in range(begin, begin + self.count[node])]
                rows.sort(key=lambda r: (-r[0], r[1], r[2]))
                if self.status != 'running':
                    if len(self.cache) > 24:
                        self.cache.clear()
                    self.cache[key] = rows
            items = []
            for size, is_file, i in rows[:limit]:
                if is_file:
                    items.append(dict(id=f'f{i}', file=True, name=self.name_of(i), size=size, kind=KIND_IDS[self.kind[i]]))
                else:
                    volume = self._volume(self.names[i])
                    items.append(dict(id=f'd{i}', file=False, name=self.names[i], size=size, node=i,
                                      files=sum(self.files[i * _K:(i + 1) * _K]), denied=i in self.blocked,
                                      label=volume['label'] if volume else ''))
            crumbs, at = [], node
            while at >= 0:
                crumbs.append(dict(node=at, name=self.names[at]))
                at = self.parent[at]
            crumbs.reverse()
            path = self.path_of(node)
            volume = self._volume(path)
            if node == 0 and self.everything:
                parts = list(self.volumes.values())
                volume = {k: sum(v[k] for v in parts) for k in ('total', 'free', 'used')}
            home = self.volumes.get(path[:3].casefold())
            return dict(node=node, path=path, crumbs=crumbs, size=self.total(node), folders=self.folders[node],
                        files=sum(self.files[node * _K:(node + 1) * _K]), count=len(rows), items=items,
                        rest=sum(r[0] for r in rows[limit:]), denied=node in self.blocked,
                        kinds=[dict(id=k, size=self.bytes[node * _K + i], files=self.files[node * _K + i])
                               for i, k in enumerate(KIND_IDS)],
                        volume={k: volume[k] for k in ('total', 'free', 'used')} if volume else None,
                        disk=dict(letter=home['letter'], total=home['total']) if home else None)

    def largest(self, node, kind, days, offset, limit):
        """The biggest files below a folder, optionally of one kind or untouched for some time."""
        key = ('files', node, kind, days)
        with self.turn:
            if not 0 <= node < len(self.names):
                raise ValueError('分析结果已变化，请重新分析')
            hit = self.cache.get(key)
            if hit is None:
                # Copies: the columns must stay free to grow while this one is read.
                n = len(self.size)
                size = np.array(self.size, dtype=np.uint64)
                mask = np.ones(n, dtype=bool)
                if kind:
                    mask &= np.array(self.kind, dtype=np.uint8) == KIND_IDS.index(kind)
                if days:
                    mask &= np.array(self.written, dtype=np.int64) < int((time.time() - days * 86400) * 1e7) + _EPOCH
                if node:
                    # A parent always comes before its children.
                    below = bytearray(len(self.names))
                    below[node] = 1
                    for i in range(node + 1, len(self.names)):
                        if below[self.parent[i]]:
                            below[i] = 1
                    mask &= np.frombuffer(below, dtype=np.uint8)[np.array(self.owner, dtype=np.uint32)].astype(bool)
                index = np.flatnonzero(mask)
                total, amount = len(index), int(size[index].sum())
                if total > _BIG:
                    index = index[np.argpartition(size[index], total - _BIG)[total - _BIG:]]
                index = index[np.lexsort((index, -size[index].astype(np.int64)))]
                hit = (index.tolist(), total, amount)
                if self.status != 'running':
                    if len(self.cache) > 24:
                        self.cache.clear()
                    self.cache[key] = hit
            found, total, amount = hit
            rows = [self.row(i) for i in found[offset:offset + limit]]
        return dict(files=rows, listed=len(found), total=total, size=amount)

    def row(self, index):
        name = self.name_of(index)
        return dict(id=f'f{index}', name=name, path=os.path.join(self.path_of(self.owner[index]), name),
                    size=self.size[index], kind=KIND_IDS[self.kind[index]],
                    mtime=str((self.written[index] - _EPOCH) * 100))

    def find(self, path):
        """Node of a folder or index of a file given by path, None when it was not measured."""
        for node in self.root_nodes:
            root = self.names[node]
            if not inside(path, root):
                continue
            parts = Path(path).relative_to(root).parts
            for depth, part in enumerate(parts):
                want = part.casefold()
                hit = next((c for c in self.children(node) if self.names[c].casefold() == want), None)
                if hit is None:
                    if depth == len(parts) - 1:
                        begin = self.first[node]
                        for i in range(begin, begin + self.count[node]):
                            if self.name_of(i).casefold() == want:
                                return 'f', i
                    return None
                node = hit
            return 'd', node
        return None


def _known_folder(guid):
    class Guid(ctypes.Structure):
        _fields_ = [('a', ctypes.c_ulong), ('b', ctypes.c_ushort), ('c', ctypes.c_ushort), ('d', ctypes.c_ubyte * 8)]
    value = uuid.UUID(guid)
    shell, ole = ctypes.WinDLL('shell32'), ctypes.WinDLL('ole32')
    out = ctypes.c_wchar_p()
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    if shell.SHGetKnownFolderPath(ctypes.byref(Guid.from_buffer_copy(value.bytes_le)), 0, None, ctypes.byref(out)):
        return ''
    try:
        return out.value or ''
    finally:
        ole.CoTaskMemFree(out)


def landmarks(roots):
    """Places that often grow unnoticed, with what can be done about them."""
    if os.name != 'nt':
        return []
    env = os.environ.get
    windows = env('WINDIR', 'C:\\Windows')
    system = windows[:3]
    places = [
        ('下载', _known_folder('374DE290-123F-4565-9164-39C4925E467B'), '安装包和旧资料常留在这里'),
        ('桌面', _known_folder('B4BFCC3A-DB2C-424C-B029-7FE99A87C641'), '大文件可以挪到其他磁盘'),
        ('临时文件', os.path.realpath(env('TEMP', '')) if env('TEMP') else '', '可在 Windows 设置的“存储”中清理'),
        ('更新缓存', windows + '\\SoftwareDistribution\\Download', '可在 Windows 设置的“存储”中清理'),
        ('旧版 Windows', system + 'Windows.old', '升级后留下，可在 Windows 设置的“存储”中清理'),
        ('休眠文件', system + 'hiberfil.sys', '关闭休眠后由系统移除'),
        ('虚拟内存', system + 'pagefile.sys', '由系统管理，请勿删除'),
        ('应用数据', env('LOCALAPPDATA', ''), '各软件的缓存和数据，请在对应软件中清理'),
    ]
    places += [('系统回收站 ' + r[0], r[:3] + '$Recycle.Bin', '清空系统回收站即可释放') for r in roots if len(r) == 3]
    return [p for p in places if p[1]]


class StorageManager:
    """One analysis at a time, kept in memory until it is cleared or replaced."""

    def __init__(self, engine):
        self.engine = engine
        self.protected = _protected_roots(engine.data_dir)
        self.job = StorageJob()
        self.lock = threading.Lock()
        self.transfer = None

    def start(self, roots=None, everything=False):
        if everything and roots:
            raise ValueError('分析整台设备时不能同时指定文件夹')
        volumes = drives()
        if everything:
            paths = [Path(v['path']) for v in volumes if not v['removable']]
            volumes = [v for v in volumes if not v['removable']]
        else:
            paths = []
            for value in roots or []:
                root = safe_path(value, directory=True)
                root = safe_path(root.resolve(strict=True), directory=True)
                if not any(inside(root, p) for p in paths):
                    paths = [p for p in paths if not inside(p, root)] + [root]
        if not paths:
            raise ValueError('请选择要分析的磁盘或文件夹')
        with self.lock:
            if self.job.status == 'running':
                raise ValueError('已有分析正在进行，请先停止或等待完成')
            if self.transfer and self.transfer['status'] == 'running':
                raise ValueError('正在移动文件，请稍候')
            job = StorageJob(paths, everything, volumes)
            job.thread = threading.Thread(target=job.run, name='storage-main', daemon=True)
            job.thread.start()
            self.job = job
            self.transfer = None
            return job

    def current(self, job_id=None):
        with self.lock:
            if job_id is not None and (not job_id or job_id != self.job.id):
                raise ValueError('分析结果已变化，请重新分析')
            return self.job

    def state(self, node=0, limit=60):
        job = self.current()
        info = job.summary()
        info['view'] = job.view(node, limit) if job.id else None
        if job.id:
            path = info['view']['path']
            info['view']['system'] = not path or path == Path(path).anchor or self.fixed(path)
        return info

    def cancel(self, job_id):
        job = self.current(job_id)
        if job.status != 'running':
            return False
        job.stop.set()
        with job.turn:
            job.turn.notify_all()
        return True

    def clear(self):
        with self.lock:
            if self.transfer and self.transfer['status'] == 'running':
                raise ValueError('正在移动文件，请稍候')
            previous, self.job, self.transfer = self.job, StorageJob(), None
        previous.stop.set()
        with previous.turn:
            previous.turn.notify_all()
        if previous.thread:
            previous.thread.join(timeout=2)

    def close(self):
        if self.transfer:
            self.transfer['stop'].set()
        self.job.stop.set()

    def fixed(self, path):
        """Files of Windows and of installed programs are shown, never moved."""
        p = Path(path)
        return any(s.rstrip(' .').casefold() in _BLOCKED for s in p.parts) or any(inside(p, x) for x in self.protected)

    def files(self, job_id, node=0, kind='', days=0, offset=0, limit=50):
        if kind and kind not in KIND_IDS:
            raise ValueError('文件类型无效')
        job = self.current(job_id)
        data = job.largest(node, kind, days, offset, limit)
        for row in data['files']:
            row['state'] = 'ready'
            if self.fixed(row['path']):
                row['state'] = 'system'
                continue
            try:
                s = os.lstat(_extended(row['path']) if os.name == 'nt' else row['path'])
                if getattr(s, 'st_file_attributes', 0) & _UNAVAILABLE or s.st_nlink > 1:
                    row['state'] = 'system'
            except FileNotFoundError:
                row['state'] = 'gone'
            except OSError:
                row['state'] = 'system'
        return data

    def places(self, job_id):
        job = self.current(job_id)
        found = []
        for label, path, note in landmarks(job.roots):
            hit = job.find(path)
            if not hit:
                continue
            kind, i = hit
            size = job.size[i] if kind == 'f' else job.total(i)
            if size >= 32 << 20:
                found.append(dict(label=label, path=path, note=note, size=size, node=i if kind == 'd' else None))
        return sorted(found, key=lambda p: -p['size'])

    def _path(self, job, item):
        kind, digits = item[:1], item[1:]
        if kind not in ('d', 'f') or not digits.isascii() or not digits.isdecimal() or len(digits) > 10:
            raise ValueError('文件不在当前分析结果中')
        i = int(digits)
        if i >= len(job.names if kind == 'd' else job.size):
            raise ValueError('文件不在当前分析结果中')
        return job.path_of(i) if kind == 'd' else job.row(i)['path']

    def reveal(self, job_id, item):
        path = safe_path(self._path(self.current(job_id), item))
        if not os.path.lexists(_extended(str(path)) if os.name == 'nt' else path):
            raise ValueError('文件已移动或删除，请重新分析')
        _select_in_explorer(path)
        return dict(ok=True)

    # --- moving single files to the bin ------------------------------------------

    def move(self, job_id, items, confirm):
        if confirm != '移到回收站':
            raise ValueError('请确认移到回收站')
        job = self.current(job_id)
        if job.status == 'running':
            raise ValueError('请等待分析完成，或先停止分析')
        if not items or len(items) > 200 or len(set(items)) != len(items):
            raise ValueError('一次可以移动 1 到 200 个文件')
        wanted = []
        for item in items:
            path = self._path(job, item)
            if item[0] != 'f':
                raise ValueError('只能移动单个文件')
            if self.fixed(path):
                raise ValueError('系统和程序文件不能移动')
            wanted.append((item, path, job.written[int(item[1:])], os.lstat(_extended(path) if os.name == 'nt' else path).st_size))
        with self.lock:
            if self.transfer and self.transfer['status'] == 'running':
                raise ValueError('正在移动文件，请稍候')
            if not self.engine.work_lock.acquire(False):
                raise ValueError('已有任务正在执行')
            state = self.transfer = dict(id=uuid.uuid4().hex, status='running', done=0, bytes=0, count=len(wanted),
                                         total=sum(w[3] for w in wanted), name='', results=[], stop=threading.Event())
        threading.Thread(target=self._move, args=(job, state, wanted), name='storage-move', daemon=True).start()
        return self.moving()

    def _move(self, job, state, wanted):
        batch = uuid.uuid4().hex

        def read(n):
            state['bytes'] += n
        try:
            for item, path, written, _ in wanted:
                if state['stop'].is_set():
                    break
                state['name'] = os.path.basename(path)
                try:
                    moved = self.engine.isolate_file(batch, path, (written - _EPOCH) * 100, job.roots,
                                                     read, state['stop'].is_set)
                    job.moved.add(item)
                    state['results'].append(dict(id=item, path=path, ok=True, entry=moved))
                except InterruptedError:
                    break
                except Exception as exc:
                    state['results'].append(dict(id=item, path=path, ok=False, error=str(exc)))
                state['done'] += 1
        finally:
            self.engine.work_lock.release()
            state['status'] = 'cancelled' if state['stop'].is_set() else 'complete'

    def moving(self):
        state = self.transfer
        if not state:
            return dict(status='idle')
        return {k: list(v) if k == 'results' else v for k, v in state.items() if k != 'stop'}

    def stop_moving(self):
        if self.transfer:
            self.transfer['stop'].set()
        return self.moving()
