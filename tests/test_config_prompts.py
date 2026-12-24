import contextlib
import io
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from config.config_prompt_cli import ConfigPromptCli
from filemanagers.config_file_manager import ConfigFileManager

try:
    import tkinter as tk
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
        with patch.object(tk, 'Tk', side_effect=tk.TclError('no display')), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(ConfigFileManager._create_window())


@unittest.skipIf(tk is None, "tkinter is not installed")
class TestGuiPrompt(unittest.TestCase):
    CURRENT = {'dropbox_sync': True, 'dropbox_app_key': 'k', 'dropbox_app_secret': 's', 'dropbox_refresh_token': 'old'}

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"No display: {e}")
        self.root.withdraw()
        self.root.mainloop = lambda: None
        self.addCleanup(self.root.destroy)

    def save(self, gui):
        gui._save_config()
        return gui.get_config()

    def test_resaving_keeps_refresh_token(self):
        config = self.save(ConfigPromptGui(self.root, load_schema(), dict(self.CURRENT)))
        self.assertEqual(config['dropbox_refresh_token'], 'old')
        self.assertNotIn('dropbox_access_code', config)

    def test_changed_credentials_drop_refresh_token(self):
        gui = ConfigPromptGui(self.root, load_schema(), dict(self.CURRENT))
        gui.config['dropbox_app_key'].set('other')
        self.assertNotIn('dropbox_refresh_token', self.save(gui))

    def test_access_code_is_exchanged_for_token(self):
        gui = ConfigPromptGui(self.root, load_schema())
        gui.config['dropbox_sync'].set(True)
        gui.config['dropbox_app_key'].set('k')
        gui.config['dropbox_app_secret'].set('s')
        gui.config['dropbox_access_code'].set('code')
        with patch.object(gui.dropbox_token_setup, 'get_authorization_token_with_access_code',
                          return_value=MagicMock(refresh_token='new')) as exchange:
            config = self.save(gui)
        self.assertEqual(exchange.call_args.args[1], 'code')
        self.assertEqual(config['dropbox_refresh_token'], 'new')

    def test_save_button_stays_visible_on_small_screens(self):
        self.root.winfo_screenheight = lambda: 600
        gui = ConfigPromptGui(self.root, load_schema())
        self.root.deiconify()
        self.root.update()
        # Without the title bar and the taskbar
        self.assertLessEqual(gui.save_button.winfo_y() + gui.save_button.winfo_height(), 500)
        self.assertLessEqual(self.root.winfo_height(), 520)
        canvas = self.root.winfo_children()[1]
        self.assertLess(canvas.yview()[1], 1)
        canvas.yview_moveto(1)
        self.assertEqual(canvas.yview()[1], 1)

    def test_access_code_link_opens_dropbox(self):
        gui = ConfigPromptGui(self.root, load_schema(), dict(self.CURRENT))
        self.root.deiconify()
        self.root.update()
        with patch('webbrowser.open_new') as open_new:
            gui.links['dropbox_access_code'].event_generate('<Button-1>')
            self.root.update()
        self.assertTrue(open_new.call_args.args[0].startswith('https://www.dropbox.com/oauth2/authorize'))


if __name__ == '__main__':
    unittest.main()
