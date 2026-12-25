import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import requests

import configure
import updater
from config import connection_checks
from config.config_prompt_cli import ConfigPromptCli
from filemanagers.config_file_manager import ConfigFileManager

try:
    import tkinter as tk
    from config import config_prompt_gui
    from config.config_prompt_gui import ConfigPromptGui
except ImportError:
    tk = None  # Not installed on some Linux systems

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config_schema.json')


def load_schema():
    with open(SCHEMA_PATH, 'r') as f:
        return json.load(f)


class TestCliPrompt(unittest.TestCase):
    def run_cli(self, answers, current_config=None):
        prompts = []

        def answer(prompt):
            prompts.append(prompt)
            return next((value for text, value in answers.items() if text in prompt), '')

        with patch('builtins.input', side_effect=answer), contextlib.redirect_stdout(io.StringIO()):
            return ConfigPromptCli().get_config(load_schema(), current_config), prompts

    def test_blank_answers_use_defaults(self):
        config, _ = self.run_cli({})
        self.assertEqual(config['steam_id'], '*')
        self.assertFalse(config['dropbox_sync'])

    def test_nextcloud_questions_are_each_asked_once(self):
        config, prompts = self.run_cli({'on Nextcloud?': 'y', 'URL of the Nextcloud': 'https://h',
                                        'user name': 'me', 'password': 'pw'})
        self.assertEqual((config['nextcloud_url'], config['nextcloud_user'], config['nextcloud_password']),
                         ('https://h', 'me', 'pw'))
        self.assertEqual(len(prompts), len(set(prompts)))

    def test_enter_keeps_current_settings(self):
        current, _ = self.run_cli({})
        current.update({
            'steam_id': '123', 'launch': True, 'bigpicture': True, 'download-images': True, 'steam_api_key': 'secret-1',
            'steamgriddb_api_key': 'secret-2', 'dropbox_sync': True, 'dropbox_app_key': 'secret-3',
            'dropbox_app_secret': 'secret-4', 'dropbox_refresh_token': 'secret-5'})
        config, prompts = self.run_cli({}, current)
        self.assertEqual(config, current)
        self.assertNotIn('secret-', ''.join(prompts))

    def test_turning_an_option_off_keeps_its_keys(self):
        current, _ = self.run_cli({})
        current.update({'launch': True, 'bigpicture': True, 'download-images': True, 'steam_api_key': 'k'})
        config, _ = self.run_cli({'Launch Steam': 'n', 'grid art?': 'n'}, current)
        self.assertEqual((config['launch'], config['bigpicture'], config['download-images'], config['steam_api_key']),
                         (False, False, False, 'k'))

    def test_changed_dropbox_credentials_need_a_new_sign_in(self):
        current = {'dropbox_sync': True, 'dropbox_app_key': 'k', 'dropbox_app_secret': 's', 'dropbox_refresh_token': 'old'}
        with patch('config.config_prompt_cli.DropboxTokenSetup') as setup:
            setup.return_value.get_authorization_token_from_user.return_value = MagicMock(refresh_token='new')
            config, _ = self.run_cli({'Dropbox App Key': 'other'}, current)
        self.assertEqual(config['dropbox_refresh_token'], 'new')


class TestWindowFallback(unittest.TestCase):
    def test_uses_cli_without_tkinter(self):
        with patch.dict(sys.modules, {'tkinter': None}), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(ConfigFileManager._create_window())

    @unittest.skipIf(tk is None, "tkinter is not installed")
    def test_uses_cli_without_a_display(self):
        with patch.object(config_prompt_gui, 'create_root', side_effect=tk.TclError('no display')), \
             patch('console_window.show') as show_console, contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(ConfigFileManager._create_window())
        show_console.assert_called_once()  # The questions would be invisible otherwise


