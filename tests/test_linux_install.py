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
        result = self.install('--no-autostart')
        self.assertEqual(result.returncode, 1)
        self.assertIn('standalone executables', result.stdout)
        self.assertFalse(os.path.exists(self.menu))

    def test_unknown_option(self):
        self.add_executables()
        result = self.install('--help')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Usage', result.stdout)
        self.assertFalse(os.path.exists(self.menu))
        self.assertFalse(os.path.exists(self.service))


if __name__ == '__main__':
    unittest.main()
