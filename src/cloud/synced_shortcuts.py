import re

# The artwork of a game: "p" for the cover, "_hero", "_logo", or nothing. Some tools add others, like "-icon".
STEAM_NAME = re.compile(r'([0-9]+)(p|[_-][^.]+)?')
# Shortcuts are stored by the hash of their name, because their IDs differ between devices
SHORTCUT_NAME = re.compile(r'\{?([0-9a-f]{64})\}?(p|[_-][^.]+)?')
# IDs of shortcuts have at least this many digits
SHORTCUT_ID_LENGTH = 10


class SyncedShortcuts:
    """
    Matches the IDs of shortcuts on this device with their names in the cloud. If several have the
    same name, only one of them is synced. They would replace each other's artwork otherwise.
    """

    def __init__(self, non_steam_games):
        self.ids = {game['CloudName']: game_id for game_id, game in sorted(non_steam_games.items(), reverse=True)}
        self.cloud_names = {game_id: cloud_name for cloud_name, game_id in self.ids.items()}
        self.all_ids = set(non_steam_games)


    def get_cloud_name(self, name):
        """
        Returns (True if it belongs to a shortcut, name in the cloud) for the name of a local file
        without extension, or None if it isn't synced.
        """
        match = STEAM_NAME.fullmatch(name)
        if not match:
            return None
        game_id, postfix = match.groups('')
        if game_id in self.cloud_names:
            return True, self.cloud_names[game_id] + postfix
        # The others belong to shortcuts that were removed, or that share their name
        if game_id in self.all_ids or len(game_id) >= SHORTCUT_ID_LENGTH:
            return None
        return False, name


    def get_local_name(self, is_shortcut, name):
        """The reverse of get_cloud_name. Returns None for artwork that doesn't belong on this device."""
        if not is_shortcut:
            return name if self.get_cloud_name(name) == (False, name) else None
        match = SHORTCUT_NAME.fullmatch(name)
        if not match or match[1] not in self.ids:
            return None
        return self.ids[match[1]] + match.groups('')[1]
