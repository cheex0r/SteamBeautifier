import json

from cloud.dropbox_token_setup import DropboxTokenSetup
from interfaces.cli_user_interaction import CLIUserInteraction


class ConfigPromptCli:
    def get_config(self, schema, current_config=None):
        current_config = current_config or {}
        if current_config:
            print("\nPress Enter to keep the current value of a setting.")
        config = {}
        for group_key, group in schema.items():
            print(f"\n==== {group_key} Parameters ====")
            for key, item_config in group.items():
                if item_config.get('skip_cli', False):
                    continue
                current_value = current_config.get(key)
                if current_value is None:
                    current_value = item_config['default']
                # Check dependencies
                dependencies = item_config.get('depends_on', [])
                if isinstance(dependencies, str):
                    dependencies = [dependencies]
                if not all(config.get(dependency) for dependency in dependencies):
                    # Turn off options that need this one, but keep keys and names for later
                    config[key] = False if item_config['type'] == 'bool' else current_value
                    continue
                # Prompt user
                config[key] = self._prompt_user(item_config, key, current_value)
        self._add_dropbox_tokens(config, current_config)
        return config

    def _prompt_user(self, item_config, parameter, current_value):
        print()
        if item_config['type'] == 'bool':
            user_input = input(f"{item_config['description']} (True/False) [{current_value}]: ").strip().lower()
            if not user_input:
                return current_value
            return user_input in ['true', 't', 'yes', 'y', '1']
        elif item_config['type'] == 'str':
            if 'url' in item_config:
                print(f"You can get your {parameter} here: {item_config['url']}")
            hint = ''
            if current_value:
                hint = ' [saved]' if item_config.get('secret') else f' [{current_value}]'
            return input(f"{item_config['description']}{hint}: ").strip() or current_value

    def _add_dropbox_tokens(self, config, current_config):
        app_key = config.get('dropbox_app_key', None)
        app_secret = config.get('dropbox_app_secret', None)

        # Keep the existing Dropbox sign-in unless the app credentials changed
        refresh_token = current_config.get('dropbox_refresh_token')
        if refresh_token and app_key == current_config.get('dropbox_app_key') and \
           app_secret == current_config.get('dropbox_app_secret'):
            config['dropbox_refresh_token'] = refresh_token

        if not (config.get('dropbox_sync') and app_key and app_secret):
            return
        if config.get('dropbox_refresh_token'):
            answer = input("\nDropbox is already connected. Sign in again? (True/False) [False]: ")
            if answer.strip().lower() not in ['true', 't', 'yes', 'y', '1']:
                return

        dropbox_token_setup = DropboxTokenSetup(app_key, app_secret)
        try:
            oauth_result = dropbox_token_setup.get_authorization_token_from_user(CLIUserInteraction())
            if oauth_result is None:
                return
            config['dropbox_refresh_token'] = oauth_result.refresh_token
            print("Dropbox authentication successful.")
        except Exception as e:
            print(f"Error getting Dropbox tokens: {e}")


def main():
    with open('config_schema.json', 'r') as schema_file:
        schema = json.load(schema_file)

    config_prompt = ConfigPromptCli()
    config = config_prompt.get_config(schema)
    print(config)


if __name__ == "__main__":
    main()