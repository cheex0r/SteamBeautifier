import sys

import updater
from filemanagers.config_file_manager import ConfigFileManager
from version import __version__

def main():
    if '--version' in sys.argv[1:]:  # The updater checks with this whether a new version works
        print(__version__)
        return

    config_file_manager = ConfigFileManager()
    # Always launch GUI for this entry point
    config = config_file_manager.edit_preferences(use_gui=True)
    if config and updater.is_supported():
        updater.remember_setting(bool(config.get('auto_update')))

if __name__ == "__main__":
    main()
