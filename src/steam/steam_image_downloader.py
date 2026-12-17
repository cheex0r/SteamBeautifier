import argparse
import os
import time


from api_proxies.steam_api_proxy import get_owned_games, has_600x900_grid_image
from api_proxies.steamgriddb_api_proxy import (
    get_gameid_from_steam_appid,
    get_grid_url_from_gameid,
    get_hero_url_from_gameid, get_logo_url_from_gameid
)
from data.app_data import AppData
from downloader.image_downloader import save_image_as_png
from steam.steam_directory_finder import (
    get_steam_path,
    get_grid_path
)
from steam.steam_id import SteamId
from steam.steam_image_handler import get_artwork_key


CACHE_FILE_NAME = 'games_with_vertical_grids.json'


def format_time_remaining(seconds):
    """Format seconds into human-readable time string."""
    if seconds < 60:
        return f"{int(seconds)}s"
    elif seconds < 3600:
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{minutes}m {secs}s"
    else:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h {minutes}m"


def download_missing_images(steam_api_key, steamgriddb_api_key, steam_id: SteamId, skip_if_exists=True, progress=None, task_id=None, skip_appids=(), skip_images=()):
    """
    Args:
        skip_appids: Games to leave alone, because their custom artwork still has to be downloaded from the cloud.
        skip_images: Names of images that must stay missing, such as "123p" or "123_hero".
    """
    owned_games = get_owned_games(steam_api_key, steam_id)
    steam_path = get_steam_path()
    grid_path = get_grid_path(steam_id)
    steam_grid_path = os.path.join(steam_path, grid_path)
    if not os.path.exists(steam_grid_path):
        os.makedirs(steam_grid_path)
    existing_artwork = get_existing_artwork(steam_grid_path) | set(skip_images)
    steam_games_with_vertical_grid_images = get_steam_games_with_vertical_grids()
    
    if progress and task_id:
        progress.update(task_id, total=len(owned_games), description="[magenta]🎨 Fetching missing art...")

    images_processed = 0
    total_time = 0
    samples = 0

    for game in owned_games:
        appid = str(game['appid'])
        
        # Track download time for estimation (first 5 images to warm up)
        if progress and task_id and images_processed > 0 and samples >= 5:
            avg_time_per_image = total_time / samples
            remaining = len(owned_games) - images_processed
            est_remaining = avg_time_per_image * remaining
            progress.update(task_id, 
                          description=f"[magenta]🎨 Fetching missing art... ~{format_time_remaining(est_remaining)} remaining")
        
        start_time = time.time()
        if appid not in skip_appids:
            download_missing_images_for_game(steamgriddb_api_key,
                                             appid,
                                             steam_grid_path,
                                             existing_artwork,
                                             steam_games_with_vertical_grid_images,
                                             skip_if_exists)
        elapsed = time.time() - start_time
        
        # Track timing for estimation (skip first 5 to warm up)
        if images_processed >= 5:
            total_time += elapsed
            samples += 1
        images_processed += 1
        
        if progress and task_id:
            progress.update(task_id, advance=1)
    
    save_steam_games_with_vertical_grids(steam_games_with_vertical_grid_images)


def get_existing_artwork(path):
    """Returns the names of the images in the folder, without extension, such as "123p" and "123_hero"."""
    existing_artwork = set()
    with os.scandir(path) as it:
        for entry in it:
            key = get_artwork_key(entry.name)
            if key and key[1] == 'image' and entry.is_file() and entry.stat().st_size > 0:
                existing_artwork.add(key[0])
    return existing_artwork


def get_steam_games_with_vertical_grids():
    return AppData.read_json_from_file(CACHE_FILE_NAME, set)


def save_steam_games_with_vertical_grids(games):
    AppData.save_json_to_file(CACHE_FILE_NAME, games, list)


def download_missing_images_for_game(steamgriddb_api_key,
                                     appid, steam_grid_path,
                                     existing_artwork,
                                     steam_games_with_vertical_grid_images,
                                     skip_if_exists=True):
    # TODO: ivestigate why VRX_Player_Steam_Edition causes issues appid: 844880
    if appid == '844880':
        return
    try:
        if skip_if_exists and f'{appid}p' in existing_artwork:
            return
        if appid in steam_games_with_vertical_grid_images or has_600x900_grid_image(appid):
            steam_games_with_vertical_grid_images.add(appid)
            return
        time.sleep(0.1)
        game_id = get_gameid_from_steam_appid(steamgriddb_api_key, appid)
        if game_id is None:
            return
        # Check each image: the user may have set only some of them
        for name, get_image in ((f'{appid}p', get_vertical_image),
                                (appid, get_horizontal_image),
                                (f'{appid}_hero', get_hero_image),
                                (f'{appid}_logo', get_logo_image)):
            if not (skip_if_exists and name in existing_artwork):
                get_image(steamgriddb_api_key, game_id, steam_grid_path, appid, overwrite=not skip_if_exists)
    except Exception as e:
        pass
        # print(f"An exception occurred getting images for Steam AppId {appid}: {e}")


def get_logo_image(steamgriddb_api_key, gameid, steam_grid_path, appid, overwrite=True):
    url = get_logo_url_from_gameid(steamgriddb_api_key, gameid)
    filename = str(appid) + "_logo.png"
    download_image(url, steam_grid_path, filename, overwrite)


def get_hero_image(steamgriddb_api_key, gameid, steam_grid_path, appid, overwrite=True):
    url = get_hero_url_from_gameid(steamgriddb_api_key, gameid)
    filename = str(appid) + "_hero.png"
    download_image(url, steam_grid_path, filename, overwrite)


def get_horizontal_image(steamgriddb_api_key, gameid, steam_grid_path, appid, overwrite=True):
    url = get_grid_url_from_gameid(steamgriddb_api_key, gameid, dimensions='920x430,460x215')
    filename = str(appid) + ".png"
    download_image(url, steam_grid_path, filename, overwrite)


def get_vertical_image(steamgriddb_api_key, gameid, steam_grid_path, appid, overwrite=True):
    url = get_grid_url_from_gameid(steamgriddb_api_key, gameid)
    filename = str(appid) + "p.png"
    download_image(url, steam_grid_path, filename, overwrite)


def download_image(url, steam_grid_path, image_name, overwrite=True):
    full_filepath = os.path.join(steam_grid_path, image_name)
    save_image_as_png(url, full_filepath, overwrite)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Download ')
    parser.add_argument('--steam_api_key', type=str, default=None)
    parser.add_argument('--steamgriddb_api_key', type=str)
    parser.add_argument('--steam_id64', type=int)
    parser.add_argument('--steam_app_id', type=int, default=None)
    parser.add_argument('--skip_if_exists', type=bool, default=True)

    args = parser.parse_args()

    steam_id = SteamId(steamid64=args.steam_id64)

    skip_if_exists=False
    if args.skip_if_exists is not None:
        skip_if_exists=True
    if args.steam_api_key is not None:
        download_missing_images(args.steam_api_key, args.steamgriddb_api_key, steam_id, args.skip_if_exists)
    if args.steam_app_id is not None:
        download_missing_images_for_game(args.steamgriddb_api_key, steam_id, args.steam_app_id, args.skip_if_exists)
