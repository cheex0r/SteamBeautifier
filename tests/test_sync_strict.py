"""
Random histories in which the right result is always known from docs/sync-rules.md, without exceptions:

- The latest choice wins everywhere, unless exactly that choice was removed afterwards.
- No custom image disappears from a device without a copy.

Images are chosen repeatedly on purpose. The clouds fail, are switched off, or go back to an older state,
files are locked, the app is closed at any time, the clocks of the devices are wrong, and the user makes
changes in the middle of a sync. Servers are moved, games are renamed, and Steam is found through a link.

Set SYNC_TEST_RUNS to try more histories than the default, and SYNC_TEST_SEED to start with a different one.
"""
import contextlib
import errno
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from sync_helpers import HOUR, Clock, Device, MemoryCloud, make_generic, make_link
from cloud import steam_grid_sync_manager
from cloud.choice import GENERIC_TIME, TIME_STEP, Choice
from cloud.steam_grid_sync_manager import ContentHash, SteamGridSyncManager

RUNS = int(os.getenv('SYNC_TEST_RUNS', '10'))
FIRST_SEED = int(os.getenv('SYNC_TEST_SEED', '0'))
# The shortcut has a different ID on each device. Each device only has one of them, and can rename it to the other one.
SHORTCUT_ARTWORK = ('shortcut_hero', 'renamed_hero')
ARTWORK = (*SHORTCUT_ARTWORK, '10p', '10_hero', '20p')
GENERIC_ARTWORK = '30p'  # The app downloads generic art for this one if it is missing
CLOUD_NAMES = {name: hashlib.sha256(name.encode()).hexdigest() for name in ('shortcut', 'renamed')}


class AppClosed(BaseException):
    pass


class HistoryDevice(Device):
    """Uses the names from ARTWORK."""

    def __init__(self, folder, number, clock, clouds, clock_error):
        self.shortcut_id = str(3000000000 + number)
        self.shortcut = 'shortcut'
        super().__init__(os.path.join(folder, str(number)), clock, clouds, {self.shortcut_id: {'CloudName': CLOUD_NAMES['shortcut']}}, clock_error)
        make_link(os.path.join(folder, str(number)), os.path.join(folder, f'{number}_link'))
        self.folders = [self.folder, os.path.join(folder, f'{number}_link', 'grid')]
        self.number = number
        self.pending = {}  # {name: (time, content, date of the file), or None if it was removed} since the last sync

    def has(self, name):
        return name not in SHORTCUT_ARTWORK or name.startswith(self.shortcut)

    def get_name(self, name):
        return name.replace(self.shortcut, self.shortcut_id)

    def rename_shortcut(self):
        old, = (name for name in SHORTCUT_ARTWORK if self.has(name))
        new, = (name for name in SHORTCUT_ARTWORK if not self.has(name))
        self.pending.pop(old, None)  # Nobody knows anymore that it belonged to the old name
        self.shortcut = new.split('_')[0]
        self.games = {self.shortcut_id: {'CloudName': CLOUD_NAMES[self.shortcut]}}
        for file in os.listdir(self.folder):
            if file.startswith(self.shortcut_id):
                path = os.path.join(self.folder, file)
                modified = os.path.getmtime(path) - self.clock_error
                self.pending[new] = modified, self.get(new), modified

    def choose(self, name, content, **kwargs):
        super().choose(self.get_name(name), content, **kwargs)

    def remove(self, name):
        super().remove(self.get_name(name))

    def get(self, name):
        return super().get(self.get_name(name))

    def get_known(self, name):
        """Returns (Choice, when the device last saw that image), or (None, 0)."""
        state, key = self.make_manager().state, (self.get_name(name), 'image')
        if key not in state.entries or state.entries[key]['cloud_name'] != name.replace(self.shortcut, CLOUD_NAMES[self.shortcut]):
            return None, 0
        return state.get(key), state.entries[key]['seen']


