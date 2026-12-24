import datetime
import dropbox
import hashlib
import requests


from api_proxies.clock import get_clock_offset
from api_proxies.constants import REQUEST_TIMEOUT
from cloud.cloud_file import CloudError, CloudFile
from cloud.constants import (
    DROPBOX_GRID_DIRECTORY,
    DROPBOX_GRID_NON_STEAM_DIRECTORY,
    DROPBOX_MANIFEST_PATH,
)
from steam.steam_id import SteamId


# Dropbox content hash of an empty file, which is left over from a failed sync
EMPTY_CONTENT_HASH = hashlib.sha256().hexdigest()

# Problems with a single file
FILE_ERRORS = (dropbox.exceptions.DropboxException, requests.RequestException)


class DropboxManager:
    """Access to the files in Dropbox. SteamGridSyncManager decides what to transfer."""
    NAME = 'Dropbox'

    def __init__(self, app_key, app_secret, refresh_token, steam_id: SteamId):
        self.app_key = app_key
        self.app_secret = app_secret
        self.refresh_token = refresh_token
        self.access_token = None
        self.clock_offset = 0  # Seconds that the clock of the server is ahead

        self.steam_folder = DROPBOX_GRID_DIRECTORY.format(user_id=steam_id.get_steamid())
        self.shortcut_folder = DROPBOX_GRID_NON_STEAM_DIRECTORY.format(user_id=steam_id.get_steamid())
        self.manifest_path = DROPBOX_MANIFEST_PATH.format(user_id=steam_id.get_steamid())


    def connect(self):
        """Raises if signing in fails, so a sync never continues halfway."""
        self.access_token = self._get_access_token()


    def list_files(self, folder):
        """Returns {file name: CloudFile}. Raises if the folder can't be read."""
        files = {}
        for metadata in self._list_folder(folder):
            # Empty files come from failed syncs. Leaving them out lets a device that still
            # has the image upload it again.
            if metadata.content_hash == EMPTY_CONTENT_HASH:
                continue
            uploaded = metadata.server_modified.replace(tzinfo=datetime.timezone.utc).timestamp()
            files[metadata.name] = CloudFile(version=metadata.content_hash, modified=uploaded, hash=metadata.content_hash)
        return files


    def download(self, path):
        try:
            _, response = self._client().files_download(path=path)
            return response.content
        except FILE_ERRORS as e:
            raise CloudError(f"Error downloading {path}: {e}") from e


    def prepare_upload(self):
        pass  # Dropbox creates missing folders


    def upload(self, path, content):
        """Returns the new CloudFile."""
        try:
            metadata = self._client().files_upload(content, path, mode=dropbox.files.WriteMode('overwrite'))
        except FILE_ERRORS as e:
            raise CloudError(f"Error uploading {path}: {e}") from e
        return CloudFile(version=metadata.content_hash)


    def delete(self, path):
        try:
            self._client().files_delete_v2(path)
        except FILE_ERRORS as e:
            raise CloudError(f"Error deleting {path}: {e}") from e


    def read_manifest(self):
        """Returns None if there is none yet. Raises on other problems."""
        try:
            _, response = self._client().files_download(path=self.manifest_path)
        except dropbox.exceptions.ApiError as e:
            if isinstance(e.error, dropbox.files.DownloadError) and e.error.is_path() and e.error.get_path().is_not_found():
                return None
            raise
        return response.content


    def write_manifest(self, content):
        self.upload(self.manifest_path, content)


    def _client(self):
        return dropbox.Dropbox(self.access_token)


    def _list_folder(self, folder):
        """Returns the metadata of all files in the folder, handling pagination."""
        client = self._client()
        try:
            result = client.files_list_folder(folder)
        except dropbox.exceptions.ApiError as e:
            # The folder doesn't exist before the first upload
            if isinstance(e.error, dropbox.files.ListFolderError) and e.error.is_path() and e.error.get_path().is_not_found():
                return []
            raise
        entries = list(result.entries)
        while result.has_more:
            result = client.files_list_folder_continue(result.cursor)
            entries.extend(result.entries)
        return [entry for entry in entries if isinstance(entry, dropbox.files.FileMetadata)]


    def _get_access_token(self):
        url = "https://api.dropbox.com/oauth2/token"
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
            "client_id": self.app_key,
            "client_secret": self.app_secret,
        }

        try:
            response = requests.post(url, data=data, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            raise RuntimeError(f"Could not reach Dropbox ({type(e).__name__})") from e

        if response.status_code == 200:
            self.clock_offset = get_clock_offset(response, self.clock_offset)
            return response.json()['access_token']
        raise RuntimeError(f"Dropbox sign-in failed: {response.text}")
