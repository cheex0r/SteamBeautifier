# Steam Beautifier
A utility to enhance the visual aesthetics of games within the Steam library.

## Table of Contents
- [Description](#description)
- [Installation](#installation)
- [Usage](#usage)
- [Features](#features)
- [Screenshots](#screenshots)

## Description
Steam Beautifier is designed for users who want a cleaner, more visually appealing Steam library experience. It focuses on optimizing the look of your library and personalizing your game art across devices. With Steam Beautifier, you can:

Declutter Your Library: Automatically remove the "What's New" section from your Steam Library, keeping the focus on your game collection without unnecessary distractions.

Complete Your Cover Art: Download high-quality vertical cover art (600x900) for games that lack it, ensuring every title in your library has a consistent, polished look.

Sync Custom Artwork Across Devices: If you set custom cover art for a game, Steam Beautifier will sync it across all devices running the utility, so your personalized artwork is seamlessly applied wherever you play.

Whether you’re looking for a streamlined library or cohesive cover art across your collection, Steam Beautifier makes managing and beautifying your Steam Library effortless.

## Installation
You can install and run Steam Beautifier in several ways, depending on your operating system and preference:

### Windows

1. **Using the Windows Installer** (recommended):
   - Download `Setup_SteamBeautifier.exe` from the [latest release](https://github.com/cheex0r/SteamBeautifier/releases/latest).
   - Run it and follow the on-screen instructions. It needs no administrator rights.
   - Once installed, launch *Steam Beautifier* or *Steam Beautifier Configuration* from the Start menu.
   - To install a newer version, run its installer. You don't need to uninstall first, and your settings are kept. Versions up to 1.2.3 were installed for all users, so Windows asks for administrator rights once to remove them.
   - When you uninstall it, you can choose whether to delete your settings too.

2. **Using the Standalone Windows Executables**:
   - Download `steam_beautifier.exe` and `steam_beautifier_config.exe` from the [latest release](https://github.com/cheex0r/SteamBeautifier/releases/latest) to the same folder.
   - Double-click `steam_beautifier.exe` to run. No installation required!
   - `steam_beautifier_config.exe` changes the settings later.

The files are not signed, so Windows may show "Windows protected your PC" the first time. Choose "More info" and then "Run anyway".

### Python (Cross-platform)

If you prefer to run *Steam Beautifier* directly as a Python app, make sure you have Python installed (version 3.11 or newer). Then, follow these steps:

1. **Clone or download the repository**:
   ```bash
   git clone https://github.com/cheex0r/SteamBeautifier.git
   cd  SteamBeautifier
   ```

2.  **Install dependencies**:
    ```bash
    pip install -r requirements.txt
    ```

3.  **Run the application**:
    ```bash
    python src/main.py
    ```

### Steam Deck / Linux

#### Option 1: Installer

This needs a release newer than 2.1.1: the installer of 2.1.1 and older can't download the app. If the latest release is 2.1.1, use option 2.

1. Download `install_steambeautifier_linux.sh` from the [latest release](https://github.com/cheex0r/SteamBeautifier/releases/latest).
2. Run `bash install_steambeautifier_linux.sh` in the folder of the download. It downloads *Steam Beautifier* to `~/.local/share/SteamBeautifier`, adds it and its settings to the app menu, and starts it with your device. It needs no `sudo`. Add `--no-autostart` to only add it to the app menu.
3. Open *Steam Beautifier Settings* in the app menu to configure (first time setup).

To remove it from the app menu and from the start of your device, run `bash install_steambeautifier_linux.sh --uninstall`. Your settings and the app stay: delete `~/.local/share/SteamBeautifier` to remove the app too.

#### Option 2: Standalone Executable (Recommended)

1. Download `steam_beautifier_linux.tar.gz` from the [latest release](https://github.com/cheex0r/SteamBeautifier/releases/latest).
2. Extract it where the app should stay, for example in your home folder. On a Steam Deck, right-click the file in Desktop Mode and choose "Extract". This creates the folder `SteamBeautifier`.
3. Run `steam_beautifier_config` in that folder to configure (first time setup). The settings window fits the screen of the Steam Deck. If you prefer questions in the terminal, run `steam_beautifier_config --cli`.
4. Run `steam_beautifier` to sync and launch Steam.
5. Optional: run `bash install_steambeautifier_linux.sh` in that folder. It adds *Steam Beautifier* and its settings to the app menu, and starts it with your device.
   - `bash install_steambeautifier_linux.sh --no-autostart` only adds it to the app menu.
   - `bash install_steambeautifier_linux.sh --uninstall` removes both again. Your settings and the folder stay.
   - Run it again if you move the folder.

The release also has `steam_beautifier` and `steam_beautifier_config` as single files. They are the same as in the package. If you download those, make them executable first: `chmod +x steam_beautifier steam_beautifier_config`.

#### Option 3: Python Installation

If you prefer to install via Python (3.11 or newer):

1. **Clone or download the repository**:
   ```bash
   git clone https://github.com/cheex0r/SteamBeautifier.git
   cd SteamBeautifier
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Run the application**:
   ```bash
   python src/main.py
   ```

### Building on Windows

If you want to build the executable yourself, follow these steps:

1.  **Prerequisites**:
    - Python 3.11+
    - [Inno Setup](https://jrsoftware.org/isdl.php) (for creating the installer)

2.  **Setup Environment**:
    ```powershell
    # Create and activate virtual environment
    python -m venv venv
    .\venv\Scripts\activate

    # Install dependencies
    pip install -r requirements.txt
    pip install pyinstaller
    ```

3.  **Build Executable**:
    From the project root directory:
    ```powershell
    python packaging/windows/version_info.py build/version_info
    pyinstaller --noconfirm --onefile --name "steam_beautifier" --icon "assets/steam_beautifier.ico" --version-file "build/version_info/steam_beautifier.txt" --add-data "config_schema.json;." --add-data "assets;assets"  "src/main.py"
    pyinstaller --noconfirm --onefile --name "steam_beautifier_config" --hide-console "hide-early" --icon "assets/steam_beautifier_config.ico" --version-file "build/version_info/steam_beautifier_config.txt" --add-data "config_schema.json;." --add-data "assets;assets"  "src/configure.py"
    ```
    The first command writes what Windows shows in the properties of the two files.

4.  **Create Installer**:
    - Every release already has an installer, so you only need this for your own builds.
    - If the installed app should update itself, replace the two files in `dist` with the ones from the latest [release](https://github.com/cheex0r/SteamBeautifier/releases). Your own builds never update themselves.
    - Open `packaging/windows/steam_beautifier.iss` with Inno Setup Compiler.
    - Compile the script.
    - The installer will be generated in `packaging/windows/Output`.

## Usage
Steam Beautifier is split into two executables:

1.  **steam_beautifier_config.exe**: Run this first to configure your settings (Steam ID, API keys, Cloud sync, etc.). "Save and run now" then starts the sync right away. On Windows, the settings have no console window of their own if you start them from the Start menu or with a double-click (Windows Terminal keeps a minimized window in the taskbar), and the sync then opens in its own window. On Linux, the button is only there if you started the settings from a terminal, where you can see the progress.
2.  **steam_beautifier.exe**: Run this to perform the actual sync and launch Steam. This is what you should set to run on startup.

If you run `steam-beautifier.exe` without configuring it first, it will automatically launch the setup utility so you can configure it.

### Initial Configuration

The settings window has four pages. The sidebar shows next to each page whether it is off, ready or still needs something.

1. **Library**:
   - **Hide the What's New shelf**: Removes the "What's New" section from your Steam Library for a cleaner look.
   - **Steam accounts**: "All accounts" applies the settings to every Steam account on this device. With "Only some", enter the SteamID64 of each account, separated by commas.

2. **Cover art**:
   - **Download missing cover art**: Downloads cover (grid) art for games without default vertical images (600x900).
   - **Steam Web API key**: Required for downloading cover art. You can obtain your API key from the [Steam API Key page](https://steamcommunity.com/dev/apikey).
   - **SteamGridDB API key**: Also required. Obtain it from [SteamGridDB](https://www.steamgriddb.com/profile/preferences/api) (sign-up may be required).
   - **Test keys** checks both keys before you save.

3. **Sync** (Dropbox, Nextcloud or both):
   - **Dropbox**: Create a Dropbox app in the [Dropbox App Console](https://www.dropbox.com/developers/apps) and enter its **App key** and **App secret**. Then press "Sign in to Dropbox", approve access in your browser, paste the **Access code** that Dropbox shows you, and press "Connect". If no browser opens, "Copy address" puts the address of the sign-in page in the clipboard.
   - **Nextcloud**: Enter the server address, your user name (not the email address) and your password. "Test connection" checks them.

4. **Startup and updates**:
   - **Start with this computer**: Starts *Steam Beautifier* automatically with your PC (Windows). On Linux and Steam Deck, run `install_steambeautifier_linux.sh` instead.
   - **Open Steam when finished**: Launches Steam after *Steam Beautifier* finishes its tasks.
   - **Use Big Picture mode**: If launching Steam automatically, you can choose to start it in Big Picture mode.
   - **Update automatically**: See [Automatic Updates](#automatic-updates).

Every text field has a "Paste" button, which saves typing long keys with the on-screen keyboard of a Steam Deck.

After completing this initial configuration, *Steam Beautifier* will save your settings and run automatically whenever it’s launched, applying your customizations and syncing any selected features.

### Automatic Updates

Turn on **Update Steam Beautifier automatically** in the configuration. Whenever *Steam Beautifier* runs, it then looks for a newer [release](https://github.com/cheex0r/SteamBeautifier/releases), installs it and continues with the new version. If there is no network yet, or if the download takes too long, it tries again when it is done, and uses the new version the next time.

- In terminals with many colors, the banner of the old version turns gray after an update, and an arrow points to the one of the new version.
- It updates `steam_beautifier` and, if it is in the same folder, `steam_beautifier_config`. Your settings stay as they are.
- A download is only used if it matches the checksum that GitHub has for it and if it starts on your device. Otherwise the current version keeps running.
- The folder must be writable without administrator rights. If the app is in `C:\Program Files`, run the latest installer, which moves it to a folder of your own. On Windows, the drive also has to use NTFS, not exFAT or FAT32.
- The Windows installer chooses such a folder. The list of installed apps in the Windows settings keeps showing the version that you installed, also after updates.
- It waits until no other window of the app or its settings is open.
- A version that doesn't start on your device, or can't be installed, is tried again after a few days.
- This only works with the executables from a release. If you run the source code, use `git pull`. Executables that you build yourself don't update.
- Versions up to 1.2.3 can't update themselves, so install the next one by hand.

## Features

*Steam Beautifier* offers a range of features to enhance the appearance and functionality of your Steam library:

1. **Remove "What's New" Section from Library**  
   Automatically removes the "What's New" section from your Steam Library, providing a cleaner and more focused view of your game collection.

2. **Automatic Cover Art Downloads**  
   Downloads high-quality cover art (600x900) for games without default vertical images, giving your library a polished, consistent look. Supports both Steam's API and SteamGridDB for a broader range of cover art options.

3. **Cross-Device Artwork Syncing**  
   Syncs custom cover art across all your devices running *Steam Beautifier*. Configure Dropbox or Nextcloud integration to ensure any custom artwork you set on one device is automatically updated on others.
   - The latest choice wins on every device, also if you go back to an earlier image. If you copy an old version of the `grid` folder back, its images count as your new choice.
   - An image that you remove on one device is removed everywhere.
   - The first time a device syncs, artwork that is already in the cloud replaces the local version. Generic art from SteamGridDB never replaces your own images.
   - Before the app replaces or removes one of your images, it keeps a copy in the `replaced_artwork` folder. It is in `%APPDATA%\Steam Beautifier` on Windows and `~/.config/SteamBeautifier` on Linux. You can delete copies that you don't need.
   - If Steam is reinstalled, all images are downloaded again.
   - Use the same version of the app on all devices. Older ones bring removed images back. [Automatic updates](#automatic-updates) take care of this.
   - All rules are in [docs/sync-rules.md](docs/sync-rules.md).
   - If several non-Steam games have the same name, only the artwork of one of them is synced.

With these features, *Steam Beautifier* helps you create a visually appealing, organized Steam library that reflects your personal style and preferences across devices.

## Screenshots

### "What's New" Removed
![Cleaned-Up Library](screenshots/library.png)

### Settings
![Settings window](screenshots/gui.png)
