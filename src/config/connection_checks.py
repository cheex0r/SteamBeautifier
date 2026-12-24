"""Checks for the settings window. Each returns (True if it worked, a message for the user)."""
import requests

from api_proxies.constants import REQUEST_TIMEOUT
from api_proxies.nextcloud_api_proxy import NextcloudApiProxy

# Without a key, Steam answers this one with 200 too, so an empty key is never sent
STEAM_URL = 'https://api.steampowered.com/ISteamWebAPIUtil/GetSupportedAPIList/v1/'
# Any game does: only how the server answers to the key matters
STEAMGRIDDB_URL = 'https://www.steamgriddb.com/api/v2/games/steam/220'


def check_art_keys(steam_api_key, steamgriddb_api_key):
    steam_worked, steam_message = check_steam_api_key(steam_api_key)
    steamgriddb_worked, steamgriddb_message = check_steamgriddb_api_key(steamgriddb_api_key)
    if steam_worked and steamgriddb_worked:
        return True, "Both keys work."
    return False, ' '.join(message for worked, message in ((steam_worked, steam_message),
                                                           (steamgriddb_worked, steamgriddb_message)) if not worked)


def check_steam_api_key(api_key):
    api_key = api_key.strip()
    if not api_key:
        return False, "The Steam key is missing."
    try:
        response = requests.get(STEAM_URL, params={'key': api_key}, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        # Without the message of the exception: it contains the URL, including the key
        return False, f"Could not reach Steam ({type(e).__name__})."
    return _judge(response.status_code, "Steam")


def check_steamgriddb_api_key(api_key):
    api_key = api_key.strip()
    if not api_key:
        return False, "The SteamGridDB key is missing."
    try:
        response = requests.get(STEAMGRIDDB_URL, headers={'Authorization': f'Bearer {api_key}'}, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        return False, f"Could not reach SteamGridDB ({type(e).__name__})."
    # 404 means that the key was accepted, but the game is gone
    return _judge(200 if response.status_code == 404 else response.status_code, "SteamGridDB")


def check_nextcloud(url, user, password):
    url = url.strip()
    if not (url and user and password):
        return False, "Enter the server address, the user name and the password first."
    if not url.lower().startswith(('https://', 'http://')):
        return False, "The server address has to start with https://"
    try:
        NextcloudApiProxy(url, user, password).check_user_folder()
    except requests.RequestException as e:
        return False, f"Could not reach the server ({type(e).__name__})."
    except Exception as e:
        return False, str(e)
    if url.lower().startswith('http://'):
        return True, "Connected, but without https:// your password is sent unencrypted."
    return True, "Connected."


def _judge(status_code, service):
    if status_code == 200:
        return True, f"The {service} key works."
    if status_code in (401, 403):
        return False, f"{service} rejected its key."
    return False, f"{service} answered with status {status_code}. Try again later."
