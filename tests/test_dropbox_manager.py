"""Syncs with a fake of the Dropbox SDK."""
import contextlib
import datetime
import email.utils
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import dropbox
import requests
from dropbox.files import DownloadError, ListFolderError, LookupError as DropboxLookupError

sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from sync_helpers import HOUR, Clock, Device
from cloud.dropbox_manager import DropboxManager
from cloud.steam_grid_sync_manager import ContentHash
from steam.steam_id import SteamId

GRID = '/1/grid'
MANIFEST = '/1/manifest.json'


def api_error(error):
    return dropbox.exceptions.ApiError('id', error, None, None)


class FakeDropbox:
    """Takes the place of dropbox.Dropbox."""

    def __init__(self, clock):
        self.clock = clock
        self.files = {}  # {path: (content, upload time)}
        self.broken = set()  # Paths that can't be transferred
        self.can_list = True

    def files_list_folder(self, folder):
        if not self.can_list:
            raise api_error(ListFolderError.other)
        entries = [
            dropbox.files.FileMetadata(name=path.rsplit('/', 1)[1], content_hash=ContentHash.of_bytes(content),
                                       server_modified=datetime.datetime.fromtimestamp(uploaded, datetime.timezone.utc).replace(tzinfo=None))
            for path, (content, uploaded) in self.files.items() if path.rsplit('/', 1)[0] == folder]
        if not entries:
            raise api_error(ListFolderError.path(DropboxLookupError.not_found))
        return MagicMock(has_more=False, entries=entries)

    def files_download(self, path):
        if path in self.broken:
            raise requests.ConnectionError('blip')
        if path not in self.files:
            raise api_error(DownloadError.path(DropboxLookupError.not_found))
        return MagicMock(), MagicMock(content=self.files[path][0])

    def files_upload(self, content, path, mode=None):
        if path in self.broken:
            raise api_error('insufficient_space')
        self.files[path] = (content, self.clock.now)
        return MagicMock(content_hash=ContentHash.of_bytes(content))

    def files_delete_v2(self, path):
        if path in self.broken:
            raise api_error('too_many_write_operations')
        del self.files[path]


