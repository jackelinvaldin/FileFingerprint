"""Metadata-only, session-scoped file lookup independent of duplicate scanning."""
from __future__ import annotations

import ctypes
import os
import stat
import sys
import threading
import time
import uuid
from array import array
from pathlib import Path

from .filesystem import SKIP_DIRS, inside, io_path, safe_path, signature


# Check these names before touching the entry, even when it is a search root.
_BLOCKED = SKIP_DIRS | {'system volume information', 'appdata', 'application data',
                        'local settings', 'programdata', 'windows', 'program files',
                        'program files (x86)', 'recovery', '$windows.~bt', '$winreagent'}
_UNAVAILABLE = (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_SYSTEM |
                stat.FILE_ATTRIBUTE_OFFLINE | 0x40000 | 0x400000)  # cloud placeholders


def fixed_drives() -> list[Path]:
    """Never open a network or removable drive to test whether it is present."""
    if os.name != 'nt':
        raise ValueError('全机查找仅支持 Windows 本机固定磁盘')
    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    drives = []
    for i in range(26):
        if mask & (1 << i):
            drive = chr(65 + i) + ':\\'
            if kernel.GetDriveTypeW(drive) == 3:  # DRIVE_FIXED
                drives.append(Path(drive))
    return drives


def _protected_roots(data_dir: Path) -> tuple[Path, ...]:
    protected = [Path(data_dir).resolve()]
    if os.name == 'nt':
        for key in ('WINDIR', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData',
                    'LOCALAPPDATA', 'APPDATA'):
            if os.environ.get(key):
                protected.append(Path(os.environ[key]))
    if getattr(sys, 'frozen', False):
        protected.append(Path(sys.executable).resolve().parent)
    return tuple(protected)


def _validate_root(value, protected):
    raw = Path(value)
    if any(p.rstrip(' .').casefold() in _BLOCKED for p in raw.parts):
        raise ValueError('请不要查找系统目录、应用数据或回收站')
    root = safe_path(value, directory=True)
    # Canonicalise local Windows short-name aliases before applying exclusions.
    root = safe_path(root.resolve(strict=True), directory=True)
    if root == Path(root.anchor):
        raise ValueError('请指定资料文件夹，或使用全机查找')
    if (any(p.casefold() in _BLOCKED for p in root.parts)
            or any(inside(root, p) for p in protected)):
        raise ValueError('请不要查找系统目录或应用数据目录')
    return root


def _select_in_explorer(path: Path):
    """Use the shell's select-item API, with no command line or file execution."""
    if os.name != 'nt':
        raise ValueError('文件定位仅支持 Windows 桌面')
    from ctypes import wintypes as w

    ole = ctypes.WinDLL('ole32')
    shell = ctypes.WinDLL('shell32')
    ole.CoInitializeEx.argtypes = [w.LPVOID, w.DWORD]
    ole.CoInitializeEx.restype = ctypes.c_long
    ole.CoTaskMemFree.argtypes = [w.LPVOID]
    ole.CoTaskMemFree.restype = None
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    shell.SHParseDisplayName.argtypes = [w.LPCWSTR, w.LPVOID, ctypes.POINTER(w.LPVOID),
                                         w.DWORD, w.LPVOID]
    shell.SHParseDisplayName.restype = ctypes.c_long
    shell.SHOpenFolderAndSelectItems.argtypes = [w.LPVOID, w.UINT, w.LPVOID, w.DWORD]
    shell.SHOpenFolderAndSelectItems.restype = ctypes.c_long
    result = ole.CoInitializeEx(None, 2)
    if result < 0 and result != -2147417850:  # RPC_E_CHANGED_MODE means COM is ready.
        raise ValueError('无法连接资源管理器')
    item = w.LPVOID()
    try:
        if (shell.SHParseDisplayName(str(path), None, ctypes.byref(item), 0, None) < 0
                or not item.value
                or shell.SHOpenFolderAndSelectItems(item, 0, None, 0) < 0):
            raise ValueError('无法定位此文件，请确认文件位置或复制路径')
    finally:
        if item.value:
            ole.CoTaskMemFree(item)
        if result >= 0:
            ole.CoUninitialize()


