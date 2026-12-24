"""Tests for each rule in docs/sync-rules.md."""
import errno
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from sync_helpers import HOUR, START, Clock, Device, MemoryCloud, make_generic, make_link
from cloud import steam_grid_sync_manager
from cloud.steam_grid_sync_manager import ContentHash

GAME_HASH = hashlib.sha256(b'Game').hexdigest()
OTHER_GAME_HASH = hashlib.sha256(b'Other game').hexdigest()


def make_unmarked_generic(**settings):
    """Like the art that version 1.2.1 fetched, unless there are other settings."""
    file = io.BytesIO()
    Image.effect_noise((60, 90), 90).save(file, format='PNG', **settings)
    return file.getvalue()


class SyncTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = temp_dir.name
        self.clock = Clock()
        self.cloud = MemoryCloud(self.clock)
        self.device, self.other = self.make_device(), self.make_device()

    def make_device(self, *clouds, **kwargs):
        return Device(tempfile.mkdtemp(dir=self.folder), self.clock, list(clouds) or [self.cloud], **kwargs)

    def sync(self, *devices):
        """Syncs the devices one after the other, one hour apart. Returns the last manager."""
        for device in devices or (self.device,):
            self.clock.now += HOUR
            manager = device.sync()
        return manager

    def choose(self, device, content, name='10p.png', **kwargs):
        self.clock.now += HOUR
        device.choose(name, content, **kwargs)

    def check(self, content, *devices, artwork='10p'):
        """The devices and their clouds have to have this image, or none if content is None."""
        devices = devices or (self.device, self.other)
        for device in devices:
            self.assertEqual(device.get(artwork), content)
        for cloud in {id(cloud): cloud for device in devices for cloud in device.clouds}.values():
            current = [file for path, file in cloud.files.items() if path.split('/')[1].split('.')[0] == artwork]
            self.assertEqual(max(current, key=lambda file: file[1])[0] if current else None, content)


class TestLatestChoice(SyncTestCase):
    """Rules 1 and 2"""

    def setUp(self):
        super().setUp()
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)
        self.cloud.uploads.clear(), self.cloud.downloads.clear()

    def test_nothing_is_transferred_without_changes(self):
        with patch.object(ContentHash, 'of_file') as read:
            self.sync(self.device, self.other)
        read.assert_not_called()
        self.assertEqual((self.cloud.uploads, self.cloud.downloads), ([], []))

    def test_latest_choice_wins(self):
        for first, second in ((self.device, self.other), (self.other, self.device)):
            self.choose(self.device, b'from device')
            self.choose(self.other, content := b'from other %d' % self.clock.now)
            self.sync(first, second, first)
            self.check(content)

    def test_going_back_is_a_new_choice(self):
        self.choose(self.other, b'older choice')
        self.choose(self.device, b'BB')
        self.sync()
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)
        self.check(b'A')

    def test_going_back_wins_against_an_older_choice_elsewhere(self):
        self.choose(self.device, b'BB')
        self.sync()
        self.choose(self.other, b'CCC')
        self.sync(self.other)
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)
        self.check(b'A')

    def test_restored_server_does_not_change_when_an_image_was_chosen(self):
        """Rule 13"""
        third = self.make_device()
        self.sync(third)
        backup = self.cloud.save_state()
        self.choose(self.other, b'B')
        self.sync(self.other, third)
        self.choose(self.other, b'A')
        self.sync(self.other, self.device)
        self.cloud.restore_state(backup)
        self.sync(self.device, third, self.device)
        self.check(b'A', self.device, third)

    def test_choosing_the_same_image_on_two_devices(self):
        self.choose(self.device, b'same')
        self.sync()
        third = self.make_device()
        self.sync(third)
        self.choose(third, b'older')
        self.choose(self.other, b'same')
        self.sync(self.other, third)
        self.check(b'same', self.device, self.other, third)

    def test_choices_at_the_same_time_have_the_same_result_everywhere(self):
        for number in range(4):  # Not just by chance
            self.clock.now += HOUR
            for device in (self.device, self.other):
                device.choose('10p.png', b'%d %d' % (number, id(device)))
            self.sync(self.device, self.other, self.device, self.other)
            self.check(self.device.get('10p'))

    def test_format_can_change(self):
        self.choose(self.device, b'B', '10p.jpg')
        self.sync(self.device, self.other)
        self.assertEqual(self.other.files(), {'10p.jpg': b'B'})
        self.check(b'B')

    def test_capitalization_of_the_extension_does_not_matter(self):
        self.choose(self.device, b'B', '10p.PNG')
        self.sync(self.device, self.other)
        self.assertEqual(list(self.cloud.files), ['steam/10p.png'])
        self.check(b'B')

    def test_works_with_content_hashes_as_versions(self):
        self.cloud = MemoryCloud(self.clock, has_content_hashes=True)
        self.device, self.other = self.make_device(), self.make_device()
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)
        self.test_going_back_is_a_new_choice()


class TestCopies(SyncTestCase):
    """Rule 3"""

    def setUp(self):
        super().setUp()
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)

    def test_replaced_images_are_kept_once(self):
        for content in (b'B', b'A', b'B'):
            self.choose(self.device, content)
            self.sync(self.device, self.other)
        self.assertEqual(self.other.backups(), [b'A', b'B'])
        self.assertEqual(self.device.backups(), [])  # The user replaced them there

    def test_image_is_not_replaced_if_the_copy_fails(self):
        self.choose(self.device, b'B')
        self.sync()
        with patch.object(steam_grid_sync_manager.SteamGridSyncManager, '_keep_copy', side_effect=OSError(errno.ENOSPC, 'full')):
            self.assertTrue(self.sync(self.other).had_errors)
        self.assertEqual(self.other.get('10p'), b'A')
        self.check(b'B', self.device)
        self.sync(self.other)
        self.check(b'B')

    def test_locked_image_is_copied_once(self):
        self.choose(self.device, b'B')
        self.sync()
        replace = os.replace

        def replace_unless_locked(source, target):
            if target == os.path.join(self.other.folder, '10p.png'):
                raise PermissionError(errno.EACCES, 'in use')
            replace(source, target)

        with patch.object(os, 'replace', replace_unless_locked):
            self.sync(self.other, self.other)
        self.assertEqual(self.other.files(), {'10p.png': b'A'})
        self.sync(self.other)
        self.assertEqual(self.other.backups(), [b'A'])
        self.check(b'B')

    def test_full_disk_does_not_damage_images(self):
        self.choose(self.device, b'new image')
        self.sync()
        real_open = open

        def open_on_full_disk(path, mode='r'):
            file = real_open(path, mode)
            if 'w' in mode:
                file.write(b'cut o')
                file.close()
                raise OSError(errno.ENOSPC, 'No space left on device')
            return file

        with patch.object(steam_grid_sync_manager, 'open', open_on_full_disk, create=True):
            self.sync(self.other)
        self.assertEqual(self.other.files(), {'10p.png': b'A'})
        self.check(b'new image', self.device)


