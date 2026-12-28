import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = 'install_steambeautifier_linux.sh'
PROJECT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def unescape_value(value):
    """How a desktop reads the value of a key."""
    return value.replace('\\\\', '\\')


def parse_exec(value):
    """Returns the command of an Exec key as a desktop runs it."""
    arguments, argument, is_quoted, characters = [], None, False, iter(unescape_value(value))
    for character in characters:
        if is_quoted and character == '\\':
            character = next(characters)
            assert character in '"`$\\', character
            argument += character
        elif character == '"':
            is_quoted = not is_quoted
            argument = argument or ''
        elif character == ' ' and not is_quoted:
            if argument is not None:
                arguments.append(argument)
            argument = None
        else:
            assert is_quoted or character not in '`$\\\'', character  # These need quotes
            argument = (argument or '') + character
    assert not is_quoted
    arguments += [argument] if argument is not None else []
    assert all('%' not in argument.replace('%%', '') for argument in arguments)  # Otherwise it is a code
    return [argument.replace('%%', '%') for argument in arguments]


@unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'Linux only, and the script refuses to run as root')
class TestInstallScript(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.app = os.path.join(self.home, 'My Apps', 'SteamBeautifier')  # Folders with spaces are common
        os.makedirs(self.app)
        shutil.copy(os.path.join(PROJECT, SCRIPT), self.app)
        self.menu = os.path.join(self.home, 'data', 'applications')
        self.service = os.path.join(self.home, 'config', 'systemd', 'user', 'steambeautifier.service')

        # Records what the script asks of systemd
        tools = os.path.join(self.home, 'tools')
        os.makedirs(tools)
        self.systemctl_log = os.path.join(self.home, 'systemctl.log')
        with open(os.path.join(tools, 'systemctl'), 'w') as file:
            file.write(f'#!/bin/sh\necho "$@" >> "{self.systemctl_log}"\n')
        os.chmod(os.path.join(tools, 'systemctl'), 0o755)
        self.environment = {**os.environ, 'HOME': self.home, 'XDG_DATA_HOME': os.path.join(self.home, 'data'),
                            'XDG_CONFIG_HOME': os.path.join(self.home, 'config'),
                            'PATH': tools + os.pathsep + os.environ['PATH']}

    def add_executables(self, with_icons=True):
        for name in ('steam_beautifier', 'steam_beautifier_config'):
            open(os.path.join(self.app, name), 'w').close()  # As a browser saves them: without the permission to run
            if with_icons:
                os.makedirs(os.path.join(self.app, 'assets'), exist_ok=True)
                open(os.path.join(self.app, 'assets', f'{name}.png'), 'w').close()

    def install(self, *options, shell='bash'):
        return subprocess.run([shell, os.path.join(self.app, SCRIPT), *options], env=self.environment,
                              capture_output=True, text=True)

    def read_entry(self, name):
        with open(os.path.join(self.menu, f'{name}.desktop')) as file:
            lines = file.read().splitlines()
        self.assertEqual(lines[0], '[Desktop Entry]')
        return dict(line.split('=', 1) for line in lines[1:])

    def read_systemctl_log(self):
        if not os.path.exists(self.systemctl_log):
            return ''
        with open(self.systemctl_log) as file:
            return file.read()

    def test_adds_the_app_and_its_settings_to_the_menu(self):
        self.add_executables()
        result = self.install('--no-autostart')
        self.assertEqual(result.returncode, 0, result.stderr)

        app = self.read_entry('steam-beautifier')
        self.assertEqual(app['Name'], 'Steam Beautifier')
        self.assertEqual(parse_exec(app['Exec'])[:2] + parse_exec(app['Exec'])[3:],
                         ['sh', '-c', 'sh', f'{self.app}/steam_beautifier'])
        self.assertEqual(app['Icon'], f'{self.app}/assets/steam_beautifier.png')
        self.assertEqual(app['Terminal'], 'true')  # Its progress would be invisible otherwise
        settings = self.read_entry('steam-beautifier-settings')
        self.assertEqual(parse_exec(settings['Exec']), [f'{self.app}/steam_beautifier_config'])
        self.assertEqual(settings['Icon'], f'{self.app}/assets/steam_beautifier_config.png')
        self.assertEqual(settings['Terminal'], 'false')

        self.assertTrue(os.access(os.path.join(self.app, 'steam_beautifier_config'), os.X_OK))
        # Only the menu was asked for
        self.assertFalse(os.path.exists(self.service))
        self.assertEqual(self.read_systemctl_log(), '')

    def test_folder_with_special_characters(self):
        folder = os.path.join(self.home, 'Games 100% $HOME `date` "new" back\\slash')
        os.makedirs(folder)
        shutil.move(self.app, folder)
        self.app = os.path.join(folder, 'SteamBeautifier')
        self.add_executables()
        with open(os.path.join(self.app, 'steam_beautifier'), 'w') as file:
            file.write('#!/bin/sh\necho "synced in $PWD"\n')
        self.assertEqual(self.install('--no-autostart').returncode, 0)

        app = self.read_entry('steam-beautifier')
        self.assertEqual(unescape_value(app['Path']), self.app)
        self.assertEqual(unescape_value(app['Icon']), f'{self.app}/assets/steam_beautifier.png')
        self.assertEqual(parse_exec(self.read_entry('steam-beautifier-settings')['Exec']), [f'{self.app}/steam_beautifier_config'])
        # The terminal stays open until Enter, so that the result can be read
        result = subprocess.run(parse_exec(app['Exec']), cwd=unescape_value(app['Path']), input='\n', capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'synced in {self.app}\n\nPress Enter to close this window.\n')

    def test_the_terminal_waits_for_enter(self):
        self.add_executables()
        with open(os.path.join(self.app, 'steam_beautifier'), 'w') as file:
            file.write('#!/bin/sh\necho failed\nexit 3\n')
        self.install('--no-autostart')
        command = parse_exec(self.read_entry('steam-beautifier')['Exec'])
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            self.assertEqual(process.stdout.readline(), 'failed\n')
            with self.assertRaises(subprocess.TimeoutExpired):
                process.wait(0.5)
            process.communicate('\n')
        self.assertEqual(process.returncode, 0)

    def test_started_with_sh(self):
        # On Debian and Ubuntu, sh is not bash
        self.add_executables()
        result = self.install('--no-autostart', shell='sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(parse_exec(self.read_entry('steam-beautifier-settings')['Exec']), [f'{self.app}/steam_beautifier_config'])
        self.assertFalse(os.path.exists(self.service))  # The option arrived too

    def test_single_files_of_a_release_have_no_icons(self):
        self.add_executables(with_icons=False)
        self.assertEqual(self.install('--no-autostart').returncode, 0)
        self.assertNotIn('Icon', self.read_entry('steam-beautifier'))
        self.assertNotIn('Icon', self.read_entry('steam-beautifier-settings'))

    def test_without_options_it_also_starts_with_the_device(self):
        self.add_executables()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.menu, 'steam-beautifier.desktop')))
        with open(self.service) as file:
            self.assertIn(f'ExecStart="{self.app}/steam_beautifier"\n', file.read())
        self.assertIn('--user enable steambeautifier.service', self.read_systemctl_log())

    def test_uninstall_keeps_the_app(self):
        self.add_executables()
        self.install()
        result = self.install('--uninstall')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.listdir(self.menu), [])
        self.assertFalse(os.path.exists(self.service))
        self.assertIn('--user disable steambeautifier.service', self.read_systemctl_log())
        self.assertTrue(os.path.exists(os.path.join(self.app, 'steam_beautifier')))

    def test_uninstall_without_install(self):
        result = self.install('--uninstall')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_systemctl_log(), '')

    def test_source_code_gets_no_menu_entries(self):
        # There is nothing that the entry for the settings could start
        shutil.copy(os.path.join(PROJECT, 'start_steambeautifier_linux.sh'), self.app)
        result = self.install('--no-autostart')
        self.assertEqual(result.returncode, 1)
        self.assertIn('standalone executables', result.stdout)
        self.assertFalse(os.path.exists(self.menu))

    def test_without_a_release_there_is_nothing_to_download(self):
        # Only the script of the repository or of the package, which don't know a checksum
        for options in ([], ['--no-autostart']):
            result = self.install(*options)
            self.assertEqual(result.returncode, 1)
            self.assertIn('steam_beautifier_linux.tar.gz', result.stdout)
            self.assert_nothing_installed()

    def test_source_code_starts_with_the_device(self):
        shutil.copy(os.path.join(PROJECT, 'start_steambeautifier_linux.sh'), self.app)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(self.service) as file:
            self.assertIn(f'ExecStart=/usr/bin/env bash "{self.app}/start_steambeautifier_linux.sh"\n', file.read())

    def test_unknown_option(self):
        self.add_executables()
        result = self.install('--help')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Usage', result.stdout)
        self.assertFalse(os.path.exists(self.menu))
        self.assertFalse(os.path.exists(self.service))

    # Below: the single file of a release, which downloads the app

    def prepare_release(self, version='1.2.3', app_version=None):
        """Makes a package, the installer that belongs to it, and a curl that downloads it."""
        self.data = os.path.join(self.home, 'data')
        self.installed = os.path.join(self.data, 'SteamBeautifier')
        source = os.path.join(self.home, 'source', 'SteamBeautifier')
        os.makedirs(os.path.join(source, 'assets'), exist_ok=True)
        shutil.copy(os.path.join(PROJECT, SCRIPT), source)
        for name in ('steam_beautifier', 'steam_beautifier_config'):
            with open(os.path.join(source, name), 'w') as file:
                file.write(f'#!/bin/sh\necho {app_version or version}\n')
            os.chmod(os.path.join(source, name), 0o755)
            open(os.path.join(source, 'assets', f'{name}.png'), 'w').close()
        self.package = os.path.join(self.home, 'package.tar.gz')
        subprocess.run(['tar', '-czf', self.package, '-C', os.path.dirname(source), 'SteamBeautifier'], check=True)
        subprocess.run(['bash', os.path.join(PROJECT, 'scripts', 'prepare_linux_installer.sh'), version, self.package,
                        os.path.join(self.app, SCRIPT)], check=True)
        self.set_curl(f'while [ "$1" != --output ]; do shift; done\ncp "{self.package}" "$2"')

    def set_curl(self, commands):
        self.curl_log = os.path.join(self.home, 'curl.log')
        path = os.path.join(self.home, 'tools', 'curl')
        with open(path, 'w') as file:
            file.write(f'#!/bin/sh\necho "$@" >> "{self.curl_log}"\n{commands}\n')
        os.chmod(path, 0o755)

    def save_settings(self):
        folder = os.path.join(self.home, 'config', 'SteamBeautifier')
        os.makedirs(folder)
        open(os.path.join(folder, 'config.json'), 'w').close()

    def assert_nothing_installed(self):
        self.assertFalse(os.path.exists(self.service))
        self.assertFalse(os.path.exists(self.menu))
        self.assertEqual(self.read_systemctl_log(), '')
        data = os.path.join(self.home, 'data')
        self.assertEqual(os.listdir(data) if os.path.exists(data) else [], [])  # No leftovers of a download either

    def test_downloads_the_app(self):
        self.prepare_release()
        result = self.install(shell='sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(self.curl_log) as file:
            self.assertIn('/releases/download/v1.2.3/steam_beautifier_linux.tar.gz', file.read())
        self.assertEqual(sorted(os.listdir(self.data)), ['SteamBeautifier', 'applications'])
        self.assertEqual(os.listdir(self.app), [SCRIPT])  # Nothing depends on the folder of the download
        self.assertEqual(self.read_entry('steam-beautifier-settings')['Icon'], f'{self.installed}/assets/steam_beautifier_config.png')
        with open(self.service) as file:
            self.assertIn(f'ExecStart="{self.installed}/steam_beautifier"\n', file.read())
        # It can't sync before the user has opened the settings
        self.assertIn('--user enable steambeautifier.service', self.read_systemctl_log())
        self.assertNotIn('start', self.read_systemctl_log())
        self.assertIn('Steam Beautifier Settings', result.stdout)

    def test_starts_after_the_download_if_there_are_settings(self):
        self.prepare_release()
        self.save_settings()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('--user start --no-block steambeautifier.service', self.read_systemctl_log())
        self.assertNotIn('Next, open', result.stdout)

    def test_download_only_for_the_menu(self):
        self.prepare_release()
        self.assertEqual(self.install('--no-autostart').returncode, 0)
        self.assertEqual(self.read_entry('steam-beautifier')['Path'], self.installed)
        self.assertEqual(self.read_systemctl_log(), '')

    def test_downloads_only_once(self):
        self.prepare_release()
        self.install()
        self.set_curl('exit 1')
        os.remove(self.curl_log)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('already in', result.stdout)
        self.assertFalse(os.path.exists(self.curl_log))

    def read_installed_versions(self):
        return [subprocess.run([os.path.join(self.installed, name), '--version'], capture_output=True, text=True).stdout.strip()
                for name in ('steam_beautifier', 'steam_beautifier_config')]

    def test_replaces_an_older_app(self):
        self.prepare_release('1.9.0')
        self.install()
        open(os.path.join(self.installed, 'mine.txt'), 'w').close()
        self.prepare_release('1.10.0')
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read_installed_versions(), ['1.10.0', '1.10.0'])
        self.assertTrue(os.path.exists(os.path.join(self.installed, 'mine.txt')))
        self.assertEqual(sorted(os.listdir(self.data)), ['SteamBeautifier', 'applications'])

    def test_replaces_an_app_that_does_not_start(self):
        self.prepare_release()
        self.install()
        open(os.path.join(self.installed, 'steam_beautifier'), 'w').close()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read_installed_versions(), ['1.2.3', '1.2.3'])

    def test_keeps_a_newer_app(self):
        self.prepare_release('1.10.0')
        self.install()
        self.prepare_release('1.9.0')
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.read_installed_versions(), ['1.10.0', '1.10.0'])

    def test_failed_replacement_keeps_the_older_app(self):
        self.prepare_release('1.9.0')
        self.install()
        self.prepare_release('1.10.0')
        self.set_curl('exit 22')
        self.assertEqual(self.install().returncode, 1)
        self.assertEqual(self.read_installed_versions(), ['1.9.0', '1.9.0'])

    def test_replaces_missing_or_different_settings_app(self):
        self.prepare_release()
        self.install()
        settings = os.path.join(self.installed, 'steam_beautifier_config')
        os.remove(settings)
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.read_installed_versions(), ['1.2.3', '1.2.3'])
        with open(settings, 'w') as file:
            file.write('#!/bin/sh\necho 1.2.2\n')
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.read_installed_versions(), ['1.2.3', '1.2.3'])

    def test_old_app_can_not_sync_during_the_check(self):
        # Releases up to 1.2.3 ignore --version, and sync if they find settings
        self.prepare_release()
        self.install()
        self.save_settings()
        synced = os.path.join(self.home, 'synced')
        with open(os.path.join(self.installed, 'steam_beautifier'), 'w') as file:
            file.write(f'#!/bin/sh\nif [ -f "$XDG_CONFIG_HOME/SteamBeautifier/config.json" ] || [ -n "$DISPLAY" ] || read -r line; '
                       f'then touch "{synced}"; fi\n')
        self.environment['DISPLAY'] = ':0'
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.exists(synced))
        self.assertEqual(self.read_installed_versions(), ['1.2.3', '1.2.3'])

    def test_replaces_an_app_that_hangs(self):
        self.prepare_release()
        self.install()
        with open(os.path.join(self.installed, 'steam_beautifier'), 'w') as file:
            file.write('#!/bin/sh\nsleep 300\n')
        path = os.path.join(self.home, 'tools', 'timeout')  # Waits only a second
        with open(path, 'w') as file:
            file.write(f'#!/bin/sh\nwhile [ "$1" != 120 ]; do shift; done\nshift\nexec "{shutil.which("timeout")}" 1 "$@"\n')
        os.chmod(path, 0o755)
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.read_installed_versions(), ['1.2.3', '1.2.3'])

    def add_app(self, version):
        """Next to the installer, as a browser saves it: without the permission to run."""
        for name in ('steam_beautifier', 'steam_beautifier_config'):
            with open(os.path.join(self.app, name), 'w') as file:
                file.write(f'#!/bin/sh\necho {version}\n')

    def test_does_not_use_an_older_app_next_to_it(self):
        self.prepare_release()
        self.add_app('1.2.2')
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("won't be used", result.stdout)
        self.assertEqual(self.read_installed_versions(), ['1.2.3', '1.2.3'])
        self.assertEqual(self.read_entry('steam-beautifier')['Path'], self.installed)

    def test_does_not_replace_a_running_app(self):
        self.prepare_release('1.9.0')
        self.install()
        settings = os.path.join(self.installed, 'steam_beautifier_config')
        shutil.copy(shutil.which('bash'), settings)  # A script would run as its shell
        self.prepare_release('1.10.0')
        with subprocess.Popen([settings, '-c', 'read -r line'], stdin=subprocess.PIPE) as process:
            try:
                result = self.install()
            finally:
                process.kill()
        self.assertEqual(result.returncode, 1)
        self.assertIn('close them first', result.stdout)
        self.assertEqual(self.read_installed_versions()[0], '1.9.0')

    def test_uses_a_current_app_next_to_it(self):
        self.prepare_release()
        self.add_app('1.2.3')
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'Using the app in {self.app}\n', result.stdout)
        self.assertFalse(os.path.exists(self.curl_log))
        self.assertFalse(os.path.exists(self.installed))
        self.assertIn('--user start', self.read_systemctl_log())

    def test_rejects_another_file(self):
        self.prepare_release()
        with open(self.package, 'ab') as file:
            file.write(b'x')
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn('damaged', result.stdout)
        self.assert_nothing_installed()

    def test_failed_download(self):
        self.prepare_release()
        self.set_curl('exit 22')
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn('The download failed', result.stdout)
        self.assert_nothing_installed()

    def test_app_that_does_not_start(self):
        self.prepare_release(app_version='broken')
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn("doesn't start on this device", result.stdout)
        self.assert_nothing_installed()

    def test_keeps_other_files_in_the_folder(self):
        self.prepare_release()
        os.makedirs(self.installed)
        open(os.path.join(self.installed, 'mine.txt'), 'w').close()
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(os.listdir(self.installed), ['mine.txt'])
        self.assertFalse(os.path.exists(self.curl_log))
        self.assertFalse(os.path.exists(self.service))

    def test_uninstall_names_the_folder_of_the_download(self):
        self.prepare_release()
        self.install()
        result = self.install('--uninstall')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.installed, result.stdout)
        self.assertFalse(os.path.exists(self.service))
        self.assertTrue(os.path.exists(os.path.join(self.installed, 'steam_beautifier')))


if __name__ == '__main__':
    unittest.main()
