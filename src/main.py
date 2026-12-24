import contextlib
import math
import os
import subprocess
import sys
import threading
import traceback

import requests

import updater
from filemanagers.config_file_manager import ConfigFileManager
from config.start_on_boot_manager import start_on_boot
from steam.launch_steam import launch_steam
from steam.steam_directory_finder import get_grid_path, get_steam_ids
from steam.steam_image_downloader import download_missing_images, get_steam_games_with_vertical_grids
from steam.steam_remove_whats_new import remove_whats_new
from steam.steam_shortcuts_manager import parse_shortcuts_vdf
from steam.steam_id import SteamId, parse_steam_ids
from steam.steam_image_handler import get_appid_from_artwork_key
from steam.steam_directory_finder import get_steam_path
from filemanagers.device_state_file_manager import DeviceStateFileManager

from api_proxies.nextcloud_api_proxy import NextcloudApiProxy
from api_proxies.steam_api_proxy import SteamApiError
from cloud.dropbox_manager import DropboxManager
from cloud.nextcloud_manager import NextcloudManager
from cloud.device_state import DeviceState
from cloud.steam_grid_sync_manager import SteamGridSyncManager

from rich.console import Console
from rich.markup import escape
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TimeRemainingColumn
from rich.panel import Panel
from rich.text import Text
from version import __version__

HEADER = r"""
 ____    __                                                             
/\  _`\ /\ \__                                                          
\ \,\L\_\ \ ,_\    __     __      ___ ___                               
 \/_\__ \\ \ \/  /'__`\ /'__`\  /' __` __`\                             
   /\ \L\ \ \ \_/\  __//\ \L\.\_/\ \/\ \/\ \                            
   \ `\____\ \__\ \____\ \__/.\_\ \_\ \_\ \_\                           
    \/_____/\/__/\/____/\/__/\/_/\/_/\/_/\/_/                           
                                                                        
                                                                        
 ____                              __           ___                     
/\  _`\                           /\ \__  __  /'___\ __                 
\ \ \L\ \     __     __     __  __\ \ ,_\/\_\/\ \__//\_\     __   _ __  
 \ \  _ <'  /'__`\ /'__`\  /\ \/\ \\ \ \/\/\ \ \ ,__\/\ \  /'__`\/\`'__\
  \ \ \L\ \/\  __//\ \L\.\_\ \ \_\ \\ \ \_\ \ \ \ \_/\ \ \/\  __/\ \ \/ 
   \ \____/\ \____\ \__/.\_\\ \____/ \ \__\\ \_\ \_\  \ \_\ \____\\ \_\ 
    \/___/  \/____/\/__/\/_/ \/___/   \/__/ \/_/\/_/   \/_/\/____/ \/_/                                                        
"""

# Steam starts after the first check for updates, so these are short (in seconds). The end of the run has time for the rest
QUICK_TIMEOUT = (3, 5)  # To connect and to answer
CHECK_LIMIT = 8  # For the whole check
DOWNLOAD_LIMIT = 30

console = Console()

def main():
    if '--version' in sys.argv[1:]:  # The updater checks with this whether a new version works
        print(__version__)
        return

    if updater.is_packaged():
        updater.remove_old_files()
    try:
        _run()
    except Exception:
        if not updater.is_supported() or not updater.was_enabled():
            raise
        # Every start may end like this, also before the usual check. A newer version could be the only way out
        traceback.print_exc()
        try:
            release = updater.find_update()
            if release:
                print(f"Updating to {release['tag_name']}...")
                updater.install_update(release)
                sys.exit(updater.restart(release))
        except Exception as e:
            print(f"Could not update: {e}")
        sys.exit(1)


