import contextlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import traceback
import unittest
from unittest.mock import MagicMock, patch

import requests
from rich.console import Console

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import main
from api_proxies import steam_api_proxy
from cloud.choice import Choice
from cloud.device_state import DeviceState
from filemanagers.device_state_file_manager import DeviceStateFileManager
from filemanagers.file_manager_base import FileManagerBase
from steam import steam_remove_whats_new
from steam.steam_id import SteamId

STEAM_ID = SteamId(steamid=1)


class TestSteamApi(unittest.TestCase):
    def get_owned_games(self, **mock_args):
        with patch.object(requests, 'get', **mock_args) as get:
            return steam_api_proxy.get_owned_games('fake-key', STEAM_ID), get

    def test_uses_https_and_a_timeout(self):
        response = MagicMock(status_code=200)
        response.json.return_value = {'response': {'games': [{'appid': 10}]}}
        games, get = self.get_owned_games(return_value=response)
        self.assertEqual(games, [{'appid': 10}])
        self.assertTrue(get.call_args.args[0].startswith('https://'))
        self.assertIsNotNone(get.call_args.kwargs['timeout'])

    def test_rejected_key_gives_a_clear_message(self):
        with self.assertRaisesRegex(steam_api_proxy.SteamApiError, 'rejected the API key'):
            self.get_owned_games(return_value=MagicMock(status_code=401))

    def test_connection_error_does_not_reveal_the_key(self):
        with self.assertRaises(steam_api_proxy.SteamApiError) as raised:
            self.get_owned_games(side_effect=requests.ConnectionError('url?key=fake-key'))
        self.assertNotIn('fake-key', ''.join(traceback.format_exception(raised.exception)))


