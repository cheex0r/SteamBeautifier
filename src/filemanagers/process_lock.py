import os

if os.name == 'nt':
    import msvcrt
else:
    import fcntl


class ProcessLock:
    """Only one process can hold it. The system releases it when the process ends, also after a crash."""

    def __init__(self, path):
        try:
            self._file = open(path, 'ab')
        except PermissionError:
            if not os.path.exists(path):
                raise
            self._file = open(path, 'rb')  # Another user may have created it

    def acquire(self):
        """Returns False if another process has it. Raises OSError if the file system doesn't support locks."""
        try:
            if os.name == 'nt':
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (BlockingIOError, PermissionError):
            return False

    def close(self):
        self._file.close()