class TestTimeOfAChoice(SyncTestCase):
    """Rules 4, 5 and 15"""

    def setUp(self):
        super().setUp()
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)

    def test_file_with_an_old_date(self):
        self.choose(self.device, b'photo from 2010', age=100_000 * HOUR)
        self.sync(self.device, self.other)
        self.check(b'photo from 2010')

    def test_file_that_is_older_than_the_last_sync(self):
        """Its date is later than the last known choice, but it was copied after the choice of the other device."""
        for clock_error in (0, 100_000 * HOUR, -100_000 * HOUR):
            device = self.make_device(clock_error=clock_error)
            self.choose(self.other, b'A%d' % clock_error)
            self.sync(self.other, device)
            self.clock.now += 5 * HOUR
            self.sync(device)
            self.choose(self.other, b'chosen first')
            self.sync(self.other)
            self.choose(device, b'copied last', age=5 * HOUR, created_age=1000 * HOUR)
            self.sync(device, self.other)
            self.check(b'copied last', device, self.other)

    def test_copied_file_on_a_device_that_was_not_synced_for_a_while(self):
        self.clock.now += 100 * HOUR
        self.choose(self.other, b'chosen first')
        self.sync(self.other)
        self.choose(self.device, b'copied last', age=50 * HOUR)
        self.sync(self.device, self.other)
        self.check(b'copied last')

    def test_file_that_is_overwritten(self):
        """Windows keeps the creation time."""
        self.choose(self.device, b'chosen first', created_age=1000 * HOUR)
        self.choose(self.other, b'chosen second')
        self.sync(self.device, self.other, self.device)
        self.check(b'chosen second')
        self.choose(self.other, b'chosen third')
        self.choose(self.device, b'chosen last', created_age=1.5 * HOUR)
        self.sync(self.other, self.device, self.other)
        self.check(b'chosen last')

    def test_file_from_the_future(self):
        self.choose(self.device, b'chosen first', age=-1000 * HOUR)
        self.choose(self.other, b'chosen last')
        self.sync(self.device, self.other, self.device)
        self.check(b'chosen last')

    def test_choice_before_the_one_of_another_device(self):
        self.choose(self.device, b'chosen first')
        self.choose(self.other, b'chosen last')
        self.sync(self.other, self.device)
        self.check(b'chosen last')

    def test_wrong_clocks(self):
        for clock_error in (100_000 * HOUR, -100_000 * HOUR, 2 * HOUR):
            device = self.make_device(clock_error=clock_error)
            self.sync(device)
            for chooser, older in ((device, self.other), (self.device, device), (device, self.device)):
                self.choose(older, b'older choice')
                self.choose(chooser, content := b'latest choice %d' % self.clock.now)
                self.sync(chooser, older, device, self.device, self.other)
                self.check(content, device, self.device, self.other)

    def test_image_put_into_the_cloud_folder_by_hand(self):
        """File managers can keep the old date of a file."""
        self.cloud.put('steam/10p.png', b'by hand', modified=START - 1000 * HOUR)
        self.sync(self.device, self.other)
        self.check(b'by hand')

    def test_image_put_into_the_cloud_folder_in_another_format(self):
        """It can have an old date, just like the older images in other formats that aren't in use anymore."""
        manifest = json.loads(self.cloud.manifest)
        del manifest['leftovers']  # Like the manifest of an older version
        self.cloud.manifest = json.dumps(manifest).encode()
        self.cloud.put('steam/10p.webp', b'leftover from an older version', START - 50 * HOUR)
        self.sync(self.device, self.other)
        self.check_devices(b'A')
        for number, extension in enumerate(('jpg', 'gif')):
            self.cloud.put(f'steam/10p.{extension}', content := b'by hand %d' % number, START - 100 * HOUR)
            self.sync(self.device, self.other, self.device)
            self.check_devices(content)
        self.choose(self.device, b'chosen last')
        self.sync(self.device, self.other, self.device)
        self.check_devices(b'chosen last')

    def check_devices(self, content):
        self.assertEqual((self.device.get('10p'), self.other.get('10p')), (content, content))

    def test_interrupted_upload_keeps_its_time(self):
        """The image arrives in the cloud, but the app is closed before it can write down when it was chosen."""
        for has_content_hashes in (False, True):
            self.cloud = MemoryCloud(self.clock, has_content_hashes=has_content_hashes)
            self.device, self.other = self.make_device(), self.make_device()
            self.choose(self.device, b'A')
            self.sync(self.device, self.other)
            self.choose(self.device, b'chosen first')
            self.choose(self.other, b'chosen second')
            self.cloud.breaks_after = 2  # The announcement and the image
            self.assertTrue(self.sync(self.device).had_errors)
            self.assertIn(b'chosen first', self.cloud.contents().values())
            self.cloud.breaks_after = None
            self.sync(self.other, self.device)
            self.check(b'chosen second')

    def test_image_deleted_from_the_cloud_folder_by_hand(self):
        del self.cloud.files['steam/10p.png']
        self.sync(self.device, self.other)
        self.check(b'A')

    def test_moved_server(self):
        """It gives all files new versions, but nobody chose anything."""
        self.device.remove('10p')
        self.cloud.change_versions()
        self.sync(self.device, self.other)
        self.check(None)

    def test_moved_server_after_an_interrupted_upload(self):
        """The image is the same as an earlier one, so both times are known."""
        self.choose(self.device, b'B', '10p.jpg')
        self.sync(self.device, self.other)
        self.choose(self.other, b'chosen second')
        self.choose(self.device, b'A')
        self.cloud.breaks_after = 2
        self.sync(self.device)
        self.cloud.breaks_after = None
        self.cloud.change_versions()
        third = self.make_device()
        self.sync(third)
        self.assertEqual(third.get('10p'), b'A')
        self.sync(self.other, self.device, third)
        self.check(b'A', self.device, self.other, third)

    def test_nothing_is_uploaded_if_it_can_not_be_announced(self):
        self.choose(self.device, b'B')
        self.cloud.breaks_after = 0
        self.assertTrue(self.sync().had_errors)
        self.assertEqual(self.cloud.contents(), {'steam/10p.png': b'A'})
        self.cloud.breaks_after = None
        self.sync(self.device, self.other)
        self.check(b'B')


