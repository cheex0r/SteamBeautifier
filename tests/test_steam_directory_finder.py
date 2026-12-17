import unittest
import sys
import os
import tempfile
from unittest.mock import mock_open, patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))


class TestIsSteamDeck(unittest.TestCase):
    """Test the is_steam_deck function."""

    def test_non_deck_system(self):
        """Test that non-Deck systems return False."""
        from steam.steam_directory_finder import is_steam_deck
        
        # This should return False on non-Deck systems
        result = is_steam_deck()
        self.assertFalse(result, "Non-Deck systems should return False")

    def test_detects_both_models(self):
        from steam.steam_directory_finder import is_steam_deck

        for name, expected in (("Jupiter", True), ("Galileo", True), ("Some Laptop", False)):
            with patch('builtins.open', mock_open(read_data=name + '\n')), patch('os.path.exists', return_value=False):
                self.assertEqual(is_steam_deck(), expected, name)


class TestGetSteamIds(unittest.TestCase):
    def test_ignores_entries_that_are_not_users(self):
        from steam import steam_directory_finder

        with tempfile.TemporaryDirectory() as folder:
            for name in ('123', 'anonymous'):
                os.makedirs(os.path.join(folder, 'userdata', name))
            with patch.object(steam_directory_finder, 'get_steam_path', return_value=folder):
                ids = [steam_id.get_steamid() for steam_id in steam_directory_finder.get_steam_ids()]
        self.assertEqual(ids, ['123'])


class TestFindSteamPathUnix(unittest.TestCase):
    """Test the find_steam_path_unix function."""

    def test_finds_valid_steam_path(self):
        """Test that valid Steam paths are found."""
        from steam.steam_directory_finder import find_steam_path_unix
        
        # On systems with Steam, this should return a path
        # On systems without Steam, this should return None
        result = find_steam_path_unix()
        
        # Just verify it returns None or a string (path)
        self.assertTrue(result is None or isinstance(result, str), 
                       "find_steam_path_unix should return None or string path")


class TestGetSteamPath(unittest.TestCase):
    """Test the get_steam_path function."""

    def test_returns_valid_path(self):
        """Test that get_steam_path returns a valid path or None."""
        from steam.steam_directory_finder import get_steam_path
        
        result = get_steam_path()
        
        # Just verify it returns None or a string (path)
        self.assertTrue(result is None or isinstance(result, str),
                       "get_steam_path should return None or string path")

    @unittest.skipUnless(os.name == 'nt', 'uses the registry')
    def test_drive_that_is_not_connected(self):
        from steam.steam_directory_finder import find_steam_path_windows

        with tempfile.TemporaryDirectory() as folder, patch('winreg.OpenKey'), patch.object(os, 'getenv', return_value=folder):
            for path, expected in ((folder, folder), (os.path.join(folder, 'missing'), None)):
                with patch('winreg.QueryValueEx', return_value=(path, 1)):
                    self.assertEqual(find_steam_path_windows(), expected)


if __name__ == '__main__':
    unittest.main()