class TestWhatsNew(unittest.TestCase):
    def test_missing_stylesheet_does_not_exit(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(steam_remove_whats_new, 'get_steam_path', return_value=folder):
            self.assertFalse(steam_remove_whats_new.remove_whats_new())

    def test_hides_section(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(steam_remove_whats_new, 'get_steam_path', return_value=folder):
            path = os.path.join(folder, *steam_remove_whats_new.paths)
            os.makedirs(os.path.dirname(path))
            with open(path, 'w') as f:
                f.write('.' + steam_remove_whats_new.css_class_name + '{display: flex; margin: 0 0 0 0 0 0 0 0}')
            self.assertTrue(steam_remove_whats_new.remove_whats_new())
            with open(path) as f:
                self.assertIn('display: none !important;', f.read())


    def hide_section(self, css, **mocks):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(steam_remove_whats_new, 'get_steam_path', return_value=folder), \
             patch('sys.stdout', io.StringIO()), contextlib.ExitStack() as stack:
            path = os.path.join(folder, *steam_remove_whats_new.paths)
            os.makedirs(os.path.dirname(path))
            with open(path, 'w') as f:
                f.write(css)
            os.chmod(path, stat.S_IREAD)
            for name, mock in mocks.items():
                stack.enter_context(patch.object(os, name, mock))
            result = steam_remove_whats_new.remove_whats_new()
            stack.close()
            os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)
            with open(path) as f:
                return result, f.read(), os.listdir(os.path.dirname(path)), os.stat(path).st_mode

    def test_stylesheet_is_replaced_in_one_step(self):
        css = '.' + steam_remove_whats_new.css_class_name + '{display: flex; margin: 0 0 0 0 0 0 0 0}'
        result, hidden, files, mode = self.hide_section(css)
        self.assertTrue(result)
        self.assertNotEqual(hidden, css)
        if os.name != 'nt':
            self.assertFalse(mode & stat.S_IWOTH, 'other users can change it')
        # Like after a crash or on a full disk
        result, content, files, _ = self.hide_section(css, replace=MagicMock(side_effect=OSError('full')))
        self.assertEqual((result, content, files), (False, css, ['sp.css']))
        # Nothing to do
        replace = MagicMock()
        self.assertTrue(self.hide_section(hidden, replace=replace)[0])
        replace.assert_not_called()

    def test_finds_hashed_chunk_stylesheet_and_class_from_js(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(steam_remove_whats_new, 'get_steam_path', return_value=folder):
            steamui_dir = os.path.join(folder, 'steamui')
            css_dir = os.path.join(steamui_dir, 'css')
            os.makedirs(css_dir)
            js_path = os.path.join(steamui_dir, 'chunk~abc123.js')
            css_path = os.path.join(css_dir, 'chunk~abc123.css')
            other_css_path = os.path.join(css_dir, 'chunk~other.css')
            with open(js_path, 'w') as f:
                f.write(
                    'var e=`UnrelatedGlobal`;'
                    'var TXi=`txLryFC2Jig-`;'
                    'function render(){let{className:e,bInGamepadUI:n}=this.props;'
                    'return(0,Y.jsx)(`div`,{className:U(e,TXi),children:(0,Y.jsx)(So,{'
                    'children:(0,Y.jsx)(sS,{className:void 0,name:A(`#LibraryHome_NewUpdates`)})})})}'
                )
            with open(other_css_path, 'w') as f:
                f.write('.UnrelatedGlobal{display:flex;color:white}')
            original_css = (
                '@media (prefers-contrast:more){.txLryFC2Jig-{background:#000}}'
                '.OtherRule{color:red}'
                '.txLryFC2Jig-{box-sizing:border-box;height:324px;padding-top:16px}'
                '.LibraryDisplaySizeSmall .txLryFC2Jig-{height:283px}'
            )
            with open(css_path, 'w') as f:
                f.write(original_css)

            self.assertTrue(steam_remove_whats_new.remove_whats_new())
            with open(css_path) as f:
                updated = f.read()
            self.assertIn('.txLryFC2Jig-{display: none !important;', updated)
            self.assertIn('@media (prefers-contrast:more){.txLryFC2Jig-{background:#000}}', updated)
            self.assertEqual(len(updated), len(original_css))
            with open(other_css_path) as f:
                self.assertEqual(f.read(), '.UnrelatedGlobal{display:flex;color:white}')


class TestSyncSelection(unittest.TestCase):
    DROPBOX = {'dropbox_app_key': 'k', 'dropbox_app_secret': 's', 'dropbox_refresh_token': 't'}

    NEXTCLOUD = {'nextcloud_url': 'https://h', 'nextcloud_user': 'u', 'nextcloud_password': 'p'}
    ART = {'download-images': True, 'steam_api_key': 'k', 'steamgriddb_api_key': 'k'}

    def run_task(self, art_error=None, changes=lambda manager: None, errors_in=(), **config):
        """
        Runs everything with a fake sync manager. Returns True if it was reported as successful.

        Args:
            changes: Changes the fake before it is used.
            errors_in: Names of the steps in which some files fail.
        """
        config = {'dropbox_sync': False, 'download-images': False, **config}
        self.progress = MagicMock(tasks=[])

        def make_manager(clouds, games, state, backup_folder, games_with_covers):
            self.assertEqual(games_with_covers, {'50'})
            self.manager = manager = MagicMock(had_errors=False, failed_artwork=set(), backups=[], unavailable=[],
                                               catalogs=[MagicMock(cloud=cloud) for cloud in clouds])
            self.clouds = [cloud.NAME for cloud in clouds]
            for step in ('pull', 'push'):
                getattr(manager, step).side_effect = lambda *args, step=step, **kwargs: setattr(manager, 'had_errors', step in errors_in)
            manager.get_known_artwork.return_value = set()
            manager.mark_unavailable.side_effect = manager.unavailable.append
            changes(manager)
            return manager

        with patch.object(main, 'SteamGridSyncManager', side_effect=make_manager), \
             patch.object(main, 'DeviceStateFileManager', return_value=MagicMock(**{'load.return_value': {}})), \
             patch.object(main, 'get_grid_path', return_value='x'), patch.object(main, 'parse_shortcuts_vdf', return_value={}), \
             patch.object(main, 'get_steam_games_with_vertical_grids', return_value={'50'}), \
             patch.object(main, 'download_missing_images', side_effect=art_error) as self.download_art:
            return main._run_task_for_user(config, 'x', STEAM_ID, self.progress)

    def test_only_clouds_that_are_switched_on_are_used(self):
        for config, expected in (({**self.NEXTCLOUD, 'nextcloud_sync': True}, ['Nextcloud']),
                                 ({**self.NEXTCLOUD, 'nextcloud_sync': False}, []),
                                 (self.NEXTCLOUD, ['Nextcloud']),  # Configs saved before the checkbox existed
                                 ({**self.NEXTCLOUD, 'dropbox_sync': True, **self.DROPBOX}, ['Nextcloud', 'Dropbox'])):
            self.assertTrue(self.run_task(**config))
            self.assertEqual(self.clouds, expected)
            # Without a cloud, the sync still notes whether Steam is reinstalled
            self.manager.pull.assert_called_once()
            self.manager.push.assert_called_once()

    def test_failed_files_are_reported(self):
        for config in (self.NEXTCLOUD, {}):
            for step in ('pull', 'push'):
                self.assertFalse(self.run_task(errors_in=(step,), **config))

    def test_unavailable_cloud_is_reported_and_skips_missing_art(self):
        changes = lambda manager: manager.unavailable.append('Dropbox')
        self.assertFalse(self.run_task(changes=changes, **self.NEXTCLOUD, **self.ART))
        self.download_art.assert_not_called()
        self.manager.push.assert_called_once()

    def test_incomplete_dropbox_settings(self):
        self.assertFalse(self.run_task(dropbox_sync=True, **self.NEXTCLOUD))
        self.assertEqual((self.clouds, self.manager.unavailable), (['Nextcloud'], ['Dropbox']))

    def test_known_and_failed_artwork_is_not_filled_with_generic_art(self):
        def changes(manager):
            manager.failed_artwork = {('10p', 'image'), ('20_hero', 'image')}
            # The logo position doesn't stand for the image
            manager.get_known_artwork.return_value = {('40p', 'image'), ('40', 'json')}

        self.run_task(changes=changes, **self.NEXTCLOUD, **self.ART)
        self.assertEqual(self.download_art.call_args.kwargs['skip_appids'], {'10', '20'})
        self.assertEqual(self.download_art.call_args.kwargs['skip_images'], {'40p'})

    def test_copies_are_announced(self):
        self.run_task(changes=lambda manager: manager.backups.append(os.path.join('my copies', '10p.png')), **self.NEXTCLOUD)
        self.assertEqual(str(self.progress.console.print.call_args_list).count('my copies'), 1)

    def test_unreadable_shortcuts_stop_the_sync(self):
        """Without them, the app would forget what it knows about their artwork."""
        with patch.object(main, 'parse_shortcuts_vdf', side_effect=SyntaxError('cut off')), \
             patch.object(main, 'SteamGridSyncManager') as manager:
            self.assertFalse(main._run_task_for_user({}, 'x', STEAM_ID, MagicMock(tasks=[])))
        manager.assert_not_called()

    def test_problems_with_missing_art_do_not_stop_the_upload(self):
        for error in (OSError('disk full'), ValueError('url?key=fake-key'), steam_api_proxy.SteamApiError('rejected')):
            self.assertFalse(self.run_task(art_error=error, **self.NEXTCLOUD, **self.ART))
            self.manager.push.assert_called_once()
            self.assertNotIn('fake-key', str(self.progress.mock_calls))


class TestDeviceStateFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        for target in (patch.object(FileManagerBase, '_get_file_path', lambda manager: os.path.join(self.folder, manager.filename)),
                       patch('sys.stdout', io.StringIO())):
            target.start()
            self.addCleanup(target.stop)
        self.manager = DeviceStateFileManager(STEAM_ID)

    def test_is_saved_and_loaded(self):
        state = DeviceState(self.manager)
        state.folder = 'folder'
        state.set(('10p', 'image'), Choice(5, 'x'), [1, 2], seen=7)
        state.set(('10', 'json'), Choice(6.001, 'y', is_removed=True), None, seen=7)
        state.save()
        loaded = DeviceState(self.manager)
        self.assertEqual((loaded.folder, loaded.entries), (state.folder, state.entries))
        self.assertEqual(loaded.get(('10', 'json')), Choice(6.001, 'y', is_removed=True))

    def test_unreadable_file_is_not_replaced(self):
        """The app would forget everything otherwise."""
        with open(os.path.join(self.folder, 'artwork_1.json'), 'w') as f:
            f.write('{"cut off')
        with self.assertRaisesRegex(OSError, 'artwork_1.json'):
            DeviceState(self.manager)

    def test_list_of_older_versions_is_found(self):
        manifest = {'/1/grid/10p.png': {'hash': 'x', 'timestamp': 5}}
        with open(os.path.join(self.folder, 'dropbox_1.json'), 'w') as f:
            json.dump(manifest, f)
        self.assertEqual(DeviceState(self.manager).legacy_manifest, manifest)


class TestMain(unittest.TestCase):
    CONFIG = {'remove_whats_new': False, 'launch': False, 'bigpicture': True}

    def run_main(self, saved_config, edit_preferences=None, steam_path='steam'):
        self.output = io.StringIO()
        with patch.object(main, 'ConfigFileManager') as manager, patch.object(main, 'start_on_boot'), \
             patch.object(main, 'get_steam_path', return_value=steam_path), patch.object(main, 'get_steam_ids', return_value=[]), \
             patch.object(main, 'launch_steam') as launch, \
             patch.object(main, 'console', Console(file=self.output, force_terminal=True, width=200)):
            manager.return_value.load_or_create_preferences.return_value = saved_config
            manager.return_value.edit_preferences.side_effect = edit_preferences
            main.main()
        return launch.called

    def test_unexpected_errors_do_not_stop_the_other_users(self):
        with patch.object(main, '_run_task_for_user', side_effect=[ValueError('odd [file]'), True]) as run:
            self.run_main({**self.CONFIG, 'steam_id': '76561197960265729,76561197960265730'})
        self.assertEqual(run.call_count, 2)
        self.assertIn('odd [file]', re.sub(r'\x1b\[[0-9;]*m', '', self.output.getvalue()))  # Without colors
        self.assertNotIn('completed successfully', self.output.getvalue())

    def test_invalid_steam_id_is_explained(self):
        with patch.object(main, '_run_task_for_user', return_value=True) as run:
            self.run_main({**self.CONFIG, 'steam_id': 'gabe, 76561197960265729,'})
        self.assertEqual(run.call_count, 1)
        self.assertIn('is not a valid SteamID64', self.output.getvalue())
        self.assertNotIn('completed successfully', self.output.getvalue())

    def test_missing_steam_is_explained(self):
        for steam_id in ('*', '76561197960265729'):
            self.run_main({**self.CONFIG, 'steam_id': steam_id}, steam_path=None)
            self.assertIn('Steam installation not found', self.output.getvalue())
            self.assertNotIn('completed successfully', self.output.getvalue())

    def test_big_picture_alone_does_not_launch_steam(self):
        self.assertFalse(self.run_main(self.CONFIG))
        self.assertTrue(self.run_main({**self.CONFIG, 'launch': True}))

    def test_progress_display_is_stopped_during_setup(self):
        displays = []
        progress_class = main.BannerProgress

        def create(*args, **kwargs):
            displays.append(progress_class(*args, **kwargs))
            return displays[0]

        def edit_preferences(use_gui):
            self.assertFalse(displays[0].live.is_started)
            return self.CONFIG

        with patch.object(main, 'BannerProgress', side_effect=create):
            self.run_main(None, edit_preferences)


if __name__ == '__main__':
    unittest.main()
