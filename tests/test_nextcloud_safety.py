import os
import socket
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from api_proxies.nextcloud_api_proxy import NextcloudApiProxy


class TestRemoteListing(unittest.TestCase):
    def test_skips_folders_and_unsafe_names(self):
        base = '/remote.php/dav/files/u/SteamGridSync/'
        hrefs = ['', '..%5C..%5Cevil.bat', '..%2F..%2Fevil.sh', '..', 'C%3Aevil.bat', '10p.png', 'my%20logo.png']
        body = ''.join(f'<d:response><d:href>{base}{href}</d:href></d:response>' for href in hrefs)
        body += (f'<d:response><d:href>{base}folder</d:href><d:propstat><d:prop><d:resourcetype><d:collection/>'
                 '</d:resourcetype></d:prop></d:propstat></d:response>')
        body += (f'<d:response><d:href>{base}20p.png</d:href><d:propstat><d:prop>'
                 '<d:getcontentlength>0</d:getcontentlength></d:prop></d:propstat></d:response>')
        proxy = NextcloudApiProxy('https://host', 'u', 'p')
        proxy.session = MagicMock()
        proxy.session.request.return_value = MagicMock(
            status_code=207, content=f'<d:multistatus xmlns:d="DAV:">{body}</d:multistatus>'.encode())
        self.assertEqual(set(proxy.list_files('SteamGridSync')), {'10p.png', 'my logo.png'})


class TestUnreadableListing(unittest.TestCase):
    def list_files(self, content):
        proxy = NextcloudApiProxy('https://host', 'u', 'p')
        proxy.session = MagicMock()
        proxy.session.request.return_value = MagicMock(status_code=207, content=content)
        return proxy.list_files('SteamGridSync')

    def test_raises_instead_of_returning_an_incomplete_list(self):
        for content in (b'<html>maintenance', b'<html/>', b''):
            with self.assertRaisesRegex(Exception, 'Could not read the file list'):
                self.list_files(content)

    def test_one_bad_date_does_not_hide_other_files(self):
        files = self.list_files(
            b'<d:multistatus xmlns:d="DAV:"><d:response><d:href>/a/10p.png</d:href><d:propstat><d:prop>'
            b'<d:getlastmodified>soon</d:getlastmodified></d:prop></d:propstat></d:response><d:response><d:href>/a/20p.png</d:href>'
            b'<d:propstat><d:prop><d:getlastmodified>Thu, 01 Jan 1970 00:01:40 GMT</d:getlastmodified></d:prop></d:propstat>'
            b'</d:response></d:multistatus>')
        self.assertEqual({name: file.modified for name, file in files.items()}, {'10p.png': None, '20p.png': 100})


class TestUpload(unittest.TestCase):
    def test_timeout_applies_to_each_chunk(self):
        """The whole upload may take longer than the timeout, as long as data keeps flowing."""
        size = 3_000_000
        received = []
        server = socket.socket()
        self.addCleanup(server.close)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        server.bind(('127.0.0.1', 0))
        server.listen(1)

        def serve():
            connection, _ = server.accept()
            with connection:
                data = b''
                while b'\r\n\r\n' not in data:
                    data += connection.recv(1024)
                headers, data = data.split(b'\r\n\r\n', 1)
                total = len(data)
                while total < size:
                    total += len(connection.recv(20000))
                    time.sleep(0.01)
                received.append((headers.lower(), total))
                connection.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 0\r\n\r\n')

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        proxy = NextcloudApiProxy(f'http://127.0.0.1:{server.getsockname()[1]}', 'u', 'p')
        put = proxy.session.put
        proxy.session.put = lambda *args, **kwargs: put(*args, **{**kwargs, 'timeout': (0.5, 30)})
        self.assertIsNone(proxy.upload_file(b'x' * size, '10p.png'))  # No ETag
        thread.join(30)
        self.assertEqual(received[0][1], size)
        self.assertIn(f'content-length: {size}'.encode(), received[0][0])


if __name__ == '__main__':
    unittest.main()
