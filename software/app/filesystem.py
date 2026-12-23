"""Windows reads and mutations use the same locked handle to prevent path races."""
import os
import stat
import ctypes
import hashlib
import threading
from pathlib import Path
from contextlib import contextmanager

CHUNK = 1024 * 1024
_buffers = threading.local()
QUARANTINE = '.fingerprint-quarantine'  # Existing 2.2 entries remain recoverable.
BIN_DIR = '.filefingerprint-bin'
PRIVATE_DIRS = {BIN_DIR, QUARANTINE}
SKIP_DIRS = PRIVATE_DIRS | {'$recycle.bin'}

def io_path(path, *, directory_tree=False):
    """Use extended local Win32 names for I/O only, never for storage or display."""
    p=Path(path)
    if os.name=='nt' and (directory_tree or len(str(p))>=120) and not str(p).startswith('\\\\'):
        return Path('\\\\?\\'+str(p))
    return p

def is_reparse(p):
    s = os.lstat(io_path(p))
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s, 'st_file_attributes', 0) & 0x400)

def safe_path(path, directory=False):
    value = os.path.expanduser(str(path))
    if not Path(value).is_absolute() or '\0' in value:
        raise ValueError('请使用完整的本机路径')
    p = Path(os.path.abspath(value))
    if any(part.casefold() == '$recycle.bin' for part in p.parts):
        raise ValueError('请勿访问系统回收站目录')
    if os.name == 'nt' and (str(p).startswith('\\\\') or ':' in str(p)[2:]):
        raise ValueError('仅支持本机磁盘普通路径，不支持网络路径或数据流')
    if os.name == 'nt' and ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) == 4:
        raise ValueError('不支持映射网络磁盘，请选择本机文件夹')
    # Check the parent chain first. A dangling junction must not be treated
    # like a missing regular file merely because exists() follows its target.
    for part in [*reversed(p.parents), p]:
        if os.name == 'nt' and part.name and (part.name.endswith((' ', '.')) or part.is_reserved()):
            raise ValueError('不支持设备名或以空格、句点结尾的路径')
        try:
            if is_reparse(part):
                raise ValueError('路径包含符号链接、联接或重解析点')
        except FileNotFoundError:
            break
    if directory and not io_path(p).is_dir():
        raise ValueError('文件夹不存在')
    return p

def inside(p, root):
    try:
        Path(p).relative_to(root)
        return True
    except ValueError:
        return False

def signature(s):
    return {'dev': str(s.st_dev), 'ino': str(s.st_ino), 'size': s.st_size,
            'mtime': str(s.st_mtime_ns)}

def check_signature(s, expected):
    if signature(s) != {k: expected[k] for k in ('dev', 'ino', 'size', 'mtime')}:
        raise ValueError('文件已变化，请重新扫描')
    if not stat.S_ISREG(s.st_mode) or s.st_nlink > 1 or getattr(s, 'st_file_attributes', 0) & 0x400:
        raise ValueError('仅处理普通文件；硬链接不进入清理')

@contextmanager
def locked_file(path, mutate=False):
    p = safe_path(path)
    if is_reparse(p):
        raise ValueError('跳过链接文件')
    if os.name == 'nt':
        import msvcrt
        from ctypes import wintypes as w
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        kernel.CreateFileW.restype = w.HANDLE
        # SHARE_READ only: writers/renamers cannot change a verified file while held.
        h = kernel.CreateFileW('\\\\?\\' + str(p), 0x80000000 | (0x10000 if mutate else 0),
                               1, None, 3, 0x00200000 | 0x08000000, None)
        if h == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            fd = msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            kernel.CloseHandle(w.HANDLE(h))
            raise
        with os.fdopen(fd, 'rb') as f:
            s = os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400:
                raise ValueError('不是可处理的普通文件')
            yield f
    else:
        with open(p, 'rb') as f:
            yield f

def _buffer(name):
    # Reuse storage per worker. A tiny file should not allocate a fresh 1 MiB
    # block on every read and another on every end-of-file probe.
    buf = getattr(_buffers, name, None)
    if buf is None:
        buf = bytearray(CHUNK)
        setattr(_buffers, name, buf)
    return buf

def digest(f, on_read=None, cancelled=None):
    f.seek(0)
    h = hashlib.sha256()
    buf = _buffer('first')
    while True:
        if cancelled and cancelled():
            raise InterruptedError('扫描已取消')
        n = f.readinto(buf)
        if n is None:
            raise OSError('文件读取未完成')
        if not n:
            return h.hexdigest()
        h.update(memoryview(buf)[:n])
        if on_read:
            on_read(n)

def equal(a, b, on_read=None, cancelled=None):
    a.seek(0); b.seek(0)
    first, second = _buffer('first'), _buffer('second')
    while True:
        if cancelled and cancelled():
            raise InterruptedError('扫描已取消')
        x, y = a.readinto(first), b.readinto(second)
        if x is None or y is None:
            raise OSError('文件读取未完成')
        if on_read:
            on_read(x + y)
        if x != y:
            return False
        if not x:
            return True
        same = first == second if x == CHUNK else first[:x] == second[:x]
        if not same:
            return False

def rename_handle(f, source, target):
    target = safe_path(target)
    if io_path(target).exists():
        raise FileExistsError('目标已存在，禁止覆盖')
    if os.name != 'nt':
        # Tests on other OSs use link/unlink for no-replace semantics.
        os.link(source, target); os.unlink(source)
        return
    import msvcrt
    from ctypes import wintypes as w
    name = '\\\\?\\' + str(target)
    length = len(name.encode('utf-16-le'))
    class Rename(ctypes.Structure):
        _fields_ = [('replace', w.BOOL), ('root', w.HANDLE), ('length', w.DWORD),
                    ('name', w.WCHAR * (length // 2 + 1))]
    info = Rename(False, None, length, name)
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.SetFileInformationByHandle.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.SetFileInformationByHandle.restype = w.BOOL
    if not k.SetFileInformationByHandle(w.HANDLE(msvcrt.get_osfhandle(f.fileno())), 3,
                                        ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())

def delete_handle(f, source):
    """Mark only the already-verified, locked private bin file for deletion on close."""
    p=safe_path(source)
    if p.parent.name.casefold() not in PRIVATE_DIRS:
        raise ValueError('只能彻底删除软件回收站内的文件')
    if os.name!='nt':
        if not os.path.samestat(os.fstat(f.fileno()),p.stat()):
            raise ValueError('回收站中的文件已变化')
        p.unlink()
        return
    import msvcrt
    from ctypes import wintypes as w
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.SetFileInformationByHandle.argtypes=[w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD]
    kernel.SetFileInformationByHandle.restype=w.BOOL
    # FileDispositionInfo is a single BOOLEAN, not a path-based delete request.
    disposition=ctypes.c_ubyte(1)
    if not kernel.SetFileInformationByHandle(w.HANDLE(msvcrt.get_osfhandle(f.fileno())),4,
                                              ctypes.byref(disposition),ctypes.sizeof(disposition)):
        raise ctypes.WinError(ctypes.get_last_error())