class FinderJob:
    def __init__(self, roots=(), all_drives=False):
        self.id = uuid.uuid4().hex if roots else ''
        self.roots = tuple(roots)
        self.all_drives = all_drives
        self.status = 'running' if roots else 'idle'
        self.current = self.error = ''
        self.skipped = 0
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.query_lock = threading.Lock()
        self.thread = None

        # Compact append-only columns. A million rows need no million Python
        # dictionaries, UUIDs or repeated absolute parent paths.
        self.folders = []
        self.parents = array('I')
        self.names = []
        self.sizes = array('Q')
        self.times = array('q')
        self.rare_times = {}  # NTFS also permits timestamps outside signed nanoseconds.
        self.filter = None
        self.cursor = 0
        self.matches = array('I')

    def page_item(self, index):
        name = self.names[index]
        return dict(id=f'{self.id}-{index}', name=name,
                    path=os.path.join(self.folders[self.parents[index]], name),
                    size=self.sizes[index], mtime=str(self.rare_times.get(index, self.times[index])))

    def search(self, q, extensions, page, limit):
        needle = q.strip().casefold().replace('/', os.sep)
        path_query = os.sep in needle
        exts = frozenset(x.strip().casefold().lstrip('.') for x in
                         extensions.replace('，', ',').split(',') if x.strip().lstrip('.'))
        begin = (page - 1) * limit
        with self.query_lock:
            # The producer only appends. The captured length is a stable
            # snapshot, so keyword matching never blocks traversal or cancel.
            with self.lock:
                total = len(self.names)
                info = dict(id=self.id, status=self.status, roots=list(map(str, self.roots)),
                            all=self.all_drives, total=total, skipped=self.skipped,
                            current=self.current, error=self.error, page=page, limit=limit)
            if not (needle or exts):
                rows = range(total)
            else:
                if self.filter != (needle, exts):
                    self.filter = (needle, exts)
                    self.matches = array('I')
                    self.cursor = 0
                # Reusing a filter for polling or paging touches only new rows.
                previous = -1
                for i in range(self.cursor, total):
                    name = self.names[i]
                    if exts:
                        stem, _, suffix = name.rpartition('.')
                        if not stem or suffix.casefold() not in exts:
                            continue
                    if needle:
                        parent = self.parents[i]
                        if parent != previous:
                            previous = parent
                            base = self.folders[parent].casefold()
                            if not base.endswith(os.sep):
                                base += os.sep
                            folder_match = needle in base
                        if not folder_match:
                            item = name.casefold()
                            if needle not in (base + item if path_query else item):
                                continue
                    self.matches.append(i)
                self.cursor = total
                rows = self.matches
            info['matched'] = len(rows)
            info['files'] = [self.page_item(i) for i in rows[begin:begin + limit]]
            return info

    def run(self, protected):
        status = 'complete'
        pending = []
        skipped = 0
        folder = ''
        last_flush = 0

        def flush():
            nonlocal skipped, last_flush
            with self.lock:
                self.skipped += skipped
                skipped = 0
                self.current = folder
                if pending:
                    if not self.folders or self.folders[-1] != folder:
                        self.folders.append(folder)
                    parent = len(self.folders) - 1
                    for name, size, mtime in pending:
                        self.parents.append(parent)
                        self.sizes.append(size)
                        if not -(1 << 63) <= mtime < (1 << 63):
                            self.rare_times[len(self.names)] = mtime
                            mtime = 0
                        self.times.append(mtime)
                        self.names.append(name)
                    pending.clear()
            last_flush = time.monotonic()

        try:
            stack = list(reversed(self.roots))
            protected_keys = {os.path.normcase(str(p)) for p in protected}
            while stack and not self.stop.is_set():
                directory = stack.pop()
                folder = str(directory)
                if time.monotonic() - last_flush > .12:
                    flush()
                try:
                    # Check all ancestors again just before entering a directory:
                    # a junction may have replaced a previously ordinary folder.
                    safe_path(directory, directory=True)
                    with os.scandir(io_path(directory, directory_tree=True)) as entries:
                        for entry in entries:
                            if self.stop.is_set():
                                break
                            try:
                                name = entry.name
                                if (name.rstrip(' .').casefold() in _BLOCKED
                                        or name.endswith((' ', '.'))):
                                    skipped += 1
                                    continue
                                data = entry.stat(follow_symlinks=False)
                                if (getattr(data, 'st_file_attributes', 0) & _UNAVAILABLE
                                        or stat.S_ISLNK(data.st_mode)):
                                    skipped += 1
                                    continue
                                if stat.S_ISDIR(data.st_mode):
                                    child = directory / name
                                    if os.path.normcase(str(child)) in protected_keys:
                                        skipped += 1
                                    else:
                                        stack.append(child)
                                elif stat.S_ISREG(data.st_mode):
                                    pending.append((name, data.st_size, data.st_mtime_ns))
                                    if len(pending) >= 512:
                                        flush()
                                else:
                                    skipped += 1
                            except (ValueError, OSError):
                                skipped += 1
                except (ValueError, OSError):
                    skipped += 1
                if pending:
                    flush()
        except Exception as exc:
            self.error = str(exc) or '内存不足，请缩小查找范围'
            status = 'failed'
        finally:
            with self.lock:
                self.skipped += skipped
                self.current = ''
                self.status = 'cancelled' if self.stop.is_set() else status


