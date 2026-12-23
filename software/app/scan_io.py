"""Read-only scan helpers. Destructive operations always use filesystem.locked_file."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import stat

from .filesystem import SKIP_DIRS, io_path, locked_file, safe_path


def enumerate_files(config, visit, report, cancelled):
    """Yield a single authoritative lstat per entry including its Windows file ID.

    Each root is checked against excluded ancestors before scanning. Pruning any
    excluded entry before descent also excludes its entire subtree, in O(1)
    per entry regardless of the number of exclusion paths.
    """
    excluded = {os.path.normcase(x) for x in config['excludes']}
    extensions = {s.strip().lower().lstrip('.') for s in
                  config.get('extensions', '').replace('，', ',').split(',') if s.strip()}
    minimum = int(config.get('min_size', 0))
    stack = list(reversed(config['roots']))
    seen = set()
    while stack:
        parent = stack.pop()
        visit(parent)
        try:
            safe_path(parent, directory=True)
            directory = str(io_path(parent, directory_tree=True))
            # Keep deterministic ordering for the representative of each bucket.
            names = []
            with os.scandir(directory) as entries:
                for entry in entries:
                    if cancelled():
                        raise InterruptedError('扫描已取消')
                    names.append(entry.name)
            names.sort()
        except InterruptedError:
            raise
        except (OSError, ValueError) as exc:
            report(parent, exc)
            continue
        children = []
        for name in names:
            path = os.path.join(parent, name)
            visit(path)
            if (name.casefold() in SKIP_DIRS or name.casefold() == 'system volume information'
                    or os.path.normcase(path) in excluded):
                continue
            try:
                if os.name == 'nt' and (name.endswith((' ', '.')) or ':' in name or Path(name).is_reserved()):
                    raise ValueError('不支持设备名、数据流或以空格、句点结尾的路径')
                # DirEntry.stat on Windows returns zeros for dev/ino/nlink.
                st = os.lstat(os.path.join(directory, name))
                if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
                    raise ValueError('已跳过链接、联接或云占位项')
                if stat.S_ISDIR(st.st_mode):
                    children.append(path)
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                if st.st_nlink > 1:
                    raise ValueError('已跳过硬链接，避免重复计算空间')
                if st.st_size < minimum or (extensions and Path(name).suffix[1:].lower() not in extensions):
                    continue
                key = st.st_dev, st.st_ino
                if key in seen:
                    continue
                seen.add(key)
                yield path, name, st
            except InterruptedError:
                raise
            except (OSError, ValueError) as exc:
                report(path, exc)
        stack.extend(reversed(children))


if os.name == 'nt':
    from ctypes import wintypes as w
    import msvcrt

    class _UnicodeString(ctypes.Structure):
        _fields_ = [('length', w.USHORT), ('max_length', w.USHORT), ('value', w.LPWSTR)]

    class _ObjectAttributes(ctypes.Structure):
        _fields_ = [('length', w.ULONG), ('root', w.HANDLE), ('name', ctypes.POINTER(_UnicodeString)),
                    ('attributes', w.ULONG), ('security', w.LPVOID), ('quality', w.LPVOID)]

    class _IoStatus(ctypes.Structure):
        _fields_ = [('status', w.LPVOID), ('information', ctypes.c_size_t)]

    _nt = ctypes.WinDLL('ntdll')
    _open = _nt.NtOpenFile
    _open.argtypes = [ctypes.POINTER(w.HANDLE), w.ULONG, ctypes.POINTER(_ObjectAttributes),
                      ctypes.POINTER(_IoStatus), w.ULONG, w.ULONG]
    _open.restype = w.LONG
    _error = _nt.RtlNtStatusToDosError
    _error.argtypes = [w.LONG]
    _error.restype = w.ULONG
    _kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel.GetDriveTypeW.argtypes = [w.LPCWSTR]
    _kernel.GetDriveTypeW.restype = w.UINT
    _kernel.CloseHandle.argtypes = [w.HANDLE]
    _kernel.CloseHandle.restype = w.BOOL

    @contextmanager
    def scan_file(path):
        """Read a canonical local path emitted by enumerate_files, never a caller-supplied name.

        OBJ_DONT_REPARSE checks *all* path components at open time. This avoids
        repeated parent lstats and rejects a junction swapped in after traversal.
        FILE_SHARE_READ rejects concurrent writers/renames throughout the read.
        Callers also compare the opened handle's identity to the scan record.
        """
        if (len(path)<4 or path[1:3]!=':\\' or not path[0].isascii() or not path[0].isalpha()
                or ':' in path[2:] or _kernel.GetDriveTypeW(path[:3])==4):
            raise ValueError('仅支持本机普通文件')
        native = '\\??\\' + path
        length = len(native.encode('utf-16-le'))
        if length > 65532:
            raise ValueError('文件路径过长')
        name = _UnicodeString(length, length+2, native)
        attrs = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), None, ctypes.pointer(name),
                                  0x1000 | 0x40, None, None)  # DONT_REPARSE | CASE_INSENSITIVE
        h = w.HANDLE()
        ios = _IoStatus()
        # FILE_GENERIC_READ, FILE_SHARE_READ, FILE_NON_DIRECTORY_FILE |
        # FILE_SYNCHRONOUS_IO_NONALERT | FILE_SEQUENTIAL_ONLY
        status = _open(ctypes.byref(h), 0x120089, ctypes.byref(attrs), ctypes.byref(ios), 1, 0x64)
        if status < 0:
            if status & 0xffffffff in (0xc000000d, 0xc00000bb):
                # File systems that reject these NT open options use the
                # original full validation + CreateFileW path.
                with locked_file(path) as file:
                    yield file
                return
            raise ctypes.WinError(_error(status))
        try:
            fd = msvcrt.open_osfhandle(h.value, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            _kernel.CloseHandle(h)
            raise
        with os.fdopen(fd, 'rb') as file:
            yield file
else:
    scan_file = locked_file


def ordered_results(items, worker, cancelled, *, batch=24, workers=4):
    """Limit queued work and preserve deterministic ordering with a single writer."""
    workers = min(workers, os.cpu_count() or 1)
    if workers == 1 or len(items) < batch * 4:
        for item in items:
            if cancelled():
                raise InterruptedError('扫描已取消')
            yield worker(item)
        return

    def run_chunk(chunk):
        result = []
        for item in chunk:
            if cancelled():
                raise InterruptedError('扫描已取消')
            result.append(worker(item))
        return result

    pending = deque()
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='fingerprint') as pool:
        try:
            for i in range(0, len(items), batch):
                if cancelled():
                    raise InterruptedError('扫描已取消')
                pending.append(pool.submit(run_chunk, items[i:i+batch]))
                if len(pending) >= workers * 2:
                    yield from pending.popleft().result()
            while pending:
                yield from pending.popleft().result()
        finally:
            for task in pending:
                task.cancel()