class TestSettingsApp(unittest.TestCase):
    def run_app(self, arguments=(), run_requested=False, main_app=('app',), has_terminal=True, start_error=None):
        output = io.StringIO()
        with patch.object(configure, 'ConfigFileManager') as manager, patch.object(sys, 'argv', ['app', *arguments]), \
             patch.object(updater, 'get_main_app', return_value=main_app), \
             patch.object(updater, 'start_main_app', side_effect=start_error) as start, \
             patch.object(configure, '_has_terminal', return_value=has_terminal), contextlib.redirect_stdout(output), \
             patch.object(configure.console_window, 'show') as self.show_console, \
             patch('builtins.input', side_effect=EOFError) as self.wait:
            manager.return_value.edit_preferences.return_value = {'auto_update': False}
            manager.return_value.run_requested = run_requested
            configure.main()
        self.output = output.getvalue()
        return manager.return_value.edit_preferences.call_args.kwargs, start

    def test_opens_the_window_and_only_saves(self):
        options, start = self.run_app()
        self.assertEqual(options, {'use_gui': True, 'can_run': True})
        start.assert_not_called()
        self.show_console.assert_not_called()  # On Windows it is hidden, so that only the window is there

    def test_save_and_run_starts_the_app(self):
        _, start = self.run_app(run_requested=True)
        start.assert_called_once_with(('app',))

    def test_cli_option_asks_in_the_terminal(self):
        self.assertFalse(self.run_app(['--cli'])[0]['use_gui'])
        # A shortcut with --cli has no terminal of its own to ask in
        self.show_console.assert_called_once()

    def test_cannot_run_without_the_main_app(self):
        self.assertFalse(self.run_app(main_app=None)[0]['can_run'])

    def test_cannot_run_where_nobody_sees_the_output(self):
        self.assertFalse(self.run_app(has_terminal=False)[0]['can_run'])
        with patch.object(sys, 'stdout', None):
            self.assertEqual(configure._has_terminal(), os.name == 'nt')

    def test_app_that_cannot_be_started_is_explained(self):
        self.run_app(run_requested=True, start_error=PermissionError('Permission denied'))
        self.assertIn('settings are saved', self.output)
        self.assertIn('Permission denied', self.output)
        # The terminal would close with the app, before anyone can read that
        self.wait.assert_called_once()
        self.show_console.assert_called_once()

    def test_app_that_starts_does_not_wait(self):
        self.run_app(run_requested=True)
        self.wait.assert_not_called()

    def test_app_gets_its_own_console_if_the_one_of_the_settings_is_hidden(self):
        # Otherwise nobody would see its progress. From a terminal, it stays in that terminal
        for is_hidden, expected in ((True, 16), (False, 0)):
            with patch.object(updater, 'is_packaged', return_value=True), patch.object(updater.subprocess, 'Popen') as start, \
                 patch.object(updater.subprocess, 'CREATE_NEW_CONSOLE', 16, create=True), \
                 patch.object(updater.console_window, 'is_hidden', return_value=is_hidden):
                updater.start_main_app(['app'])
            self.assertEqual(start.call_args.args[0], ['app'])
            self.assertEqual(start.call_args.kwargs['creationflags'], expected)

    def crash(self, is_hidden):
        with patch.object(configure, 'ConfigFileManager') as manager, patch.object(sys, 'argv', ['app']), \
             patch.object(configure.console_window, 'is_hidden', return_value=is_hidden), \
             patch.object(configure.console_window, 'show') as self.show_console, \
             patch('builtins.input', side_effect=EOFError) as self.wait, contextlib.redirect_stderr(io.StringIO()) as errors:
            manager.return_value.edit_preferences.side_effect = PermissionError('read-only')
            try:
                configure.main()
            finally:
                self.errors = errors.getvalue()

    def test_error_is_shown_if_the_console_was_hidden(self):
        # The window is gone by then, and nobody would know that nothing was saved
        with self.assertRaises(SystemExit) as stopped:
            self.crash(is_hidden=True)
        self.assertEqual(stopped.exception.code, 1)
        self.show_console.assert_called_once()
        self.assertIn('PermissionError: read-only', self.errors)
        self.wait.assert_called_once()  # The console closes with the app

    def test_error_in_a_terminal_is_left_to_it(self):
        with self.assertRaisesRegex(PermissionError, 'read-only'):
            self.crash(is_hidden=False)
        self.show_console.assert_not_called()
        self.wait.assert_not_called()

    def test_source_code_runs_main(self):
        command = updater.get_main_app()
        self.assertEqual(command[0], sys.executable)
        self.assertTrue(os.path.isfile(command[1]) and command[1].endswith('main.py'))


