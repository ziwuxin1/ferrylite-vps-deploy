"""Windows user-scoped DPAPI and per-node locks for the FerryLite controller."""

import contextlib
import ctypes
from ctypes import wintypes
import errno
import os
from pathlib import Path
import stat
import time


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


if os.name == "nt":
    import msvcrt

    # Only load the operating system libraries from System32.
    _crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True, winmode=0x800)
    _kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    _free = _kernel32.LocalFree
    _free.argtypes = [ctypes.c_void_p]
    _free.restype = ctypes.c_void_p
    _protect = _crypt32.CryptProtectData
    _unprotect = _crypt32.CryptUnprotectData
    _blob_ptr = ctypes.POINTER(_Blob)
    for _func, _description in ((_protect, wintypes.LPCWSTR),
                                (_unprotect, ctypes.POINTER(wintypes.LPWSTR))):
        _func.argtypes = [_blob_ptr, _description, _blob_ptr, ctypes.c_void_p,
                          ctypes.c_void_p, wintypes.DWORD, _blob_ptr]
        _func.restype = wintypes.BOOL


def _dpapi(data, encrypt):
    if os.name != "nt":
        raise OSError("Windows DPAPI is unavailable.")
    if not isinstance(data, bytes) or len(data) > 0xFFFFFFFF:
        raise ValueError("Expected bytes within the Windows DPAPI size limit.")
    buffer = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(buffer))
    result = _Blob()
    function = _protect if encrypt else _unprotect
    try:
        # CRYPTPROTECT_UI_FORBIDDEN. Omit LOCAL_MACHINE to bind to this user.
        success = function(ctypes.byref(source), None, None, None, None, 1,
                           ctypes.byref(result))
        if not success:
            raise OSError(ctypes.get_last_error(), "Windows DPAPI operation failed.")
        return ctypes.string_at(result.data, result.size) if result.size else b""
    finally:
        ctypes.memset(source.data, 0, source.size)
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            _free(result.data)


def protect(data: bytes) -> bytes:
    """Protect bytes for the signed-in Windows user, with no plaintext fallback."""
    return _dpapi(data, True)


def unprotect(data: bytes) -> bytes:
    """Recover DPAPI-protected bytes in memory only."""
    return _dpapi(data, False)


def _check_path(path, is_dir=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if is_dir:
            raise
        return
    if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (is_dir and not stat.S_ISDIR(info.st_mode))
            or (not is_dir and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
        raise OSError("Unsafe Windows monitor storage path.")


@contextlib.contextmanager
def exclusive(directory, timeout=90):
    """Serialize a persistent per-node directory within a trusted user profile."""
    if os.name != "nt":
        raise OSError("Windows file locking is unavailable.")
    directory = Path(directory)
    if not directory.is_absolute():
        raise OSError("An absolute Windows storage path is required.")
    directory.mkdir(mode=0o700, exist_ok=True)
    _check_path(directory, is_dir=True)
    path = directory / ".monitor.lock"
    _check_path(path)
    # The lock file stays in place. Process exit releases the byte range.
    with path.open("a+b", buffering=0) as stream:
        stream.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise OSError("Windows monitor registration is busy.") from None
                time.sleep(0.1)
        try:
            for name in ("registration.json", "agent.json", "api-key.json", "komari.dpapi"):
                _check_path(directory / name)
            yield
        finally:
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
