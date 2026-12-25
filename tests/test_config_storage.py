import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from config import encryption_manager
from filemanagers.config_file_manager import ConfigFileManager

SECRETS = {
    'steam_api_key': 'fake-steam-key',
    'dropbox_refresh_token': 'fake-token-\u00e9',
    'nextcloud_password': 'fake-password',
}


class ConfigStorageTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        env = patch.dict(os.environ, {'APPDATA': temp_dir.name, 'XDG_CONFIG_HOME': temp_dir.name})
        env.start()
        self.addCleanup(env.stop)
        self.manager = ConfigFileManager()
        self.path = self.manager._get_file_path()

    def write_raw(self, data):
        with open(self.path, 'w') as f:
            json.dump(data, f)

    def read_raw(self):
        with open(self.path) as f:
            return f.read()

    def assert_no_plaintext_secrets(self):
        values = json.loads(self.read_raw())
        for field, secret in SECRETS.items():
            self.assertNotEqual(values[field], secret)
            self.assertTrue(encryption_manager.EncryptionManager.is_encrypted(values[field]))


class TestConfigStorage(ConfigStorageTestCase):
    def test_secrets_are_encrypted_and_round_trip(self):
        config = {**SECRETS, 'launch': True, 'steamgriddb_api_key': ''}
        self.assertEqual(self.manager.save_file(config), config)
        self.assert_no_plaintext_secrets()
        self.assertEqual(ConfigFileManager().load_or_create_preferences(), config)

    def test_plaintext_config_is_upgraded_on_load(self):
        self.write_raw({**SECRETS, 'launch': True})
        self.assertEqual(self.manager.load_or_create_preferences(), {**SECRETS, 'launch': True})
        self.assert_no_plaintext_secrets()
        self.assertEqual(self.manager.load_or_create_preferences(), {**SECRETS, 'launch': True})

    def test_nextcloud_stays_on_for_configs_without_the_option(self):
        self.write_raw({'nextcloud_url': 'https://h'})
        self.assertTrue(self.manager.load_or_create_preferences()['nextcloud_sync'])

    def test_settings_outside_the_prompts_are_kept(self):
        self.manager.save_file({'nextcloud_base_folder': 'Mine', 'dropbox_refresh_token': 'old', 'launch': True})
        with patch.object(ConfigFileManager, '_create_window', return_value=None), \
             patch('filemanagers.config_file_manager.ConfigPromptCli') as prompt:
            prompt.return_value.get_config.return_value = {'launch': False}
            self.manager.edit_preferences()
        # The prompts left out the Dropbox sign-in, so it must not come back
        self.assertEqual(self.manager.load_or_create_preferences(), {'launch': False, 'nextcloud_base_folder': 'Mine'})

    def test_damaged_file_is_explained_where_it_can_be_seen(self):
        # The settings app hides its console, and would only show empty settings
        with open(self.path, 'w') as f:
            f.write('{"steam_id": ')
        with patch('console_window.show') as show_console, patch('builtins.print') as say:
            self.assertIsNone(self.manager.load_or_create_preferences())
        show_console.assert_called_once()
        self.assertIn('Error decoding JSON', say.call_args.args[0])

    def test_unreadable_secret_is_not_erased_from_disk(self):
        self.write_raw({'steam_api_key': 'fernet:damaged', 'nextcloud_password': 'plain'})
        before = self.read_raw()
        config = self.manager.load_or_create_preferences()
        self.assertIsNone(config['steam_api_key'])
        self.assertEqual(config['nextcloud_password'], 'plain')
        self.assertEqual(self.read_raw(), before)

    def test_legacy_encrypted_config_is_upgraded(self):
        # Written by the original EncryptionManager with this salt, MAC address and host name
        salt = 'AAECAwQFBgcICQoLDA0ODw=='
        encrypted = '6ywijlA+y6CitfoqiOXI5pQ0mkGHTwNU8GciPdow'
        self.write_raw({'steam_api_key': encrypted, 'encryption_salt': salt,
                        '_encrypted_fields': ['steam_api_key']})
        with patch('uuid.getnode', return_value=0xAABBCCDDEEFF), patch('platform.node', return_value='HOST'):
            config = self.manager.load_or_create_preferences()
        self.assertEqual(config, {'steam_api_key': 'fake-steam-key'})
        # Readable without the original machine details once upgraded
        self.assertEqual(self.manager.load_or_create_preferences(), {'steam_api_key': 'fake-steam-key'})


class TestConfigStorageWithKeyFile(TestConfigStorage):
    """Run the same tests the way non-Windows systems store secrets."""

    def setUp(self):
        super().setUp()
        no_dpapi = patch.object(encryption_manager, 'win32crypt', None)
        no_dpapi.start()
        self.addCleanup(no_dpapi.stop)

    def test_damaged_key_file_is_replaced(self):
        for damaged in (b'', b'partial'):
            with open(os.path.join(os.path.dirname(self.path), 'secret.key'), 'wb') as f:
                f.write(damaged)
            self.manager.save_file(SECRETS)
            self.assertEqual(self.manager.load_or_create_preferences(), SECRETS)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), ['config.json', 'secret.key'])

    @unittest.skipIf(os.name == 'nt', "POSIX permissions")
    def test_files_are_private(self):
        self.manager.save_file(SECRETS)
        for path in (self.path, os.path.join(os.path.dirname(self.path), 'secret.key')):
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


if __name__ == '__main__':
    unittest.main()
