import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import vdf

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from data.app_data import AppData
from steam.steam_id import SteamId
from steam.steam_shortcuts_manager import (
    _generate_non_steam_game_appid, get_shortcuts_vdf_path_from_steamid, parse_shortcuts_vdf
)


class TestShortcuts(unittest.TestCase):
    def parse(self, *shortcuts):
        with tempfile.TemporaryDirectory() as folder:
            path = get_shortcuts_vdf_path_from_steamid(folder, SteamId(steamid=1))
            os.makedirs(os.path.dirname(path))
            with open(path, 'wb') as f:
                f.write(vdf.binary_dumps({'shortcuts': {str(i): s for i, s in enumerate(shortcuts)}}))
            return {key: game['AppName'] for key, game in parse_shortcuts_vdf(folder, SteamId(steamid=1)).items()}

    def test_current_format_uses_the_stored_id(self):
        games = self.parse({'appid': -1294967296, 'AppName': 'Game A', 'Exe': 'a.exe'},
                           {'appid': -1294967295, 'AppName': 'Game B', 'Exe': 'b.exe'})
        self.assertEqual(games, {'3000000000': 'Game A', '3000000001': 'Game B'})

    def test_old_format_calculates_the_id(self):
        games = self.parse({'appname': 'Game A', 'exe': 'a.exe'})
        self.assertEqual(games, {_generate_non_steam_game_appid('a.exe', 'Game A')[0]: 'Game A'})

    def test_shortcuts_without_a_name_are_skipped(self):
        self.assertEqual(self.parse({'appid': 1, 'Exe': 'a.exe'}), {})


class TestUnreadableShortcuts(unittest.TestCase):
    def test_empty_or_incomplete_file_is_not_an_empty_list(self):
        """Steam may be writing it. The sync would forget the artwork of all shortcuts."""
        with tempfile.TemporaryDirectory() as folder:
            steam_id = SteamId(steamid=1)
            path = get_shortcuts_vdf_path_from_steamid(folder, steam_id)
            self.assertEqual(parse_shortcuts_vdf(folder, steam_id), {})  # There are none
            os.makedirs(os.path.dirname(path))
            content = vdf.binary_dumps({'shortcuts': {'0': {'appid': -5, 'AppName': 'Game'}}})
            for cut_off in (b'', content[:-9]):
                with open(path, 'wb') as f:
                    f.write(cut_off)
                with self.assertRaises(Exception):
                    parse_shortcuts_vdf(folder, steam_id)


@unittest.skipIf(os.name == 'nt', "Linux paths")
class TestLinuxCache(unittest.TestCase):
    def test_cache_is_stored_in_a_lasting_folder(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'XDG_CACHE_HOME': folder}):
            AppData.save_json_to_file('cache.json', {'10'}, list)
            self.assertTrue(os.path.isfile(os.path.join(folder, 'SteamBeautifier', 'cache.json')))
            self.assertEqual(AppData.read_json_from_file('cache.json', set), {'10'})


if __name__ == '__main__':
    unittest.main()
