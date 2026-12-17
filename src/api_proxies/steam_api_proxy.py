import argparse
import pprint
import requests
from api_proxies.constants import REQUEST_TIMEOUT
from steam.steam_id import SteamId

class SteamApiError(Exception):
    """The list of owned games could not be fetched. The message is safe to show to the user."""


def get_owned_games(api_key, steam_id: SteamId):
    url = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v0001/"
    params = {
        'key': api_key,
        'steamid': steam_id.get_steamid64(),
        'include_appinfo': 'true'
    }
    try:
        owned_games = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        # Leave out the original exception: its message contains the URL, including the API key
        raise SteamApiError(f"Could not reach the Steam API ({type(e).__name__}).") from None
    if owned_games.status_code in (401, 403):
        raise SteamApiError("Steam rejected the API key. Please check it in the configuration.")
    try:
        response_data = owned_games.json().get('response', {})
    except ValueError:
        raise SteamApiError(f"Unexpected response from the Steam API (status {owned_games.status_code}).") from None
    if 'games' in response_data:
        return response_data['games']
    else:
        print(f"No games found or an error for user {steam_id.get_steamid64()}.")
        return []

def has_600x900_grid_image(app_id):
    # Steam API endpoint for getting app details
    url = f"https://steamcdn-a.akamaihd.net/steam/apps/{app_id}/library_600x900.jpg"

    try:
        # HEAD checks that the image exists without downloading it
        response = requests.head(url, allow_redirects=True, timeout=REQUEST_TIMEOUT)

        # Check if the request was successful and the app data is available
        if response.status_code == 200:
             return True
              
    except Exception as e:
        print(f"An error occurred fetching steam library image from steamcdn-a: {e}")
        return False
    return False

def get_games_without_600x900_grid_image(api_key, steam_id: SteamId):
    owned_games_json = get_owned_games(api_key, steam_id)
    games_without_600x900_image = set()

    for game in owned_games_json:
        has_grid_image = has_600x900_grid_image(game['appid'])
        if not has_grid_image:
            games_without_600x900_image.add(game['appid'])
    
    return games_without_600x900_image

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Check for Steam games without 600x900 grid images.')
    parser.add_argument('--api_key', type=str, help='Your Steam API key')
    parser.add_argument('--steam_id', type=str, help='Your Steam ID')

    args = parser.parse_args()

    steam_id = SteamId(steamid64=args.steam_id)
    games = get_games_without_600x900_grid_image(args.api_key, steam_id)

    print("Games without a 600x900 grid image:")
    for game in games:
        pprint(game.json())
