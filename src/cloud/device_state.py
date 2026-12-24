from cloud.choice import Choice
from cloud.constants import DROPBOX_GRID_DIRECTORY, DROPBOX_GRID_NON_STEAM_DIRECTORY
from steam.steam_image_handler import get_artwork_key


class DeviceState:
    """
    What this device remembers: which image it has for each artwork, and when that was chosen. It doesn't
    depend on the cloud, so it stays valid if one is switched off, replaced or unreachable.

    entries maps artwork keys (see get_artwork_key) to:
        hash: Content hash of the image. If it was removed: of the last one.
        time: When it was chosen
        removed: True if it was removed
        stat: Size and date of the file, to notice changes without reading it
        seen: When this was still the image on this device. A change must have happened later.
        incoming: {'hash', 'time', 'date'} of an image that the app is about to download, and the date of its file
        cloud_name: The name in the cloud. It changes if a shortcut is renamed.
        legacy: True if it comes from an older version of the app
    """

    def __init__(self, file_manager):
        self.file_manager = file_manager
        data = file_manager.load()
        self.folder = data.get('folder')
        self.entries = {tuple(key.rsplit('.', 1)): entry for key, entry in data.get('artwork', {}).items()}
        # Older versions had a similar list for Dropbox
        self.legacy_manifest = {} if 'artwork' in data else file_manager.load_legacy()


    def import_legacy_manifest(self, shortcuts):
        grid, non_steam_grid = (path.rpartition('/')[2] for path in (DROPBOX_GRID_DIRECTORY, DROPBOX_GRID_NON_STEAM_DIRECTORY))
        for path, entry in self.legacy_manifest.items():
            folder, _, filename = path.rpartition('/')
            folder = folder.rpartition('/')[2]
            key = get_artwork_key(filename)
            # Without a timestamp, it is an image that was there before the first sync
            if key and folder in (grid, non_steam_grid) and isinstance(entry, dict) and entry.get('hash') and entry.get('timestamp'):
                key = (shortcuts.get_local_name(folder == non_steam_grid, key[0]), key[1])
                if key[0] and entry['timestamp'] > self.entries.get(key, {'time': 0})['time']:
                    self.entries[key] = {'hash': entry['hash'], 'time': entry['timestamp'], 'stat': None, 'legacy': True}
        self.legacy_manifest = {}


    def get(self, key):
        """Returns a Choice, or None if the artwork isn't known."""
        entry = self.entries.get(key)
        return entry and Choice(entry['time'], entry['hash'], bool(entry.get('removed')))


    def set(self, key, choice, stat, seen):
        self.entries[key] = {'hash': choice.hash, 'time': choice.time, 'stat': stat, 'seen': seen}
        if choice.is_removed:
            self.entries[key]['removed'] = True


    def save(self):
        self.file_manager.save_file({
            'folder': self.folder,
            'artwork': {'.'.join(key): entry for key, entry in self.entries.items()},
        })
