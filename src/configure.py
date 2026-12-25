import contextlib
import os
import sys
import traceback

import console_window
import updater
from filemanagers.config_file_manager import ConfigFileManager
from version import __version__

def main():
    if '--version' in sys.argv[1:]:  # The updater checks with this whether a new version works
        print(__version__)
        return

    try:
        _edit_settings()
    except Exception:
        if not console_window.is_hidden():
            raise  # The terminal shows it
        # Nobody would see why the window is gone, or that nothing was saved
        console_window.show()
        traceback.print_exc()
        with contextlib.suppress(EOFError):
            input("\nThe settings stopped because of this error. Press Enter to close.")
        sys.exit(1)


def _edit_settings():
    config_file_manager = ConfigFileManager()
    main_app = updater.get_main_app()
    # The window, unless --cli asks for the questions in the terminal
    use_gui = '--cli' not in sys.argv[1:]
    if not use_gui:
        console_window.show()  # A shortcut with --cli has no terminal, so the console of this app was hidden
    config = config_file_manager.edit_preferences(use_gui=use_gui, can_run=bool(main_app) and _has_terminal())
    if config and updater.is_supported():
        updater.remember_setting(bool(config.get('auto_update')))
    if config and config_file_manager.run_requested is True:
        try:
            updater.start_main_app(main_app)
        except OSError as e:
            console_window.show()
            print(f"\nYour settings are saved, but Steam Beautifier could not be started ({e}). Please start it yourself.")
            if os.name != 'nt':
                print(f"If it isn't allowed to run yet: chmod +x \"{main_app[0]}\"")
            # A terminal that was opened for this app closes with it, before anyone can read this
            with contextlib.suppress(EOFError):
                input("\nPress Enter to close.")


def _has_terminal():
    """
    Steam Beautifier shows its progress in the terminal of this app. On Windows there always is one, or Steam Beautifier
    gets its own, see updater.start_main_app. Elsewhere this app may have been started from a file manager, and nobody
    would see what Steam Beautifier does or why it failed.
    """
    return os.name == 'nt' or (sys.stdout is not None and sys.stdout.isatty())

if __name__ == "__main__":
    main()
