import io
import urllib.parse
import requests
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from api_proxies.clock import get_clock_offset
from api_proxies.constants import REQUEST_TIMEOUT
from cloud.cloud_file import CloudFile


class NextcloudApiProxy:
    def __init__(self, base_url, username, password):
        """
        Initialize the NextcloudManager.

        Args:
            base_url (str): The base URL of your Nextcloud instance 
                            (e.g., 'https://nextcloud.example.com').
            username (str): The Nextcloud username. Signing in also works with the email address, but the
                            address of the files needs the username.
            password (str): The Nextcloud password.
        """
        self.base_url = base_url.strip().rstrip('/')
        self.username = username
        self.auth = (username, password)
        self.session = requests.Session()
        self.session.auth = self.auth
        self.clock_offset = 0  # Seconds that the clock of the server is ahead
        self.session.hooks['response'].append(self._check_clock)


    def _check_clock(self, response, *args, **kwargs):
        self.clock_offset = get_clock_offset(response, self.clock_offset)


    def _get_remote_url(self, remote_path):
        """
        Construct the full URL for the remote folder.
        """
        encoded_user = urllib.parse.quote(self.username, safe='')
        remote_path = remote_path.strip('/')
        encoded_folder = urllib.parse.quote(remote_path, safe='/')
        return f"{self.base_url}/remote.php/dav/files/{encoded_user}/{encoded_folder}"


    def check_user_folder(self):
        """
        Raises if the folder with all files of the user can't be read. If it doesn't exist, every other
        folder would look like it is empty.
        """
        response = self.session.request('PROPFIND', self._get_remote_url(''), headers={'Depth': '0'}, timeout=REQUEST_TIMEOUT)
        if response.status_code == 404:
            raise Exception("There are no files for this user name (404). Please check the user name and the URL in the "
                            "configuration. The email address doesn't work as the user name.")
        if response.status_code == 401:
            raise Exception("Authentication failed (401). Check credentials.")
        if response.status_code not in (200, 207):
            raise Exception(f"Failed to check the user's folder: {response.status_code}")


    def ensure_remote_folder(self, remote_folder):
        """
        Ensure that the remote folder (and its parent directories) exists on Nextcloud.
        If a folder does not exist, it is created.
        """
        parts = remote_folder.strip('/').split('/')
        current_path = ""
        for part in parts:
            current_path = f"{current_path}/{part}" if current_path else part
            folder_url = self._get_remote_url(current_path)
            
            # Check if the collection exists
            response = self.session.request('PROPFIND', folder_url, headers={'Depth': '0'}, timeout=REQUEST_TIMEOUT)

            # 404 means it doesn't exist, so we need to create it.
            if response.status_code == 404:
                print(f"Folder '{current_path}' does not exist. Creating it...")
                mkcol_response = self.session.request('MKCOL', folder_url, timeout=REQUEST_TIMEOUT)
                
                # 201 Created is success.
                # 405 Method Not Allowed often means it was created by another process
                # between our PROPFIND and MKCOL calls (a race condition), so we treat it as success.
                if mkcol_response.status_code in (201, 405):
                    pass
                    # print(f"Folder '{current_path}' created successfully.")
                else:
                    # print(f"Failed to create folder '{current_path}': {mkcol_response.status_code} {mkcol_response.text}")
                    # You might want to raise an exception here to stop the script
                    raise Exception(f"Failed to create folder '{current_path}': {mkcol_response.status_code}")
            
            # 200 or 207 means it already exists.
            elif response.status_code in (200, 207):
                pass
                # print(f"Folder '{current_path}' already exists.")
            
            # Handle other unexpected errors
            else:
                # print(f"Unexpected response ({response.status_code}) when checking folder '{current_path}'.")
                # print(response.text)
                raise Exception(f"Failed to check/create folder '{current_path}': {response.status_code}")


    @staticmethod
    def _is_safe_filename(filename):
        """
        The server chooses these names and they are used as local file names, so reject
        anything that could point outside the local folder (on any OS).
        """
        return filename not in ('.', '..') and not any(c in filename for c in '/\\:\0')


    @staticmethod
    def _clean_etag(etag):
        """Web servers in front of Nextcloud can mark the ETag as weak or compressed."""
        return (etag or '').removeprefix('W/').strip('"').removesuffix('-gzip') or None


    def list_files(self, remote_folder):
        """
        Lists the files in the remote folder by performing a PROPFIND with Depth 1.
        Returns a dictionary mapping filenames to a CloudFile.
        Empty files are left out: they come from failed syncs, so they count as missing and
        a device that still has the image uploads it again.

        Raises if the listing can't be read. An incomplete one would make files look missing,
        and they would be replaced by local ones.
        """
        folder_url = self._get_remote_url(remote_folder)
        headers = {'Depth': '1'}
        response = self.session.request('PROPFIND', folder_url, headers=headers, timeout=REQUEST_TIMEOUT)
        files = {}
        if response.status_code not in [200, 207]:
            if response.status_code == 404:
                return {} # Folder doesn't exist, so it's empty
            if response.status_code == 401:
                raise Exception("Authentication failed (401). Check credentials.")
            raise Exception(f"Failed to list files: {response.status_code}")
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as e:
            raise Exception(f"Could not read the file list from Nextcloud: {e}") from e
        if root.tag != '{DAV:}multistatus':
            raise Exception("Could not read the file list from Nextcloud: unexpected response")

        ns = {'d': 'DAV:'}
        # Each <d:response> represents either the folder itself or a file/subfolder
        for response_elem in root.findall('d:response', ns):
            href = response_elem.findtext('d:href', namespaces=ns)
            if not href:
                continue
            # Skip folders, including the listed folder itself
            if response_elem.find('.//d:resourcetype/d:collection', ns) is not None:
                continue
            # Extract the file name from the URL path
            path = urllib.parse.urlparse(href).path
            # Decode the filename to convert %20 back to spaces
            filename = urllib.parse.unquote(path.rsplit('/', 1)[-1])
            # Folder URLs end in '/', which leaves an empty filename
            if not filename:
                continue
            if not self._is_safe_filename(filename):
                print(f"Skipping remote file with an unsafe name: {filename!r}")
                continue
            size = response_elem.findtext('.//d:getcontentlength', namespaces=ns) or ''
            size = int(size) if size.isdecimal() else None
            if size == 0:
                continue
            try:
                modified = parsedate_to_datetime(response_elem.findtext('.//d:getlastmodified', namespaces=ns)).timestamp()
            except (TypeError, ValueError):
                modified = None
            etag = self._clean_etag(response_elem.findtext('.//d:getetag', namespaces=ns))
            files[filename] = CloudFile(version=etag or str(modified), modified=modified, size=size)
        return files


    def upload_file(self, file_contents, remote_file):
        """
        Upload file contents to Nextcloud.

        Args:
            file_contents (bytes): The content of the file.
            remote_file (str): The remote file path.

        Returns:
            str: The ETag of the new version, or None if the server didn't send it.

        Raises if the upload fails.
        """
        # Sent as a stream so the timeout applies to each chunk. With plain bytes it would
        # limit the whole upload, and large images on slow connections would fail.
        response = self.session.put(self._get_remote_url(remote_file), data=io.BytesIO(file_contents), timeout=REQUEST_TIMEOUT)
        if response.status_code not in [200, 201, 204]:
            raise Exception(f"Failed to upload. Status: {response.status_code}")
        return self._clean_etag(response.headers.get('OC-ETag') or response.headers.get('ETag'))


    def download_file(self, remote_file):
        """
        Download a file from Nextcloud.

        Args:
            remote_file (str): The remote file path.

        Returns:
            bytes: The content, or None if the file doesn't exist. Raises if the download fails.
        """
        response = self.session.get(self._get_remote_url(remote_file), timeout=REQUEST_TIMEOUT)
        if response.status_code == 200:
            return response.content
        if response.status_code == 404:
            return None
        raise Exception(f"Failed to download. Status: {response.status_code}")


    def delete_file(self, remote_file):
        """
        Delete a file from Nextcloud. Raises if that fails, but not if it is already gone.

        Args:
            remote_file (str): The remote file path.
        """
        response = self.session.delete(self._get_remote_url(remote_file), timeout=REQUEST_TIMEOUT)
        if response.status_code not in [200, 204, 404]:
            raise Exception(f"Failed to delete. Status: {response.status_code}")