class TestDuringTheSync(SyncTestCase):
    """Rule 6: Steam is already running."""

    def setUp(self):
        super().setUp()
        self.choose(self.device, b'old')
        self.sync(self.device, self.other)
        self.choose(self.other, b'from the other device')
        self.sync(self.other)
        self.clock.now += HOUR

    def sync_with(self, function, change):
        """Make a change right before the cloud or the sync manager calls the function for the first time."""
        manager_class = steam_grid_sync_manager.SteamGridSyncManager
        owner = self.cloud if hasattr(self.cloud, function) else manager_class
        real, changes = getattr(owner, function), [change]

        def call(*args):
            if changes:
                changes.pop()()
            return real(*args)

        is_static = isinstance(vars(manager_class).get(function), staticmethod)
        with patch.object(owner, function, staticmethod(call) if is_static else call):
            return self.device.sync()

    def test_new_choice_is_never_overwritten(self):
        for function in ('_scan_local_folder', 'download', '_replace_artwork', '_announce_download', '_was_changed_during_sync',
                         '_keep_copy', '_remove_outdated'):
            for name in ('10p.png', '10p.jpg'):
                with self.subTest(function=function, name=name):
                    self.setUp()
                    self.sync_with(function, lambda: self.device.choose(name, b'chosen during the sync'))
                    self.sync(self.device, self.other, self.device)
                    self.check(b'chosen during the sync')

    def test_first_choice_is_never_overwritten(self):
        self.device = self.make_device()
        self.sync_with('download', lambda: self.device.choose('10p.jpg', b'chosen during the sync'))
        self.sync(self.device, self.other)
        self.check(b'chosen during the sync')

    def close_during_download(self):
        with patch.object(steam_grid_sync_manager.SteamGridSyncManager, '_remember', side_effect=KeyboardInterrupt), \
             self.assertRaises(KeyboardInterrupt):
            self.sync()
        self.device.created['10p.png'] = self.clock.now  # When the app wrote the file
        self.assertEqual(self.device.get('10p'), b'from the other device')

    def test_download_is_not_a_new_choice_if_the_app_is_closed(self):
        third = self.make_device()
        self.choose(third, b'chosen last')
        self.close_during_download()
        self.sync(third, self.device, self.other)
        self.check(b'chosen last', self.device, self.other, third)

    def test_image_can_be_chosen_after_the_app_was_closed(self):
        self.close_during_download()
        self.choose(self.other, b'chosen first')
        self.choose(self.device, b'from the other device')  # The same one again
        self.sync(self.other, self.device, self.other)
        self.check(b'from the other device')

    def test_nothing_is_replaced_if_the_state_can_not_be_saved(self):
        with patch.object(steam_grid_sync_manager.SteamGridSyncManager, '_announce_download', side_effect=OSError('full')):
            self.assertTrue(self.sync().had_errors)
        self.assertEqual(self.device.get('10p'), b'old')

    def test_choice_during_the_upload(self):
        self.device.sync()
        for function in ('prepare_upload', 'upload'):
            self.choose(self.device, f'before {function}'.encode())
            self.sync_with(function, lambda: self.device.choose('10p.png', f'during the {function}'.encode()))
            self.sync(self.device, self.other)
            self.check(f'during the {function}'.encode())

    def test_image_that_changes_during_the_upload_is_not_uploaded(self):
        """Steam may only have written a part of it."""
        self.device.sync()
        self.choose(self.device, b'before the upload')
        self.sync_with('_upload_artwork', lambda: self.device.choose('10p.png', b'half'))
        self.assertEqual(self.cloud.contents(), {'steam/10p.png': b'from the other device'})

    def test_image_with_the_same_size_and_date(self):
        self.device.sync()
        self.choose(self.device, b'first')
        self.sync_with('_upload_artwork', lambda: self.device.choose('10p.png', b'other'))
        self.sync(self.device, self.other)
        self.check(b'other')

    def test_choice_right_before_the_image_is_removed(self):
        self.device.sync()
        self.other.remove('10p')
        self.sync(self.other)
        self.sync_with('_remove_artwork', lambda: self.device.choose('10p.png', b'chosen during the sync'))
        self.sync(self.device, self.other)
        self.check(b'chosen during the sync')

    def test_removed_during_the_sync(self):
        for function in ('download', '_scan_local_folder'):
            self.setUp()
            self.sync_with(function, lambda: self.device.remove('10p'))
            self.sync(self.device, self.other)
            # Before the scan, it was the old image that was removed
            self.check(None if function == 'download' else b'from the other device')