class FinderManager:
    """One active in-memory result set, independent of the scanner lock."""
    def __init__(self, data_dir):
        self.protected = _protected_roots(data_dir)
        self.job = FinderJob()
        self.lock = threading.Lock()

    def start(self, roots=None, all_drives=False):
        if all_drives and roots:
            raise ValueError('全机查找不能同时指定文件夹')
        if not all_drives and not roots:
            raise ValueError('请选择要查找的文件夹或明确选择全机查找')
        paths = fixed_drives() if all_drives else []
        for value in roots or []:
            root = _validate_root(value, self.protected)
            if not any(inside(root, p) for p in paths):
                paths = [p for p in paths if not inside(p, root)]
                paths.append(root)
        if not paths:
            raise ValueError('没有可用的本机固定磁盘，请选择文件夹')
        with self.lock:
            if self.job.status == 'running':
                raise ValueError('已有快速查找正在进行，请先取消或等待完成')
            job = FinderJob(paths, all_drives)
            job.thread = threading.Thread(target=job.run, args=(self.protected,),
                                          name='file-finder', daemon=True)
            job.thread.start()
            self.job = job
            return job

    def search(self, q='', extensions='', page=1, limit=50):
        with self.lock:
            job = self.job
        return job.search(q, extensions, page, limit)

    def cancel(self, job_id):
        with self.lock:
            if not job_id or self.job.id != job_id or self.job.status != 'running':
                return False
            self.job.stop.set()
            return True

    def clear(self):
        with self.lock:
            previous = self.job
            self.job = FinderJob()
            previous.stop.set()
        if previous.thread:
            previous.thread.join(timeout=1)

    def find_file(self, file_id):
        owner, _, suffix = file_id.partition('-')
        with self.lock:
            job = self.job
            if (not owner or owner != job.id or len(suffix) > 10
                    or not suffix.isascii() or not suffix.isdecimal()):
                raise ValueError('查找结果已变化，请重新查找')
            index = int(suffix)
            with job.lock:
                if not 0 <= index < len(job.names):
                    raise ValueError('文件不在当前查找结果中')
                row = job.page_item(index)

        path = safe_path(row['path'])
        if (any(s.casefold() in _BLOCKED for s in path.parts)
                or any(inside(path, p) for p in self.protected)
                or not any(inside(path, root) for root in job.roots)):
            raise ValueError('文件超出查找范围')
        info = os.lstat(io_path(path))
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & _UNAVAILABLE
                or info.st_size != row['size'] or str(info.st_mtime_ns) != row['mtime']):
            raise ValueError('文件已移动或变更，请重新查找')
        # On Windows, scandir reports no file ID. Refresh it here, where the
        # preview code can compare the subsequently opened handle to this ID.
        row.update(signature(info), sha=None)
        with self.lock:
            if job is not self.job:
                raise ValueError('查找结果已变化，请重新查找')
        return row

    def reveal(self, file_id):
        row = self.find_file(file_id)
        _select_in_explorer(Path(row['path']))
        return {'ok': True}
