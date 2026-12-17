import json
import time

from cloud.choice import GENERIC_TIME, TIME_STEP, Choice
from steam.steam_image_handler import get_artwork_key


class CloudCatalog:
    """
    What is in one cloud: the images, when each was chosen, and which ones were removed.

    The servers only know when a file was uploaded. So there is a manifest, which maps paths to
        {'hash', 'timestamp', 'version'}: an image. 'version' is missing if it is the same as the hash.
            It can have 'announced': {'hash', 'timestamp'} of a new image. This is saved before the upload. If the
            app is closed in between, the other devices still know when that image was chosen.
        {'removed': True, 'hash', 'timestamp'}: removed artwork, at the path "folder/name#kind"
    """

    def __init__(self, cloud, shortcuts):
        self.cloud = cloud
        self.shortcuts = shortcuts
        self.files = {}  # {artwork key: [CloudFile]}, one for each image format
        self.removed = {}  # {artwork key: Choice}
        self.unusable = set()  # Keys of artwork that can't be compared
        self.verified = {}  # {(path, version): (hash, time)} of files that the manifest doesn't know yet
        self.manifest = {}


    def load(self):
        """Raises if that isn't possible: images would look missing."""
        self.cloud.connect()
        manifest = self._download_manifest()
        self.files, self.removed, self.unusable = {}, {}, set()
        for path, entry in manifest.items():
            key = self._get_removed_key(path) if entry.get('removed') else None
            if key:
                self.removed[key] = Choice(entry['timestamp'], entry['hash'], is_removed=True)

        listed = set()
        for is_shortcut, folder in ((False, self.cloud.steam_folder), (True, self.cloud.shortcut_folder)):
            for filename, file in self.cloud.list_files(folder).items():
                file.path = f"{folder}/{filename}"
                listed.add(file.path)
                key = get_artwork_key(filename)
                local_name = self.shortcuts.get_local_name(is_shortcut, key[0]) if key else None
                if local_name is None:
                    continue
                key = (local_name, key[1])
                if file.modified is None:
                    self.unusable.add(key)
                    continue
                self._set_time(file, manifest.get(file.path), self.removed.get(key))
                self.files.setdefault(key, []).append(file)
        # This keeps the entries for shortcuts that only exist on other devices
        self.manifest = {path: entry for path, entry in manifest.items() if path in listed or entry.get('removed')}


    def get_time(self):
        """The time of the server. The clock of this device can be wrong."""
        return time.time() + self.cloud.clock_offset


    def get_keys(self):
        return self.files.keys() | self.removed.keys()


    def get(self, key):
        """Returns (latest Choice, its CloudFile or None if it was removed), or None if the cloud doesn't know the artwork."""
        # Older images can be left in other formats
        choices = [(Choice(file.time, file.hash), file) for file in self.files.get(key, [])]
        if key in self.removed:
            choices.append((self.removed[key], None))
        latest = None
        for choice in choices:
            if not latest or choice[0].is_newer_than(latest[0]):
                latest = choice
        return latest


    def verify(self, file, content_hash, is_generic):
        """Use the content to find out when a file was chosen that the manifest doesn't know."""
        file.hash = content_hash
        if is_generic:
            file.time = GENERIC_TIME
        else:
            times = [possible['timestamp'] for possible in file.possible if possible['hash'] == content_hash]
            if any(times):
                file.time = min(max(times), self.get_time())
        file.is_verified = True
        self.verified[file.path, file.version] = file.hash, file.time


    def announce(self, uploads):
        """Has to be called before upload(). uploads: [(key, extension, choice)]. Raises if it fails."""
        announced = {}
        for key, extension, choice in uploads:
            path, _ = self._get_path(key, extension)
            announced[path] = {'hash': choice.hash, 'timestamp': choice.time}
        self.save(announced)


    def upload(self, key, extension, content, choice):
        path, existing = self._get_path(key, extension)
        files = self.files.setdefault(key, [])
        uploaded = self.cloud.upload(path, content)
        uploaded.path, uploaded.hash, uploaded.time, uploaded.is_verified = path, choice.hash, choice.time, True
        if existing:
            files.remove(existing)
        files.append(uploaded)


    def save(self, announced=None):
        """Raises if it fails."""
        manifest = {path: entry for path, entry in self.manifest.items()
                    if not (entry.get('removed') and self._get_removed_key(path))}
        for key in self.get_keys():
            for file in self.files.get(key, []):
                if file.hash and file.version:
                    manifest[file.path] = {'hash': file.hash, 'timestamp': file.time}
                    if file.version != file.hash:
                        manifest[file.path]['version'] = file.version
            latest = self.get(key)
            if latest[0].is_removed:
                is_shortcut, name = self.shortcuts.get_cloud_name(key[0])
                folder = self.cloud.shortcut_folder if is_shortcut else self.cloud.steam_folder
                manifest[f"{folder}/{name}#{key[1]}"] = {'removed': True, 'hash': latest[0].hash, 'timestamp': latest[0].time}
        for path, entry in (announced or {}).items():
            manifest[path] = {**manifest.get(path, {}), 'announced': entry}
        if manifest != self.manifest:
            self.cloud.write_manifest(json.dumps(manifest).encode('utf-8'))
            self.manifest = manifest


    def _get_path(self, key, extension):
        """Returns (path for an upload, the CloudFile that it replaces or None)."""
        is_shortcut, name = self.shortcuts.get_cloud_name(key[0])
        path = f"{self.cloud.shortcut_folder if is_shortcut else self.cloud.steam_folder}/{name}{extension}"
        # Keep the capitalization if the file is already there
        existing = next((file for file in self.files.get(key, []) if file.path.lower() == path.lower()), None)
        return (existing.path if existing else path), existing


    def _set_time(self, file, entry, removed):
        """Find out when an image was chosen."""
        entry = entry or {}
        if 'hash' in entry and entry.get('version', entry['hash']) == file.version:
            file.hash = entry['hash']
            file.time = min(entry['timestamp'] or file.modified, self.get_time())
            file.is_verified = True
            return
        if (file.path, file.version) in self.verified:
            file.hash, file.time = self.verified[file.path, file.version]
            file.is_verified = True
            return
        # It was changed without this version of the app. That is a new choice, even if the file has an old date.
        file.time = file.modified
        # The upload was interrupted, or the server only changed the version. This shows when the content is known.
        file.possible = [possible for possible in (entry.get('announced'), entry) if possible and 'hash' in possible]
        if 'hash' in entry:
            file.time = max(file.time, entry['timestamp'] + TIME_STEP)
        elif removed:
            file.time = max(file.time, removed.time + TIME_STEP)
        if file.hash in [possible['hash'] for possible in file.possible]:
            self.verify(file, file.hash, is_generic=False)


    def _get_removed_key(self, path):
        folder, _, name = path.rpartition('/')
        name, _, kind = name.partition('#')
        local_name = self.shortcuts.get_local_name(folder == self.cloud.shortcut_folder, name)
        return (local_name, kind) if local_name else None


    def _download_manifest(self):
        """Returns an empty manifest if there is none yet or it is damaged. Raises on other problems."""
        content = self.cloud.read_manifest()
        if not content:
            return {}
        try:
            manifest = json.loads(content.decode('utf-8'))
        except ValueError as e:
            print(f"The manifest in {self.cloud.NAME} is damaged and will be replaced: {e}")
            return {}
        if not isinstance(manifest, dict):
            return {}
        return {path: entry for path, entry in manifest.items() if self._is_valid_entry(entry)}


    @staticmethod
    def _is_valid_entry(entry):
        def is_valid(choice):
            return isinstance(choice, dict) and isinstance(choice.get('timestamp'), (int, float)) and isinstance(choice.get('hash'), str)

        if isinstance(entry, dict) and 'announced' in entry and 'hash' not in entry:
            return is_valid(entry['announced'])
        return is_valid(entry) and isinstance(entry.get('version', ''), str) and is_valid(entry.get('announced', entry))