class TestUnknownImages(SyncTestCase):
    """Rules 7 and 8"""

    def test_newer_image_in_the_cloud_wins_and_the_local_one_is_kept(self):
        self.choose(self.other, b'local', '10p.jpg')
        self.choose(self.device, b'in the cloud')
        self.sync(self.device, self.other)
        self.check(b'in the cloud')
        self.assertEqual(self.other.backups(), [b'local'])

    def test_newer_local_image_wins_and_the_one_from_the_cloud_is_kept(self):
        for clock_error in (0, 100_000 * HOUR, -100_000 * HOUR):
            for in_manifest in (True, False):
                with self.subTest(clock_error=clock_error, in_manifest=in_manifest):
                    self.setUp()
                    new = self.make_device(clock_error=clock_error)
                    self.choose(self.device, b'in the cloud')
                    self.sync()
                    if not in_manifest:  # Uploaded by an older version
                        self.cloud.manifest = None
                    self.choose(new, b'local', '10p.jpg')
                    self.sync(new, self.device, self.other, new)
                    self.check(b'local', self.device, self.other, new)
                    self.assertEqual((new.backups(), self.device.backups()), ([b'in the cloud'], [b'in the cloud']))

    def test_old_image_that_was_just_copied_to_the_device_does_not_win(self):
        self.choose(self.device, b'in the cloud')
        self.sync()
        self.choose(self.other, b'copied', age=100 * HOUR)
        self.sync(self.other)
        self.check(b'in the cloud')
        self.assertEqual(self.other.backups(), [b'copied'])

    def test_first_upload_has_the_date_of_the_file(self):
        """It doesn't matter which device is synced first."""
        for first, second in ((self.device, self.other), (self.other, self.device)):
            self.cloud.files, self.cloud.manifest = {}, None
            first.saved_state = second.saved_state = '{}'
            self.choose(self.other, b'newer', age=50 * HOUR)
            self.choose(self.device, b'older', age=100 * HOUR)
            self.sync(first, second, first)
            self.check(b'newer')

    def test_local_image_with_a_date_in_the_future(self):
        self.choose(self.device, b'in the cloud')
        self.sync()
        self.choose(self.other, b'local', age=-1000 * HOUR)
        self.sync(self.other)
        self.choose(self.device, b'chosen later')
        self.sync(self.device, self.other)
        self.check(b'chosen later')

    def test_custom_art_without_a_real_date_still_replaces_generic_art(self):
        self.choose(self.device, b'custom', age=self.clock.now + HOUR - .5)  # 1970
        self.sync()
        self.choose(self.other, make_generic('10p'))
        self.sync(self.other, self.device)
        self.check(b'custom')

    def test_local_image_only_wins_if_the_other_one_can_be_kept(self):
        self.choose(self.device, b'in the cloud')
        self.sync()
        self.choose(self.other, b'local')
        self.cloud.broken = {'steam/10p.png'}
        self.assertTrue(self.sync(self.other).had_errors)
        self.assertEqual((self.other.get('10p'), self.cloud.contents()), (b'local', {'steam/10p.png': b'in the cloud'}))
        self.cloud.broken = set()
        self.sync(self.other, self.device)
        self.check(b'local')
        self.assertEqual(self.other.backups(), [b'in the cloud'])

    def test_images_from_every_cloud_are_kept(self):
        second = MemoryCloud(self.clock, 'Dropbox', has_content_hashes=True)
        device = self.make_device(self.cloud, second)
        self.cloud.put('steam/10p.png', b'one')
        self.clock.now += HOUR
        second.put('steam/10p.jpg', b'two')
        self.choose(device, b'local')
        self.sync(device)
        self.check(b'local', device)
        self.assertEqual(device.backups(), [b'one', b'two'])

    def test_art_that_older_versions_fetched_does_not_win(self):
        info = PngImagePlugin.PngInfo()
        info.add_text('Author', 'somebody')
        for is_fetched, content in ((True, make_unmarked_generic()), (False, make_unmarked_generic(optimize=True)),
                                    (False, make_unmarked_generic(pnginfo=info))):
            for is_first in (True, False):  # Whether that device is synced first
                with self.subTest(is_fetched=is_fetched, is_first=is_first):
                    self.setUp()
                    self.choose(self.device, b'custom')
                    self.choose(self.other, content)
                    self.sync(*((self.other, self.device, self.other) if is_first else (self.device, self.other, self.device)))
                    self.check(b'custom' if is_fetched else content)

    def test_art_that_older_versions_uploaded_does_not_win(self):
        for is_by_hand in (False, True):  # An image that the user puts there is a choice, whatever it looks like
            with self.subTest(is_by_hand=is_by_hand):
                self.setUp()
                self.choose(self.device, b'custom')
                if is_by_hand:
                    self.sync(self.device)
                self.clock.now += HOUR
                self.cloud.put('steam/10p.png', content := make_unmarked_generic())
                self.sync(self.device, self.other)
                self.check(content if is_by_hand else b'custom')

    def test_art_that_older_versions_fetched_does_not_bring_removed_images_back(self):
        self.choose(self.device, b'custom')
        self.sync(self.device)
        self.device.remove('10p')
        self.sync(self.device)
        self.choose(self.other, content := make_unmarked_generic())
        self.sync(self.other, self.device, self.other)
        self.check(None)
        self.assertEqual(self.other.backups(), [content])

        # Another device removes it while the sync of this one is running
        third = self.make_device()
        self.choose(third, make_unmarked_generic(), '20p.png')
        def change(_):
            self.choose(self.device, b'custom', '20p.png')
            self.sync(self.device)
            self.device.remove('20p')
            self.sync(self.device)
        third.sync(change)
        self.sync(third, self.device)
        self.check(None, self.device, third, artwork='20p')

    def test_images_that_older_versions_never_fetched_are_choices(self):
        self.device.games, self.other.games = ({game_id: {'CloudName': GAME_HASH}} for game_id in ('3000000001', '3000000002'))
        self.choose(self.other, b'older', '3000000002p.png')
        self.choose(self.other, b'older')
        self.sync(self.other)
        content = make_unmarked_generic()
        self.choose(self.device, content, '3000000001p.png')
        self.choose(self.device, content)
        real = steam_grid_sync_manager.SteamGridSyncManager
        with patch('sync_helpers.SteamGridSyncManager', lambda *args: real(*args, games_with_covers={'10'})):
            self.sync(self.device)
        self.assertEqual(self.device.files(), {'3000000001p.png': content, '10p.png': content})

    def test_generic_art_does_not_replace_an_image_that_is_dated_1970_in_the_cloud(self):
        self.cloud.put('steam/10p.png', b'custom', .5)
        self.choose(self.device, make_generic('10p'))
        self.sync(self.device, self.device)
        self.check(b'custom', self.device)

    def test_image_that_only_one_cloud_has_is_kept(self):
        second = MemoryCloud(self.clock, 'Dropbox', has_content_hashes=True)
        self.cloud.put('steam/10p.png', b'one')
        self.clock.now += HOUR
        second.put('steam/10p.png', b'two')
        device = self.make_device(self.cloud, second)
        self.sync(device)
        self.check(b'two', device)
        self.assertEqual(device.backups(), [b'one'])

        self.cloud.put('steam/10p.png', b'by hand')
        self.choose(device, b'three')
        self.sync(device)
        self.check(b'three', device)
        self.assertEqual(device.backups(), [b'by hand', b'one'])  # The user replaced the other one on this device

        self.cloud.put('steam/20p.webp', b'leftover', START - 50 * HOUR)
        self.cloud.put('steam/20p.png', b'current')
        self.cloud.manifest = None
        device = self.make_device()
        self.sync(device)
        self.choose(device, b'in the format of the leftover', '20p.webp')
        self.sync(device)
        self.assertEqual(device.backups(), [b'leftover'])

    def test_every_replaced_format_is_kept(self):
        self.other.write('10p.png', b'a')
        self.other.write('10p.jpg', b'b', HOUR)
        self.choose(self.device, b'in the cloud')
        self.sync(self.device, self.other)
        self.assertEqual(self.other.files(), {'10p.png': b'in the cloud'})
        self.assertEqual(self.other.backups(), [b'a', b'b'])

    def test_older_format_is_not_a_new_choice(self):
        self.choose(self.device, b'in the cloud')
        self.sync()
        self.clock.now += HOUR
        self.other.write('10p.png', b'a')
        self.other.write('10p.jpg', b'b', HOUR)
        self.sync(self.other, self.device, self.other)
        self.assertEqual((self.other.files(), self.device.files()), ({'10p.png': b'a'}, {'10p.png': b'a'}))
        self.assertEqual(self.other.backups(), [b'b', b'in the cloud'])

    def test_only_the_newest_format_is_uploaded(self):
        self.device.write('10p.jpg', b'old', HOUR)
        self.device.write('10p.png', b'new')
        self.sync(self.device, self.device)
        self.assertEqual(self.cloud.contents(), {'steam/10p.png': b'new'})
        self.assertEqual(self.device.files(), {'10p.png': b'new'})
        self.assertEqual(self.device.backups(), [b'old'])

    def test_old_format_that_can_not_be_removed_is_not_a_new_choice(self):
        self.device.write('10p.jpg', b'old', HOUR)
        self.device.write('10p.png', b'new')
        with patch.object(steam_grid_sync_manager.os, 'remove', side_effect=PermissionError(errno.EACCES, 'in use')):
            self.assertTrue(self.sync().had_errors)
        self.sync()
        self.assertEqual(self.device.files(), {'10p.png': b'new'})
        self.assertEqual(self.cloud.contents(), {'steam/10p.png': b'new'})

    def test_held_back_while_a_cloud_is_unavailable(self):
        second = MemoryCloud(self.clock, 'Dropbox')
        device = self.make_device(self.cloud, second)
        device.choose('10p.png', b'unknown')
        self.clock.now += HOUR
        second.put('steam/10p.png', b'in the second cloud')
        second.is_offline = True
        manager = self.sync(device)
        self.assertEqual((self.cloud.files, manager.unavailable), ({}, ['Dropbox']))
        self.assertIn('1 images were not uploaded yet, because Dropbox', manager.output)
        second.is_offline = False
        self.sync(device)
        self.check(b'in the second cloud', device)

    def test_newer_local_image_is_held_back_while_a_cloud_is_unavailable(self):
        second = MemoryCloud(self.clock, 'Dropbox')
        device = self.make_device(self.cloud, second)
        self.cloud.put('steam/10p.png', b'older')
        self.choose(device, b'local')
        self.clock.now += HOUR
        second.put('steam/10p.png', b'newer')
        second.is_offline = True
        self.sync(device)
        self.assertEqual((device.get('10p'), self.cloud.contents()), (b'local', {'steam/10p.png': b'older'}))
        second.is_offline = False
        self.sync(device)
        self.check(b'newer', device)
        self.assertEqual(device.backups(), [b'local', b'older'])

    def test_known_choices_are_not_held_back(self):
        second = MemoryCloud(self.clock, 'Dropbox')
        device = self.make_device(self.cloud, second)
        self.choose(device, b'A')
        self.sync(device)
        second.is_offline = True
        self.choose(device, b'B')
        self.sync(device)
        self.assertEqual(self.cloud.contents(), {'steam/10p.png': b'B'})

    def test_generic_art_never_replaces_custom_art(self):
        self.choose(self.device, b'custom')
        self.sync()
        self.choose(self.other, make_generic('10p'))
        self.sync(self.other, self.device)
        self.check(b'custom')
        self.assertEqual(self.other.backups(), [])  # It can be downloaded again

    def test_custom_art_replaces_generic_art(self):
        for is_known in (False, True):
            self.setUp()
            self.choose(self.device, make_generic('10p'))
            if is_known:
                self.sync(self.device, self.other)
            self.other.choose('10p.png', b'custom', age=1000 * HOUR)
            self.sync(self.device, self.other, self.device)
            self.check(b'custom')

    def test_generic_art_in_the_cloud_without_a_manifest(self):
        self.choose(self.other, b'custom')
        self.cloud.put('steam/10p.png', make_generic('10p'), self.clock.now + HOUR)
        self.sync(self.other, self.device)
        self.check(b'custom')

    def test_different_generic_art_is_not_swapped_forever(self):
        second = MemoryCloud(self.clock)
        for cloud, content in ((self.cloud, b'1'), (second, b'22')):
            device = self.make_device(cloud)
            self.choose(device, make_generic('10p', content))
            self.sync(device)
        both = self.make_device(self.cloud, second)
        self.sync(both, both)
        uploads = len(self.cloud.uploads + second.uploads)
        self.sync(both, both)
        self.assertEqual(len(self.cloud.uploads + second.uploads), uploads)
        self.assertEqual(self.cloud.contents(), second.contents())

    def test_generic_art_can_be_chosen_for_another_artwork(self):
        self.choose(self.device, b'custom')
        self.sync(self.device, self.other)
        self.choose(self.device, make_generic('999p'))
        self.sync(self.device, self.other)
        self.check(make_generic('999p'))

    def test_edited_generic_art_is_a_choice(self):
        self.choose(self.device, make_generic('10p'))
        self.sync(self.device, self.other)
        for number in range(5):  # Not just by chance
            self.choose(self.device, content := make_generic('10p', b'edited %d' % number))
            self.sync(self.device, self.other)
            self.check(content)


