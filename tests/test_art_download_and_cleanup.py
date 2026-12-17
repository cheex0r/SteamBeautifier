import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import cleanup_duplicates
from cloud.cloud_file import CloudFile
from downloader import image_downloader
from steam import steam_image_downloader
from steam.steam_id import SteamId, parse_steam_ids

STEAMID64 = '76561197960265729'


class TestArtDownload(unittest.TestCase):
    def test_only_missing_images_are_downloaded(self):
        saved = []
        with tempfile.TemporaryDirectory() as folder, \
             patch.multiple(steam_image_downloader, has_600x900_grid_image=lambda appid: False,
                            get_gameid_from_steam_appid=lambda key, appid: 1, get_grid_url_from_gameid=lambda *a, **k: 'url',
                            get_hero_url_from_gameid=lambda *a: 'url', get_logo_url_from_gameid=lambda *a: 'url',
                            save_image_as_png=lambda url, filename, overwrite: saved.append(os.path.basename(filename))):
            with open(os.path.join(folder, '10_hero.jpg'), 'wb') as f:
                f.write(b'custom')
            existing = steam_image_downloader.get_existing_artwork(folder)
            steam_image_downloader.download_missing_images_for_game('k', '10', folder, existing, set())
        self.assertEqual(sorted(saved), ['10.png', '10_logo.png', '10p.png'])


class TestSavedImages(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.path = os.path.join(temp_dir.name, '10p.png')
        self.content = io.BytesIO()
        Image.new('RGBA', (3, 2), 'red').save(self.content, 'WEBP')

    def save(self):
        with patch.object(image_downloader.requests, 'get', return_value=MagicMock(status_code=200, content=self.content.getvalue())):
            image_downloader.save_image_as_png('url', self.path)

    def test_are_marked_as_generic(self):
        self.save()
        with Image.open(self.path) as image:
            self.assertEqual((image.format, image.size), ('PNG', (3, 2)))
        name = os.path.splitext(os.path.basename(self.path))[0]
        self.assertTrue(image_downloader.is_generic_artwork(self.path, name))
        # The user can pick it for another game
        self.assertFalse(image_downloader.is_generic_artwork(self.path, f'1{name}'))
        self.assertFalse(image_downloader.is_generic_artwork(self.content.getvalue(), name))

    def test_never_replace_an_image_that_was_chosen_meanwhile(self):
        folder = os.path.dirname(self.path)
        name = os.path.splitext(os.path.basename(self.path))[0]
        for filename in (f'{name}.png', f'{name}.jpg'):
            chosen = os.path.join(folder, filename)

            def get(*args, **kwargs):
                with open(chosen, 'wb') as f:
                    f.write(b'chosen during the download')
                return MagicMock(status_code=200, content=image.getvalue())

            image = io.BytesIO()
            Image.new('RGB', (2, 2)).save(image, 'PNG')
            with patch.object(image_downloader.requests, 'get', get):
                steam_image_downloader.download_image('url', folder, f'{name}.png', overwrite=False)
            self.assertEqual(os.listdir(folder), [filename])
            with open(chosen, 'rb') as f:
                self.assertEqual(f.read(), b'chosen during the download')
            os.remove(chosen)

    def test_failure_leaves_nothing_behind(self):
        def save(image, path, **kwargs):
            with open(path, 'wb') as f:
                f.write(b'cut o')
            raise OSError('disk full')

        with patch.object(Image.Image, 'save', save):
            self.save()
        self.assertEqual(os.listdir(os.path.dirname(self.path)), [])


class TestSteamIds(unittest.TestCase):
    def test_parse(self):
        steam_ids, invalid = parse_steam_ids(f' {STEAMID64} , gabe, 1,')
        self.assertEqual([steam_id.get_steamid() for steam_id in steam_ids], ['1'])
        self.assertEqual(invalid, ['gabe', '1'])


class TestCleanup(unittest.TestCase):
    def test_uses_the_same_folders_as_the_sync(self):
        for setting in ('*', STEAMID64):
            folders = []
            with patch.object(sys, 'argv', ['cleanup', '--dry-run']), \
                 patch.object(cleanup_duplicates, 'ConfigFileManager') as config, \
                 patch.object(cleanup_duplicates, 'get_steam_ids', return_value=[SteamId(steamid=1)]), \
                 patch.object(cleanup_duplicates, 'NextcloudManager', side_effect=lambda proxy, folder: folders.append(folder)), \
                 patch.object(cleanup_duplicates, 'cleanup_remote_duplicates'), contextlib.redirect_stdout(io.StringIO()):
                config.return_value.load_or_create_preferences.return_value = {
                    'nextcloud_url': 'https://h', 'nextcloud_user': 'u', 'nextcloud_password': 'p', 'steam_id': setting}
                cleanup_duplicates.main()
            self.assertEqual(folders, ['SteamBeautifier/1'])

    def test_keeps_the_newest_image_in_the_cloud(self):
        manager = MagicMock()
        manager.list_files.return_value = {'10p.png': CloudFile('a', 5), '10p.jpg': CloudFile('b', 9), '20p.png': CloudFile('c', 1)}
        with contextlib.redirect_stdout(io.StringIO()):
            cleanup_duplicates.cleanup_remote_duplicates(manager, 'folder')
        manager.delete.assert_called_once_with('folder/10p.png')


if __name__ == '__main__':
    unittest.main()
