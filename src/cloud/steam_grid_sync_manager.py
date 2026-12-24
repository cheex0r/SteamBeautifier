import concurrent.futures
import contextlib
import dataclasses
import hashlib
import os
import threading
import time

from cloud.choice import GENERIC_TIME, TIME_STEP, Choice
from cloud.cloud_catalog import CloudCatalog
from cloud.cloud_file import CloudError
from cloud.synced_shortcuts import SyncedShortcuts
from downloader.image_downloader import is_generic_artwork, is_unmarked_generic_artwork
from filemanagers.atomic_file import replace_when_complete
from steam.steam_image_handler import find_artwork_files, get_appid_from_artwork_key, get_artwork_key


def format_time_remaining(seconds):
    """Format seconds into human-readable time string."""
    if seconds < 60:
        return f"{int(seconds)}s"
    elif seconds < 3600:
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{minutes}m {secs}s"
    else:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h {minutes}m"


class ContentHash:
    """
    The content hash that Dropbox uses: each block of 4 MB is hashed with SHA-256, and then the
    concatenated results are hashed again.
    """
    BLOCK_SIZE = 4 * 1024 * 1024

    @classmethod
    def of_bytes(cls, content):
        blocks = (content[i:i + cls.BLOCK_SIZE] for i in range(0, len(content), cls.BLOCK_SIZE))
        return hashlib.sha256(b''.join(hashlib.sha256(block).digest() for block in blocks)).hexdigest()


    @classmethod
    def of_file(cls, path):
        result = hashlib.sha256()
        with open(path, 'rb') as f:
            while block := f.read(cls.BLOCK_SIZE):
                result.update(hashlib.sha256(block).digest())
        return result.hexdigest()


def _read_file(path):
    with open(path, 'rb') as f:
        return f.read()


def _get_stat(path):
    stat = os.stat(path)
    return [stat.st_size, stat.st_mtime_ns]


class _ChangedDuringSync(Exception):
    """The user just chose or removed an image."""


def _has_content(path):
    """False for an empty image, which is left over from a failed download."""
    try:
        return os.path.getsize(path) > 0
    except OSError:
        return True  # It is being changed right now, so leave it alone


def _get_extension(path):
    return os.path.splitext(path)[1].lower()


@dataclasses.dataclass
class LocalArtwork:
    """An image as it was when the folder was scanned. Steam is running, so it can change at any time."""
    path: str
    hash: str
    stat: list
    modified: float
    others: list = dataclasses.field(default_factory=list)  # Older images in other formats


    def is_unchanged(self):
        try:
            return _get_stat(self.path) == self.stat
        except OSError:
            return False


