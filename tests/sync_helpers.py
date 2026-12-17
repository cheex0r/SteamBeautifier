"""An in-memory cloud and devices for the sync tests. The time is simulated."""
import contextlib
import io
import json
import os
import sys
import time
from unittest.mock import MagicMock, patch

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from cloud import cloud_catalog, steam_grid_sync_manager
from cloud.cloud_file import CloudError, CloudFile
from cloud.device_state import DeviceState
from cloud.steam_grid_sync_manager import ContentHash, SteamGridSyncManager
from downloader.image_downloader import get_generic_artwork_mark

HOUR = 3600
START = 1_600_000_000


class Clock:
    """The real time. The clock of a device can differ from it."""

    def __init__(self):
        self.now = START


class MemoryCloud:
    def __init__(self, clock, name='Nextcloud', has_content_hashes=False):
        """has_content_hashes: True to act like Dropbox, where the version is the hash of the content."""
        self.clock = clock
        self.NAME = name
        self.steam_folder, self.shortcut_folder = 'steam', 'shortcuts'
        self.has_content_hashes = has_content_hashes
        self.files = {}  # {path: [content, upload time, version]}
        self.manifest = None
        self.versions = 0
        self.clock_offset = 0  # Set by the device that uses it

        self.is_offline = False
        self.broken = set()  # Paths that can't be transferred
        self.breaks_after = None  # Number of uploads before the connection is lost
        self.has_folder_error = False  # True if the folders for uploads can't be checked
        self.downloads = []
        self.uploads = []

    def put(self, path, content, modified=None):
        """modified: For files that aren't uploaded by the app and keep their own date."""
        self.versions += 1
        version = ContentHash.of_bytes(content) if self.has_content_hashes else f'v{self.versions}'
        self.files[path] = [content, modified or self.clock.now, version]
        return version

    def contents(self):
        return {path: file[0] for path, file in self.files.items()}

    def change_versions(self):
        """The server is moved. Versions that are hashes stay the same."""
        if not self.has_content_hashes:
            for file in self.files.values():
                self.versions += 1
                file[2] = f'v{self.versions}'

    def save_state(self):
        return {path: list(file) for path, file in self.files.items()}, self.manifest

    def restore_state(self, state):
        self.files, self.manifest = {path: list(file) for path, file in state[0].items()}, state[1]

    def connect(self):
        if self.is_offline:
            raise RuntimeError('offline')

    def list_files(self, folder):
        return {path.split('/')[1]: CloudFile(version, uploaded, len(content), version if self.has_content_hashes else None)
                for path, (content, uploaded, version) in self.files.items() if path.split('/')[0] == folder}

    def download(self, path):
        if path in self.broken or path not in self.files:
            raise CloudError('blip')
        self.downloads.append(path)
        return self.files[path][0]

    def prepare_upload(self):
        if self.has_folder_error:
            raise RuntimeError('Failed to check/create folder')

    def _check_connection(self, path):
        if self.breaks_after is not None:
            self.breaks_after -= 1
        if path in self.broken or (self.breaks_after is not None and self.breaks_after < 0):
            raise CloudError('blip')

    def upload(self, path, content):
        self._check_connection(path)
        self.uploads.append(path)
        return CloudFile(self.put(path, content))

    def delete(self, path):
        self._check_connection(path)
        del self.files[path]

    def read_manifest(self):
        return self.manifest

    def write_manifest(self, content):
        self._check_connection('manifest')
        self.manifest = content


def make_link(target, link):
    """Links to folders need no special permissions on Windows if they are junctions."""
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(target, link)
    else:
        os.symlink(target, link)


class Device:
    def __init__(self, folder, clock, clouds, games=None, clock_error=0):
        os.makedirs(folder, exist_ok=True)
        self.folder = os.path.join(folder, 'grid')
        self.backup_folder = os.path.join(folder, 'replaced_artwork')
        os.mkdir(self.folder)
        self.clock = clock
        self.clock_error = clock_error  # How many seconds the clock of this device is ahead
        self.clouds = clouds
        self.games = games or {}
        self.saved_state = '{}'
        self.legacy_manifest = {}
        self.created = {}  # {file name: creation time} of files from the user

    def write(self, name, content, age=0, created_age=0):
        """
        Args:
            age: How old the date of the file is. Copied files keep it.
            created_age: How old its creation time is. Windows keeps it if the file is overwritten.
        """
        self.created[name] = self.clock.now + self.clock_error - created_age
        path = os.path.join(self.folder, name)
        with open(path, 'wb') as f:
            f.write(content)
        os.utime(path, (self.clock.now + self.clock_error - age,) * 2)

    def choose(self, name, content, **kwargs):
        """Choose an image like in Steam, which removes the old one."""
        self.remove(os.path.splitext(name)[0])
        self.write(name, content, **kwargs)

    def remove(self, artwork):
        for name in os.listdir(self.folder):
            if os.path.splitext(name)[0] == artwork:
                os.remove(os.path.join(self.folder, name))

    @staticmethod
    def _read_folder(folder):
        result = {}
        for name in os.listdir(folder) if os.path.isdir(folder) else ():
            with open(os.path.join(folder, name), 'rb') as f:
                result[name] = f.read()
        return result

    def files(self):
        return self._read_folder(self.folder)

    def get(self, artwork):
        """Returns the content of an artwork in any format, or None."""
        for name in os.listdir(self.folder) if os.path.isdir(self.folder) else ():
            if os.path.splitext(name)[0] == artwork:  # Don't open others, the sync can be using them
                with open(os.path.join(self.folder, name), 'rb') as f:
                    return f.read()
        return None

    def backups(self):
        return sorted(self._read_folder(self.backup_folder).values())

    def make_manager(self):
        file_manager = MagicMock()
        file_manager.load.return_value = json.loads(self.saved_state)
        file_manager.load_legacy.return_value = self.legacy_manifest
        file_manager.save_file.side_effect = lambda data: setattr(self, 'saved_state', json.dumps(data))
        for cloud in self.clouds:
            if isinstance(cloud, MemoryCloud):
                cloud.clock_offset = -self.clock_error
        return SteamGridSyncManager(self.clouds, self.games, DeviceState(file_manager), self.backup_folder)

    def get_creation_time(self, path):
        return self.created.get(os.path.basename(path), os.path.getmtime(path))

    @contextlib.contextmanager
    def use_clock(self):
        fake_time = MagicMock(time=lambda: self.clock.now + self.clock_error, strftime=time.strftime)
        with patch.object(steam_grid_sync_manager, 'time', fake_time), patch.object(cloud_catalog, 'time', fake_time), \
             patch.object(os.path, 'getctime', self.get_creation_time):
            yield

    def sync(self, fetch_art=lambda manager: None):
        """
        Returns the manager, and what it printed as manager.output.

        fetch_art: Called between the steps, when the app downloads missing art.
        """
        with self.use_clock(), contextlib.redirect_stdout(io.StringIO()) as output:
            manager = self.make_manager()
            manager.pull(self.folder)
            had_errors = manager.had_errors
            fetch_art(manager)
            manager.push(self.folder)
        manager.had_errors |= had_errors
        manager.output = output.getvalue()
        return manager


def make_generic(artwork, content=b''):
    return get_generic_artwork_mark(artwork).encode() + content
