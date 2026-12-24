"""Syncs with Nextcloud over real HTTP connections, using a minimal WebDAV server."""
import email.utils
import http.server
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest.mock import MagicMock

sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from sync_helpers import HOUR, Clock, Device
from api_proxies.nextcloud_api_proxy import NextcloudApiProxy
from cloud.nextcloud_manager import NextcloudManager

PREFIX = '/remote.php/dav/files/me%40home/'


class WebDavHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def date_time_string(self, timestamp=None):
        return super().date_time_string(time.time() + self.server.clock_offset)

    def handle_request(self):
        server = self.server
        content = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        path = urllib.parse.unquote(self.path.removeprefix(PREFIX)).rstrip('/')
        server.requests.append((self.command, path))
        if self.command in server.broken:
            return self.respond(503)
        if self.path.startswith('/remote.php/dav/files/email/'):
            return self.respond(409 if self.command in ('PUT', 'MKCOL') else 404)  # Can sign in, but has no files
        if not self.path.startswith(PREFIX) or not self.headers.get('Authorization'):
            return self.respond(401)

        if self.command == 'GET':
            return self.respond(200, server.files[path][0]) if path in server.files else self.respond(404)
        if self.command == 'PUT':
            if path.rpartition('/')[0] not in server.folders:
                return self.respond(409)
            server.put(path, content)
            return self.respond(201, headers={'ETag': f'W/"{server.files[path][2]}-gzip"'})
        if self.command == 'DELETE':
            return self.respond(204 if server.files.pop(path, None) else 404)
        if self.command == 'MKCOL':
            if path.rpartition('/')[0] not in server.folders:
                return self.respond(409)
            server.folders.add(path)
            return self.respond(201)
        if path not in server.folders:
            return self.respond(404)
        body = f'<d:response><d:href>{self.path}/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>'
        for name, (data, modified, etag) in server.files.items():
            if self.headers['Depth'] == '1' and name.rpartition('/')[0] == path:
                body += (f'<d:response><d:href>{PREFIX}{urllib.parse.quote(name)}</d:href><d:propstat><d:prop>'
                         f'<d:getlastmodified>{email.utils.formatdate(modified, usegmt=True)}</d:getlastmodified>'
                         f'<d:getetag>"{etag}"</d:getetag><d:getcontentlength>{len(data)}</d:getcontentlength></d:prop></d:propstat></d:response>')
        self.respond(207, f'<d:multistatus xmlns:d="DAV:">{body}</d:multistatus>'.encode())

    do_GET = do_PUT = do_DELETE = do_MKCOL = do_PROPFIND = handle_request

    def respond(self, status, body=b'', headers=None):
        self.send_response(status)
        for name, value in {**(headers or {}), 'Content-Length': str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


class WebDavServer(http.server.ThreadingHTTPServer):
    request_queue_size = 50

    def __init__(self):
        super().__init__(('127.0.0.1', 0), WebDavHandler)
        self.files = {}  # {path: (content, upload time, ETag)}
        self.folders = {''}
        self.requests = []
        self.broken = set()
        self.version = 0
        self.clock_offset = 0

    def put(self, path, content, age=0):
        self.version += 1
        self.files[path] = (content, time.time() - age, f'etag{self.version}')


class TestNextcloudSync(unittest.TestCase):
    def setUp(self):
        self.server = WebDavServer()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.clock = Clock()
        self.clock.now = time.time()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.device, self.other = (Device(os.path.join(folder.name, name), self.clock, []) for name in ('device', 'other'))

    def sync(self, device, user='me@home'):
        proxy = NextcloudApiProxy(f'http://127.0.0.1:{self.server.server_port}/', user, 'password')
        self.addCleanup(proxy.session.close)
        device.clouds = [NextcloudManager(proxy, '/Steam Beautifier/1/')]
        self.server.requests.clear()
        self.clock.now = time.time()
        return device.sync()

    def count_requests(self, *methods):
        return sum(method in methods for method, _ in self.server.requests)

    def test_changes_reach_the_other_device(self):
        for number in range(40):
            self.device.write(f'{number}p.png', b'image %d' % number)
        self.assertFalse(self.sync(self.device).had_errors)
        self.assertFalse(self.sync(self.other).had_errors)
        self.assertEqual(len(self.device.files()), 40)
        self.assertEqual(self.device.files(), self.other.files())

        # An older date doesn't matter, and neither does another format
        self.other.write('1p.png', b'changed', 30 * HOUR)
        self.other.choose('2p.jpg', b'other format', age=30 * HOUR)
        self.other.remove('3p')
        self.assertFalse(self.sync(self.other).had_errors)
        self.assertFalse(self.sync(self.device).had_errors)
        self.assertEqual(self.device.files(), self.other.files())
        self.assertEqual((self.device.get('1p'), self.device.get('2p'), self.device.get('3p')), (b'changed', b'other format', None))
        self.assertNotIn('Steam Beautifier/1/SteamGridSync/3p.png', self.server.files)

    def test_only_lists_the_files_if_nothing_changed(self):
        for device in (self.device, self.other):
            for number in range(5):
                device.write(f'{number}p.png', b'image')
            for _ in range(2):
                self.sync(device)
            self.assertEqual(self.count_requests('PUT', 'MKCOL', 'DELETE'), 0)
            self.assertEqual(self.count_requests('GET'), 2)  # The manifest
            self.assertEqual(self.count_requests('PROPFIND'), 6)

    def test_failed_transfers_are_reported_and_tried_again(self):
        self.device.write('10p.png', b'image')
        self.server.broken = {'PUT'}
        self.assertTrue(self.sync(self.device).had_errors)
        self.server.broken = set()
        self.assertFalse(self.sync(self.device).had_errors)
        self.assertEqual(self.server.files['Steam Beautifier/1/SteamGridSync/10p.png'][0], b'image')
        self.device.remove('10p')
        self.server.broken = {'DELETE'}
        self.assertTrue(self.sync(self.device).had_errors)
        self.server.broken = set()
        self.assertFalse(self.sync(self.device).had_errors)
        self.assertEqual(list(self.server.files), ['Steam Beautifier/1/manifest.json'])

        self.server.broken = {'GET'}  # The manifest can't be read
        self.assertEqual(self.sync(self.other).unavailable, ['Nextcloud'])

    def test_nothing_to_sync_is_no_error(self):
        for _ in range(2):
            self.assertFalse(self.sync(self.device).had_errors)
        self.assertEqual(self.count_requests('PUT', 'MKCOL'), 0)

    def test_wrong_user_name_is_not_an_empty_cloud(self):
        self.device.write('10p.png', b'image')
        for user, message in (('email', 'check the user name'), ('stranger', 'Authentication failed')):
            manager = self.sync(self.device, user)
            self.assertEqual(manager.unavailable, ['Nextcloud'])
            self.assertIn(message, manager.output)
            self.assertEqual(self.device.saved_state, '{}')  # Nothing was recorded
            self.assertEqual(self.count_requests('PUT', 'MKCOL'), 0)
        self.assertFalse(self.sync(self.device).had_errors)
        self.assertEqual(self.server.files['Steam Beautifier/1/SteamGridSync/10p.png'][0], b'image')

    def test_clock_of_the_server_is_used(self):
        self.server.clock_offset = 10 * HOUR
        self.sync(self.device)
        self.assertAlmostEqual(self.device.clouds[0].clock_offset, 10 * HOUR, delta=5)
        self.device.clouds[0].api_proxy._check_clock(MagicMock(headers={}))  # A proxy can leave out the date
        self.assertAlmostEqual(self.device.clouds[0].clock_offset, 10 * HOUR, delta=5)


if __name__ == '__main__':
    unittest.main()
