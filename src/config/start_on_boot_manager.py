import os
import sys
if os.name == 'nt':  # Windows
    import winshell


def start_on_boot(start_on_boot=True):
    if os.name == 'nt':  # Windows
        _start_on_boot_windows(start_on_boot)
    elif start_on_boot and not os.path.exists(_get_linux_service_path()):
        print("'Start on boot' only works on Windows. On Linux, run install_steambeautifier_linux.sh from the source code instead.")


def _get_linux_service_path():
    """Where install_steambeautifier_linux.sh puts the service."""
    config_home = os.getenv('XDG_CONFIG_HOME') or os.path.join(os.path.expanduser('~'), '.config')
    return os.path.join(config_home, 'systemd', 'user', 'steambeautifier.service')


def _start_on_boot_windows(start_on_boot):
    startup_path = os.path.join(os.getenv('APPDATA'), 'Microsoft\\Windows\\Start Menu\\Programs\\Startup')
    shortcut_path = os.path.join(startup_path, "SteamBeautifier.lnk")
    if start_on_boot:
        _set_start_on_boot_windows(shortcut_path)
    else:
        _delete_windows_startup_lnk(shortcut_path)


def _set_start_on_boot_windows(shortcut_path):
    if getattr(sys, 'frozen', False):  # The packaged app
        _create_windows_startup_lnk(shortcut_path, sys.executable)
    else:
        project_folder = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        script_path = os.path.join(project_folder, 'src', 'main.py')
        _create_windows_startup_lnk(shortcut_path, sys.executable, f'"{script_path}"', project_folder)


def _create_windows_startup_lnk(shortcut_path, target, arguments='', working_directory=''):
    shortcut = winshell.shortcut(shortcut_path)
    shortcut.path = target
    shortcut.arguments = arguments
    shortcut.working_directory = working_directory
    shortcut.description = "Shortcut to launch Steam Beautifier"
    shortcut.write()


def _delete_windows_startup_lnk(shortcut_path):
    if os.path.exists(shortcut_path):
        os.remove(shortcut_path)
