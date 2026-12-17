import base64
import os
import platform
import tempfile
import uuid

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

try:
    import win32crypt  # Windows only, part of pywin32
except ImportError:
    win32crypt = None


DPAPI_PREFIX = 'dpapi:'
FERNET_PREFIX = 'fernet:'
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class EncryptionManager:
    """
    Encrypts secrets before they are written to disk.

    On Windows this uses DPAPI, so only the same Windows user can decrypt them.
    Elsewhere it uses a random key in a file that only the current user can read.
    Encrypted values start with a prefix naming the method used.
    """

    def __init__(self, key_path):
        self.key_path = key_path


    @staticmethod
    def is_encrypted(value):
        return isinstance(value, str) and value.startswith((DPAPI_PREFIX, FERNET_PREFIX))


    def encrypt(self, plaintext):
        data = plaintext.encode('utf-8')
        if win32crypt:
            blob = win32crypt.CryptProtectData(data, None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN)
            return DPAPI_PREFIX + base64.b64encode(blob).decode('ascii')
        return FERNET_PREFIX + Fernet(self._load_or_create_key()).encrypt(data).decode('ascii')


    def decrypt(self, value):
        if value.startswith(DPAPI_PREFIX):
            if not win32crypt:
                raise RuntimeError("This value can only be decrypted on Windows.")
            blob = base64.b64decode(value[len(DPAPI_PREFIX):])
            return win32crypt.CryptUnprotectData(blob, None, None, None, CRYPTPROTECT_UI_FORBIDDEN)[1].decode('utf-8')
        if value.startswith(FERNET_PREFIX):
            key = self._read_key()
            if not key:
                raise RuntimeError(f"The key file is missing or damaged: {self.key_path}")
            return Fernet(key).decrypt(value[len(FERNET_PREFIX):].encode('ascii')).decode('utf-8')
        raise ValueError("Value is not encrypted.")


    def _read_key(self):
        """Returns None if the key file is missing or doesn't hold a valid key."""
        try:
            with open(self.key_path, 'rb') as f:
                key = f.read()
            Fernet(key)
            return key
        except (FileNotFoundError, ValueError):
            return None


    def _load_or_create_key(self):
        key = self._read_key()
        if key:
            return key

        # Write the whole key before giving it its final name, so that an interruption or
        # another process can't end up with a partial one. mkstemp makes the file private.
        fd, temp_path = tempfile.mkstemp(dir=os.path.dirname(self.key_path), suffix='.tmp')
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(Fernet.generate_key())
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(self.key_path):
                os.replace(temp_path, self.key_path)  # Damaged, so nothing can be decrypted with it
            else:
                try:
                    os.link(temp_path, self.key_path)  # Fails if another process just made one
                except FileExistsError:
                    pass
                except OSError:
                    os.replace(temp_path, self.key_path)  # File system without hard links
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        return self._read_key()


def decrypt_legacy(encoded_encryption, salt):
    """Decrypt a value written by the original (2024) config format."""
    from cryptography.hazmat.decrepit.ciphers.modes import CFB

    # The original code only used the last two bytes of the MAC address.
    node = uuid.getnode()
    mac_suffix = f"{(node >> 8) & 0xff:02x}:{node & 0xff:02x}"
    machine_identifier = f"{mac_suffix}-{platform.node()}"

    salt += '=' * (-len(salt) % 4)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=base64.urlsafe_b64decode(salt), iterations=100000)
    key = kdf.derive(machine_identifier.encode())

    encrypted_data = base64.b64decode(encoded_encryption)
    decryptor = Cipher(algorithms.AES(key), CFB(encrypted_data[:16])).decryptor()
    return (decryptor.update(encrypted_data[16:]) + decryptor.finalize()).decode('utf-8')