def _run():
    console.print(Panel(Text(HEADER, justify="left", style="bold cyan"), title="Welcome", subtitle=_get_version()))
    check_again = False
    
    with _create_progress() as progress:
        
        setup_task = progress.add_task("[green]Loading configuration...", total=None)
        
        config_file_manager = ConfigFileManager()
        config = config_file_manager.load_or_create_preferences()

        if not config:
            progress.console.print("[yellow]Configuration not found. Launching setup...[/yellow]")
            # Command-line prompts need the display to themselves: each redraw erases typed text
            progress.stop()
            config = config_file_manager.edit_preferences(use_gui=True)
            progress.start()

            if not config:
                progress.console.print("[red]Setup cancelled. Exiting.[/red]")
                return

        if updater.is_supported():
            updater.remember_setting(bool(config.get('auto_update')))
        if config.get('auto_update'):
            try:
                release = _install_update(progress, is_quick=True)
                if release:
                    progress.update(setup_task, visible=False)
                    progress.stop()
                    sys.exit(updater.restart(release))
            except requests.RequestException:
                check_again = True  # The network is slow, or not ready yet, as often when the device starts
            except updater.NotRestoredError as e:
                # Loading more modules would fail now, so do only what matters most
                progress.console.print(f"[red]Could not update: {escape(str(e))}[/red]")
                if config['launch']:
                    launch_steam(config['bigpicture'])
                sys.exit(1)
            except updater.UpdateError as e:
                # The previous version is back, so go on with it
                progress.console.print(f"[yellow]Could not update: {escape(str(e))}[/yellow]")
                progress.update(setup_task, visible=True)
                progress.start()

        try:
            start_on_boot(config.get('start_on_boot', False))
        except Exception as e:
            progress.console.print(f"[red]Could not change whether the app starts with your computer: {escape(str(e))}[/red]")
        
        if config['remove_whats_new']:
            progress.update(setup_task, description="[green]Removing 'What's New' section...")
            if remove_whats_new():
                progress.console.print("[green]✔ 'What's New' section removed[/green]")
            else:
                progress.console.print("[yellow]Could not remove the 'What's New' section[/yellow]")

        if config['launch']:
            launch_task = progress.add_task("[yellow]Launching Steam...", total=None)
            launch_steam(config['bigpicture'])
            progress.update(launch_task, total=100, completed=100)
        
        progress.update(setup_task, total=100, completed=100, visible=False)

        steam_path = get_steam_path()
        if not steam_path:
            progress.console.print("[red]Steam installation not found. Nothing was synced.[/red]")
            progress.stop()
            if check_again:
                _update_at_the_end()
            return

        succeeded = True
        steam_id64s = (config.get('steam_id') or '*').strip()
        if steam_id64s == '*':
            steam_ids = get_steam_ids()
        else:
            steam_ids, invalid = parse_steam_ids(steam_id64s)
            for part in invalid:
                progress.console.print(f"[red]'{escape(part)}' is not a valid SteamID64 (17 digits). Please correct it in the configuration.[/red]")
                succeeded = False

        for steam_id in steam_ids: 
            user_task = progress.add_task(f"[bold blue]Processing User: {steam_id.get_steamid()}", total=None)
            try:
                succeeded &= _run_task_for_user(config, steam_path, steam_id, progress)
            except Exception as e:
                # The other users can still be synced
                progress.console.print(f"[red]Unexpected error ({type(e).__name__}): {escape(str(e))}[/red]")
                succeeded = False
            progress.update(user_task, completed=100) # Keep visible so we know which user was processed



    if succeeded:
        console.print("[bold green]All tasks completed successfully![/bold green]")
    else:
        console.print("[bold yellow]Finished, but some tasks failed. See the messages above.[/bold yellow]")

    if check_again:
        _update_at_the_end()


def _update_at_the_end():
    """Do nothing after this, see updater.install_update."""
    try:
        with _create_progress() as progress:
            _install_update(progress)
    except requests.RequestException as e:
        console.print(f"[yellow]Could not check for updates ({type(e).__name__}). Trying again next time.[/yellow]")


def _get_version():
    if not updater.is_packaged():
        # The source code has no version number of its own
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            return subprocess.run(['git', 'describe', '--tags', '--always'], cwd=os.path.dirname(os.path.abspath(__file__)),
                                  capture_output=True, text=True, timeout=5, check=True).stdout.strip()
    return f"v{__version__}"


def _create_progress():
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeRemainingColumn(),
        console=console
    )


def _find_update_quickly():
    """The timeout of requests doesn't include looking up the name of the server, which can take long without a network."""
    results = []

    def find():
        try:
            results.append((updater.find_update(QUICK_TIMEOUT), None))
        except Exception as e:
            results.append((None, e))

    thread = threading.Thread(target=find, daemon=True)
    thread.start()
    thread.join(CHECK_LIMIT)
    if not results:
        raise requests.Timeout("GitHub doesn't answer")
    release, error = results[0]
    if error:
        raise error
    return release


def _install_update(progress, is_quick=False):
    """
    Returns the release if a newer version was installed, otherwise None. It is used from the next start on.
    Raises requests.RequestException if GitHub can't be reached or, with is_quick, if it takes too long.
    Other problems are only shown.
    """
    if not updater.is_supported():
        progress.console.print("[yellow]Automatic updates only work with the executables from a release, not with the source code or your own builds.[/yellow]")
        return None
    task = progress.add_task("[green]Checking for updates...", total=None)
    try:
        release = _find_update_quickly() if is_quick else updater.find_update()
        if not release:
            return None
        progress.update(task, description=f"[green]Updating to {escape(release['tag_name'])}...")
        updater.install_update(release, lambda completed, total: progress.update(task, completed=completed, total=total),
                               DOWNLOAD_LIMIT if is_quick else math.inf)
        # Only plain characters: where the output can't show a symbol, this would fail after the update
        progress.console.print(f"[green]Updated to {escape(release['tag_name'])}[/green]")
        return release
    except requests.RequestException:
        raise
    except Exception as e:
        # The current version still works
        progress.console.print(f"[yellow]Could not update: {escape(str(e))}[/yellow]")
        return None
    finally:
        progress.remove_task(task)


def _finish_step(progress, task_id, title, manager=None):
    """Show a step as finished. Returns False if some of its files failed."""
    # Ensure bar looks complete even if 0 files
    for task in progress.tasks:
        if task.id == task_id and not task.total:
            progress.update(task_id, total=1, completed=1)
    if manager and manager.had_errors:
        progress.update(task_id, description=f"[yellow]☁️  {title} finished, but some files failed")
        return False
    progress.update(task_id, description=f"[green]☁️  {title} complete")
    return True


