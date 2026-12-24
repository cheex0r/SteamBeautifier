import contextlib
import os
import sys

import updater
from filemanagers.config_file_manager import ConfigFileManager
from version import __version__

def main():
    if '--version' in sys.argv[1:]:  # The updater checks with this whether a new version works
        print(__version__)
        return

    config_file_manager = ConfigFileManager()
    main_app = updater.get_main_app()
    # The window, unless --cli asks for the questions in the terminal
    config = config_file_manager.edit_preferences(use_gui='--cli' not in sys.argv[1:],
                                                  can_run=bool(main_app) and _has_terminal())
    if config and updater.is_supported():
        updater.remember_setting(bool(config.get('auto_update')))
    if config and config_file_manager.run_requested is True:
        try:
            updater.start_main_app(main_app)
        except OSError as e:
            print(f"\nYour settings are saved, but Steam Beautifier could not be started ({e}). Please start it yourself.")
            if os.name != 'nt':
                print(f"If it isn't allowed to run yet: chmod +x \"{main_app[0]}\"")
            # A terminal that was opened for this app closes with it, before anyone can read this
            with contextlib.suppress(EOFError):
                input("\nPress Enter to close.")


def _has_terminal():
    """
    Steam Beautifier shows its progress in the terminal of this app. On Windows there always is one. Elsewhere this app
    may have been started from a file manager, and nobody would see what Steam Beautifier does or why it failed.
    """
    return os.name == 'nt' or (sys.stdout is not None and sys.stdout.isatty())

if __name__ == "__main__":
    main()
