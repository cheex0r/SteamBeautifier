import os
import argparse
import sys

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from filemanagers.config_file_manager import ConfigFileManager
from api_proxies.nextcloud_api_proxy import NextcloudApiProxy
from cloud.cloud_file import CloudError
from cloud.constants import NEXTCLOUD_GRID_DIRECTORY, NEXTCLOUD_GRID_NON_STEAM_DIRECTORY
from cloud.nextcloud_manager import NextcloudManager
from steam.steam_image_handler import get_artwork_key
from steam.steam_directory_finder import get_steam_ids
from steam.steam_id import parse_steam_ids

def cleanup_remote_duplicates(manager, remote_folder, dry_run=False):
    print(f"\nScanning remote folder: {remote_folder}")
    files_map = {name: file.modified for name, file in manager.list_files(remote_folder).items()}
    
    groups = {}
    for filename, mtime in files_map.items():
        key = get_artwork_key(filename)
        if key is None or key[1] != 'image' or mtime is None: continue
        if key not in groups: groups[key] = []
        groups[key].append((filename, mtime))

    for key, duplicates in groups.items():
        if len(duplicates) > 1:
            print(f"Found duplicates for {key}: {[d[0] for d in duplicates]}")
            # Sort by mtime (newest first)
            duplicates.sort(key=lambda x: x[1], reverse=True)
            keep = duplicates[0]
            remove = duplicates[1:]
            
            print(f"  -> Keeping: {keep[0]} (mtime: {keep[1]})")
            for r in remove:
                print(f"  -> Deleting: {r[0]} (mtime: {r[1]})")
                if not dry_run:
                    try:
                        manager.delete(f"{remote_folder}/{r[0]}")
                    except CloudError as e:
                        print(e)

def main():
    parser = argparse.ArgumentParser(description="Cleanup duplicate images (conflicting extensions)")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without deleting")
    args = parser.parse_args()

    config_manager = ConfigFileManager()
    config = config_manager.load_or_create_preferences()

    if not config or not config.get('nextcloud_url'):
        print("Nextcloud not configured.")
        return

    print("Connecting to Nextcloud...")
    
    setting = (config.get('steam_id') or '*').strip()
    if setting == '*':
        steam_ids = get_steam_ids()
    else:
        steam_ids, invalid = parse_steam_ids(setting)
        for part in invalid:
            print(f"Skipping invalid Steam ID: {part}")

    for steam_id in steam_ids:
        print(f"\nProcessing Steam ID: {steam_id.get_steamid()}")
        
        # The same folder that main.py uses. The grid folder on this device is cleaned up by every sync, which
        # knows which image was chosen last and keeps copies of the others.
        cloud_base = config.get('nextcloud_base_folder', 'SteamBeautifier')
        cloud_folder = f"{cloud_base}/{steam_id.get_steamid()}"
        api_proxy = NextcloudApiProxy(config['nextcloud_url'], config['nextcloud_user'], config['nextcloud_password'])
        manager = NextcloudManager(api_proxy, cloud_folder)
        
        cleanup_remote_duplicates(manager, NEXTCLOUD_GRID_DIRECTORY, args.dry_run)
        cleanup_remote_duplicates(manager, NEXTCLOUD_GRID_NON_STEAM_DIRECTORY, args.dry_run)

if __name__ == "__main__":
    main()
