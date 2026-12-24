import contextlib
import os

if os.name == 'nt':
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TH32CS_SNAPPROCESS = 0x2
    ERROR_ACCESS_DENIED = 5
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG), ('dwFlags', wintypes.DWORD),
                    ('szExeFile', wintypes.WCHAR * 260)]

    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Process32FirstW.argtypes = _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]


def is_running_elsewhere(paths):
    """
    Returns True if another process runs one of these executables. This also finds a packaged app that is still
    unpacking itself, before any of its own code runs. The system doesn't show where the programs of other users
    are, so those count if they have the same name.
    """
    paths = {os.path.normcase(os.path.realpath(path)) for path in paths}
    names = {_normalize_name(os.path.basename(path)) for path in paths}
    own = (os.getpid(), os.getppid())  # The parent of a packaged app is the process that unpacked it
    get_processes, get_executable = (_get_processes_windows, _get_executable_windows) if os.name == 'nt' else \
                                    (_get_processes_linux, _get_executable_linux)
    for pid, name in get_processes():
        if pid in own:
            continue
        path = get_executable(pid)
        if _normalize_name(name) in names if path is None else os.path.normcase(path) in paths:
            return True
    return False


def _normalize_name(name):
    return os.path.normcase(name) if os.name == 'nt' else name[:15]  # Linux cuts off the rest


def _get_processes_linux():
    for pid in filter(str.isdigit, os.listdir('/proc')):
        with contextlib.suppress(OSError):  # It ended
            with open(f'/proc/{pid}/comm', errors='replace') as f:
                yield int(pid), f.read().removesuffix('\n')


def _get_processes_windows():
    snapshot = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        raise OSError("can't list the running processes")
    try:
        entry = PROCESSENTRY32W(dwSize=ctypes.sizeof(PROCESSENTRY32W))
        found = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            yield entry.th32ProcessID, entry.szExeFile
            found = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snapshot)


def _get_executable_linux(pid):
    """Returns None if it belongs to another user."""
    try:
        return os.readlink(f'/proc/{pid}/exe')
    except PermissionError:
        return None
    except OSError:
        return ''  # It ended


def _get_executable_windows(pid):
    """Returns None if it belongs to another user."""
    process = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return None if ctypes.get_last_error() == ERROR_ACCESS_DENIED else ''
    try:
        path = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(path))
        if not _kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
            return ''  # Not another user's: those can't be opened at all. It is starting or ending right now
        return os.path.realpath(path.value)  # It has short names such as RUNNER~1 if the program was started with them
    finally:
        _kernel32.CloseHandle(process)
