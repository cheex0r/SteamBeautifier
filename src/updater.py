"""Replaces the standalone executables with the ones from the latest GitHub release."""
import contextlib
import glob
import hashlib
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

import requests

import console_window
from api_proxies.constants import REQUEST_TIMEOUT
from filemanagers.file_manager_base import FileManagerBase
from filemanagers.process_lock import ProcessLock
from running_processes import is_running_elsewhere
from version import __version__

LATEST_RELEASE_URL = 'https://api.github.com/repos/cheex0r/SteamBeautifier/releases/latest'
EXE_SUFFIX = '.exe' if os.name == 'nt' else ''
MAIN_ASSET = f'steam_beautifier{EXE_SUFFIX}'
CONFIG_ASSET = f'steam_beautifier_config{EXE_SUFFIX}'
LOCK_NAME = 'steam_beautifier_update.lock'
SELF_TEST_TIMEOUT = 120  # Seconds. The first start is slow on some devices, for example because of a virus scan
LOCK_PATIENCE = 10  # Seconds. Virus scanners often keep a new file open for a moment
RETRY_AFTER = 3 * 24 * 60 * 60  # Seconds. Some problems, such as a full disk, are gone after a while


class UpdateError(Exception):
    """The release can't be installed on this device. The current version is still in place."""


class BusyError(UpdateError):
    """Nothing is wrong with the release, so the next start tries it again."""


class NotRestoredError(UpdateError):
    """The new version can't be started, and the previous one could not be put back."""


def is_packaged():
    return getattr(sys, 'frozen', False)


def is_supported():
    """Only released executables update themselves. A local build would be replaced by an older version."""
    return is_packaged() and 'dev' not in __version__


def get_main_app():
    """Returns the command that starts Steam Beautifier itself from its settings app, or None if it isn't next to it."""
    if is_packaged():
        path = os.path.join(os.path.dirname(os.path.realpath(sys.executable)), MAIN_ASSET)
        return [path] if os.path.exists(path) else None
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'main.py')]