class TestRemovedImages(SyncTestCase):
    """Rules 9 to 11"""

    def setUp(self):
        super().setUp()
        self.names = [f'{appid}p' for appid in range(10, 40)]
        for name in self.names:
            self.device.write(f'{name}.png', name.encode())
        self.sync(self.device, self.other)

    def test_is_removed_everywhere_and_kept_on_every_device(self):
        self.device.remove('10p')
        self.sync(self.device, self.other, self.device, self.other)
        self.check(None)
        self.assertEqual((self.device.backups(), self.other.backups()), ([b'10p'], [b'10p']))
        self.assertEqual(len(self.cloud.files), 29)
        new = self.make_device()
        self.sync(new)
        self.assertEqual(len(new.files()), 29)

    def test_all_formats_are_removed_from_the_cloud(self):
        self.choose(self.device, b'new format', '10p.jpg')
        self.sync(self.device, self.other)
        self.device.remove('10p')
        self.sync(self.device)
        self.check(None, self.device)

    def test_newer_choice_wins(self):
        for first, second in ((self.device, self.other), (self.other, self.device)):
            self.choose(self.other, content := b'new choice %d' % self.clock.now)
            self.device.remove('10p')
            self.sync(first, second, first, second)
            self.check(content)

    def test_can_be_chosen_again(self):
        self.device.remove('10p')
        self.sync(self.device, self.other)
        self.choose(self.other, b'10p')  # The same image
        self.sync(self.other, self.device)
        self.check(b'10p')

    def test_unknown_image_is_only_removed_if_it_is_the_same(self):
        for name in ('10p', '11p'):
            self.device.remove(name)
        self.sync()
        new = self.make_device()
        new.write('10p.png', b'10p')
        new.write('11p.png', b'own image')
        self.sync(new, self.device)
        self.assertEqual((new.get('10p'), self.device.get('11p')), (None, b'own image'))
        self.assertEqual(new.backups(), [b'10p'])

    def test_nothing_is_deleted_if_the_copy_or_the_list_fails(self):
        self.device.remove('10p')
        for broken in ('manifest', 'steam/10p.png'):
            self.cloud.broken = {broken}
            self.assertTrue(self.sync().had_errors)
            self.assertIn('steam/10p.png', self.cloud.files)
        self.cloud.broken = set()
        self.sync(self.device, self.other)
        self.check(None)

    def test_image_that_was_just_uploaded_is_not_deleted(self):
        self.device.remove('10p')
        download = self.cloud.download

        def replace_first(path):
            self.cloud.put(path, b'just uploaded')
            return download(path)

        with patch.object(self.cloud, 'download', replace_first):
            self.sync()
        self.assertEqual(self.cloud.contents()['steam/10p.png'], b'just uploaded')

    def test_app_is_closed_while_reinstalled_steam_gets_everything_back(self):
        for name in self.names:
            self.device.remove(name)
        os.rmdir(self.device.folder)
        real, downloads = steam_grid_sync_manager.SteamGridSyncManager._replace_artwork, iter(range(20))

        def replace(*args):
            if next(downloads, None) is None:
                raise KeyboardInterrupt
            return real(*args)

        with patch.object(steam_grid_sync_manager.SteamGridSyncManager, '_replace_artwork', replace), \
             self.assertRaises(KeyboardInterrupt):
            self.sync()
        self.assertEqual(len(self.device.files()), 20)
        self.sync(self.device, self.other)
        self.assertEqual((len(self.device.files()), len(self.other.files()), len(self.cloud.files)), (30, 30, 30))

    def test_older_format_does_not_come_back_if_it_can_not_be_deleted(self):
        self.cloud.put('steam/99p.webp', b'leftover from an older version', START - 50 * HOUR)
        self.cloud.put('steam/99p.png', b'current')
        self.cloud.manifest = None
        self.sync(self.device, self.other)
        self.device.remove('99p')
        self.cloud.broken = {'steam/99p.webp'}
        self.assertTrue(self.sync().had_errors)
        self.cloud.broken = set()
        self.sync(self.other, self.device)
        self.check(None, artwork='99p')

    def test_image_put_into_the_cloud_folder_after_a_removal(self):
        self.device.remove('10p')
        self.sync(self.device, self.other)
        self.choose(self.device, b'other artwork', '99p.png')  # The list in the cloud forgets the deleted file now
        self.sync()
        self.cloud.put('steam/10p.png', b'by hand', START - 50 * HOUR)
        self.sync(self.device, self.other)
        self.assertEqual((self.device.get('10p'), self.other.get('10p')), (b'by hand', b'by hand'))

    def test_removal_is_saved_even_if_an_upload_fails(self):
        self.device.remove(self.names[0])
        self.choose(self.device, b'new', '99p.png')
        self.cloud.broken = {'steam/99p.png'}
        self.assertNotIn('Could not update', self.sync().output)
        self.assertNotIn(f'steam/{self.names[0]}.png', self.cloud.files)

    def test_reinstalled_steam_gets_everything_back(self):
        def remove(names):
            for name in names:
                self.device.remove(name)

        def delete_folder():
            remove(self.names)
            os.rmdir(self.device.folder)

        def empty_folder():
            remove(self.names)

        def delete_most():
            remove(self.names[5:])

        def move_folder():
            self.device.folder += ' of another installation'
            os.mkdir(self.device.folder)

        for change in (delete_folder, empty_folder, delete_most, move_folder):
            with self.subTest(change.__name__):
                change()
                self.sync(self.device, self.other)
                self.assertEqual((len(self.device.files()), len(self.other.files()), len(self.cloud.files)), (30, 30, 30))

    def test_small_collections(self):
        for artwork, is_removed in ((('10p', '10_hero', '20p', '20_hero'), True), (('10p', '20p', '30p'), False)):
            cloud = MemoryCloud(self.clock)
            device = self.make_device(cloud)
            for name in artwork:
                device.write(f'{name}.png', b'image')
            self.sync(device)
            for name in artwork:
                device.remove(name)
            self.sync(device)
            self.assertEqual((len(device.files()), len(cloud.files)), (0, 0) if is_removed else (len(artwork),) * 2)

    def test_small_collection_in_another_place(self):
        cloud = MemoryCloud(self.clock)
        device = self.make_device(cloud)
        device.write('10p.png', b'image')
        self.sync(device)
        device.folder += ' of another installation'
        os.mkdir(device.folder)
        self.sync(device)
        self.assertEqual((device.files(), len(cloud.files)), ({'10p.png': b'image'}, 1))

    def test_link_to_the_same_folder(self):
        """On Linux, ~/.steam/steam is a link to ~/.local/share/Steam."""
        self.choose(self.device, b'newest')
        folder, name = os.path.split(self.device.folder)
        make_link(folder, folder + '_link')
        self.device.folder = os.path.join(folder + '_link', name)
        self.device.remove('11p')
        self.sync(self.device, self.other)
        self.check(b'newest')
        self.check(None, artwork='11p')

    def test_damaged_image_is_not_a_removed_one(self):
        self.device.write('10p.png', b'')
        self.sync(self.device, self.other)
        self.check(b'10p')

    def test_removed_shortcut_is_not_a_removed_image(self):
        self.device.games = self.other.games = {'3000000000': {'CloudName': GAME_HASH}}
        self.choose(self.device, b'shortcut', '3000000000p.png')
        self.sync(self.device, self.other)
        self.device.remove('3000000000p')
        self.device.games = {}
        self.sync(self.device, self.other)
        self.assertEqual(self.other.get('3000000000p'), b'shortcut')
        self.device.games = {'3111111111': {'CloudName': GAME_HASH}}  # Added again
        self.sync(self.device)
        self.assertEqual(self.device.get('3111111111p'), b'shortcut')

    def test_restored_folder_is_the_new_choice(self):
        old = self.device.files()
        for name in self.names[:3]:
            self.choose(self.other, b'newer', f'{name}.png')
        self.sync(self.other, self.device)
        for name, content in old.items():
            self.device.write(name, content, age=50 * HOUR)
        self.sync(self.device, self.other)
        self.assertEqual(self.other.files(), old)
        self.assertEqual(self.other.backups(), [b'newer'] * 3)


