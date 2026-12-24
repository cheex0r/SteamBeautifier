import contextlib
import hashlib
import io
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import requests
from rich.console import Console

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import configure
import main
import running_processes
import updater
from filemanagers.process_lock import ProcessLock
from running_processes import is_running_elsewhere


def make_release(files, tag='v9.0.0'):
    return {'tag_name': tag, 'assets': [
        {'name': name, 'size': len(content), 'digest': f'sha256:{hashlib.sha256(content).hexdigest()}',
         'browser_download_url': f'https://example.test/{name}'} for name, content in files.items()]}


class UpdaterTestCase(unittest.TestCase):
    """Keeps the files of the updater out of the settings folder of whoever runs the tests."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = patch.dict(os.environ, {'APPDATA': folder.name, 'XDG_CONFIG_HOME': folder.name})
        settings.start()
        self.addCleanup(settings.stop)


class TestFindUpdate(UpdaterTestCase):
    def find(self, latest, current):
        response = MagicMock(json=lambda: {'tag_name': latest})
        with patch('requests.get', return_value=response), patch.object(updater, '__version__', current):
            return updater.find_update()

    def test_only_newer_versions_are_installed(self):
        self.assertTrue(self.find('v1.2.10', '1.2.9'))
        self.assertTrue(self.find('v1.3', '1.2.9'))
        self.assertIsNone(self.find('v1.2.3', '1.2.3'))
        self.assertIsNone(self.find('v1.2', '1.2.0'))
        self.assertIsNone(self.find('v1.2.3', '1.3.0'))

    def test_unknown_version_is_rejected(self):
        with self.assertRaises(updater.UpdateError):
            self.find('nightly', '1.2.3')

    def test_version_that_failed_is_skipped(self):
        updater._change_state(failed_version='v1.3.0', failed_at=time.time())
        self.assertIsNone(self.find('v1.3.0', '1.2.3'))
        self.assertTrue(self.find('v1.3.1', '1.2.3'))
        # The problem may be gone after a few days, or the clock was wrong
        for failed_at in (time.time() - updater.RETRY_AFTER, time.time() + 1000):
            updater._change_state(failed_at=failed_at)
            self.assertTrue(self.find('v1.3.0', '1.2.3'))

    def test_development_builds_are_not_updated(self):
        with patch.object(sys, 'frozen', True, create=True):
            self.assertFalse(updater.is_supported())  # With the version number in the repository
            with patch.object(updater, '__version__', '1.2.3'):
                self.assertTrue(updater.is_supported())


class TestInstallUpdate(UpdaterTestCase):
    NEW = {updater.MAIN_ASSET: b'new main', updater.CONFIG_ASSET: b'new config'}

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.realpath(folder.name)
        self.main_path = self.write('renamed by the user.exe', b'old main')
        self.config_path = self.write(updater.CONFIG_ASSET, b'old config')
        self.served = dict(self.NEW)
        self.run = MagicMock(side_effect=self.make_process(b'9.0.0\n'))
        self.download_time = 0
        for target in (patch.object(sys, 'executable', self.main_path), patch('requests.get', side_effect=self.serve),
                       patch.object(updater.subprocess, 'Popen', self.run), patch.object(updater, 'LOCK_PATIENCE', 0.5)):
            target.start()
            self.addCleanup(target.stop)

    def open_lock(self):
        return ProcessLock(os.path.join(self.folder, updater.LOCK_NAME))

    @staticmethod
    def make_process(stdout=b'', stderr=b'', exit_code=0):
        def start(*args, **kwargs):
            kwargs['stdout'].write(stdout)
            kwargs['stderr'].write(stderr)
            return MagicMock(returncode=exit_code, wait=lambda timeout: exit_code)
        return start

    def write(self, name, content):
        path = os.path.join(self.folder, name)
        with open(path, 'wb') as f:
            f.write(content)
        os.chmod(path, 0o755)
        return path

    def read(self, path):
        with open(path, 'rb') as f:
            return f.read()

    def serve(self, url, **kwargs):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.side_effect = lambda size: time.sleep(self.download_time) or [self.served[url.rsplit('/', 1)[1]]]
        return response

    def assert_unchanged(self):
        self.assertEqual((self.read(self.main_path), self.read(self.config_path)), (b'old main', b'old config'))
        self.assertEqual(self.list_files(), 2)

    def list_files(self):
        return len(set(os.listdir(self.folder)) - {updater.LOCK_NAME})

    def test_replaces_both_executables(self):
        progress = []
        updater.install_update(make_release(self.NEW), lambda *args: progress.append(args))
        self.assertEqual((self.read(self.main_path), self.read(self.config_path)), (b'new main', b'new config'))
        self.assertEqual(progress[-1], (18, 18))
        self.assertTrue(os.access(self.main_path, os.X_OK))
        with patch.object(updater, '__version__', '9.0.0'):  # The new version starts
            updater.remove_old_files()
        self.assertEqual(self.read(self.config_path), b'new config')
        self.assertEqual(self.list_files(), 2)

    def test_configuration_app_is_optional(self):
        os.remove(self.config_path)
        updater.install_update(make_release(self.NEW))
        self.assertEqual(self.read(self.main_path), b'new main')
        self.assertFalse(os.path.exists(self.config_path))

    def test_changed_download_is_rejected(self):
        self.served[updater.MAIN_ASSET] = b'tampered'
        with self.assertRaisesRegex(updater.UpdateError, 'damaged'):
            updater.install_update(make_release(self.NEW))
        self.assert_unchanged()
        self.assertEqual(self.run.call_count, 1)  # The file that was changed isn't started

    def test_download_without_checksum_is_rejected(self):
        release = make_release(self.NEW)
        release['assets'][0]['digest'] = None
        with self.assertRaisesRegex(updater.UpdateError, 'checksum'):
            updater.install_update(release)
        self.assert_unchanged()

    def test_incomplete_release_is_rejected(self):
        with self.assertRaisesRegex(updater.UpdateError, 'has no'):
            updater.install_update(make_release({updater.MAIN_ASSET: b'new main'}))
        self.assert_unchanged()

    def test_new_version_must_work(self):
        for result, message in ((OSError('Exec format error'), 'Exec format error'),
                                (self.make_process(stderr=b"GLIBC_2.99' not found\n", exit_code=1), 'GLIBC_2.99'),
                                (self.make_process(b'1.0.0\n'), '1.0.0'), (self.make_process(), 'no output')):
            self.run.side_effect = result
            with self.assertRaisesRegex(updater.UpdateError, message):
                updater.install_update(make_release(self.NEW))
            self.assert_unchanged()
            self.assertEqual(updater._load_state()['failed_version'], 'v9.0.0')

    def test_warnings_of_the_new_version_are_ignored(self):
        self.run.side_effect = self.make_process(b'9.0.0\n', b'cannot change locale\n')
        updater.install_update(make_release(self.NEW))
        self.assertEqual(self.read(self.main_path), b'new main')

    @unittest.skipIf(os.name == 'nt', 'Windows has no such permission')
    def test_settings_app_without_execute_permission(self):
        os.chmod(self.config_path, 0o644)
        updater.install_update(make_release(self.NEW))
        self.assertTrue(os.access(self.config_path, os.X_OK))

    def test_only_failures_after_a_download_are_remembered(self):
        self.served[updater.MAIN_ASSET] = b'damaged'
        with self.assertRaisesRegex(updater.UpdateError, 'few days'):
            updater.install_update(make_release(self.NEW))
        self.assertEqual(updater._load_state()['failed_version'], 'v9.0.0')
        updater._change_state(failed_version=None)
        for problem in (patch.object(updater, 'open', side_effect=PermissionError('read-only'), create=True),
                        patch('requests.get', side_effect=requests.ConnectionError()),
                        patch.object(updater, 'is_running_elsewhere', side_effect=[False, True])):
            self.served = dict(self.NEW)
            with problem, self.assertRaises((updater.UpdateError, OSError)):
                updater.install_update(make_release(self.NEW))
            self.assert_unchanged()
            with open(updater._get_state_file()._get_file_path()) as f:
                self.assertNotIn('v9.0.0', f.read())

    def test_slow_download_is_stopped(self):
        self.download_time = 0.2
        with self.assertRaises(requests.Timeout):
            updater.install_update(make_release(self.NEW), time_limit=0.1)
        self.assert_unchanged()
        # The next quick attempt doesn't even start, but one with enough time does
        self.assertEqual(updater._load_state(), {'slow_version': 'v9.0.0'})
        self.download_time = 0
        with patch('requests.get') as get, self.assertRaises(requests.Timeout):
            updater.install_update(make_release(self.NEW), time_limit=30)
        get.assert_not_called()
        updater.install_update(make_release(self.NEW))
        self.assertEqual(self.read(self.main_path), b'new main')

    def test_previous_version_is_back_if_the_new_one_cannot_be_started(self):
        updater.install_update(make_release(self.NEW))
        with patch.object(subprocess, 'call', side_effect=PermissionError('blocked')), self.assertRaisesRegex(updater.UpdateError, 'blocked'):
            updater.restart(make_release(self.NEW))
        self.assert_unchanged()
        self.assertEqual(updater._load_state()['failed_version'], 'v9.0.0')

    def test_lost_connection_does_not_count_as_slow(self):
        with patch('requests.get', side_effect=requests.ConnectionError()), self.assertRaises(requests.ConnectionError):
            updater.install_update(make_release(self.NEW), time_limit=30)
        self.assertEqual(updater._load_state(), {})

    def test_short_lock_does_not_stop_the_update(self):
        replace, attempts = os.replace, []

        def fail_twice(source, target):
            if target == self.main_path:
                attempts.append(source)
                if len(attempts) < 3:
                    raise PermissionError('in use')
            replace(source, target)

        with patch('os.replace', side_effect=fail_twice), patch.object(updater, 'LOCK_PATIENCE', 20):
            updater.install_update(make_release(self.NEW))
        self.assertEqual((self.read(self.main_path), len(attempts)), (b'new main', 3))

    def test_previous_version_cannot_be_put_back(self):
        updater.install_update(make_release(self.NEW))
        replace = os.replace

        def fail_for_main(source, target):
            if target == self.main_path:
                raise PermissionError('in use')
            replace(source, target)

        with patch.object(subprocess, 'call', side_effect=PermissionError('blocked')), \
             patch('os.replace', side_effect=fail_for_main), self.assertRaisesRegex(updater.NotRestoredError, 'could not be put back'):
            updater.restart(make_release(self.NEW))
        self.assertEqual(self.read(updater._get_backup(self.main_path)), b'old main')
        self.assertEqual(self.read(self.config_path), b'new config')  # Fits to the main app
        # The user follows the message
        os.replace(updater._get_backup(self.main_path), self.main_path)
        updater.remove_old_files()
        self.assert_unchanged()
        updater.install_update(make_release(self.NEW))
        with contextlib.closing(self.open_lock()) as other:
            other.acquire()
            with patch.object(subprocess, 'call', side_effect=PermissionError('blocked')), self.assertRaises(updater.NotRestoredError):
                updater.restart(make_release(self.NEW))

    def test_waits_for_other_updates(self):
        with contextlib.closing(self.open_lock()) as other:
            other.acquire()
            with self.assertRaisesRegex(updater.UpdateError, 'already updating'):
                updater.install_update(make_release(self.NEW))
        self.assert_unchanged()

    def test_waits_for_other_copies(self):
        # The second one starts during the download
        for running, downloads in (([True], 0), ([False, True], 2)):
            self.run.reset_mock()
            with patch.object(updater, 'is_running_elsewhere', side_effect=running), \
                 self.assertRaisesRegex(updater.UpdateError, 'another window'):
                updater.install_update(make_release(self.NEW))
            self.assert_unchanged()
            self.assertEqual(self.run.call_count, downloads)

    def test_file_system_without_locks(self):
        with patch.object(ProcessLock, 'acquire', side_effect=OSError('No locks available')), self.assertRaisesRegex(OSError, 'No locks'):
            updater.install_update(make_release(self.NEW))
        self.assert_unchanged()

    def test_leftovers_are_removed_unless_an_update_is_running(self):
        for suffix in ('.old', '.new'):
            self.write(f'{updater.CONFIG_ASSET}{suffix}', b'x')
        with contextlib.closing(self.open_lock()) as other:
            other.acquire()
            updater.remove_old_files()
            self.assertEqual(self.list_files(), 4)
        updater.remove_old_files()
        self.assert_unchanged()

    def test_file_system_without_second_names(self):
        with patch('os.link', side_effect=OSError(1, 'not supported')):
            if os.name == 'nt':  # There would be a moment without an executable
                with self.assertRaisesRegex(updater.UpdateError, 'not supported'):
                    updater.install_update(make_release(self.NEW))
                self.assert_unchanged()
                self.run.assert_not_called()
            else:
                updater.install_update(make_release(self.NEW))
                self.assertEqual((self.read(self.main_path), self.read(self.config_path)), (b'new main', b'new config'))

    @unittest.skipUnless(os.name == 'nt', 'Linux ignores this')
    def test_read_only_executable(self):
        os.chmod(self.main_path, stat.S_IREAD)
        self.addCleanup(os.chmod, self.main_path, stat.S_IWRITE)
        with self.assertRaisesRegex(updater.UpdateError, 'write-protected'):
            updater.install_update(make_release(self.NEW))
        self.assert_unchanged()
        self.run.assert_not_called()

    def test_short_lock_does_not_stop_the_start(self):
        start = self.make_process(b'9.0.0\n')
        attempts = []

        def fail_once(command, **kwargs):
            attempts.append(command[0])
            if attempts.count(command[0]) == 1:
                raise PermissionError('in use')
            return start(command, **kwargs)

        self.run.side_effect = fail_once
        updater.install_update(make_release(self.NEW))
        self.assertEqual((self.read(self.main_path), len(attempts)), (b'new main', 4))
        with patch.object(subprocess, 'call', side_effect=[PermissionError('in use'), 7]):
            self.assertEqual(updater.restart(make_release(self.NEW)), 7)
        self.assertEqual(self.read(self.main_path), b'new main')

    def test_locked_start_does_not_delay_steam(self):
        self.run.side_effect = PermissionError('in use')
        with patch.object(updater, 'LOCK_PATIENCE', 60), self.assertRaises(requests.Timeout):
            updater.install_update(make_release(self.NEW), time_limit=0.5)
        self.assert_unchanged()
        self.assertEqual(updater._load_state(), {'slow_version': 'v9.0.0'})

    def test_copy_that_is_opened_while_waiting_for_a_lock(self):
        replace, opened = os.replace, []

        def fail_for_main(source, target):
            if target == self.main_path:
                opened.append(target)
                raise PermissionError('in use')
            replace(source, target)

        with patch('os.replace', side_effect=fail_for_main), patch.object(updater, 'LOCK_PATIENCE', 60), \
             patch.object(updater, 'is_running_elsewhere', side_effect=lambda paths: any(path in opened for path in paths)), \
             self.assertRaisesRegex(updater.BusyError, 'another window'):
            updater.install_update(make_release(self.NEW))
        self.assertEqual(len(opened), 1)
        self.assert_unchanged()
        self.assertEqual(updater._load_state(), {})

    def test_next_start_puts_the_settings_app_back(self):
        replace = os.replace

        def fail(source, target):
            if target == self.main_path or source == updater._get_backup(self.config_path) and target == self.config_path:
                raise PermissionError('in use')
            replace(source, target)

        def update():
            with patch('os.replace', side_effect=fail), self.assertRaisesRegex(updater.UpdateError, 'next start'):
                updater.install_update(make_release(self.NEW))
            self.assertEqual((self.read(self.main_path), self.read(self.config_path)), (b'old main', b'new config'))

        update()
        with patch.object(updater, 'is_running_elsewhere', return_value=True):
            updater.remove_old_files()
        self.assertEqual(self.read(self.config_path), b'new config')
        updater.remove_old_files()
        self.assert_unchanged()
        # The second failed update must not replace the backup with the new version
        update()
        update()
        updater.remove_old_files()
        self.assert_unchanged()
        # A later update or a newer version that was installed by hand makes that unnecessary
        for install in (lambda: updater.install_update(make_release(self.NEW)),
                        lambda: self.write('renamed by the user.exe', b'new main')):
            self.write('renamed by the user.exe', b'old main')
            self.write(updater.CONFIG_ASSET, b'old config')
            update()
            install()
            with patch.object(updater, '__version__', '9.0.0'):
                updater.remove_old_files()
            self.assertEqual((self.read(self.main_path), self.read(self.config_path)), (b'new main', b'new config'))
            self.assertEqual(self.list_files(), 2)

    def test_interrupted_update_is_undone(self):
        replace = os.replace

        def switch_off(source, target):
            if target == self.main_path:
                raise KeyboardInterrupt
            replace(source, target)

        for link in (os.link, MagicMock(side_effect=OSError(1, 'not supported'))) if os.name != 'nt' else (os.link,):
            with patch('os.replace', side_effect=switch_off), patch('os.link', link), self.assertRaises(KeyboardInterrupt):
                updater.install_update(make_release(self.NEW))
            self.assertEqual((self.read(self.main_path), self.read(self.config_path)), (b'old main', b'new config'))
            updater.remove_old_files()
            self.assert_unchanged()

    @unittest.skipUnless(os.name == 'nt', 'Linux ignores such locks')
    def test_short_lock_does_not_stop_the_check(self):
        replace, attempts = os.replace, []

        def fail_once(source, target):
            attempts.append(target)
            if len(attempts) == 1:
                raise PermissionError('in use')
            replace(source, target)

        with patch('os.replace', side_effect=fail_once):
            updater.install_update(make_release(self.NEW))
        self.assertEqual(attempts[:2], [f'{self.config_path}.old'] * 2)
        self.assertEqual(self.read(self.main_path), b'new main')

    @unittest.skipUnless(os.name == 'nt', 'Linux ignores such locks')
    def test_check_that_fails_slowly_does_not_delay_every_start(self):
        def update(error, patience, **limit):
            with patch('os.replace', side_effect=lambda source, target, replace=os.replace:
                       replace(source, target) if target.endswith('.json') else self.fail_with(error)), \
                 patch.object(updater, 'LOCK_PATIENCE', patience), self.assertRaises((updater.UpdateError, requests.Timeout)) as raised:
                updater.install_update(make_release(self.NEW), **limit)
            self.assert_unchanged()
            return raised.exception, updater._load_state()

        self.assertEqual(update(OSError('not supported'), 60)[1], {})  # Fails right away
        self.assertEqual(update(PermissionError('denied'), 60, time_limit=0.5)[1], {'slow_version': 'v9.0.0'})
        error, state = update(PermissionError('denied'), 0.5)
        self.assertEqual(state['failed_version'], 'v9.0.0')
        self.assertRegex(str(error), "can't safely replace.*a few days")

    @staticmethod
    def fail_with(error):
        raise error

    def test_other_files_of_the_user_are_kept(self):
        for name in ('renamed by the user.exe.backup.old', f'{updater.CONFIG_ASSET}.txt'):
            self.write(name, b'x')
        self.write(f'{updater.CONFIG_ASSET}.new', b'x')
        updater.remove_old_files()
        self.assertEqual(self.list_files(), 4)

    def test_failed_replacement_is_undone(self):
        replace = os.replace

        def fail_for_new_main(source, target):
            if target == self.main_path:
                raise PermissionError('in use')
            replace(source, target)

        with patch('os.replace', side_effect=fail_for_new_main), self.assertRaisesRegex(updater.UpdateError, 'in use'):
            updater.install_update(make_release(self.NEW))
        self.assert_unchanged()
        self.assertEqual(updater._load_state()['failed_version'], 'v9.0.0')


class TestRealProcesses(unittest.TestCase):
    def test_new_version_that_hangs_is_ended_with_its_child_processes(self):
        with tempfile.TemporaryDirectory() as folder:
            pid_file = os.path.join(folder, 'pid')
            # The child process keeps the output open, like the second process of a packaged app
            child = f"import os, time; open({pid_file!r}, 'w').write(str(os.getpid())); time.sleep(60)"
            parent = f'import subprocess, sys; subprocess.call([sys.executable, "-c", {child!r}])'
            popen = subprocess.Popen
            start = time.monotonic()
            with patch.object(updater, 'SELF_TEST_TIMEOUT', 3), \
                 patch.object(updater.subprocess, 'Popen', lambda command, **kwargs: popen(
                     [sys.executable, '-c', parent] if command[0] == 'new' else command, **kwargs)):
                with self.assertRaisesRegex(updater.UpdateError, "doesn't respond"):
                    updater._self_test('new', '9.0.0')
            self.assertLess(time.monotonic() - start, 20)
            with open(pid_file) as f:
                self.assertTrue(self.has_ended(int(f.read())))

    def test_slow_self_test_is_not_a_failure(self):
        popen = subprocess.Popen
        with patch.object(updater.subprocess, 'Popen', lambda command, **kwargs: popen(
                [sys.executable, '-c', 'import time; time.sleep(60)'] if command[0] == 'new' else command, **kwargs)):
            start = time.monotonic()
            with self.assertRaises(requests.Timeout):
                updater._self_test('new', '9.0.0', time.monotonic() + 0.5)
            self.assertLess(time.monotonic() - start, 20)

    @unittest.skipUnless(os.name == 'nt', 'Windows only')
    def test_program_that_is_ending_is_not_one_of_another_user(self):
        with patch.object(running_processes, '_kernel32', MagicMock(QueryFullProcessImageNameW=MagicMock(return_value=0))) as kernel32:
            self.assertEqual(running_processes._get_executable_windows(1), '')
            kernel32.OpenProcess.return_value = None
            for error, expected in ((5, None), (87, '')):
                with patch('ctypes.get_last_error', return_value=error):
                    self.assertEqual(running_processes._get_executable_windows(1), expected)

    def test_programs_of_other_users_count_by_name(self):
        name = 'steam_beautifier.exe' if os.name == 'nt' else 'steam_beautifie'
        system = 'windows' if os.name == 'nt' else 'linux'
        for path, expected in ((None, True), ('', False), (os.path.realpath('elsewhere'), False)):
            with patch.object(running_processes, f'_get_processes_{system}', return_value=[(-1, name)]), \
                 patch.object(running_processes, f'_get_executable_{system}', return_value=path):
                self.assertEqual(is_running_elsewhere(['folder/steam_beautifier' + updater.EXE_SUFFIX]), expected)
                self.assertFalse(is_running_elsewhere(['folder/other']))

    @staticmethod
    def has_ended(pid):
        for _ in range(50):
            if os.name == 'nt':
                running = str(pid) in subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True).stdout
            else:
                running = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()[:1] not in ('', 'Z')
            if not running:
                return True
            time.sleep(0.1)
        return False

    def test_finds_running_executables(self):
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, 'my app'))
            # Keep the name: on newer Ubuntu versions, one program contains all of these tools and checks what it is called
            tool = 'ping.exe' if os.name == 'nt' else 'sleep'
            path = os.path.join(folder, 'my app', tool)
            shutil.copy(shutil.which(tool), path)
            self.assertFalse(is_running_elsewhere([path]))
            process = subprocess.Popen([path, '-n', '30', '127.0.0.1'] if os.name == 'nt' else [path, '30'], stdout=subprocess.DEVNULL)
            try:
                self.assertTrue(is_running_elsewhere(['other', path]))
                self.assertFalse(is_running_elsewhere(['other']))
            finally:
                process.kill()
                process.wait()
            self.assertFalse(is_running_elsewhere([path]))

    @unittest.skipUnless(os.name == 'nt', 'Windows only')
    def test_finds_executables_started_with_a_short_path(self):
        import ctypes
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, 'a long folder name'))
            short = ctypes.create_unicode_buffer(1000)
            ctypes.windll.kernel32.GetShortPathNameW(os.path.join(folder, 'a long folder name'), short, len(short))
            path = os.path.join(short.value, 'app.exe')
            shutil.copy(shutil.which('ping'), path)
            process = subprocess.Popen([path, '-n', '30', '127.0.0.1'], stdout=subprocess.DEVNULL)
            try:
                self.assertTrue(is_running_elsewhere([path]))
            finally:
                process.kill()
                process.wait()

    @unittest.skipUnless(os.name == 'nt', 'Linux can always replace a running file')
    def test_running_executable_is_never_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'app.exe')
            shutil.copy(os.path.join(os.environ['SystemRoot'], 'System32', 'PING.EXE'), path)
            with open(f'{path}.new', 'wb') as f:
                f.write(b'new')
            process = subprocess.Popen([path, '-n', '30', '127.0.0.1'], stdout=subprocess.DEVNULL)
            try:
                replace = os.replace
                # A rename of the file itself would leave nothing at its path for a moment
                with patch('os.replace', side_effect=replace) as calls, patch.object(updater, 'is_running_elsewhere', return_value=False):
                    updater._replace(path, f'{path}.new')
                calls.assert_called_once_with(f'{path}.new', path)
                self.assertIsNone(process.poll())
                with open(path, 'rb') as f:
                    self.assertEqual(f.read(), b'new')
            finally:
                process.kill()
                process.wait()


class TestProcessLock(unittest.TestCase):
    def test_is_released_when_the_process_ends(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'x.lock')
            source = os.path.join(os.path.dirname(__file__), '..', 'src')
            script = "import sys; sys.path.append(sys.argv[1]); from filemanagers.process_lock import ProcessLock; " \
                     "lock = ProcessLock(sys.argv[2]); print(lock.acquire(), flush=True); sys.stdin.read()"
            process = subprocess.Popen([sys.executable, '-c', script, source, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(process.stdout.readline().strip(), 'True')
                with contextlib.closing(ProcessLock(path)) as lock:
                    self.assertFalse(lock.acquire())
                    process.kill()
                    # Windows may need a moment to release it
                    self.assertTrue(any(lock.acquire() or time.sleep(0.1) for _ in range(50)))
            finally:
                process.kill()
                process.communicate()


class TestEnvironment(unittest.TestCase):
    def test_new_process_does_not_use_our_files(self):
        with patch.dict(os.environ, {'LD_LIBRARY_PATH': '/tmp/_MEI1', 'LD_LIBRARY_PATH_ORIG': '/own'}):
            environment = updater._get_clean_environment()
        self.assertEqual(environment['PYINSTALLER_RESET_ENVIRONMENT'], '1')
        if os.name != 'nt':
            self.assertEqual(environment['LD_LIBRARY_PATH'], '/own')


class TestMain(UpdaterTestCase):
    CONFIG = {'remove_whats_new': False, 'launch': False, 'bigpicture': False, 'steam_id': '*'}

    def run_main(self, find_update, install_update=None, supported=True, load_error=None, restart=(3,), steam_path='steam', **config):
        output = io.StringIO()
        with patch.object(main, 'ConfigFileManager') as manager, patch.object(main, 'start_on_boot') as self.start, \
             patch.object(main, 'get_steam_path', return_value=steam_path), patch.object(main, 'get_steam_ids', return_value=[]), \
             patch.object(main, 'console', Console(file=output, width=200)), \
             patch.object(updater, 'is_supported', return_value=supported), patch.object(updater, 'remove_old_files'), \
             patch.object(updater, 'find_update', side_effect=find_update) as self.find, \
             patch.object(updater, 'install_update', side_effect=install_update) as self.install, \
             patch.object(updater, 'restart', side_effect=restart) as self.restart:
            manager.return_value.load_or_create_preferences.side_effect = load_error
            manager.return_value.load_or_create_preferences.return_value = {**self.CONFIG, **config}
            try:
                main.main()
            finally:
                self.output = output.getvalue()

    def test_is_off_unless_chosen(self):
        self.run_main([make_release({})])
        self.find.assert_not_called()

    def test_runs_the_new_version_instead(self):
        with self.assertRaises(SystemExit) as exit:
            self.run_main([make_release({})], auto_update=True)
        self.assertEqual(exit.exception.code, 3)
        self.start.assert_not_called()

    def test_continues_without_an_update(self):
        for find_update, install_update in ([None], None), ([make_release({})], updater.UpdateError('bad [file]')), \
                                           ([make_release({})], PermissionError('read-only')), ([KeyError('assets')], None):
            self.run_main(find_update, install_update, auto_update=True)
            self.restart.assert_not_called()
            self.assertIn('completed successfully', self.output)
            self.assertEqual(self.find.call_count, 1)

    def test_version_that_crashes_early_can_be_replaced(self):
        def crash():
            with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as exit:
                self.run_main([make_release({})], load_error=ValueError('new bug'))
            self.assertIn('new bug', errors.getvalue())
            return exit.exception.code

        with self.assertRaisesRegex(ValueError, 'new bug'):  # Automatic updates were never on
            self.run_main([make_release({})], load_error=ValueError('new bug'))
        self.find.assert_not_called()
        self.run_main([None], auto_update=True)
        self.assertEqual(crash(), 3)
        self.install.assert_called_once()
        self.run_main([None], auto_update=False)
        with self.assertRaisesRegex(ValueError, 'new bug'):
            self.run_main([make_release({})], load_error=ValueError('new bug'))

    def test_first_check_is_short(self):
        self.run_main([requests.Timeout(), None], auto_update=True)
        self.assertEqual([call.args for call in self.find.call_args_list], [(main.QUICK_TIMEOUT,), ()])

    def test_first_check_does_not_wait_for_a_name_lookup(self):
        release = threading.Event()
        self.addCleanup(release.set)
        start = time.monotonic()
        with patch.object(main, 'CHECK_LIMIT', 0.1):
            self.run_main(lambda *args: release.wait(20) and None if args else None, auto_update=True)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(self.find.call_count, 2)
        self.assertIn('completed successfully', self.output)

    def test_slow_download_is_finished_at_the_end(self):
        self.run_main([make_release({})] * 2, [requests.Timeout(), None], auto_update=True)
        self.assertEqual([call.args[2] for call in self.install.call_args_list], [main.DOWNLOAD_LIMIT, math.inf])
        self.restart.assert_not_called()
        self.assertGreater(self.output.index('Updated to v9.0.0'), self.output.index('completed successfully'))

    def test_update_at_the_end_does_not_need_steam(self):
        self.run_main([requests.Timeout(), make_release({})], steam_path=None, auto_update=True)
        self.install.assert_called_once()
        self.assertGreater(self.output.index('Updated to v9.0.0'), self.output.index('Steam installation not found'))

    def test_continues_if_the_new_version_cannot_be_started(self):
        self.run_main([make_release({})], restart=updater.UpdateError('blocked'), auto_update=True)
        self.assertEqual((self.find.call_count, self.install.call_count, self.restart.call_count), (1, 1, 1))
        self.assertIn('blocked', self.output)
        self.assertIn('completed successfully', self.output)

    def test_only_launches_steam_if_the_previous_version_is_not_back(self):
        with patch.object(main, 'launch_steam') as launch, self.assertRaises(SystemExit) as exit:
            self.run_main([make_release({})], restart=updater.NotRestoredError('blocked'), auto_update=True, launch=True)
        self.assertEqual(exit.exception.code, 1)
        launch.assert_called_once_with(False)
        self.start.assert_not_called()
        self.assertIn('blocked', self.output)

    def test_settings_app_remembers_the_choice(self):
        updater.remember_setting(True)
        for saved, expected in ((None, True), ({'auto_update': False}, False), ({'auto_update': True}, True)):
            with patch.object(configure, 'ConfigFileManager') as manager, patch.object(updater, 'is_supported', return_value=True):
                manager.return_value.edit_preferences.return_value = saved
                configure.main()
            self.assertEqual(updater.was_enabled(), expected)

    def test_source_code_shows_its_commit(self):
        with patch.object(subprocess, 'run', return_value=MagicMock(stdout='v1.2.3-4-gabc\n')):
            self.assertEqual(main._get_version(), 'v1.2.3-4-gabc')
        with patch.object(subprocess, 'run', side_effect=FileNotFoundError('git')):
            self.assertEqual(main._get_version(), f'v{main.__version__}')

    def test_tries_again_at_the_end_if_the_network_was_not_ready(self):
        self.run_main([requests.ConnectionError(), make_release({})], auto_update=True)
        self.install.assert_called_once()
        self.restart.assert_not_called()
        self.assertGreater(self.output.index('Updated to v9.0.0'), self.output.index('completed successfully'))
        self.run_main([requests.ConnectionError(), requests.ConnectionError()], auto_update=True)
        self.assertIn('Could not check for updates', self.output)

    def test_source_code_is_not_updated(self):
        self.run_main([make_release({})], supported=False, auto_update=True)
        self.find.assert_not_called()
        self.assertIn('not with the source code', self.output)

    def test_version_is_the_only_output(self):
        for app in (main, configure):
            output = io.StringIO()
            with patch.object(sys, 'argv', ['app', '--version']), contextlib.redirect_stdout(output):
                app.main()
            self.assertRegex(output.getvalue(), re.compile(r'^\d+\.\d+\.\d+(\.dev0)?\n$'))


if __name__ == '__main__':
    unittest.main()