def start_main_app(command):
    """
    Doesn't wait for it. It shares the terminal of this app, which stays open until both are done. If this app has
    hidden its console, it gets one of its own, where its progress can be seen. Raises OSError.
    """
    if is_packaged():
        subprocess.Popen(command, env=_get_clean_environment(),
                         creationflags=subprocess.CREATE_NEW_CONSOLE if console_window.is_hidden() else 0)
    else:
        subprocess.Popen(command, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@contextlib.contextmanager
def clean_environment():
    """For starting another program from this process, such as the browser: a packaged app would make it use our files."""
    if not is_packaged():
        yield
        return
    original = dict(os.environ)
    clean = _get_clean_environment()
    os.environ.clear()
    os.environ.update(clean)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(original)


def remember_setting(is_enabled):
    """So that a version that can't read the settings can still be replaced, see main."""
    if was_enabled() != is_enabled:
        with contextlib.suppress(OSError):
            _change_state(auto_update=is_enabled)


def was_enabled():
    return _load_state().get('auto_update', False)


def find_update(timeout=REQUEST_TIMEOUT):
    """
    Returns the latest release if it is newer than this version, otherwise None. Leaves out a release that
    didn't work on this device in the last days, because each attempt downloads it again and delays the start of Steam.
    Raises requests.RequestException if GitHub can't be reached.
    """
    response = requests.get(LATEST_RELEASE_URL, headers={'Accept': 'application/vnd.github+json'}, timeout=timeout)
    response.raise_for_status()
    release = response.json()
    if _parse_version(release['tag_name']) <= _parse_version(__version__):
        return None
    state = _load_state()
    if release['tag_name'] == state.get('failed_version') and 0 <= time.time() - state.get('failed_at', 0) < RETRY_AFTER:
        return None
    return release


def install_update(release, on_progress=lambda completed, total: None, time_limit=math.inf):
    """
    Raises requests.Timeout if the download and the test take longer than time_limit (in seconds), or did so before.
    Downloads and checks all executables before the first one is replaced. Afterwards, import nothing new:
    a packaged app loads its modules from its executable, which is a different file now.
    """
    assets = {asset['name']: asset for asset in release['assets']}
    updates = []
    for path, name in _get_executables():
        if name not in assets:
            raise UpdateError(f"{release['tag_name']} has no {name}")
        updates.append((path, assets[name]))

    total = sum(asset['size'] for _, asset in updates)
    completed = 0
    start = time.monotonic()
    deadline = start + time_limit
    if time_limit < math.inf and _load_state().get('slow_version') == release['tag_name']:
        raise requests.Timeout("the last attempt took too long")
    with _as_only_updater():
        paths = [path for path, _ in updates]
        try:
            # Before the download, which would be useless otherwise
            _check_nothing_else_runs(paths)
            for path in paths:
                _check_replaceable(path, deadline)
            for path, asset in updates:
                for size in _download(asset, f'{path}.new', deadline):
                    completed += size
                    on_progress(completed, total)
                # The settings app may never have been made executable
                os.chmod(f'{path}.new', stat.S_IMODE(os.stat(path).st_mode) | stat.S_IRWXU)
                _self_test(f'{path}.new', release['tag_name'].removeprefix('v'), deadline)
            _check_nothing_else_runs(paths)
            _replace_all(paths)
        except BusyError:
            raise
        except requests.RequestException:
            if time.monotonic() >= deadline:
                with contextlib.suppress(OSError):
                    _change_state(slow_version=release['tag_name'])
            raise
        except (UpdateError, OSError) as e:
            if not completed and time.monotonic() - start < LOCK_PATIENCE:
                raise  # Trying again costs nothing
            _remember_failure(release)
            raise UpdateError(f"{e}. {release['tag_name']} won't be tried again for a few days") from e
        finally:
            for path in paths:
                _remove_if_possible(f'{path}.new')


def restart(release):
    """
    Runs the new version in this window, and returns its exit code. If it can't be started, for example because
    a virus scanner blocks it, this puts the previous version back and raises UpdateError. If that isn't possible
    either, it raises NotRestoredError. This process can't load any more modules then, see install_update.
    """
    command = [os.path.realpath(sys.executable), *sys.argv[1:]]
    try:
        return _retry_while_locked(lambda: subprocess.call(command, env=_get_clean_environment()))
    except OSError as e:
        *others, main_path = [path for path, _ in _get_executables()]
        is_restored, note = False, ''
        with contextlib.suppress(OSError, UpdateError), _as_only_updater(LOCK_PATIENCE):
            # This app first: if that fails, the others also stay at the new version, which fits together.
            # If the user puts it back later, its next start does the same with the others
            is_restored = _restore(main_path)
            if is_restored:
                note = _restore_others(others)
        _remember_failure(release)
        if not is_restored:
            name, backup = os.path.basename(main_path), os.path.basename(_get_backup(main_path))
            raise NotRestoredError(f"{release['tag_name']} can't be started ({e}), and the previous version could not be put back. "
                                   f"If it still doesn't start later, delete {name} and rename {backup} to {name}") from e
        raise UpdateError(f"{release['tag_name']} can't be started ({e}). It won't be tried again for a few days{note}") from e


def remove_old_files():
    """
    The previous version is kept until the new one has started, and Windows can't delete it while it runs.
    Also removes what is left of an update that was interrupted. If this app still has the version of a backup,
    that update wasn't finished or was undone, so this puts back the other executables.
    """
    paths = [path for path, _ in _get_executables()]
    leftovers = [name for path in paths for name in glob.glob(f'{glob.escape(path)}.*')
                 if re.fullmatch(r'(\.\d[\w.]*)?\.(old|new)', name[len(path):])]
    if not leftovers:
        return
    with contextlib.suppress(OSError, UpdateError), _as_only_updater():
        for path in paths[:-1]:
            backup = _get_backup(path)
            if os.path.exists(backup):
                try:
                    _check_nothing_else_runs([path])
                    os.replace(backup, path)
                except (OSError, UpdateError):
                    leftovers.remove(backup)  # The next start tries it again
        for name in leftovers:
            _remove_if_possible(name)


@contextlib.contextmanager
def _as_only_updater(patience=0):
    """The lock is next to the executables, because several users of a computer may share them."""
    with contextlib.closing(ProcessLock(os.path.join(os.path.dirname(os.path.realpath(sys.executable)), LOCK_NAME))) as lock:
        deadline = time.monotonic() + patience
        while not lock.acquire():
            if time.monotonic() >= deadline:
                raise BusyError("another copy of the app is already updating")
            time.sleep(0.2)
        yield


def _check_nothing_else_runs(paths):
    """A packaged app reads its modules from its executable while it runs, so it breaks if that is a different file."""
    if is_running_elsewhere(paths):
        raise BusyError("Steam Beautifier or its settings are also open in another window. Trying again next time")


def _get_state_file():
    return FileManagerBase('updates.json')


def _load_state():
    """Reads the file directly: this also has to work if a new version has a bug in its settings code."""
    try:
        with open(_get_state_file()._get_file_path()) as f:
            return dict(json.load(f))
    except (OSError, ValueError, TypeError):
        return {}


def _change_state(**changes):
    _get_state_file().save_file({**_load_state(), **changes})


def _remember_failure(release):
    with contextlib.suppress(OSError):
        _change_state(failed_version=release['tag_name'], failed_at=time.time())


def _parse_version(text):
    match = re.fullmatch(r'v?(\d+)\.(\d+)(?:\.(\d+))?', text)
    if not match:
        raise UpdateError(f"'{text}' is not a version number")
    return tuple(int(part or 0) for part in match.groups())


def _get_executables():
    """Returns (path, name in the release). This app is last: it only counts as updated once the others are."""
    main_path = os.path.realpath(sys.executable)
    config_path = os.path.join(os.path.dirname(main_path), CONFIG_ASSET)
    executables = [(config_path, CONFIG_ASSET)] if os.path.exists(config_path) else []
    return executables + [(main_path, MAIN_ASSET)]


def _get_backup(path):
    """The name of the previous version. The version number is always the one of this app, see remove_old_files."""
    return f'{path}.{__version__}.old'


def _download(asset, path, deadline):
    """Yields the size of each part. Raises if the file isn't exactly the one that was published."""
    expected_hash = asset.get('digest') or ''
    if not expected_hash.startswith('sha256:'):
        raise UpdateError(f"GitHub has no checksum for {asset['name']}")
    file_hash = hashlib.sha256()
    timeout = tuple(min(seconds, max(deadline - time.monotonic(), 1)) for seconds in REQUEST_TIMEOUT)
    # Open the file first: there is no need to download anything if this folder is read-only
    with open(path, 'wb') as f, requests.get(asset['browser_download_url'], stream=True, timeout=timeout) as response:
        response.raise_for_status()
        for chunk in response.iter_content(64 * 1024):
            if time.monotonic() > deadline:
                raise requests.Timeout("the download takes too long")
            f.write(chunk)
            file_hash.update(chunk)
            yield len(chunk)
        # Media PCs and handhelds are often switched off without warning
        f.flush()
        os.fsync(f.fileno())
    if f'sha256:{file_hash.hexdigest()}' != expected_hash:
        raise UpdateError(f"the download of {asset['name']} is damaged")


def _self_test(path, version, deadline=math.inf):
    """An app that doesn't start could never update itself again, so make sure that the new one works here."""
    # Not pipes: reading those would wait for all processes that the new version starts, however long they run
    with tempfile.TemporaryFile() as output_file, tempfile.TemporaryFile() as error_file:
        try:
            # The new session puts all of its processes in one group, see _stop
            process = _retry_while_locked(lambda: subprocess.Popen(
                [path, '--version'], env=_get_clean_environment(), stdin=subprocess.DEVNULL,
                stdout=output_file, stderr=error_file, start_new_session=True), deadline)
        except OSError as e:
            if time.monotonic() >= deadline:
                raise requests.Timeout("the new version can't be tested in time") from e
            raise UpdateError(f"the new version doesn't start on this device ({e})") from e
        remaining = max(deadline - time.monotonic(), 0)
        try:
            exit_code = process.wait(min(SELF_TEST_TIMEOUT, remaining))
        except subprocess.TimeoutExpired as e:
            if remaining < SELF_TEST_TIMEOUT:
                raise requests.Timeout("the test of the new version takes too long") from e  # It may still work
            raise UpdateError("the new version doesn't respond on this device") from e
        finally:
            if process.returncode is None:
                _stop(process)
        output, errors = (_read_text(file) for file in (output_file, error_file))
    if exit_code != 0 or output != version:
        reason = (errors or output or 'no output').splitlines()[-1]
        raise UpdateError(f"the new version doesn't work on this device ({reason})")


def _read_text(file):
    file.seek(0)
    return file.read().decode('utf-8', 'replace').strip()


def _stop(process):
    """Also ends its child processes: a packaged app consists of two processes, and the second one does the work."""
    if os.name == 'nt':
        taskkill = os.path.join(os.environ.get('SystemRoot', 'C:\\Windows'), 'System32', 'taskkill.exe')
        with contextlib.suppress(OSError):
            subprocess.call([taskkill, '/F', '/T', '/PID', str(process.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.wait()


def _check_replaceable(path, deadline=math.inf):
    """Tries what _replace does with a second name of the executable, so that nothing can happen to the real one."""
    if os.name != 'nt':
        return
    if not os.access(path, os.W_OK):
        raise UpdateError(f"{os.path.basename(path)} is write-protected")
    _remove_if_possible(f'{path}.old')
    try:
        os.link(path, f'{path}.old')
        with open(f'{path}.new', 'wb'):
            pass
        _retry_while_locked(lambda: os.replace(f'{path}.new', f'{path}.old'), deadline)
    except OSError as e:
        if time.monotonic() >= deadline:
            raise requests.Timeout(f"{os.path.basename(path)} is locked for too long") from e
        raise UpdateError(f"Windows can't safely replace {os.path.basename(path)} in this folder ({e})") from e
    finally:
        _remove_if_possible(f'{path}.new')
        _remove_if_possible(f'{path}.old')


def _replace_all(paths):
    replaced = []
    try:
        for path in paths:
            _replace(path, f'{path}.new')
            replaced.append(path)
    except (OSError, BusyError) as e:
        note = _restore_others(replaced)
        if not note:
            raise
        raise (BusyError if isinstance(e, BusyError) else UpdateError)(f'{e}{note}') from e


def _replace(path, new_path):
    """Keeps the previous version, see _get_backup. There is always a working file at path, even if the device is switched off."""
    backup = _get_backup(path)
    is_first = not os.path.exists(backup)  # Otherwise the file at path is from an update that could not be undone yet
    if is_first:
        _back_up(path, backup)
    try:
        _replace_patiently(new_path, path)
    except (OSError, BusyError):
        if is_first:
            _remove_if_possible(backup)
        raise


def _back_up(path, backup):
    try:
        # Windows only overwrites a running executable if that has a second name
        os.link(path, backup)
    except OSError:
        if os.name == 'nt':
            raise
        # Some file systems, such as exFAT, have no second names. The backup must never be incomplete
        temp_path = f"{backup.removesuffix('.old')}.new"
        shutil.copy2(path, temp_path)
        with open(temp_path, 'rb+') as f:
            os.fsync(f.fileno())
        os.replace(temp_path, backup)


def _restore(path):
    """Returns False if the new version is still there."""
    try:
        _replace_patiently(_get_backup(path), path)
        return True
    except (OSError, BusyError):
        return False


def _restore_others(paths):
    """For all executables but this app. Leaves what fails to remove_old_files, and returns a note about it for the user."""
    failed = [path for path in paths if not _restore(path)]
    names = ' and '.join(os.path.basename(path) for path in failed)
    return f". {names} could not be put back yet. The next start tries it again" if failed else ''


def _replace_patiently(source, target):
    def replace():
        _check_nothing_else_runs([target])  # Each time: the user may have opened it in the meantime
        os.replace(source, target)

    _retry_while_locked(replace)


def _retry_while_locked(action, deadline=math.inf):
    """Repeats it on PermissionError, for LOCK_PATIENCE seconds or until the deadline."""
    deadline = min(deadline, time.monotonic() + LOCK_PATIENCE)
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.2)


def _get_clean_environment():
    """Without the changes that PyInstaller made for this process, which would make the other one use our files."""
    environment = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')
    if os.name != 'nt':
        original = environment.pop('LD_LIBRARY_PATH_ORIG', None)
        environment.pop('LD_LIBRARY_PATH', None)
        if original is not None:
            environment['LD_LIBRARY_PATH'] = original
    return environment


def _remove_if_possible(path):
    with contextlib.suppress(OSError):
        os.remove(path)