class TestProblems(SyncTestCase):
    """Rules 12 to 14"""

    def setUp(self):
        super().setUp()
        self.second = MemoryCloud(self.clock, 'Dropbox', has_content_hashes=True)
        self.device, self.other = (self.make_device(self.cloud, self.second) for _ in range(2))
        self.choose(self.device, b'A')
        self.sync(self.device, self.other)

    def test_error_in_one_cloud_does_not_stop_the_other(self):
        self.choose(self.device, b'to remove', '20p.png')
        self.sync(self.device, self.other)
        for cloud, working in ((self.cloud, self.second), (self.second, self.cloud)):
            self.choose(self.device, b'new for %s' % working.NAME.encode())
            self.device.write('20p.png', b'to remove')
            self.sync(self.device)
            self.choose(self.device, content := b'newer for %s' % working.NAME.encode())
            self.device.remove('20p')
            cloud.has_folder_error = True
            manager = self.sync(self.device)
            self.assertTrue(manager.had_errors)
            self.assertIn(cloud.NAME, manager.output)
            self.assertEqual(working.contents(), {'steam/10p.png': content})
            self.assertNotIn('steam/20p.png', cloud.contents())  # This works without new folders
            cloud.has_folder_error = False
            self.sync(self.device, self.other)
            self.check(content)

    def test_cloud_that_is_behind_catches_up(self):
        for change in ('offline', 'failed upload', 'switched off'):
            with self.subTest(change):
                self.choose(self.device, b'A')
                self.sync(self.device, self.other)
                if change == 'offline':
                    self.second.is_offline = True
                elif change == 'failed upload':
                    self.second.broken = {'steam/10p.png'}
                else:
                    self.device.clouds = [self.cloud]
                self.choose(self.device, b'BB')
                self.sync()
                self.assertEqual(self.second.contents()['steam/10p.png'], b'A')
                self.second.is_offline, self.second.broken = False, set()
                self.device.clouds = [self.cloud, self.second]
                self.sync(self.other)
                self.check(b'BB')
                self.choose(self.device, b'A')  # Going back must not look like "nothing changed"
                self.sync(self.device, self.other)
                self.check(b'A')

    def test_choices_while_all_clouds_are_switched_off(self):
        self.device.clouds = []
        self.choose(self.device, b'BB')
        self.sync()
        self.device.clouds = [self.cloud, self.second]
        self.sync(self.device, self.other)
        self.check(b'BB')

    def test_reinstalled_steam_while_all_clouds_are_switched_off(self):
        """Generic art fills the gaps, but must not replace the custom art in the cloud later."""
        self.device.clouds = []
        self.device.remove('10p')
        os.rmdir(self.device.folder)
        self.sync()
        self.device.choose('10p.png', make_generic('10p'))
        self.sync()
        self.device.clouds = [self.cloud, self.second]
        self.sync(self.device, self.other)
        self.check(b'A')

    def test_images_from_a_time_without_clouds_stay_unknown(self):
        device = self.make_device()
        device.clouds = []
        self.choose(device, b'local', age=100 * HOUR)
        self.sync(device)
        device.clouds = [self.cloud]
        self.sync(device)
        self.check(b'A', device)
        self.assertEqual(device.backups(), [b'local'])

    def test_different_images_with_the_same_name_in_both_clouds(self):
        self.cloud.put('steam/10p.png', b'older', self.clock.now + 2 * HOUR)
        self.second.put('steam/10p.png', b'newer', self.clock.now + 3 * HOUR)
        self.clock.now += 4 * HOUR
        self.sync(self.device, self.other)
        self.check(b'newer')
        self.assertEqual((self.device.backups(), self.other.backups()), ([b'A', b'older'], [b'A']))

        # The generic one looks newer until the app has read it
        self.other.clouds = [self.second]
        self.choose(self.other, b'custom')
        self.sync(self.other)
        self.clock.now += HOUR
        self.cloud.put('steam/10p.png', make_generic('10p'))
        self.other.clouds = [self.cloud, self.second]
        self.sync(self.device, self.other)
        self.check(b'custom')

    def test_restored_server(self):
        state = self.cloud.save_state()
        self.choose(self.device, b'newest', '10p.jpg')
        self.device.write('20p.png', b'new artwork')
        self.sync(self.device, self.other)
        for clouds in ([self.cloud, self.second], [self.cloud]):
            self.device.clouds = self.other.clouds = clouds
            self.cloud.restore_state(state)
            self.sync(self.other, self.device)
            self.check(b'newest')
            self.check(b'new artwork', artwork='20p')

    def test_restored_server_does_not_bring_back_removed_images(self):
        state = self.cloud.save_state()
        self.device.remove('10p')
        self.sync(self.device, self.other)
        self.cloud.restore_state(state)
        self.sync(self.other, self.device)
        self.check(None)

    def test_wrong_address_does_not_change_what_is_known(self):
        self.choose(self.device, b'choice')
        wrong = MemoryCloud(self.clock)
        wrong.is_offline = True
        self.device.clouds = [wrong]
        state = self.device.saved_state
        manager = self.sync()
        self.assertEqual((manager.unavailable, self.device.saved_state), (['Nextcloud'], state))
        self.device.clouds = [self.cloud, self.second]
        self.sync(self.device, self.other)
        self.check(b'choice')

    def test_another_account_gets_everything(self):
        self.device.clouds = [MemoryCloud(self.clock)]
        self.sync()
        self.check(b'A', self.device)

    def test_failed_download_is_tried_again(self):
        self.device.clouds = self.other.clouds = [self.cloud]
        self.choose(self.other, b'BB')
        self.other.write('20p.png', b'other')
        self.sync(self.other)
        self.cloud.broken = {'steam/10p.png'}
        manager = self.sync()
        self.assertTrue(manager.had_errors)
        self.assertEqual(manager.failed_artwork, {('10p', 'image')})
        self.assertEqual(self.device.files(), {'10p.png': b'A', '20p.png': b'other'})
        self.cloud.broken = set()
        self.sync()
        self.check(b'BB')

    def test_unreadable_images_do_not_stop_the_others(self):
        real_open = open

        def open_unless_locked(path, mode='r'):
            if '10p' in path and 'r' in mode:
                raise PermissionError(errno.EACCES, 'in use')
            return real_open(path, mode)

        self.choose(self.device, b'locked')
        self.device.write('20p.png', b'image')
        with patch.object(steam_grid_sync_manager, 'open', open_unless_locked, create=True):
            manager = self.sync()
        self.assertEqual(manager.failed_artwork, {('10p', 'image')})
        self.assertEqual(self.cloud.contents(), {'steam/10p.png': b'A', 'steam/20p.png': b'image'})
        self.sync(self.device, self.other)
        self.check(b'locked')

    def test_undated_files_are_left_alone(self):
        self.cloud.put('steam/20p.png', b'cloud')
        self.cloud.files['steam/20p.png'][1] = None
        self.device.write('20p.jpg', b'local')
        manager = self.sync()
        self.assertEqual(self.device.files(), {'10p.png': b'A', '20p.jpg': b'local'})
        self.assertEqual(manager.failed_artwork, {('20p', 'image')})

    def test_unexpected_manifests(self):
        entry = {'hash': 'x', 'timestamp': 5}
        odd_entries = [5, {'timestamp': '5'}, {**entry, 'timestamp': '5'}, {**entry, 'hash': 5}, {**entry, 'version': 5},
                       {**entry, 'announced': 5}, {'announced': {'hash': 'x'}}, {'removed': True}]
        manifests = [json.dumps({path: odd_entry}).encode() for odd_entry in odd_entries for path in ('steam/10p.png', 'steam/10p#image')]
        self.device.clouds = self.other.clouds = [self.cloud]
        for manifest in (b'{"cut off', b'[]', b'\xff', *manifests):
            with self.subTest(manifest):
                self.choose(self.device, manifest)
                self.cloud.manifest = manifest
                self.assertFalse(self.sync(self.device, self.other).had_errors)
                self.check(manifest)

    def test_manifest_keeps_entries_of_other_devices(self):
        with_shortcut = self.make_device(games={'3000000000': {'CloudName': GAME_HASH}})
        for name in ('3000000000p.png', '3000000000_hero.png'):
            with_shortcut.write(name, b'shortcut')
        self.sync(with_shortcut)
        with_shortcut.remove('3000000000_hero')
        self.sync(with_shortcut)
        self.choose(self.device, b'BB')
        self.sync()
        self.assertEqual(set(json.loads(self.cloud.manifest)), {
            'leftovers', 'steam/10p.png', f'shortcuts/{GAME_HASH}p.png', f'shortcuts/{GAME_HASH}_hero#image'})