class TestDropbox(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = temp_dir.name
        self.clock = Clock()
        self.server = FakeDropbox(self.clock)
        for target in (patch.object(DropboxManager, '_get_access_token', return_value='token'), patch('dropbox.Dropbox', return_value=self.server)):
            target.start()
            self.addCleanup(target.stop)
        self.device, self.other = self.make_device(), self.make_device()

    def make_device(self, **kwargs):
        return Device(tempfile.mkdtemp(dir=self.folder), self.clock, [DropboxManager('k', 's', 'r', SteamId(steamid=1))], **kwargs)

    def sync(self, *devices):
        for device in devices:
            self.clock.now += HOUR
            manager = device.sync()
        return manager

    def contents(self):
        return {path: content for path, (content, _) in self.server.files.items() if path != MANIFEST}

    def test_changes_reach_the_other_device(self):
        for i in range(6):
            self.device.write(f'{i + 10}p.png', b'image %d' % i)
        self.assertFalse(self.sync(self.device, self.other).had_errors)
        self.assertEqual(self.other.files(), self.device.files())
        self.clock.now += HOUR
        self.other.choose('10p.jpg', b'changed')
        self.other.remove('11p')
        self.assertFalse(self.sync(self.other, self.device).had_errors)
        self.assertEqual(self.other.files(), self.device.files())
        self.assertEqual(self.device.get('10p'), b'changed')
        self.assertNotIn(f'{GRID}/11p.png', self.contents())
        self.assertEqual(self.device.backups(), [b'image 0', b'image 1'])

    def test_shortcuts_are_matched_by_name(self):
        cloud_name = hashlib.sha256(b'Game').hexdigest()
        self.device.games = {'3000000000': {'CloudName': cloud_name}}
        self.other.games = {'3999999999': {'CloudName': cloud_name}, '3888888888': {'CloudName': hashlib.sha256(b'Other').hexdigest()}}
        self.device.write('3000000000p.png', b'image')
        self.sync(self.device, self.other)
        self.assertEqual(self.contents(), {f'/1/grid-non-steam/{cloud_name}p.png': b'image'})
        self.assertEqual(self.other.files(), {'3999999999p.png': b'image'})

    def test_unreadable_cloud_is_left_alone(self):
        self.device.write('10p.png', b'image')
        self.server.can_list = False
        self.assertEqual(self.sync(self.device).unavailable, ['Dropbox'])
        self.server.can_list = True
        self.server.broken = {MANIFEST}
        self.assertEqual(self.sync(self.device).unavailable, ['Dropbox'])
        self.assertEqual(self.server.files, {})

    def test_failed_transfers_are_tried_again(self):
        self.device.write('10p.png', b'old')
        self.sync(self.device, self.other)
        self.clock.now += HOUR
        self.device.choose('10p.png', b'new')
        self.server.broken = {f'{GRID}/10p.png'}
        self.assertTrue(self.sync(self.device).had_errors)
        self.server.broken = set()
        self.sync(self.device)
        self.server.broken = {f'{GRID}/10p.png'}
        self.assertTrue(self.sync(self.other).had_errors)
        self.assertEqual(self.other.files(), {'10p.png': b'old'})
        self.server.broken = set()
        self.sync(self.other)
        self.assertEqual(self.other.files(), {'10p.png': b'new'})

    def test_emptied_images_are_repaired(self):
        """They come from failed syncs of older versions."""
        self.server.files = {f'{GRID}/10p.png': (b'', self.clock.now), f'{GRID}/20p.png': (b'good', self.clock.now)}
        self.device.write('10p.png', b'good')
        self.device.write('20p.png', b'')
        self.sync(self.device)
        self.assertEqual(self.device.files(), {'10p.png': b'good', '20p.png': b'good'})
        self.assertEqual(self.contents(), {f'{GRID}/10p.png': b'good', f'{GRID}/20p.png': b'good'})

    def test_manifest_of_older_versions(self):
        """It has the same format, but 0 as the time of images that were never changed."""
        for name, timestamp, uploaded in (('10p', 0, HOUR), ('20p', -2 * HOUR, HOUR)):
            self.server.files[f'{GRID}/{name}.png'] = (b'cloud', self.clock.now + uploaded)
            manifest = json.loads(self.server.files.get(MANIFEST, (b'{}',))[0])
            manifest[f'{GRID}/{name}.png'] = {'hash': ContentHash.of_bytes(b'cloud'), 'timestamp': timestamp and self.clock.now + timestamp}
            self.server.files[MANIFEST] = (json.dumps(manifest).encode(), self.clock.now)
            self.device.write(f'{name}.png', b'device')
            self.device.legacy_manifest[f'{GRID}/{name}.png'] = {'hash': ContentHash.of_bytes(b'device'), 'timestamp': self.clock.now}
        self.sync(self.device)
        self.assertEqual((self.device.get('10p'), self.device.get('20p')), (b'cloud', b'device'))


class TestContentHash(unittest.TestCase):
    def test_large_files_have_the_hash_of_dropbox(self):
        content = b'x' * (ContentHash.BLOCK_SIZE + 1)
        expected = hashlib.sha256(hashlib.sha256(b'x' * ContentHash.BLOCK_SIZE).digest() + hashlib.sha256(b'x').digest()).hexdigest()
        self.assertEqual(ContentHash.of_bytes(content), expected)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'big')
            with open(path, 'wb') as f:
                f.write(content)
            self.assertEqual(ContentHash.of_file(path), expected)


class TestSignIn(unittest.TestCase):
    def test_failure_stops_the_sync(self):
        with tempfile.TemporaryDirectory() as folder:
            for post in ({'side_effect': requests.Timeout()}, {'return_value': MagicMock(status_code=400, text='invalid_grant')}):
                device = Device(tempfile.mkdtemp(dir=folder), Clock(), [DropboxManager('k', 's', 'r', SteamId(steamid=1))])
                device.write('10p.png', b'image')
                with patch.object(requests, 'post', **post):
                    manager = device.sync()
                self.assertEqual((manager.unavailable, manager.had_errors), (['Dropbox'], True))

    def test_clock_of_the_server_is_used(self):
        manager = DropboxManager('k', 's', 'r', SteamId(steamid=1))
        for offset, expected in ((0, 0), (5, 0), (10 * HOUR, 10 * HOUR), (-10 * HOUR, -10 * HOUR), (None, -10 * HOUR)):
            headers = {} if offset is None else {'Date': email.utils.formatdate(time.time() + offset, usegmt=True)}
            with patch.object(requests, 'post', return_value=MagicMock(status_code=200, headers=headers)), contextlib.redirect_stdout(io.StringIO()):
                manager.connect()
            self.assertAlmostEqual(manager.clock_offset, expected, delta=2)


if __name__ == '__main__':
    unittest.main()
