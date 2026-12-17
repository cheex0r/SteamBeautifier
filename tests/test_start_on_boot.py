import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from config import start_on_boot_manager


class TestShortcut(unittest.TestCase):
    def create(self):
        with patch.object(start_on_boot_manager, 'winshell', create=True) as winshell:
            start_on_boot_manager._set_start_on_boot_windows('x.lnk')
        return winshell.shortcut.return_value

    def test_from_source_starts_the_app(self):
        shortcut = self.create()
        self.assertEqual(shortcut.path, sys.executable)
        self.assertTrue(os.path.samefile(shortcut.arguments.strip('"'), os.path.join(os.path.dirname(__file__), '..', 'src', 'main.py')))
        # The app reads this from the working folder
        self.assertTrue(os.path.exists(os.path.join(shortcut.working_directory, 'config_schema.json')))

    def test_packaged_app_is_started_directly(self):
        with patch.object(sys, 'frozen', True, create=True):
            shortcut = self.create()
        self.assertEqual((shortcut.path, shortcut.arguments), (sys.executable, ''))


@unittest.skipIf(os.name == 'nt', 'Linux only')
class TestLinux(unittest.TestCase):
    def run_with(self, setting):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            start_on_boot_manager.start_on_boot(setting)
        return output.getvalue()

    def test_explains_how_to_start_on_boot(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'XDG_CONFIG_HOME': folder}):
            self.assertIn('install_steambeautifier_linux.sh', self.run_with(True))
            self.assertEqual(self.run_with(False), '')
            os.makedirs(os.path.join(folder, 'systemd', 'user'))
            open(os.path.join(folder, 'systemd', 'user', 'steambeautifier.service'), 'w').close()
            self.assertEqual(self.run_with(True), '')


if __name__ == '__main__':
    unittest.main()