class TestNames(SyncTestCase):
    def test_same_named_shortcuts_keep_their_own_images(self):
        self.device.games = {'3000000001': {'CloudName': GAME_HASH}, '3000000002': {'CloudName': GAME_HASH}}
        files = {'3000000001p.png': b'one', '3000000002p.png': b'two'}
        for name, content in files.items():
            self.device.write(name, content)
        for _ in range(2):
            self.sync()
            self.assertEqual(self.device.files(), files)
        self.assertEqual(self.cloud.contents(), {f'shortcuts/{GAME_HASH}p.png': b'one'})

    def test_renamed_shortcut(self):
        """It keeps its ID, but the clouds store artwork by name."""
        self.device.games = {'3000000001': {'CloudName': GAME_HASH}, '3000000002': {'CloudName': OTHER_GAME_HASH}}
        for removed in (True, False):  # Whether the art was removed from the game that had the name before
            cloud = MemoryCloud(self.clock)
            device = self.make_device(cloud, games=self.device.games)
            self.choose(device, b'mine', '3000000001p.png')
            self.choose(device, b'other', '3000000002p.png')
            self.sync(device)
            if removed:
                device.remove('3000000002p')
                self.sync(device)
            device.remove('3000000002p')
            device.games = {'3000000001': {'CloudName': OTHER_GAME_HASH}}
            self.sync(device, device)
            self.assertEqual(device.files(), {'3000000001p.png': b'mine' if removed else b'other'})
            self.assertEqual(cloud.contents()[f'shortcuts/{GAME_HASH}p.png'], b'mine')
            self.assertEqual(cloud.contents()[f'shortcuts/{OTHER_GAME_HASH}p.png'], b'mine' if removed else b'other')
            if not removed:
                self.assertIn(b'mine', device.backups())

    def test_renamed_shortcut_with_a_new_name(self):
        for device, shortcut in ((self.device, '3000000001'), (self.other, '3000000002')):
            device.games = {shortcut: {'CloudName': GAME_HASH}}
        self.choose(self.device, b'A', '3000000001p.png')
        self.sync(self.device, self.other)
        self.device.games = {'3000000001': {'CloudName': OTHER_GAME_HASH}}
        self.sync(self.device)
        self.choose(self.device, b'newer', '3000000001p.png')
        self.sync(self.device, self.other)
        self.assertEqual(self.other.get('3000000002p'), b'A')
        self.other.games = {'3000000002': {'CloudName': OTHER_GAME_HASH}}  # Renamed later on the other device
        self.sync(self.other, self.device)
        self.assertEqual((self.device.get('3000000001p'), self.other.get('3000000002p')), (b'newer', b'newer'))

    def test_names_with_a_dash(self):
        self.device.games = {'3000000000': {'CloudName': GAME_HASH}}
        self.other.games = {'3000000001': {'CloudName': GAME_HASH}}
        self.choose(self.device, b'icon', '3000000000-icon.png')
        self.sync(self.device, self.other)
        self.assertEqual(self.other.files(), {'3000000001-icon.png': b'icon'})

    def test_files_that_are_not_artwork_are_ignored(self):
        for name in ('cover.png', '10p.png.bak', '3000000000p.png', 'x' * 64 + 'p.png'):
            self.cloud.put(f'steam/{name}', b'x')
            self.cloud.put(f'shortcuts/{name}', b'x')
            self.device.write(name, b'y')
        before = self.device.files()
        self.sync()
        self.assertEqual(self.device.files(), before)
        self.assertEqual((self.cloud.uploads, self.cloud.downloads), ([], []))

    def test_folder_is_listed_once_per_step(self):
        for appid in range(10, 60):
            self.cloud.put(f'steam/{appid}p.png', b'image')
        with patch.object(steam_grid_sync_manager.os, 'listdir', side_effect=os.listdir) as listdir:
            self.sync()
        self.assertEqual(listdir.call_count, 2)