class TestConnectionChecks(unittest.TestCase):
    def check_keys(self, steam_status, steamgriddb_status):
        def get(url, **options):
            return MagicMock(status_code=steam_status if 'steampowered' in url else steamgriddb_status)

        with patch.object(requests, 'get', side_effect=get):
            return connection_checks.check_art_keys('steam-key', 'grid-key')

    def test_working_keys(self):
        self.assertEqual(self.check_keys(200, 200), (True, "Both keys work."))

    def test_rejected_keys_are_named(self):
        self.assertEqual(self.check_keys(403, 200), (False, "Steam rejected its key."))
        self.assertEqual(self.check_keys(200, 401), (False, "SteamGridDB rejected its key."))
        self.assertEqual(self.check_keys(403, 401), (False, "Steam rejected its key. SteamGridDB rejected its key."))

    def test_missing_key_is_not_sent(self):
        # Steam answers a request without a key like one with a working key
        with patch.object(requests, 'get') as get:
            self.assertEqual(connection_checks.check_steam_api_key('  '), (False, "The Steam key is missing."))
        get.assert_not_called()

    def test_network_error_does_not_show_the_key(self):
        with patch.object(requests, 'get', side_effect=requests.ConnectionError('https://host/?key=steam-key')):
            worked, message = connection_checks.check_steam_api_key('steam-key')
        self.assertFalse(worked)
        self.assertNotIn('steam-key', message)

    def test_nextcloud(self):
        with patch.object(connection_checks, 'NextcloudApiProxy') as proxy:
            self.assertEqual(connection_checks.check_nextcloud('https://h', 'me', 'pw'), (True, "Connected."))
            self.assertIn('unencrypted', connection_checks.check_nextcloud('http://h', 'me', 'pw')[1])
            proxy.return_value.check_user_folder.side_effect = Exception("Authentication failed (401). Check credentials.")
            self.assertEqual(connection_checks.check_nextcloud('https://h', 'me', 'pw'),
                             (False, "Authentication failed (401). Check credentials."))
            proxy.reset_mock()
            self.assertFalse(connection_checks.check_nextcloud('h', 'me', 'pw')[0])
            self.assertFalse(connection_checks.check_nextcloud('https://h', 'me', '')[0])
        proxy.assert_not_called()