class History:
    def __init__(self, test, seed, clouds, is_harsh):
        """
        Args:
            clouds (str): "n" for a cloud like Nextcloud and "d" for one like Dropbox
            is_harsh (bool): False to check every sync, which is only possible if nothing fails
        """
        self.test = test
        self.label = f'seed={seed} clouds={clouds} is_harsh={is_harsh}'
        self.random = random.Random(self.label)
        self.is_harsh = is_harsh
        self.clock = Clock()
        self.clouds = [MemoryCloud(self.clock, {'n': 'Nextcloud', 'd': 'Dropbox'}[name], name == 'd') for name in clouds]
        self.log = []
        names = (*ARTWORK, GENERIC_ARTWORK)
        self.choices = {name: [] for name in names}  # [(time, content)] of every choice that was synced
        self.removed = {name: set() for name in names}  # Times of the choices that were removed
        self.numbers = 0
        self.contents = {}  # {content hash: content}

    def check(self, condition, message):
        self.test.assertTrue(condition, '\n  '.join([f'{message} [{self.label}]', *map(str, self.log)]))

    def get_winner(self, name):
        if not self.choices[name]:
            return None
        time, content = max(self.choices[name])
        return None if time in self.removed[name] else content

    def make_content(self, name, can_repeat=True):
        previous = [content for time, content in self.choices[name] if time != GENERIC_TIME]
        if can_repeat and previous and self.random.random() < .5:
            return self.random.choice(previous)
        self.numbers += 1
        content = f'{name} {self.numbers}{"." * self.numbers}'.encode()
        self.contents[ContentHash.of_bytes(content)] = content
        return content

    def choose(self, device, name):
        content = self.make_content(name)
        self.clock.now += self.random.randrange(1, HOUR)
        # Either the date or the creation time of the file shows when it was chosen
        ages = {self.random.choice(['age', 'created_age']): self.random.choice([0, HOUR, 5 * HOUR, 5000 * HOUR])}
        device.choose(f"{name}.{self.random.choice(['png', 'jpg', 'PNG'])}", content, **ages)
        device.pending[name] = self.clock.now, content, self.clock.now - ages.get('age', 0)
        self.log.append((self.clock.now, device.number, 'chooses', name, content, ages))

    def remove(self, device, name):
        if device.get(name) is not None:
            device.remove(name)
            device.pending[name] = None
            self.log.append((self.clock.now, device.number, 'removes', name))

    def reinstall_steam(self, device):
        shutil.rmtree(device.folder)
        device.pending = {}
        self.log.append((self.clock.now, device.number, 'reinstalls Steam'))
        self.sync(device)

    def commit(self, device):
        """
        Note what the user did on the device since the last sync, following rule 4. Returns a list of
        (name, change, time, True if it was removed).
        """
        committed = []
        for name, change in device.pending.items():
            known, _ = device.get_known(name)
            time = self.note_known(name, known)
            if change:
                time, content, modified = change
                if known and not known.is_removed and known.hash == ContentHash.of_bytes(content):
                    continue  # It is the same image again, or the last sync already noticed this choice
                if known is None:  # Rule 7
                    time = modified
                    if self.choices[name]:
                        latest, latest_content = max(self.choices[name])
                        if latest_content == content:
                            continue  # The same image, also if it was removed
                        if self.get_winner(name) is None or self.is_only_generic(name):
                            time = max(time, latest + TIME_STEP)
                        elif time <= latest:
                            continue  # The cloud has a newer one
                self.choices[name].append((time, content))
                committed.append((name, change, time, False))
            elif known and time not in self.removed[name]:
                self.removed[name].add(time)
                committed.append((name, change, time, True))
        device.pending = {}
        return committed

    def check_committed(self, device, committed, can_fail):
        """
        If something went wrong, the app may not have noted a change yet. Then it counts as of the next sync, or
        never if the user changes the artwork again before.
        """
        for name, change, time, is_removed in committed:
            known, _ = device.get_known(name)
            if known is None or known.time < time or (is_removed and known.time == time):
                self.check(can_fail, f'{name} was not noted')
                if is_removed:
                    self.removed[name].discard(time)
                else:
                    self.choices[name].remove((time, change[1]))
                device.pending.setdefault(name, change)

    def note_known(self, name, known):
        """
        The last sync can already have noticed a change that was made while it was running. Returns the time of the
        last choice that the device knows.
        """
        if not known:
            return None
        time = round(known.time - TIME_STEP, 3) if known.is_removed else known.time
        if time not in dict(self.choices[name]):
            self.choices[name].append((time, self.contents[known.hash]))
        return time

    def is_only_generic(self, name):
        return bool(self.choices[name]) and max(self.choices[name])[0] == GENERIC_TIME

    def fetch_art(self, device, manager):
        key = device.get_name(GENERIC_ARTWORK), 'image'
        if not manager.unavailable and key not in manager.get_known_artwork() and device.get(GENERIC_ARTWORK) is None:
            self.check(not self.choices[GENERIC_ARTWORK] or not device.clouds, 'generic art was downloaded again')
            content = make_generic(GENERIC_ARTWORK, str(device.number).encode())
            self.contents[ContentHash.of_bytes(content)] = content
            device.write(f'{GENERIC_ARTWORK}.png', content)
            if device.clouds:
                self.choices[GENERIC_ARTWORK].append((GENERIC_TIME, content))

    def sync(self, device, can_change=False):
        self.clock.now += self.random.randrange(1, HOUR)
        self.log.append((self.clock.now, device.number, 'syncs with', [cloud.NAME for cloud in device.clouds]))
        # Without a cloud, the changes are found out later, and then get their time
        is_online = not all(cloud.is_offline for cloud in device.clouds)
        device.folder = self.random.choice(device.folders)
        names = [name for name in (*ARTWORK, GENERIC_ARTWORK) if device.has(name)]
        before = {name: device.get(name) for name in names}
        changed = set(device.pending)
        committed = self.commit(device) if is_online else []
        is_closed = False
        during = None
        if can_change and self.random.random() < .2:
            during = self.make_change_during_sync(device, changed)
        try:
            with during or contextlib.nullcontext(), self.break_device() if can_change else contextlib.nullcontext():
                manager = device.sync(lambda manager: self.fetch_art(device, manager))
            self.check('Unexpected' not in manager.output, manager.output)
            if not self.is_harsh:
                self.check(not manager.had_errors and not manager.unavailable, manager.output)
                for name in names:
                    known, seen = device.get_known(name)
                    self.check(known is None or abs(seen - self.clock.now) < 1, f'{name} was last seen at {seen}')
        except AppClosed:
            self.log.append('the app is closed')
            is_closed = True
        self.check_committed(device, committed, is_closed or manager.had_errors)
        kept = device.backups()
        for name, content in before.items():
            if content is not None and not content.startswith(make_generic('')[:10]) and device.get(name) != content and name not in device.pending:
                self.check(content in kept, f'{content} was lost on device {device.number}')

    @contextlib.contextmanager
    def break_device(self):
        """Lock files, fill the disk, or close the app at a random time."""
        lock_chance, write_chance = self.random.choice([(0, 0), (0, 0), (.2, 0), (0, .2)])
        calls_left = self.random.choice([None, None, None, self.random.randrange(40)])
        lock = threading.Lock()
        chances = random.Random(self.random.random())

        def open_file(path, mode='r'):
            nonlocal calls_left
            with lock:
                if calls_left is not None:
                    calls_left -= 1
                    if calls_left < 0:
                        raise AppClosed()
                fails = chances.random() < (write_chance if 'w' in mode else lock_chance)
            if fails and 'w' not in mode:
                raise PermissionError(errno.EACCES, 'in use')
            file = open(path, mode)
            if fails:
                file.write(b'cut o')
                file.close()
                raise OSError(errno.ENOSPC, 'the disk is full')
            return file

        with patch.object(steam_grid_sync_manager, 'open', open_file, create=True):
            yield

    def make_change_during_sync(self, device, changed):
        """
        Choose or remove an image when the sync manager is about to call a random function. This doesn't replace
        another change that the sync manager may not have seen yet: then that one doesn't count.
        """
        names = [name for name in ARTWORK if name not in changed and device.has(name)]
        if not names:
            return None
        name = self.random.choice(names)
        function = self.random.choice(['_scan_local_folder', '_pull_artwork', '_replace_artwork', '_remove_artwork', '_upload_artwork'])
        real = getattr(SteamGridSyncManager, function)
        calls = []
        # Before the first scan, the change belongs to what the user did before the sync
        scans = []

        def call(manager, *args):
            if function == '_scan_local_folder' and not scans:
                scans.append(function)
                return real(manager, *args)
            is_about_other = any(isinstance(arg, tuple) and arg[0] != device.get_name(name) for arg in args[:2])
            if not calls and not is_about_other:
                calls.append(function)
                if device.get(name) is not None and self.random.random() < .3:
                    self.remove(device, name)
                else:
                    content = self.make_content(name, can_repeat=False)
                    device.choose(f'{name}.png', content)
                    device.pending[name] = self.clock.now, content, self.clock.now
                    self.log.append((self.clock.now, device.number, f'chooses during the sync, before {function}', name, content))
            return real(manager, *args)

        return patch.object(SteamGridSyncManager, function, call)

    def break_something(self):
        for cloud in self.clouds:
            cloud.is_offline = self.random.random() < .15
            cloud.broken = {path for path in (*cloud.files, 'manifest') if self.random.random() < .15}
            cloud.breaks_after = self.random.choice([None, None, None, 1, 2, 3])
            cloud.has_folder_error = self.random.random() < .1
            if self.random.random() < .05:
                if cloud.saved_state and self.random.random() < .5:
                    cloud.restore_state(cloud.saved_state)
                    self.log.append((self.clock.now, cloud.NAME, 'is restored'))
                else:
                    cloud.saved_state = cloud.save_state()
        for device in self.devices:
            if self.random.random() < .1:
                device.clouds = [cloud for cloud in self.clouds if self.random.random() < .7]

    def run(self, folder):
        self.devices = []
        for number in range(3):
            clock_error = self.random.choice([0, 0, 100_000 * HOUR, -100_000 * HOUR, 3 * HOUR]) if self.is_harsh else 0
            self.devices.append(HistoryDevice(folder, number, self.clock, list(self.clouds), clock_error))
        for cloud in self.clouds:
            cloud.saved_state = None

        for device in self.devices:  # Their images from before the first sync
            for name in ARTWORK:
                # If something can fail, all devices have to know all artwork, because rule 7 depends on what they see
                if device.has(name) and (self.random.random() < .5 or (self.is_harsh and device.number == 0)):
                    self.choose(device, name)
            self.sync(device)
            self.check_device(device)
        for _ in range(25):
            device, action = self.random.choice(self.devices), self.random.random()
            names = (*ARTWORK, GENERIC_ARTWORK) if not self.is_harsh else ARTWORK
            name = self.random.choice([name for name in names if device.has(name)])
            if self.is_harsh:
                self.break_something()
            if self.random.random() < .05:
                self.log.append('the servers are moved')
                for cloud in self.clouds:
                    cloud.change_versions()
            if action < .4:
                self.choose(device, name)
            elif action < .5:
                self.remove(device, name)
            elif action < .55 and not self.is_harsh:
                self.reinstall_steam(device)
            elif action < .6 and not self.is_harsh:
                device.rename_shortcut()
                self.log.append((self.clock.now, device.number, 'renames the game to', device.shortcut))
                self.sync(device)
                self.check_device(device)
            else:
                self.sync(device, can_change=self.is_harsh)
                if not self.is_harsh:
                    self.check_device(device)

        for cloud in self.clouds:
            cloud.is_offline, cloud.broken, cloud.breaks_after, cloud.has_folder_error = False, set(), None, False
        for device in self.devices:
            device.clouds = list(self.clouds)
        self.is_harsh = False
        for device in self.devices * 4:
            self.sync(device)
        for device in self.devices:
            self.check_device(device)
        for cloud in self.clouds:
            for name in (*ARTWORK, GENERIC_ARTWORK):
                content = self.get_current(cloud, name)
                expected = next((device.get(name) for device in self.devices if device.has(name)), self.get_winner(name))
                self.check(content == expected, f'{cloud.NAME} has {content} instead of {expected}')

    def check_device(self, device):
        for name in filter(device.has, (*ARTWORK, GENERIC_ARTWORK)):
            content, expected = device.get(name), self.get_winner(name)
            if self.is_only_generic(name) and expected and content:
                expected = content  # Any of them is fine
            self.check(content == expected, f'device {device.number} has {content} instead of {expected}')
            formats = [file for file in device.files() if file.startswith(f'{device.get_name(name)}.')]
            self.check(len(formats) == (expected is not None), f'an old format was left behind: {formats}')

    @staticmethod
    def get_current(cloud, name):
        for shortcut, cloud_name in CLOUD_NAMES.items():
            name = name.replace(shortcut, cloud_name)
        # An older choice can have been uploaded later, in another format
        manifest = json.loads(cloud.manifest or '{}')
        paths = [path for path in cloud.files if path.split('/')[1].split('.')[0] == name]
        return cloud.files[max(paths, key=lambda path: manifest.get(path, {}).get('timestamp', 0))][0] if paths else None


class TestStrictHistories(unittest.TestCase):
    def run_histories(self, clouds, is_harsh):
        for seed in range(FIRST_SEED, FIRST_SEED + RUNS):
            folder = tempfile.mkdtemp()
            try:
                History(self, seed, clouds, is_harsh).run(folder)
            finally:
                shutil.rmtree(folder, ignore_errors=True)

    def test_without_failures(self):
        for clouds in ('n', 'd', 'nd'):
            self.run_histories(clouds, is_harsh=False)

    def test_with_failures(self):
        for clouds in ('n', 'd', 'nd'):
            self.run_histories(clouds, is_harsh=True)


if __name__ == '__main__':
    unittest.main()