class SteamGridSyncManager:
    """
    Syncs the grid folder with the clouds, following docs/sync-rules.md: the latest choice wins.

    pull() brings newer choices from the clouds to this device. push() then brings everything that this
    device knows to the clouds. If several clouds are used, this also passes choices on from one to another.
    """

    def __init__(self, clouds, non_steam_games, state, backup_folder=None, games_with_covers=()):
        """
        Args:
            clouds (list): DropboxManager and/or NextcloudManager
            state (DeviceState): What this device remembers.
            backup_folder (str): Where to keep copies of images that are replaced or removed.
            games_with_covers: IDs of games that Steam has a cover for. The app never fetches art for them.
        """
        self.shortcuts = SyncedShortcuts(non_steam_games)
        self.catalogs = [CloudCatalog(cloud, self.shortcuts) for cloud in clouds]
        self.state = state
        self.state_lock = threading.Lock()  # The state can be saved while other images are synced
        self.state.import_legacy_manifest(self.shortcuts)
        self.backup_folder = backup_folder
        self.backup_lock = threading.Lock()  # Images from different clouds can get the same name
        self.games_with_covers = games_with_covers

        self.unavailable = []  # Names of clouds that couldn't be checked
        self.had_errors = False
        self.failed_artwork = set()  # Keys of artwork that is left alone because of an error
        self.backups = []  # Paths of the copies that were made
        self.clock_offset = 0
        self.scan_time = 0  # When the local folder was scanned


    def pull(self, local_folder, progress=None, task_id=None):
        """Bring newer choices from the clouds to this device."""
        self.had_errors = False
        if not self._load_catalogs():
            return
        local_artwork = self._scan_local_folder(local_folder)
        os.makedirs(local_folder, exist_ok=True)

        keys = set().union(*(catalog.get_keys() for catalog in self.catalogs)) - self.failed_artwork
        count = self._run_in_parallel(lambda key: self._pull_artwork(key, local_artwork.get(key), local_folder),
                                      [((key,), key) for key in sorted(keys)], "Syncing from cloud", progress, task_id)
        self._save_state()
        if self.catalogs:
            print(f"Updated {count} images on this device")


    def push(self, local_folder, progress=None, task_id=None):
        """Bring the choices of this device to the clouds."""
        self.had_errors = False
        if not self.catalogs:
            return
        # Other devices may have made changes in the meantime
        if not self._load_catalogs():
            return
        local_artwork = self._scan_local_folder(local_folder)

        uploads = {catalog: [] for catalog in self.catalogs}
        held_back = 0
        removed = {key for key, entry in self.state.entries.items() if key not in local_artwork}
        for key in sorted((local_artwork.keys() | removed) - self.failed_artwork):
            local = local_artwork.get(key)
            try:
                choice = self._get_choice_to_push(key, local)
                if choice is None:
                    held_back += not self.state.get(key) and bool(self.unavailable)
                    continue
                if local:
                    self._remove_other_formats(key, local)
            except OSError as e:
                self._report_failure(key, e)
                continue
            known = self.state.get(key)
            self._remember(key, choice, local and local.stat)
            for catalog in self.catalogs:
                if not self._update_catalog(catalog, key, choice):
                    uploads[catalog].append((key, local, choice, known and known.hash))

        if held_back:
            print(f"{held_back} images were not uploaded yet, because {' and '.join(self.unavailable)} may have newer ones, "
                  "but couldn't be checked. They are uploaded as soon as everything works.")
        # What this device knows doesn't depend on whether the uploads succeed
        self._save_state()
        tasks = []
        for catalog, artwork in uploads.items():
            try:
                if artwork:
                    catalog.cloud.prepare_upload()
                    catalog.announce([(key, _get_extension(local.path), choice) for key, local, choice, _ in artwork])
                    tasks += [((catalog, *item), item[0]) for item in artwork]
            except Exception as e:  # The other clouds can still be used
                print(f"Could not upload anything to {catalog.cloud.NAME}: {e}")
                self.had_errors = True
        count = self._run_in_parallel(self._upload_artwork, tasks, "Syncing to cloud", progress, task_id)
        self._save_state()
        for catalog in self.catalogs:
            # Other devices need to know that an image was removed. They would upload it again otherwise.
            try:
                catalog.save()
                self._delete_removed_files(catalog)
            except Exception as e:
                print(f"Could not update the list of images in {catalog.cloud.NAME}: {e}")
                self.had_errors = True
        if self.catalogs:
            print(f"Uploaded {count} images")


    def mark_unavailable(self, name):
        """Unknown images are held back while a cloud can't be checked."""
        self.unavailable.append(name)


    def get_known_artwork(self):
        """Returns the keys of artwork that must not be filled with generic art, because it has an image or was removed."""
        return set(self.state.entries).union(*(catalog.get_keys() for catalog in self.catalogs))


    def _load_catalogs(self):
        """
        Returns False if no cloud can be reached. If no cloud is used at the moment, the sync still notes whether
        Steam is reinstalled. What the user chose or removed is found out when a cloud is used again.
        """
        if not self.catalogs:
            return not self.unavailable

        def load(catalog):
            try:
                catalog.load()
            except Exception as e:
                return e

        with concurrent.futures.ThreadPoolExecutor() as executor:
            results = list(zip(self.catalogs, executor.map(load, self.catalogs)))
        for catalog, error in results:
            if error:
                print(f"{catalog.cloud.NAME} could not be checked, so it isn't synced this time: {error}")
                self.unavailable.append(catalog.cloud.NAME)
                self.had_errors = True
            else:
                self.failed_artwork |= catalog.unusable
        self.catalogs = [catalog for catalog, error in results if not error]
        if self.catalogs:
            self.clock_offset = self.catalogs[0].cloud.clock_offset
        return bool(self.catalogs)


    def _pull_artwork(self, key, local, local_folder):
        """Returns the number of images that were changed on this device."""
        try:
            mine = self._get_local_choice(key, local)
            choice, catalog, file, content = self._get_latest_remote_choice(key, local, mine)
            if choice.is_same_as(mine or (local and Choice(0, local.hash))):
                # Another device can have chosen the same image later
                if local:
                    self._remove_other_formats(key, local)
                self._remember(key, choice if choice.is_newer_than(mine) else mine, local and local.stat)
                return 0
            if mine is None and local:
                # It was never synced. push() uploads it if the cloud only has generic art, or if a different image
                # was removed there.
                if choice.time == GENERIC_TIME:
                    return 0
                if choice.is_removed and choice.hash != local.hash and not self._is_unmarked_generic(key, local.path):
                    return 0
                first = self._get_first_choice(key, local)
                if not choice.is_removed and first.is_newer_than(choice):
                    if self.unavailable:
                        return 0  # Another cloud may have a newer one
                    self._remove_other_formats(key, local)  # They would look like new choices from now on
                    self._remember(key, first, local.stat)
                    return 0
            elif mine and not choice.is_newer_than(mine):
                return 0

            if choice.is_removed:
                return self._remove_artwork(key, local, choice)
            if content is None:
                content = self._download(catalog, file)
            if ContentHash.of_bytes(content) != choice.hash:
                raise CloudError(f"{file.path} was changed during the download")
            return self._replace_artwork(key, local, choice, content, _get_extension(file.path), local_folder)
        except Exception:
            self.failed_artwork.add(key)
            raise


    def _keep_cloud_copies(self, catalog, key, extension, hashes):
        """
        Keep copies of the images that an upload replaces, unless this device has or had them. They may not be on
        any other device.
        """
        for file in catalog.get_replaced_files(key, extension):
            if file.hash not in hashes:
                content = self._download(catalog, file)
                if ContentHash.of_bytes(content) not in hashes:
                    self._keep_copy(key, key[0] + _get_extension(file.path), content)


    def _is_unmarked_generic(self, key, image):
        """Returns True if version 1.2.1 or older probably fetched the image (path or content)."""
        is_shortcut, _ = self.shortcuts.get_cloud_name(key[0])
        if is_shortcut or get_appid_from_artwork_key(key) in self.games_with_covers:
            return False
        return is_unmarked_generic_artwork(image)


    def _get_latest_remote_choice(self, key, local, mine):
        """Returns (Choice, CloudCatalog, CloudFile or None, content if it was already downloaded or None)."""
        contents = {}
        while True:
            latest = None
            for catalog in self.catalogs:
                found = catalog.get(key)
                if found and (latest is None or found[0].is_newer_than(latest[0])):
                    latest = (found[0], catalog, found[1])
            choice, catalog, file = latest
            if choice.is_removed or file.is_verified or (mine and mine.time > choice.time):
                return choice, catalog, file, contents.get(id(file))

            # It was changed without this version of the app, so find out what it is
            if local and (file.hash == local.hash or (mine is None and self._is_same_file(local, file))):
                catalog.verify(file, local.hash, is_generic_artwork(local.path, key[0]),
                               self._is_unmarked_generic(key, local.path))
            else:
                content = contents[id(file)] = self._download(catalog, file)  # Both clouds can use the same path
                catalog.verify(file, ContentHash.of_bytes(content), is_generic_artwork(content, key[0]),
                               self._is_unmarked_generic(key, content))


    @staticmethod
    def _is_same_file(local, file):
        # Older versions of the app gave files from Nextcloud the date that they have there
        return file.hash is None and local.stat[0] == file.size and int(local.modified) == int(file.modified)


    @staticmethod
    def _download(catalog, file):
        content = catalog.cloud.download(file.path)
        if not content:
            raise CloudError(f"{file.path} is empty")
        return content


    def _get_local_choice(self, key, local):
        """Returns what was chosen on this device, or None if the artwork is missing or was never synced."""
        known = self.state.get(key)
        if local is None:
            if known and not known.is_removed:
                # Nobody knows when, so any choice after the last one wins against it
                return Choice(known.time + TIME_STEP, known.hash, is_removed=True)
            return known
        if known and not known.is_removed and known.hash == local.hash:
            return known
        incoming = known and self.state.entries[key].get('incoming')
        if incoming and incoming['hash'] == local.hash and abs(incoming['date'] - local.modified) <= 2:
            return Choice(incoming['time'], local.hash)  # The app was closed right after it downloaded this image
        if known:
            # It was still the old image at the last sync. File systems can round dates to 2 seconds.
            last_seen = self.state.entries[key].get('seen', 0) - 2
            return Choice(self._get_change_time(known.time, local, last_seen), local.hash)
        # The app only downloads generic art for artwork that isn't known. Otherwise, the user picked or edited it.
        return Choice(GENERIC_TIME, local.hash) if is_generic_artwork(local.path, key[0]) else None


    def _get_choice_to_push(self, key, local):
        """Returns the Choice that the clouds have to get, or None if there is a newer one or it isn't certain."""
        choice = self._get_local_choice(key, local)
        remote = None
        for catalog in self.catalogs:
            found = catalog.get(key)
            if found and found[0].is_newer_than(remote):
                remote = found[0]
        if choice is None:
            if local is None or self.unavailable:
                return None
            choice = self._get_first_choice(key, local)
            if remote and not choice.is_same_as(remote):
                if remote.hash == local.hash or not (remote.is_removed or remote.time == GENERIC_TIME):
                    return None
                if remote.is_removed and self._is_unmarked_generic(key, local.path):
                    return None  # pull() removes it
                choice = Choice(max(choice.time, remote.time + TIME_STEP), local.hash)
        if remote and remote.is_newer_than(choice):
            return remote if remote.is_same_as(choice) else None
        return choice


    def _get_first_choice(self, key, local):
        """Returns the Choice for an image that was never synced. Its creation time only shows when it was copied here."""
        if self._is_unmarked_generic(key, local.path):
            return Choice(GENERIC_TIME + TIME_STEP, local.hash)  # Any image that the user chose wins against it
        modified = min(local.modified, time.time()) + self.clock_offset
        return Choice(max(modified, GENERIC_TIME + TIME_STEP), local.hash)  # Some files are dated 1970


    def _get_change_time(self, last_time, local, last_seen):
        """
        Find out when an image was chosen that replaced a known one.

        Args:
            last_time: When the image was chosen that it replaced.
            last_seen: When that one was still there.
        """
        now = time.time() + self.clock_offset
        # Copied images can keep their old date. The creation/change time shows when they were copied.
        times = [file_time + self.clock_offset for file_time in (local.modified, os.path.getctime(local.path))]
        possible = [file_time for file_time in times if max(last_time, last_seen) < file_time < now]
        return max(possible, default=max(now, last_time + TIME_STEP))


    @staticmethod
    def _update_catalog(catalog, key, choice):
        """Returns False if the image has to be uploaded."""
        found = catalog.get(key)
        if choice.is_removed:
            if found is None or choice.is_newer_than(found[0]):
                catalog.removed[key] = choice
            return True
        if found and choice.is_same_as(found[0]):
            found[1].time = max(found[1].time, choice.time)
            return True
        return False


    def _upload_artwork(self, catalog, key, local, choice, known_hash):
        """Returns the number of uploaded images. known_hash: Of the image that this device had before, or None."""
        content = _read_file(local.path)
        if not local.is_unchanged() or ContentHash.of_bytes(content) != choice.hash:
            self.state.entries[key]['stat'] = None  # Read it again next time, even if the size and date match
            return 0  # The user just replaced it. The next sync uploads the new one.
        self._keep_cloud_copies(catalog, key, _get_extension(local.path), (choice.hash, known_hash))
        catalog.upload(key, _get_extension(local.path), content, choice)
        return 1


    def _delete_removed_files(self, catalog):
        """Delete the files of removed artwork. Keeps copies, as they can be the last ones."""
        def delete(key, file):
            content = catalog.cloud.download(file.path)
            if content:
                if file.hash and ContentHash.of_bytes(content) != file.hash:
                    return 0  # Another device just uploaded a new one
                self._keep_copy(key, key[0] + _get_extension(file.path), content)
            catalog.cloud.delete(file.path)
            return 1

        tasks = [((key, file), key) for key in catalog.removed if catalog.get(key)[0].is_removed
                 for file in catalog.files.get(key, [])]
        if tasks:
            count = self._run_in_parallel(delete, tasks, "Removing images")
            print(f"{catalog.cloud.NAME}: removed {count} images")


    def _remove_artwork(self, key, local, choice):
        """The artwork was removed on another device."""
        files = [local, *local.others] if local else []
        if not all(file.is_unchanged() for file in files):
            return 0  # The user just chose another one
        for file in files:
            self._keep_copy(key, os.path.basename(file.path), _read_file(file.path))
            os.remove(file.path)
        self._remember(key, choice)
        return len(files) > 0


    def _replace_artwork(self, key, local, choice, content, extension, local_folder):
        path = os.path.join(local_folder, key[0] + extension)
        file_time = choice.time - self.clock_offset
        self._announce_download(key, choice, file_time)
        files = [local, *local.others] if local else []
        try:
            if self._was_changed_during_sync(key, local, local_folder):
                raise _ChangedDuringSync
            for file in files:
                self._keep_copy(key, os.path.basename(file.path), _read_file(file.path))
            with replace_when_complete(path) as temp_path:
                with open(temp_path, 'wb') as f:
                    f.write(content)
                os.utime(temp_path, (file_time, file_time))
                stat = _get_stat(temp_path)
                # Check this last: all of the above takes a while
                if self._was_changed_during_sync(key, local, local_folder):
                    raise _ChangedDuringSync
        except _ChangedDuringSync:
            # What the user just did is the latest choice. Remember that it came after this one.
            self._remember(key, choice)
            return 0
        # Only remove the old files now that their replacement is in place
        for file in files:
            self._remove_outdated(file, path)
        self._remember(key, choice, stat)
        return 1


    def _announce_download(self, key, choice, file_time):
        """
        If the app is closed before it can save the state, the image would look like a new choice of the user. This
        isn't necessary for artwork that the device doesn't know, as the date of the file counts then.
        """
        with self.state_lock:
            if key in self.state.entries:
                self.state.entries[key]['incoming'] = {'hash': choice.hash, 'time': choice.time, 'date': file_time}
                self.state.save()


    @staticmethod
    def _was_changed_during_sync(key, local, local_folder):
        """True if the user chose or removed an image since the folder was scanned."""
        known = [local, *local.others] if local else []
        if not all(file.is_unchanged() for file in known):
            return True
        # Compare the files instead of the names: 10p.PNG and 10p.png can be the same file
        return any(not any(os.path.samefile(path, file.path) for file in known)
                   for path in find_artwork_files(local_folder, key))


    def _remove_other_formats(self, key, local):
        if local.others and not local.is_unchanged():
            return  # The user just replaced or removed it, so one of the others can be the new choice
        for file in local.others:
            if file.is_unchanged():
                self._keep_copy(key, os.path.basename(file.path), _read_file(file.path))
                self._remove_outdated(file, local.path)


    @staticmethod
    def _remove_outdated(file, current_path):
        # On Windows and some Linux file systems, 10p.PNG and 10p.png are the same file
        if file.is_unchanged() and not os.path.samefile(file.path, current_path):
            os.remove(file.path)


    def _keep_copy(self, key, filename, content):
        """Keep a copy of an image that is replaced or removed, except for generic art. Raises if it isn't possible."""
        if not self.backup_folder or is_generic_artwork(content, key[0]):
            return
        with self.backup_lock:
            self._save_copy(filename, content)


    def _save_copy(self, filename, content):
        os.makedirs(self.backup_folder, exist_ok=True)
        name, extension = os.path.splitext(filename)
        for existing in os.listdir(self.backup_folder):
            path = os.path.join(self.backup_folder, existing)
            if existing.startswith(f"{name} ") and existing.endswith(extension):
                with contextlib.suppress(OSError):
                    if os.path.getsize(path) == len(content) and _read_file(path) == content:
                        return
        base = os.path.join(self.backup_folder, f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')}")
        path, number = f"{base}{extension}", 2
        while os.path.exists(path):
            path, number = f"{base} ({number}){extension}", number + 1
        with replace_when_complete(path) as temp_path:
            with open(temp_path, 'wb') as f:
                f.write(content)
        self.backups.append(path)


    def _scan_local_folder(self, local_folder):
        """
        Returns {artwork key: LocalArtwork}, and forgets what doesn't apply anymore. Artwork that can't be read is
        added to failed_artwork instead.
        """
        self.scan_time = time.time() + self.clock_offset
        paths = {}
        if os.path.isdir(local_folder):
            for filename in os.listdir(local_folder):
                key = get_artwork_key(filename)
                path = os.path.join(local_folder, filename)
                if key and self.shortcuts.get_cloud_name(key[0]) and os.path.isfile(path):
                    paths.setdefault(key, []).append(path)
        count = len(self.state.entries)
        self._forget_lost_artwork(local_folder, paths)
        if len(self.state.entries) < count:
            # If the app is closed before it has downloaded everything again, the rest must not look like the user removed it
            self._save_state()

        result = {}
        for key, files in paths.items():
            try:
                files = [self._read_local_file(key, path) for path in files if _has_content(path)]
            except OSError as e:
                self._report_failure(key, e)
                continue
            if files:
                # Out of several formats, use the latest one that this device doesn't know yet
                known = self.state.get(key)
                files.sort(key=lambda file: (known is None or file.hash != known.hash, file.modified, file.path))
                result[key] = files.pop()
                result[key].others = files
        return result


    def _read_local_file(self, key, path):
        modified = os.path.getmtime(path)
        stat = _get_stat(path)
        entry = self.state.entries.get(key)
        is_known = entry and entry['stat'] == stat
        return LocalArtwork(path, entry['hash'] if is_known else ContentHash.of_file(path), stat, modified)


    def _forget_lost_artwork(self, local_folder, paths):
        """
        Missing artwork counts as removed by the user, and is then removed everywhere. So forget it if there can
        be another reason. It is downloaded again then.
        """
        entries = self.state.entries
        folder = os.path.normcase(os.path.realpath(local_folder))  # There can be links to the same folder
        if not os.path.isdir(local_folder) or self.state.folder not in (None, folder):
            entries.clear()  # Steam was reinstalled, or is in another place
        self.state.folder = folder

        present = {key for key in paths if any(map(_has_content, paths[key]))}
        for key in list(entries):
            cloud_name = self.shortcuts.get_cloud_name(key[0])
            if not cloud_name or entries[key].get('cloud_name', cloud_name[1]) != cloud_name[1]:
                del entries[key]  # The shortcut was removed or renamed
            elif key not in present and (key in paths or entries[key].get('legacy')):
                del entries[key]  # An empty image, or older versions may have left it out for other reasons

        known = {key for key, entry in entries.items() if not entry.get('removed')}
        missing = known - present
        games = {get_appid_from_artwork_key(key) for key in missing}
        if (len(missing) > 10 and len(missing) > len(known) / 2) or (missing == known and len(games) > 2):
            for key in missing:
                del entries[key]


    def _report_failure(self, key, error):
        print(f"Could not sync {key[0]}: {error}")
        self.failed_artwork.add(key)
        self.had_errors = True


    def _remember(self, key, choice, stat=None):
        # Whatever the user does to the image now happens after the scan
        with self.state_lock:
            self.state.set(key, choice, stat, self.scan_time)
            self.state.entries[key]['cloud_name'] = self.shortcuts.get_cloud_name(key[0])[1]


    def _save_state(self):
        for key, entry in self.state.entries.items():
            entry['cloud_name'] = self.shortcuts.get_cloud_name(key[0])[1]
        try:
            self.state.save()
        except OSError as e:
            print(f"Could not save which artwork this device has: {e}")
            self.had_errors = True


    def _run_in_parallel(self, function, tasks, title, progress=None, task_id=None):
        """tasks: [(arguments, artwork key)]. Returns the sum of the results."""
        title = f"☁️  {title}..."
        if progress and task_id:
            progress.update(task_id, total=len(tasks), description=f"[cyan]{title}")
        total = 0
        start_time = time.time()
        # Use batch size of 25 (Deck-optimized)
        with concurrent.futures.ThreadPoolExecutor(max_workers=25) as executor:
            futures = {executor.submit(function, *arguments): key for arguments, key in tasks}
            for files_processed, future in enumerate(concurrent.futures.as_completed(futures), start=1):
                name = futures[future][0]
                try:
                    total += future.result()
                except (CloudError, OSError) as e:
                    print(f"Could not sync {name}: {e}")
                    self.had_errors = True
                except Exception as e:
                    print(f"Unexpected sync error for {name}: {type(e).__name__}: {e}")
                    self.had_errors = True
                if progress and task_id:
                    progress.update(task_id, advance=1)
                    # Update description with estimated time remaining
                    if files_processed >= 5:
                        avg_time = (time.time() - start_time) / files_processed
                        est_remaining = avg_time * (len(tasks) - files_processed)
                        progress.update(task_id, description=f"[cyan]{title} ~{format_time_remaining(est_remaining)} remaining")
        return total
