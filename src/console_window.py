"""
The console window of this app on Windows. The settings app is built to hide it when it was started without a
terminal (--hide-console of PyInstaller), for example from the Start menu: its own window is all there is to see.
Windows Terminal minimizes its window instead of hiding it.
"""
import os

IS_WINDOWS = os.name == 'nt'
SW_SHOW = 5

if IS_WINDOWS:
    import ctypes

    _kernel32 = ctypes.WinDLL('kernel32')
    _user32 = ctypes.WinDLL('user32')
    _kernel32.GetConsoleWindow.restype = ctypes.c_void_p
    _user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    _user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]


def is_hidden():
    """Returns True if nobody can see what this app prints, or type an answer."""
    if not IS_WINDOWS:
        return False
    window = _kernel32.GetConsoleWindow()
    return bool(window) and not _user32.IsWindowVisible(window)


def show():
    """Call this before text that the user has to see. Does nothing if the console is there already."""
    if is_hidden():
        _user32.ShowWindow(_kernel32.GetConsoleWindow(), SW_SHOW)
