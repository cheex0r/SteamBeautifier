import os
import sys
import tempfile
import unittest
from unittest.mock import patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from data.app_data import AppData


@unittest.skipIf(os.name == 'nt', "Linux paths")
class TestLinuxCache(unittest.TestCase):
    def test_cache_is_stored_in_a_lasting_folder(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'XDG_CACHE_HOME': folder}):
            AppData.save_json_to_file('cache.json', {'10'}, list)
            self.assertTrue(os.path.isfile(os.path.join(folder, 'SteamBeautifier', 'cache.json')))
            self.assertEqual(AppData.read_json_from_file('cache.json', set), {'10'})


if __name__ == '__main__':
    unittest.main()
