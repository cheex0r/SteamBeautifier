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
    LEFTOVERS maps the paths of older images in other formats, which aren't in use anymore, to their dates. Any
    other file without an entry was put there by hand. It is missing if only older versions wrote the manifest.
    """
    LEFTOVERS = 'leftovers'

    def __init__(self, cloud, shortcuts):
        self.cloud = cloud
        self.shortcuts = shortcuts
        self.files = {}  # {artwork key: [CloudFile]}, one for each image format
        self.removed = {}  # {artwork key: Choice}
        self.unusable = set()  # Keys of artwork that can't be compared
        self.verified = {}  # {(path, version): (hash, time)} of files that the manifest doesn't know yet
        self.manifest = {}
        self.leftovers = {}  # {path: date}
        self.saved_leftovers = None  # What the manifest has


    def load(self):
        """Raises if that isn't possible: images would look missing."""
        self.cloud.connect()
        manifest, leftovers = self._download_manifest()
        times = self._get_artwork_times(manifest)
        self.leftovers = {}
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
                last_time = None  # When the image was chosen that a file placed by hand replaces
                if file.path not in manifest:
                    if leftovers is None or leftovers.get(file.path) == file.modified:
                        self.leftovers[file.path] = file.modified
                    else:
                        last_time = times.get((folder, key))
                local_name = self.shortcuts.get_local_name(is_shortcut, key[0]) if key else None
                if local_name is None:
                    continue
                key = (local_name, key[1])
                if file.modified is None:
                    self.unusable.add(key)
                    continue
                self._set_time(file, manifest.get(file.path), self.removed.get(key), last_time,
                               is_leftover=leftovers is not None and file.path in self.leftovers)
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


    def get_replaced_files(self, key, extension):
        """Returns the CloudFiles that an upload replaces: the latest one, and the one that it overwrites."""
        latest = (self.get(key) or (None, None))[1]
        existing = self._get_path(key, extension)[1]
        return [file for file in (latest, existing if existing is not latest else None) if file]


    def verify(self, file, content_hash, is_generic, is_unmarked_generic=False):
        """
        Use the content to find out when a file was chosen that the manifest doesn't know.

        is_unmarked_generic: True if it looks like art that an older version of the app fetched. This doesn't count
            for files that were put there by hand.
        """
        file.hash = content_hash
        if is_generic:
            file.time = GENERIC_TIME
        elif is_unmarked_generic and file.path in self.leftovers:
            file.time = GENERIC_TIME + TIME_STEP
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
        uploaded = self.cloud.upload(path, content)
        files = self.files.setdefault(key, [])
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
            if latest[1] is None or latest[1].is_verified:
                self.leftovers.update({file.path: file.modified for file in self.files.get(key, []) if not file.hash})
        for path, entry in (announced or {}).items():
            manifest[path] = {**manifest.get(path, {}), 'announced': entry}
        leftovers = {path: date for path, date in self.leftovers.items() if path not in manifest}
        if manifest != self.manifest or leftovers != self.saved_leftovers:
            if not self.manifest:
                self.cloud.prepare_upload()  # There can be no folder yet if there is nothing to upload
            self.cloud.write_manifest(json.dumps({**manifest, self.LEFTOVERS: leftovers}).encode('utf-8'))
            self.manifest, self.saved_leftovers = manifest, leftovers


    def _get_path(self, key, extension):
        """Returns (path for an upload, the CloudFile that it replaces or None)."""
        is_shortcut, name = self.shortcuts.get_cloud_name(key[0])
        path = f"{self.cloud.shortcut_folder if is_shortcut else self.cloud.steam_folder}/{name}{extension}"
        # Keep the capitalization if the file is already there
        existing = next((file for file in self.files.get(key, []) if file.path.lower() == path.lower()), None)
        return (existing.path if existing else path), existing


    @staticmethod
    def _get_artwork_times(manifest):
        """Returns {(folder, artwork key in the cloud): when its latest image was chosen}, whatever format it has."""
        times = {}
        for path, entry in manifest.items():
            if 'hash' in entry and not entry.get('removed'):
                folder, _, filename = path.rpartition('/')
                artwork = folder, get_artwork_key(filename)
                times[artwork] = max(times.get(artwork, 0), entry['timestamp'])
        return times


    def _set_time(self, file, entry, removed, last_time, is_leftover):
        """
        Find out when an image was chosen.

        last_time: When the image was chosen that it replaces in another format, or None.
        is_leftover: True if it is known that the file isn't in use anymore.
        """
        entry = entry or {}
        # Some files are dated 1970. They still win against generic art.
        modified = max(file.modified, GENERIC_TIME + TIME_STEP)
        if 'hash' in entry and entry.get('version', entry['hash']) == file.version:
            file.hash = entry['hash']
            file.time = min(entry['timestamp'] or modified, self.get_time())
            file.is_verified = True
            return
        if (file.path, file.version) in self.verified:
            file.hash, file.time = self.verified[file.path, file.version]
            file.is_verified = True
            return
        # It was changed without this version of the app. That is a new choice, even if the file has an old date.
        file.time = modified
        # The upload was interrupted, or the server only changed the version. This shows when the content is known.
        file.possible = [possible for possible in (entry.get('announced'), entry) if possible and 'hash' in possible]
        if 'hash' in entry:
            file.time = max(file.time, entry['timestamp'] + TIME_STEP)
        elif removed and not is_leftover:
            file.time = max(file.time, removed.time + TIME_STEP)
        elif last_time is not None:
            file.time = max(file.time, last_time + TIME_STEP)
        if file.hash in [possible['hash'] for possible in file.possible]:
            self.verify(file, file.hash, is_generic=False)


    def _get_removed_key(self, path):
        folder, _, name = path.rpartition('/')
        name, _, kind = name.partition('#')
        local_name = self.shortcuts.get_local_name(folder == self.cloud.shortcut_folder, name)
        return (local_name, kind) if local_name else None


    def _download_manifest(self):
        """
        Returns (manifest, leftovers or None if they aren't known). The manifest is empty if there is none yet or it
        is damaged. Raises on other problems.
        """
        self.saved_leftovers = None
        content = self.cloud.read_manifest()
        if not content:
            return {}, None
        try:
            manifest = json.loads(content.decode('utf-8'))
        except ValueError as e:
            print(f"The manifest in {self.cloud.NAME} is damaged and will be replaced: {e}")
            return {}, None
        if not isinstance(manifest, dict):
            return {}, None
        leftovers = manifest.pop(self.LEFTOVERS, None)
        self.saved_leftovers = leftovers if isinstance(leftovers, dict) else None
        return {path: entry for path, entry in manifest.items() if self._is_valid_entry(entry)}, self.saved_leftovers


    @staticmethod
    def _is_valid_entry(entry):
        def is_valid(choice):
            return isinstance(choice, dict) and isinstance(choice.get('timestamp'), (int, float)) and isinstance(choice.get('hash'), str)

        if isinstance(entry, dict) and 'announced' in entry and 'hash' not in entry:
            return is_valid(entry['announced'])
        return is_valid(entry) and isinstance(entry.get('version', ''), str) and is_valid(entry.get('announced', entry))
