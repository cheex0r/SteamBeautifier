from api_proxies.nextcloud_api_proxy import NextcloudApiProxy
from cloud.cloud_file import CloudError, CloudFile
from cloud.constants import NEXTCLOUD_GRID_DIRECTORY, NEXTCLOUD_GRID_NON_STEAM_DIRECTORY, NEXTCLOUD_MANIFEST_PATH


class NextcloudManager:
    """Access to the artwork in Nextcloud. SteamGridSyncManager decides what to transfer."""
    NAME = 'Nextcloud'

    steam_folder = NEXTCLOUD_GRID_DIRECTORY
    shortcut_folder = NEXTCLOUD_GRID_NON_STEAM_DIRECTORY

    def __init__(self, api_proxy: NextcloudApiProxy, base_folder=""):
        """
        Initialize the NextcloudManager.

        Args:
            api_proxy (NextcloudApiProxy): Instance to perform Nextcloud operations.
            base_folder (str): The base folder in Nextcloud. All other paths are relative to it.
        """
        self.api_proxy = api_proxy
        self.base_folder = base_folder.strip('/')


    def _get_full_path(self, path):
        return f"{self.base_folder}/{path}".strip('/')


    @property
    def clock_offset(self):
        """Seconds that the clock of the server is ahead."""
        return self.api_proxy.clock_offset


    def connect(self):
        """Raises if the user name or password is wrong."""
        self.api_proxy.check_user_folder()


    def list_files(self, folder):
        """Returns {file name: CloudFile}. Raises if the folder can't be read."""
        return self.api_proxy.list_files(self._get_full_path(folder))


    def download(self, path):
        try:
            content = self.api_proxy.download_file(self._get_full_path(path))
        except Exception as e:
            raise CloudError(f"Error downloading {path}: {e}") from e
        if content is None:
            raise CloudError(f"{path} was not found")
        return content


    def prepare_upload(self):
        """Create the folders that don't exist yet."""
        for folder in (self.steam_folder, self.shortcut_folder):
            self.api_proxy.ensure_remote_folder(self._get_full_path(folder))


    def upload(self, path, content):
        """Returns the new CloudFile."""
        try:
            return CloudFile(version=self.api_proxy.upload_file(content, self._get_full_path(path)))
        except Exception as e:
            raise CloudError(f"Error uploading {path}: {e}") from e


    def read_manifest(self):
        """Returns None if there is none yet. Raises on other problems."""
        return self.api_proxy.download_file(self._get_full_path(NEXTCLOUD_MANIFEST_PATH))


    def write_manifest(self, content):
        self.upload(NEXTCLOUD_MANIFEST_PATH, content)


    def delete(self, path):
        try:
            self.api_proxy.delete_file(self._get_full_path(path))
        except Exception as e:
            raise CloudError(f"Error deleting {path}: {e}") from e
