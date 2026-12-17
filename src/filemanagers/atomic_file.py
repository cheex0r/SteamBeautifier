import contextlib
import os


@contextlib.contextmanager
def replace_when_complete(path):
    """
    Provides the path of a temporary file to write to, and moves it to the given path afterwards.
    If writing fails (for example because the disk is full), the existing file stays as it is.
    """
    temp_path = f'{path}.tmp'
    try:
        yield temp_path
        os.replace(temp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp_path)
        raise