class TestUpgrade(SyncTestCase):
    """Older versions had a list of all local images for Dropbox. The timestamp was 0 if the image never changed."""

    def write_with_legacy(self, name, content, timestamp):
        self.device.write(f'{name}.png', content)
        self.device.legacy_manifest[f'/1/grid/{name}.png'] = {'hash': ContentHash.of_bytes(content), 'timestamp': timestamp}

    def test_different_art_that_was_never_uploaded_is_kept(self):
        self.cloud.put('steam/10p.png', b'of the other device')
        self.write_with_legacy('10p', b'mine', 0)
        self.sync()
        self.check(b'of the other device', self.device)
        self.assertEqual(self.device.backups(), [b'mine'])

    def test_known_times_are_used(self):
        for name, age in (('10p', 5 * HOUR), ('20p', 2 * HOUR)):
            self.cloud.put(f'steam/{name}.png', b'cloud', START - 3 * HOUR)
            self.write_with_legacy(name, b'device', START - age)
        self.sync()
        self.assertEqual((self.device.get('10p'), self.device.get('20p')), (b'cloud', b'device'))
        self.assertEqual(self.cloud.contents()['steam/20p.png'], b'device')

    def test_missing_images_are_not_removed_ones(self):
        self.cloud.put('steam/10p.png', b'image')
        self.write_with_legacy('10p', b'image', START)
        self.device.remove('10p')
        self.sync()
        self.check(b'image', self.device)

    def test_images_from_nextcloud_are_not_downloaded_again(self):
        """They got the date that they have there."""
        self.cloud.put('steam/10p.png', b'image', START - HOUR)
        self.device.write('10p.png', b'image', HOUR)
        self.sync()
        self.assertEqual((self.cloud.downloads, self.cloud.uploads, self.device.backups()), ([], [], []))


if __name__ == '__main__':
    unittest.main()
