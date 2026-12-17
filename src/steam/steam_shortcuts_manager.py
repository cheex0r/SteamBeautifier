import hashlib
import os
import vdf
import zlib

from steam.constants import SHORTCUTS_VDF_PATH
from steam.steam_id import SteamId

def _generate_non_steam_game_appid(exe_path, app_name):
    combined_string = f"{exe_path}{app_name}"
    crc32_value = zlib.crc32(combined_string.encode('utf-8')) & 0xFFFFFFFF
    
    intBytes = [
        (crc32_value >> 24) & 0xFF,
        (crc32_value >> 16) & 0xFF,
        (crc32_value >> 8) & 0xFF,
        crc32_value & 0xFF
    ]
    
    # Reassemble the appid from the bytes
    appid = (
        (intBytes[0] << 24) |
        (intBytes[1] << 16) |
        (intBytes[2] << 8) |
        intBytes[3]
    )
    
    appid = (((appid | 0x80000000) << 32) | 0x02000000) >> 32
    appid_old = (((crc32_value | 0x80000000) << 32) | 0x02000000)
    
    return str(appid), str(appid_old)


def _hash_game_name(game_name):
    return hashlib.sha256(game_name.encode('utf-8')).hexdigest()


def get_shortcuts_vdf_path_from_steamid(steam_dir, steam_id: SteamId):
    return os.path.join(steam_dir, SHORTCUTS_VDF_PATH.format(user_id=steam_id.get_steamid()))


def parse_shortcuts_vdf(steam_dir, steam_id: SteamId):
    file_path = get_shortcuts_vdf_path_from_steamid(steam_dir, steam_id)
    apps_info = {}
    
    try:
        with open(file_path, 'rb') as f:
            content = f.read()
    except FileNotFoundError:
        return {}
    if not content:
        raise ValueError("shortcuts.vdf is empty")
    data = vdf.binary_loads(content)
        
    shortcuts = data.get('shortcuts', {})
    
    for app_id, app_data in shortcuts.items():
        # Steam versions differ in capitalization, such as "appname" and "AppName"
        app_data = {key.lower(): value for key, value in app_data.items()}
        app_name = app_data.get('appname')
        if not app_name:
            continue # Artwork is matched between devices by name
        exe_path = app_data.get('exe', 'Unknown')   
        # Steam names the images after the stored ID (a signed 32-bit number). Files from
        # older versions don't have one, there it is calculated from the path and name.
        if app_data.get('appid'):
            grid_image_id = str(app_data['appid'] & 0xFFFFFFFF)
        else:
            grid_image_id = _generate_non_steam_game_appid(exe_path, app_name)[0]
        app_info = {
            'AppName': app_name,
            'Exe': exe_path,
            'StartDir': app_data.get('startdir', 'Unknown'),
            'LaunchOptions': app_data.get('launchoptions', ''),
            'ShortcutPath': app_data.get('shortcutpath', ''),
            'Icon': app_data.get('icon', ''),
            'Tags': app_data.get('tags', []),
            'AppId': str(app_id),
            'GridImageId': grid_image_id,
            'CloudName': _hash_game_name(app_name)
        }
        apps_info[grid_image_id] = app_info
    
    return apps_info
