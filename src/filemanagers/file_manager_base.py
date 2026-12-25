import json
import os
import tempfile

import console_window
from config.encryption_manager import EncryptionManager, decrypt_legacy


class FileManagerBase:
    def __init__(self, filename, encryption_fields=()):
        self.filename = filename
        self.encryption_fields = encryption_fields


    def load_or_create_file(self, default_data = None):
        if default_data is None:
            default_data = {}
        if not os.path.exists(self._get_file_path()):
            return self.save_file(default_data)
        return self.load_file()


    def save_file(self, data):
        """Write data to disk, encrypting the secret fields. Returns data unchanged."""
        data_out = dict(data)
        for field in self.encryption_fields:
            if data_out.get(field):
                data_out[field] = self._encryption_manager().encrypt(data_out[field])
        self._write_json(data_out)
        return data


    def load_file(self):
        file_path = self._get_file_path()
        if not os.path.exists(file_path):
            print(f"File not found: {file_path}")
            return None
        try:
            with open(file_path, 'r') as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            console_window.show()  # The settings app hides it, and would show empty settings without a reason
            print(f"Error decoding JSON from file: {e}")
            return None
        except IOError as e:
            console_window.show()
            print(f"Error reading file: {e}")
            return None
        if data is None:
            print("No data loaded; returning None.")
            return None
        if self.encryption_fields:
            self._decrypt_fields(data)
        return data


    def _decrypt_fields(self, data):
        """Decrypt secrets in place, and re-save files that still hold them in an older format."""
        legacy_salt = data.pop('encryption_salt', None)
        legacy_fields = data.pop('_encrypted_fields', [])
        needs_upgrade = False
        failed = False

        for field in self.encryption_fields:
            value = data.get(field)
            if not value:
                continue
            try:
                if EncryptionManager.is_encrypted(value):
                    data[field] = self._encryption_manager().decrypt(value)
                else:
                    needs_upgrade = True
                    if legacy_salt and field in legacy_fields:
                        data[field] = decrypt_legacy(value, legacy_salt)
            except Exception as e:
                console_window.show()
                print(f"Could not decrypt '{field}' ({type(e).__name__}). Please enter it again in the configuration.")
                data[field] = None
                failed = True

        # Don't re-save after a failure: that would erase the value we couldn't read.
        if needs_upgrade and not failed:
            try:
                self.save_file(data)
            except Exception as e:
                console_window.show()
                print(f"Could not encrypt the saved configuration: {e}")


    def _write_json(self, data):
        """Replace the file in one step, so a crash can't leave it half written."""
        file_path = os.path.realpath(self._get_file_path())
        # mkstemp creates the file readable by the current user only
        fd, temp_path = tempfile.mkstemp(dir=os.path.dirname(file_path), suffix='.tmp')
        try:
            with os.fdopen(fd, 'w') as file:
                json.dump(data, file, indent=4)
            os.replace(temp_path, file_path)
        except BaseException:
            os.remove(temp_path)
            raise


    def _encryption_manager(self):
        return EncryptionManager(os.path.join(os.path.dirname(self._get_file_path()), 'secret.key'))


    def _get_file_path(self):
        if os.name == 'nt':  # Windows
            base_path = os.path.join(os.getenv('APPDATA'), 'Steam Beautifier')
        else:  # Linux and other OS
            # Linux: Use XDG_CONFIG_HOME or fallback to ~/.config
            base_path = os.getenv('XDG_CONFIG_HOME', os.path.join(os.path.expanduser('~'), '.config'))
            base_path = os.path.join(base_path, 'SteamBeautifier')
        os.makedirs(base_path, exist_ok=True)
        return os.path.join(base_path, self.filename)