@unittest.skipIf(tk is None, "tkinter is not installed")
class TestGuiPrompt(unittest.TestCase):
    CURRENT = {'dropbox_sync': True, 'dropbox_app_key': 'k', 'dropbox_app_secret': 's', 'dropbox_refresh_token': 'old'}

    def setUp(self):
        try:
            self.root = config_prompt_gui.create_root()
        except tk.TclError as e:
            self.skipTest(f"No display: {e}")
        self.root.withdraw()
        self.root.mainloop = lambda: None
        self.addCleanup(self.close, self.root)

    def close(self, root):
        # customtkinter sets the icon of the window a moment later, which fails loudly once the window is gone
        for callback in root.tk.splitlist(root.tk.call('after', 'info')):
            root.after_cancel(callback)
        root.destroy()

    def create(self, current_config=None, **options):
        gui = ConfigPromptGui(self.root, load_schema(), current_config, **options)
        gui._run_in_background = lambda work, on_done: on_done(work())
        return gui

    def save(self, gui):
        gui._save_config()
        return gui.get_config()

    def enter_dropbox(self, gui, access_code):
        gui.config['dropbox_sync'].set(True)
        gui.config['dropbox_app_key'].set('k')
        gui.config['dropbox_app_secret'].set('s')
        gui.config['dropbox_access_code'].set(access_code)

    def test_every_setting_is_in_the_window(self):
        gui = self.create()
        for group in load_schema().values():
            for key in group:
                self.assertIn(key, gui.widgets)

    def test_defaults_are_saved_unchanged(self):
        defaults = {key: item['default'] for group in load_schema().values() for key, item in group.items()}
        del defaults['dropbox_access_code']
        self.assertEqual(self.save(self.create()), defaults)

    def test_resaving_keeps_refresh_token(self):
        config = self.save(self.create(dict(self.CURRENT)))
        self.assertEqual(config['dropbox_refresh_token'], 'old')
        self.assertNotIn('dropbox_access_code', config)

    def test_changed_credentials_drop_refresh_token(self):
        gui = self.create(dict(self.CURRENT))
        gui.config['dropbox_app_key'].set('other')
        self.assertNotIn('dropbox_refresh_token', self.save(gui))

    def test_access_code_is_exchanged_for_token_when_saving(self):
        gui = self.create()
        self.enter_dropbox(gui, 'code')
        with patch.object(config_prompt_gui.DropboxTokenSetup, 'get_authorization_token_with_access_code',
                          return_value=MagicMock(refresh_token='new')) as exchange:
            config = self.save(gui)
        self.assertEqual(exchange.call_args.args[1], 'code')
        self.assertEqual(config['dropbox_refresh_token'], 'new')

    def test_connect_signs_in_before_saving(self):
        gui = self.create()
        self.enter_dropbox(gui, 'code')
        self.assertEqual(gui._nav_items['sync'].status.cget('text'), "Needs setup")
        with patch.object(config_prompt_gui.DropboxTokenSetup, 'get_authorization_token_with_access_code',
                          return_value=MagicMock(refresh_token='new')) as exchange:
            gui.connect_dropbox()
            self.assertEqual(gui._dropbox_status.cget('text'), "Connected")
            self.assertEqual(gui._nav_items['sync'].status.cget('text'), "Dropbox")
            self.assertEqual(gui.config['dropbox_access_code'].get(), '')
            config = self.save(gui)
        exchange.assert_called_once()
        self.assertEqual(config['dropbox_refresh_token'], 'new')

    def test_rejected_access_code_keeps_the_window_open(self):
        gui = self.create()
        self.enter_dropbox(gui, 'wrong')
        with patch.object(config_prompt_gui.DropboxTokenSetup, 'get_authorization_token_with_access_code',
                          side_effect=Exception('invalid_grant')):
            self.assertIsNone(self.save(gui))
        self.assertEqual(gui.current_page, 'sync')
        self.assertIn("didn't accept the code", gui._messages['dropbox'].cget('text'))

    def test_sign_in_opens_dropbox(self):
        gui = self.create(dict(self.CURRENT))
        with patch('webbrowser.open_new') as open_new:
            gui.links['dropbox_access_code'].invoke()
        self.assertTrue(open_new.call_args.args[0].startswith('https://www.dropbox.com/oauth2/authorize'))

    def test_sign_in_needs_the_app_key(self):
        gui = self.create()
        with patch('webbrowser.open_new') as open_new:
            gui.sign_in_to_dropbox()
        open_new.assert_not_called()
        self.assertIn("app key", gui._messages['dropbox'].cget('text'))

    def test_all_accounts_are_saved_as_a_star(self):
        gui = self.create({'steam_id': '76561198000000001'})
        self.assertEqual(gui.account_scope.get(), config_prompt_gui.SOME_ACCOUNTS)
        gui.account_scope.set(config_prompt_gui.ALL_ACCOUNTS)
        self.assertEqual(self.save(gui)['steam_id'], '*')

    def test_chosen_accounts_are_saved(self):
        gui = self.create()
        gui.account_scope.set(config_prompt_gui.SOME_ACCOUNTS)
        gui.account_ids.set(' 76561198000000001, 76561198000000002 ')
        self.assertEqual(self.save(gui)['steam_id'], '76561198000000001, 76561198000000002')

    def test_wrong_steam_id_is_not_saved(self):
        gui = self.create()
        gui.show_page('sync')
        gui.account_scope.set(config_prompt_gui.SOME_ACCOUNTS)
        for text in ('', '123'):
            gui.account_ids.set(text)
            self.assertIsNone(self.save(gui))
            self.assertEqual(gui.current_page, 'library')
            self.assertTrue(gui._messages['accounts'].cget('text'))

    def test_turning_an_option_off_keeps_its_keys(self):
        gui = self.create({'download-images': True, 'steam_api_key': ' k '})
        gui.config['download-images'].set(False)
        config = self.save(gui)
        self.assertEqual((config['download-images'], config['steam_api_key']), (False, 'k'))

    def test_status_shows_what_is_missing(self):
        gui = self.create()
        status = gui._nav_items['art'].status
        self.assertEqual(status.cget('text'), "Off")
        gui.config['download-images'].set(True)
        self.assertEqual(status.cget('text'), "Needs keys")
        gui.config['steam_api_key'].set('a')
        gui.config['steamgriddb_api_key'].set('b')
        self.assertEqual(status.cget('text'), "Ready")

    def test_key_check_shows_the_result(self):
        gui = self.create({'steam_api_key': 'a', 'steamgriddb_api_key': 'b'})
        with patch.object(connection_checks, 'check_art_keys', return_value=(False, "Steam rejected its key.")) as check:
            gui.test_art_keys()
        check.assert_called_once_with('a', 'b')
        self.assertEqual(gui._messages['art'].cget('text'), "Steam rejected its key.")

    def test_checked_nextcloud_counts_as_connected(self):
        gui = self.create({'nextcloud_sync': True, 'nextcloud_url': 'https://h', 'nextcloud_user': 'me', 'nextcloud_password': 'pw'})
        with patch.object(connection_checks, 'check_nextcloud', return_value=(True, "Connected.")):
            gui.test_nextcloud()
        self.assertEqual(gui._nextcloud_status.cget('text'), "Connected")
        gui.config['nextcloud_password'].set('other')
        self.assertNotEqual(gui._nextcloud_status.cget('text'), "Connected")

    def test_big_picture_needs_launch(self):
        gui = self.create()
        self.assertEqual(gui.widgets['bigpicture'].cget('state'), 'disabled')
        gui.config['launch'].set(True)
        self.assertEqual(gui.widgets['bigpicture'].cget('state'), 'normal')

    def test_start_with_computer_is_for_windows(self):
        with patch.object(config_prompt_gui, 'IS_WINDOWS', False):
            gui = self.create({'start_on_boot': True})
            self.assertEqual(self.create().widgets['start_on_boot'].cget('state'), 'disabled')
        # A setting from another device can be turned off, but not on again
        self.assertEqual(gui.widgets['start_on_boot'].cget('state'), 'normal')
        gui.widgets['start_on_boot'].toggle()
        self.assertEqual(gui.widgets['start_on_boot'].cget('state'), 'disabled')
        self.assertFalse(self.save(gui)['start_on_boot'])

    def test_password_is_saved_as_typed(self):
        gui = self.create({'nextcloud_sync': True, 'nextcloud_url': ' https://h ', 'nextcloud_user': 'me'})
        with patch.object(self.root, 'clipboard_get', return_value=' pw \r\n'):  # Often copied with the end of its line
            gui._paste(gui.config['nextcloud_password'])
        self.assertEqual(gui.config['nextcloud_password'].get(), ' pw ')
        gui.config['nextcloud_password'].set(' pw \n')
        with patch.object(connection_checks, 'check_nextcloud', return_value=(True, "Connected.")) as check:
            gui.test_nextcloud()
        check.assert_called_once_with('https://h', 'me', ' pw ')
        config = self.save(gui)
        self.assertEqual((config['nextcloud_url'], config['nextcloud_password']), ('https://h', ' pw '))

    def test_failed_check_ends(self):
        gui = self.create()
        results = []
        ConfigPromptGui._run_in_background(gui, lambda: 'x'.encode('latin-1').missing, results.append)
        deadline = time.monotonic() + 5
        while not results and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(results, [(False, "That didn't work (AttributeError). Please check what you entered.")])

    def test_access_code_is_only_used_once(self):
        gui = self.create()
        self.enter_dropbox(gui, 'code')
        pending = []
        gui._run_in_background = lambda work, on_done: pending.append((work, on_done))
        with patch.object(config_prompt_gui.DropboxTokenSetup, 'get_authorization_token_with_access_code',
                          return_value=MagicMock(refresh_token='new')) as exchange:
            gui.connect_dropbox()
            gui.connect_dropbox()
            self.assertEqual(gui._connect_button.cget('state'), 'disabled')
            # Saving now would lose the sign-in, or use the code a second time
            self.assertIsNone(self.save(gui))
            self.assertIn("Still connecting", gui._messages['dropbox'].cget('text'))
            (work, on_done), = pending
            on_done(work())
            self.assertEqual(gui._connect_button.cget('state'), 'normal')
            self.assertEqual(self.save(gui)['dropbox_refresh_token'], 'new')
        exchange.assert_called_once()

    def test_address_is_shown_if_no_browser_opens(self):
        gui = self.create(dict(self.CURRENT))
        with patch('webbrowser.open_new', return_value=False), patch.object(config_prompt_gui.messagebox, 'showinfo') as show, \
             patch.object(self.root, 'clipboard_append') as copy, patch.object(self.root, 'clipboard_clear'):
            gui.sign_in_to_dropbox()
            gui.links['steam_api_key'].invoke()
        addresses = [call.args[0] for call in copy.call_args_list]
        self.assertTrue(addresses[0].startswith('https://www.dropbox.com/oauth2/authorize'))
        self.assertEqual(addresses[1], 'https://steamcommunity.com/dev/apikey')
        self.assertIn(addresses[0], show.call_args_list[0].args[1])
        self.assertIn("clipboard", gui._messages['dropbox'].cget('text'))

    def test_sign_in_address_can_be_copied(self):
        gui = self.create()
        with patch.object(self.root, 'clipboard_append') as copy, patch.object(self.root, 'clipboard_clear'):
            gui.copy_dropbox_address()
            copy.assert_not_called()
            self.assertIn("app key", gui._messages['dropbox'].cget('text'))
            self.enter_dropbox(gui, '')
            gui.copy_dropbox_address()
        address = copy.call_args.args[0]
        self.assertTrue(address.startswith('https://www.dropbox.com/oauth2/authorize'))
        # The code from that page works with Connect
        self.assertEqual(gui._prepare_dropbox(), address)

    def test_browser_starts_without_the_files_of_a_packaged_app(self):
        environments = []
        with patch.object(updater, 'is_packaged', return_value=True), \
             patch.dict(os.environ, {'LD_LIBRARY_PATH': '/tmp/_MEI1', 'LD_LIBRARY_PATH_ORIG': '/usr/lib'}), \
             patch('webbrowser.open_new', side_effect=lambda url: environments.append(dict(os.environ)) or True):
            self.create(dict(self.CURRENT)).sign_in_to_dropbox()
            self.assertEqual(os.environ['LD_LIBRARY_PATH'], '/tmp/_MEI1')
        self.assertEqual(environments[0].get('LD_LIBRARY_PATH'), '/tmp/_MEI1' if os.name == 'nt' else '/usr/lib')
        self.assertEqual(environments[0]['PYINSTALLER_RESET_ENVIRONMENT'], '1')

    def test_linux_follows_the_scaling_of_the_display(self):
        self.assertEqual(config_prompt_gui.get_linux_scaling(96, 1920, 1080), 1)
        self.assertEqual(config_prompt_gui.get_linux_scaling(192, 3840, 2160), 2)
        self.assertEqual(config_prompt_gui.get_linux_scaling(144, 2560, 1440), 1.5)
        # A Steam Deck that reports the real size of its small screen: the window still has to fit
        self.assertEqual(config_prompt_gui.get_linux_scaling(215, 1280, 800), 1)
        probe = MagicMock()
        probe.option_get.return_value = '192'
        self.assertEqual(config_prompt_gui._get_xft_dpi(probe), 192)
        probe.option_get.return_value = ''
        with patch.object(config_prompt_gui.subprocess, 'run', return_value=MagicMock(stdout='*color0:\t#000\nXft.dpi:\t168\n')):
            self.assertEqual(config_prompt_gui._get_xft_dpi(probe), 168)
        # The other settings may be in an encoding that can't be read. Python stands in for xrdb here
        real_run = subprocess.run
        script = "import sys; sys.stdout.buffer.write(b'XTerm*title:\\tCaf\\x81\\nXft.dpi:\\t120\\n')"
        with patch.object(config_prompt_gui.subprocess, 'run',
                          side_effect=lambda command, **options: real_run([sys.executable, '-c', script], **options)):
            self.assertEqual(config_prompt_gui._get_xft_dpi(probe), 120)
        for settings in (MagicMock(stdout='*color0:\t#000\n'), MagicMock(stdout='Xft.dpi:\tlarge\n'), FileNotFoundError('xrdb')):
            with patch.object(config_prompt_gui.subprocess, 'run', side_effect=[settings]):
                self.assertIsNone(config_prompt_gui._get_xft_dpi(probe))

        ctk = config_prompt_gui.ctk
        self.addCleanup(ctk.set_window_scaling, 1)
        self.addCleanup(ctk.set_widget_scaling, 1)
        with patch.object(config_prompt_gui, 'IS_LINUX', True), patch.object(config_prompt_gui, '_get_xft_dpi', return_value=144), \
             patch.object(config_prompt_gui, 'get_linux_scaling', return_value=1.5) as get_scaling:
            root = config_prompt_gui.create_root()
            self.addCleanup(self.close, root)
            root.withdraw()
            self.assertEqual(get_scaling.call_args.args[0], 144)
            self.assertEqual((ctk.ScalingTracker.widget_scaling, ctk.ScalingTracker.window_scaling), (1.5, 1.5))
            # The scaling was set before the window existed. Afterwards, customtkinter would lock its size for a second
            self.assertNotEqual(root.wm_minsize(), root.wm_maxsize())
            # And it is only set if it changes
            with patch.object(ctk, 'set_widget_scaling') as set_scaling:
                self.addCleanup(self.close, config_prompt_gui.create_root())
            set_scaling.assert_not_called()

    def test_window_comes_to_the_front_on_windows(self):
        # Its console is hidden as the app starts, and Windows then puts another program in front
        gui = self.create()
        with patch.object(config_prompt_gui, 'IS_WINDOWS', True):
            gui._bring_to_front()
            self.assertFalse(self.root.attributes('-topmost'))  # Not while it is hidden, as in these tests
            self.root.deiconify()
            self.root.update()
            gui._bring_to_front()
            self.assertTrue(self.root.attributes('-topmost'))
        with patch.object(config_prompt_gui, 'IS_WINDOWS', False):
            self.root.attributes('-topmost', False)
            gui._bring_to_front()
            self.assertFalse(self.root.attributes('-topmost'))

    def test_clicks(self):
        gui = self.create()
        self.root.deiconify()
        self.root.update()
        # A real click lands on the text inside the label of customtkinter
        gui._nav_items['sync'].title._label.event_generate('<Button-1>')
        self.root.update()
        self.assertEqual(gui.current_page, 'sync')
        self.assertTrue(gui.pages['sync'].winfo_ismapped())
        self.assertFalse(gui.pages['library'].winfo_ismapped())
        # The text next to a switch works like the switch
        gui.widgets['dropbox_sync'].master.winfo_children()[0]._label.event_generate('<Button-1>')
        self.root.update()
        self.assertTrue(gui.config['dropbox_sync'].get())
        self.assertTrue(gui.widgets['dropbox_app_key'].winfo_ismapped())
        gui.widgets['dropbox_sync'].toggle()
        self.root.update()
        self.assertFalse(gui.widgets['dropbox_app_key'].winfo_ismapped())

    def test_paste_removes_spaces_around_a_key(self):
        gui = self.create()
        with patch.object(self.root, 'clipboard_get', return_value=' key\n'):
            gui._paste(gui.config['steam_api_key'])
        self.assertEqual(gui.config['steam_api_key'].get(), 'key')
        with patch.object(self.root, 'clipboard_get', side_effect=tk.TclError('empty')):
            gui._paste(gui.config['steam_api_key'])
        self.assertEqual(gui.config['steam_api_key'].get(), 'key')

    def test_save_and_run_is_only_offered_where_it_works(self):
        self.assertFalse(hasattr(self.create(), 'run_button'))
        gui = self.create(can_run=True)
        gui.run_button.invoke()
        self.assertTrue(gui.run_requested)
        self.assertIsNotNone(gui.get_config())

    def test_window_fits_on_small_screens(self):
        self.root.winfo_screenheight = lambda: 600
        gui = self.create()
        gui.config['dropbox_sync'].set(True)
        gui.config['nextcloud_sync'].set(True)
        gui.show_page('sync')
        self.root.deiconify()
        self.root.update()
        # Without the title bar and the taskbar
        self.assertLessEqual(self.root.winfo_height(), 480 * self.root._get_window_scaling() + 1)
        # The save button is never cut off, and the page scrolls instead
        self.assertLessEqual(gui.save_button.winfo_rooty() + gui.save_button.winfo_height(),
                             self.root.winfo_rooty() + self.root.winfo_height())
        canvas = gui.scroll._parent_canvas
        self.assertLess(canvas.yview()[1], 1)
        canvas.yview_moveto(1)
        self.assertEqual(canvas.yview()[1], 1)


if __name__ == '__main__':
    unittest.main()
