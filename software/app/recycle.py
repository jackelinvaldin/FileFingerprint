"""The application bin uses atomic same-volume renames, never a system trash API."""
import ctypes
import os
import uuid
from pathlib import Path

from .filesystem import BIN_DIR, inside, io_path, safe_path


def bin_near(source, roots=()):
    """A bin for a single file: in the analysed folder, in one already above the file, or
    in the highest folder that may be written to. A drive itself is never chosen for a
    file in a folder."""
    source = Path(source)
    above = [p for p in reversed(source.parents) if p != Path(source.anchor)] or [source.parent]
    home = Path.home()
    if inside(source, home):
        above = [p for p in above if inside(p, home)]
    existing = [p for p in above if io_path(p / BIN_DIR / '.filefingerprint').is_file()]
    problem = None
    chosen = [p for p in above if str(p) in set(map(str, roots))]
    for root in chosen + existing + above:
        try:
            return root, bin_target(source, dict(config=dict(roots=[str(root)])))
        except (OSError, ValueError) as exc:
            problem = exc
    raise problem


def bin_target(source, task):
    root = next(Path(r) for r in task['config']['roots'] if inside(source, r))
    folder = safe_path(root / BIN_DIR)
    marker = folder / '.filefingerprint'
    try:
        io_path(folder).mkdir(mode=0o700)
    except FileExistsError:
        # Do not hide, reuse or write to an unrelated pre-existing directory.
        safe_path(folder, directory=True)
        if not io_path(safe_path(marker)).is_file():
            raise ValueError('扫描目录下有同名文件夹，无法建立软件回收站')
    else:
        safe_path(folder, directory=True)
        io_path(safe_path(marker)).touch(exist_ok=False)
        if os.name == 'nt':
            from ctypes import wintypes as w
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.SetFileAttributesW.argtypes = [w.LPCWSTR, w.DWORD]
            kernel.SetFileAttributesW.restype = w.BOOL
            attr = io_path(folder).stat().st_file_attributes
            if not kernel.SetFileAttributesW(str(io_path(folder)), attr | 0x2):
                raise ctypes.WinError(ctypes.get_last_error())
    if io_path(source).stat().st_dev != io_path(folder).stat().st_dev:
        raise ValueError('源文件和软件回收站不在同一磁盘卷，已停止移动')
    # A new name on each move invalidates open confirmations from earlier moves.
    return safe_path(folder / (uuid.uuid4().hex + '.bin'))