def _fail_step(progress, task_id, title, error):
    progress.console.print(f"[red]{title} error: {escape(str(error))}[/red]")
    progress.update(task_id, description=f"[red]☁️  {title} failed")


def _run_task_for_user(config, steam_path, steam_id: SteamId, progress):
    """Returns True if every task succeeded."""
    local_grid_file_path = get_grid_path(steam_id)
    try:
        non_steam_games = parse_shortcuts_vdf(steam_path, steam_id)
    except Exception as e:
        # Don't go on without them: the sync would forget everything it knows about their artwork
        progress.console.print("[red]Could not read your non-Steam games, so nothing was synced. Steam may be saving them "
                               f"right now, so please try again. ({type(e).__name__}: {escape(str(e))})[/red]")
        return False

    file_manager = DeviceStateFileManager(steam_id)
    clouds, has_incomplete_settings = _get_clouds(config, steam_id, progress.console)
    sync = SteamGridSyncManager(clouds, non_steam_games, DeviceState(file_manager), file_manager.get_backup_folder(),
                               get_steam_games_with_vertical_grids())
    if has_incomplete_settings:
        sync.mark_unavailable(DropboxManager.NAME)

    # 1. Cloud Download (Sync Down)
    succeeded = _run_sync_step(progress, sync, sync.pull, "Download", local_grid_file_path)

    # 2. Fetch Missing Art (SteamGridDB)
    if config['download-images'] and sync.unavailable:
        progress.console.print("[yellow]Skipping the download of missing art: your own artwork in the cloud couldn't be checked first.[/yellow]")
    elif config['download-images']:
        img_task = progress.add_task("[magenta]🎨 Fetching missing art...", total=None)
        try:
            download_missing_images(config['steam_api_key'],
                                    config['steamgriddb_api_key'],
                                    steam_id,
                                    progress=progress,
                                    task_id=img_task,
                                    skip_appids={get_appid_from_artwork_key(key) for key in sync.failed_artwork},
                                    skip_images={name for name, kind in sync.get_known_artwork() if kind == 'image'})
            _finish_step(progress, img_task, "Art: Download")
        except (SteamApiError, OSError) as e:
            _fail_step(progress, img_task, "Art: Download", e)
            succeeded = False
        except Exception as e:
            _fail_step(progress, img_task, "Art: Download", f"unexpected {type(e).__name__}")
            succeeded = False

    # 3. Cloud Upload (Sync Up)
    succeeded &= _run_sync_step(progress, sync, sync.push, "Upload", local_grid_file_path)
    if sync.backups:
        progress.console.print(f"[yellow]Kept copies of {len(sync.backups)} images that were replaced or removed "
                               f"in {escape(os.path.dirname(sync.backups[0]))}[/yellow]")
    return succeeded and not sync.unavailable


def _run_sync_step(progress, sync, step, title, local_folder):
    if not sync.catalogs:
        step(local_folder)  # Only notes what happened on this device
        return not sync.had_errors
    title = f"{' + '.join(catalog.cloud.NAME for catalog in sync.catalogs)}: {title}"
    task = progress.add_task(f"[cyan]☁️  {title}...", total=None)
    try:
        step(local_folder, progress=progress, task_id=task)
        if not sync.catalogs:
            _fail_step(progress, task, title, "No cloud could be reached")
            return False
        return _finish_step(progress, task, title, sync)
    except Exception as e:
        _fail_step(progress, task, title, e)
        return False


def _get_clouds(config, steam_id, console):
    """Returns (the clouds that are switched on, True if the settings of one are incomplete)."""
    clouds = []
    # Configs saved before 'nextcloud_sync' was added only have the URL
    if config.get('nextcloud_sync', True) and config.get('nextcloud_url'):
        if not config['nextcloud_url'].strip().lower().startswith('https://'):
            console.print("[yellow]Warning: the Nextcloud URL doesn't use https://, so your password is sent unencrypted.[/yellow]")
        cloud_folder = f"{config.get('nextcloud_base_folder', 'SteamBeautifier')}/{steam_id.get_steamid()}"
        api_proxy = NextcloudApiProxy(config['nextcloud_url'], config['nextcloud_user'], config['nextcloud_password'])
        clouds.append(NextcloudManager(api_proxy, cloud_folder))
    if config['dropbox_sync']:
        dropbox = _get_dropbox_manager(config, steam_id, console)
        if not dropbox:
            return clouds, True
        clouds.append(dropbox)
    return clouds, False


def _get_dropbox_manager(config, steam_id, console):
    try:
        return DropboxManager(
            app_key=config['dropbox_app_key'],
            app_secret=config['dropbox_app_secret'],
            refresh_token=config['dropbox_refresh_token'],
            steam_id=steam_id
        )
    except KeyError as e:
        console.print(f"[red]Error reading Dropbox values even though 'dropbox_sync' is true: {e}. Please run the configuration setup.[/red]")
        return None


if __name__ == "__main__":
    main()

