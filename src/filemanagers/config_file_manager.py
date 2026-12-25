import os
import json
import sys

import console_window
from config.config_prompt_cli import ConfigPromptCli
from filemanagers.file_manager_base import FileManagerBase


class ConfigFileManager(FileManagerBase):
    ENCRYPTED_FIELDS = [
        'steam_api_key',
        'steamgriddb_api_key',
        'dropbox_app_key',
        'dropbox_app_secret',
        'dropbox_refresh_token',
        'nextcloud_password',
    ]
    FILE_NAME = 'config.json'

    def __init__(self):
        super().__init__(filename=self.FILE_NAME, encryption_fields=self.ENCRYPTED_FIELDS)
        self.run_requested = False  # True if the user saved with "Save and run now"


    def load_or_create_preferences(self):
        config = super().load_file()
        if not config:
            return None
        # Configs saved before this option existed sync whenever there is a URL
        if config.get('nextcloud_url'):
            config.setdefault('nextcloud_sync', True)
        return config


    def edit_preferences(self, use_gui=True, can_run=False):
        """can_run lets the window offer "Save and run now". Afterwards, run_requested says whether the user chose it."""
        self.run_requested = False
        current_config = self.load_or_create_preferences()
        schema = self._get_config_schema()

        root = self._create_window() if use_gui else None
        if root:
            from config.config_prompt_gui import ConfigPromptGui

            config_prompt = ConfigPromptGui(root, schema, current_config=current_config, can_run=can_run)
            user_config = config_prompt.get_config()
            self.run_requested = config_prompt.run_requested
            root.destroy()
        else:
            config_prompt = ConfigPromptCli()
            user_config = config_prompt.get_config(schema, current_config)

        if user_config:
            # Keep settings that aren't in the prompts, such as nextcloud_base_folder. The
            # prompts decide themselves whether the Dropbox sign-in is still valid.
            prompted = {key for group in schema.values() for key in group} | {'dropbox_refresh_token'}
            for key, value in (current_config or {}).items():
                if key not in prompted:
                    user_config.setdefault(key, value)
            super().save_file(user_config)
        return user_config


    @staticmethod
    def _create_window():
        """Returns None where a window can't be shown: some Linux systems have no tkinter or no display."""
        try:
            import tkinter as tk
            from config import config_prompt_gui
        except ImportError:
            console_window.show()
            print("\ntkinter or customtkinter is not installed. Switching to CLI mode")
            return None
        try:
            return config_prompt_gui.create_root()
        except tk.TclError as e:
            console_window.show()
            print(f"\nCould not open a window ({e}). Switching to CLI mode")
            return None


    def _get_config_schema(self):
        schema_path = self._get_schema_path()
        with open(schema_path, 'r') as schema_file:
            schema = json.load(schema_file)
        return schema


    def _get_schema_path(self):
        # Check if running as a PyInstaller bundle
        if hasattr(sys, '_MEIPASS'):
            return os.path.join(sys._MEIPASS, 'config_schema.json')
        else:
            return 'config_schema.json'
