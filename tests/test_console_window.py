import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import console_window


class TestConsoleWindow(unittest.TestCase):
    def use_console(self, window, is_visible):
        """Makes the module see this console, on every system."""
        self.kernel32, self.user32 = MagicMock(), MagicMock()
        self.kernel32.GetConsoleWindow.return_value = window
        self.user32.IsWindowVisible.return_value = is_visible
        for name, value in (('IS_WINDOWS', True), ('_kernel32', self.kernel32), ('_user32', self.user32)):
            patcher = patch.object(console_window, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_hidden_console_is_shown_again(self):
        self.use_console(1234, is_visible=0)
        self.assertTrue(console_window.is_hidden())
        console_window.show()
        self.user32.ShowWindow.assert_called_once_with(1234, console_window.SW_SHOW)

    def test_visible_console_is_left_alone(self):
        self.use_console(1234, is_visible=1)
        self.assertFalse(console_window.is_hidden())
        console_window.show()
        self.user32.ShowWindow.assert_not_called()

    def test_app_without_a_console(self):
        # For example the self-test of an update, which only reads the output
        self.use_console(None, is_visible=0)
        self.assertFalse(console_window.is_hidden())
        console_window.show()
        self.user32.ShowWindow.assert_not_called()

    def test_other_systems_have_nothing_to_hide(self):
        with patch.object(console_window, 'IS_WINDOWS', False):
            self.assertFalse(console_window.is_hidden())
            console_window.show()

    @unittest.skipUnless(os.name == 'nt', 'Windows only')
    def test_real_console(self):
        self.assertIn(console_window.is_hidden(), (True, False))
        console_window.show()


if __name__ == '__main__':
    unittest.main()
