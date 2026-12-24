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

1. **Using the Windows Installer**:
   - Download the latest Windows installer `.exe` file from the [Releases](#) section.
   - Run the installer and follow the on-screen instructions.
   - Once installed, launch *Steam Beautifier* from the Start menu.

2. **Using the Standalone Windows Executable**:
   - Download the standalone `.exe` file from the [Releases](#) section.
   - Place the file in a desired directory and double-click to run. No installation required!
   - Also download `steam_beautifier_config.exe` to the same directory to change the settings later.

### Python (Cross-platform)

If you prefer to run *Steam Beautifier* directly as a Python app, make sure you have Python installed (version 3.10 or higher recommended). Then, follow these steps:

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

#### Option 1: Standalone Executable (Recommended)

1. Download the latest `steam_beautifier` and `steam_beautifier_config` executables from the [Releases](#) section.
2. Make them executable:
   ```bash
   chmod +x steam_beautifier steam_beautifier_config
   ```
3. Run `steam_beautifier_config` to configure (first time setup).
4. Run `steam_beautifier` to sync and launch Steam.
5. Optional: to start it with your device, download `install_steambeautifier_linux.sh` to the same folder and run `bash install_steambeautifier_linux.sh`.

#### Option 2: Python Installation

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
    pyinstaller --noconfirm --onefile --name "steam_beautifier" --add-data "config_schema.json;."  "src/main.py"
    pyinstaller --noconfirm --onefile --name "steam_beautifier_config" --add-data "config_schema.json;."  "src/configure.py"
    ```

4.  **Create Installer**:
    - If the installed app should update itself, replace the two files in `dist` with the ones from the latest [release](https://github.com/cheex0r/SteamBeautifier/releases). Your own builds never update themselves.
    - Open `packaging/windows/steam_beautifier.iss` with Inno Setup Compiler.
    - Compile the script.
    - The installer will be generated in `packaging/windows/Output`.

## Usage
Steam Beautifier is split into two executables:

1.  **steam_beautifier_config.exe**: Run this first to configure your settings (Steam ID, API keys, Cloud sync, etc.).
2.  **steam_beautifier.exe**: Run this to perform the actual sync and launch Steam. This is what you should set to run on startup.

If you run `steam-beautifier.exe` without configuring it first, it will automatically launch the setup utility so you can configure it.

### Initial Configuration

1. **General Settings**:
   - **Remove "What's New" section**: Choose whether to hide the "What's New" section in your Steam Library for a cleaner look.
   - **Start Steam Beautifier with PC**: Enable this option if you'd like *Steam Beautifier* to start automatically with your PC.
   - **Update Steam Beautifier automatically**: See [Automatic Updates](#automatic-updates).
   - **SteamID64**: Enter your SteamID64. (Use `*` if you want the configuration to apply to all users on this device.)
   - **Launch Steam after running Steam Beautifier**: Decide if Steam should launch automatically after *Steam Beautifier* finishes its tasks.
   - **Launch Steam in Big Picture Mode**: If launching Steam automatically, you can choose to start it in Big Picture mode.

2. **Automatic Download Missing Cover Art Settings**:
   - **Download missing grid art**: Enable this if you'd like *Steam Beautifier* to download missing cover (grid) art for games without default vertical images (600x900).
   - **Steam API Key**: Required for downloading cover art. You can obtain your API key from the [Steam API Key page](https://steamcommunity.com/dev/apikey).
   - **SteamGridDB API Key**: If you’d like additional art sources, provide your SteamGridDB API key. Obtain it from [SteamGridDB](https://www.steamgriddb.com/) (sign-up may be required).

3. **Sync Custom Artwork Across Devices** (requires Dropbox):
   - **Sync images across devices**: If you'd like your custom cover art to be synced across devices, enable this option.
   - **Dropbox App Key**: Required for syncing artwork. Create a Dropbox app to obtain this key (see instructions below).
   - **Dropbox App Secret**: Also needed for syncing. Retrieved when creating the Dropbox app.
   - **Dropbox Access Code**: Generate this code to allow *Steam Beautifier* to access your Dropbox for syncing.

   *Instructions for Dropbox setup*: You’ll need to set up a Dropbox app to allow *Steam Beautifier* to access your account for syncing. Follow the [Dropbox Developer Setup Guide](https://www.dropbox.com/developers/apps) to create an app and obtain your **App Key**, **App Secret**, and **Access Code**.

After completing this initial configuration, *Steam Beautifier* will save your settings and run automatically whenever it’s launched, applying your customizations and syncing any selected features.

### Automatic Updates

Turn on **Update Steam Beautifier automatically** in the configuration. Whenever *Steam Beautifier* runs, it then looks for a newer [release](https://github.com/cheex0r/SteamBeautifier/releases), installs it and continues with the new version. If there is no network yet, or if the download takes too long, it tries again when it is done, and uses the new version the next time.

- It updates `steam_beautifier` and, if it is in the same folder, `steam_beautifier_config`. Your settings stay as they are.
- A download is only used if it matches the checksum that GitHub has for it and if it starts on your device. Otherwise the current version keeps running.
- The folder must be writable without administrator rights. If the app is in `C:\Program Files`, uninstall it and move it to a folder of your own. On Windows, the drive also has to use NTFS, not exFAT or FAT32.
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

### GUI Setup
![GUI Setup](screenshots/gui.png)
