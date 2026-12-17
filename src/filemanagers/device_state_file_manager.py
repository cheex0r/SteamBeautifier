import os

from filemanagers.file_manager_base import FileManagerBase
from steam.steam_id import SteamId


class DeviceStateFileManager(FileManagerBase):
    """Stores which artwork this device has."""

    def __init__(self, steam_id: SteamId):
        super().__init__(filename=f'artwork_{steam_id.get_steamid()}.json')
        self.steam_id = steam_id


    def load(self):
        """Returns an empty dictionary if there is no file yet. Raises if it can't be read, so that it isn't replaced."""
        if not os.path.exists(self._get_file_path()):
            return {}
        data = self.load_file()
        if not isinstance(data, dict):
            raise OSError(f"Could not read {self._get_file_path()}. If this happens again, please delete the file.")
        return data


    def load_legacy(self):
        """Returns the list that older versions kept for Dropbox."""
        manager = FileManagerBase(filename=f'dropbox_{self.steam_id.get_steamid()}.json')
        data = manager.load_file() if os.path.exists(manager._get_file_path()) else {}
        return data if isinstance(data, dict) else {}


    def get_backup_folder(self):
        """Where to keep copies of images that were replaced or removed."""
        return os.path.join(os.path.dirname(self._get_file_path()), 'replaced_artwork', self.steam_id.get_steamid())
