#!/usr/bin/env bash
set -e

# "sh" is another shell on many systems, and this script needs bash
if [ -z "$BASH_VERSION" ]; then
    exec bash "$0" "$@"
fi

# Adds Steam Beautifier to the app menu, and starts it with your device.
#   --no-autostart  Only adds it to the app menu
#   --uninstall     Removes both again. Your settings and the app itself stay
# If the app isn't next to this script, the single file of a release downloads it first.

# scripts/prepare_linux_installer.sh fills these in for a release. Leave them empty here
PACKAGE_VERSION=
PACKAGE_SHA256=
PACKAGE_MEGABYTES=

MODE=install
case "${1:-}" in
    "") ;;
    --no-autostart) MODE=menu ;;
    --uninstall) MODE=uninstall ;;
    *)
        echo "Usage: bash $(basename "$0") [--no-autostart | --uninstall]"
        exit 1
        ;;
esac

# Runs as the current user: the app doesn't need root, and reads this user's configuration
if [ "$EUID" -eq 0 ]; then
    echo "Please run this script as your normal user, without sudo."
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
RELEASES_URL="https://github.com/cheex0r/SteamBeautifier/releases"

has_app() {
    [ -f "$1/steam_beautifier" ] || [ -f "$1/start_steambeautifier_linux.sh" ]
}

# The app is next to this script, or in the folder that this script downloads it to
INSTALL_DIR="$DATA_DIR/SteamBeautifier"
APP_DIR="$SCRIPT_DIR"
if ! has_app "$SCRIPT_DIR"; then
    APP_DIR="$INSTALL_DIR"
fi

OLD_SERVICE_PATH="/etc/systemd/system/steambeautifier.service"
SERVICE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
MENU_DIR="$DATA_DIR/applications"

# Earlier versions installed a service that ran as root
remove_old_service() {
    if [ -f "$OLD_SERVICE_PATH" ]; then
        echo "Removing the old system-wide service (needs sudo)"
        sudo systemctl disable --now steambeautifier.service || true
        sudo rm -f "$OLD_SERVICE_PATH"
        sudo systemctl daemon-reload
    fi
}

if [ "$MODE" = uninstall ]; then
    remove_old_service
    if [ -f "$SERVICE_DIR/steambeautifier.service" ]; then
        # Without --now, so that a sync that is running can finish
        systemctl --user disable steambeautifier.service || true
        rm -f "$SERVICE_DIR/steambeautifier.service"
        systemctl --user daemon-reload || true
    fi
    rm -f "$MENU_DIR/steam-beautifier.desktop" "$MENU_DIR/steam-beautifier-settings.desktop"
    echo "Removed from the app menu and from the start of your device."
    echo "Your settings are still there."
    if has_app "$SCRIPT_DIR"; then
        echo "The app in $SCRIPT_DIR is still there."
    fi
    if [ "$INSTALL_DIR" != "$SCRIPT_DIR" ] && has_app "$INSTALL_DIR"; then
        echo "The app in $INSTALL_DIR is still there."
    fi
    exit 0
fi

fail() {
    printf '%s\n' "$@"
    echo "Nothing was installed."
    exit 1
}

# Prints the version of an executable. Releases up to 1.2.3 don't know --version and start normally, so this runs it
# without the settings of the user, a display or an input: it can't sync anything then, and ends
get_version() {
    local empty_home result=0
    [ -f "$1" ] && chmod +x "$1" || return 1  # Browsers download it without this permission
    empty_home=$(mktemp -d) || return 1
    env -u DISPLAY -u WAYLAND_DISPLAY HOME="$empty_home" XDG_CONFIG_HOME="$empty_home" \
        timeout --kill-after=5 120 "$1" --version < /dev/null || result=1
    rm -rf "$empty_home"
    return "$result"
}

# Whether the app and its settings start, belong together, and are at least as new as the package of this release
is_current() {
    local version
    echo "Checking the app in $APP_DIR"
    version=$(get_version "$APP_DIR/steam_beautifier" 2> /dev/null) || return 1
    [[ $version =~ ^[0-9]+(\.[0-9]+)+$ ]] || return 1
    [ "$(printf '%s\n' "$PACKAGE_VERSION" "$version" | sort -V | tail -n 1)" = "$version" ] || return 1
    [ "$(get_version "$APP_DIR/steam_beautifier_config" 2> /dev/null)" = "$version" ]
}

# The app reads its modules from its executable while it runs, so it breaks if that is replaced
check_not_running() {
    local process name
    for process in /proc/[0-9]*/exe; do
        for name in steam_beautifier steam_beautifier_config; do
            if [ "$process" -ef "$APP_DIR/$name" ]; then
                fail "Steam Beautifier or its settings are open. Please close them first."
            fi
        done
    done
}

# Puts the package of this release in APP_DIR. It only appears there once it is complete and has been checked
download_app() {
    local url="$RELEASES_URL/download/v$PACKAGE_VERSION/steam_beautifier_linux.tar.gz" package new_app version

    if [ -z "$PACKAGE_SHA256" ]; then
        fail "Steam Beautifier is not in $SCRIPT_DIR." \
            "Download steam_beautifier_linux.tar.gz, extract it where the app should stay, and run this script in that folder:" \
            "$RELEASES_URL/latest"
    fi
    if [ "$(uname -m)" != x86_64 ]; then
        fail "Steam Beautifier can only be downloaded for x86_64, but this device is $(uname -m)."
    fi
    if [ -f "$APP_DIR/steam_beautifier" ]; then
        check_not_running
    elif [ -d "$APP_DIR" ] && [ -n "$(ls -A "$APP_DIR")" ]; then
        fail "$APP_DIR has other files in it. Please move or delete that folder first."
    fi

    echo "Downloading Steam Beautifier $PACKAGE_VERSION ($PACKAGE_MEGABYTES MB) to $APP_DIR"
    mkdir -p "$DATA_DIR"
    # Next to its final place, so that it can be moved there in one step
    DOWNLOAD_DIR=$(mktemp -d "$DATA_DIR/.SteamBeautifier.XXXXXX")
    trap 'rm -rf "$DOWNLOAD_DIR"' EXIT
    package="$DOWNLOAD_DIR/package.tar.gz"
    if command -v curl > /dev/null; then
        curl --fail --location --proto '=https' --retry 3 --connect-timeout 20 --progress-bar --output "$package" "$url" \
            || fail "The download failed: $url"
    elif command -v wget > /dev/null; then
        wget --tries=3 --output-document="$package" "$url" || fail "The download failed: $url"
    else
        fail "The download needs curl or wget. Please install one of them."
    fi
    if [ "$(sha256sum < "$package" | cut -d ' ' -f 1)" != "$PACKAGE_SHA256" ]; then
        fail "The download is damaged or not the expected file. Please try again."
    fi

    tar -xzf "$package" -C "$DOWNLOAD_DIR" || fail "The download could not be extracted."
    new_app="$DOWNLOAD_DIR/SteamBeautifier"
    version=$(get_version "$new_app/steam_beautifier") || version=
    if [ "$version" != "$PACKAGE_VERSION" ]; then
        fail "Steam Beautifier $PACKAGE_VERSION doesn't start on this device."
    fi
    if [ -f "$APP_DIR/steam_beautifier" ]; then
        # Keeps other files in the folder. The app itself is last: until then, the next run tries it again
        check_not_running
        mkdir -p "$APP_DIR/assets"
        mv -f "$new_app"/assets/* "$APP_DIR/assets/"
        mv -f "$new_app/install_steambeautifier_linux.sh" "$new_app/steam_beautifier_config" "$APP_DIR/"
        mv -f "$new_app/steam_beautifier" "$APP_DIR/"
    else
        mv -T "$new_app" "$APP_DIR" || fail "The app could not be moved to $APP_DIR."
    fi
}

# An old download may still be next to the installer of a release
if [ -n "$PACKAGE_SHA256" ] && [ "$APP_DIR" != "$INSTALL_DIR" ] && [ -f "$APP_DIR/steam_beautifier" ] && ! is_current; then
    echo "It is older, incomplete or doesn't start, so it won't be used."
    APP_DIR="$INSTALL_DIR"
fi

if ! has_app "$APP_DIR"; then
    download_app
elif [ "$APP_DIR" = "$INSTALL_DIR" ] && [ -n "$PACKAGE_SHA256" ] && [ -f "$APP_DIR/steam_beautifier" ] && ! is_current; then
    echo "It is older, incomplete or doesn't start, so it will be replaced."
    download_app
elif [ "$APP_DIR" != "$SCRIPT_DIR" ]; then
    echo "Using the app that is already in $APP_DIR. To download it again, delete that folder first."
else
    echo "Using the app in $APP_DIR"
fi

if [ -f "$APP_DIR/steam_beautifier" ]; then
    # The standalone executable. Browsers download it without this permission
    chmod +x "$APP_DIR"/steam_beautifier*
    START_COMMAND="\"$APP_DIR/steam_beautifier\""
else
    START_COMMAND="/usr/bin/env bash \"$APP_DIR/start_steambeautifier_linux.sh\""
fi

BACKSLASH='\'

# The desktop reads \\ in every value as one backslash
escape_value() {
    printf '%s' "${1//"$BACKSLASH"/"$BACKSLASH$BACKSLASH"}"
}

# One argument of Exec. Inside the quotes the desktop reads \" \` \$ and \\ as the character itself, and % starts a code
quote_for_exec() {
    local text=$1 character
    for character in "$BACKSLASH" '"' '`' '$'; do
        text=${text//"$character"/"$BACKSLASH$character"}
    done
    text=$(escape_value "$text")
    printf '"%s"' "${text//%/%%}"
}

# The terminal of the app would close with it, before anyone can read how the sync went
RUN_AND_WAIT='"$1"; echo; echo "Press Enter to close this window."; read -r reply'

# The entries point to this folder, where the app also updates itself
add_menu_entry() {
    local entry=$1 name=$2 comment=$3 executable=$4 in_terminal=$5
    [ -f "$APP_DIR/$executable" ] || return 0
    mkdir -p "$MENU_DIR"
    {
        echo "[Desktop Entry]"
        echo "Type=Application"
        echo "Name=$name"
        echo "Comment=$comment"
        if [ "$in_terminal" = true ]; then
            echo "Exec=sh -c $(quote_for_exec "$RUN_AND_WAIT") sh $(quote_for_exec "$APP_DIR/$executable")"
        else
            echo "Exec=$(quote_for_exec "$APP_DIR/$executable")"
        fi
        echo "Path=$(escape_value "$APP_DIR")"
        echo "Terminal=$in_terminal"
        echo "Categories=Utility;"
        # The icons come with the download for Linux, but not with the single files of a release
        if [ -f "$APP_DIR/assets/$executable.png" ]; then
            echo "Icon=$(escape_value "$APP_DIR/assets/$executable.png")"
        fi
    } > "$MENU_DIR/$entry.desktop"
}

if [ -f "$APP_DIR/steam_beautifier" ]; then
    # The app shows its progress in a terminal. The settings have their own window
    add_menu_entry steam-beautifier "Steam Beautifier" "Sync your artwork and open Steam" steam_beautifier true
    add_menu_entry steam-beautifier-settings "Steam Beautifier Settings" "Change the settings of Steam Beautifier" steam_beautifier_config false
    echo "Added to the app menu."
elif [ "$MODE" = menu ]; then
    echo "The app menu needs the standalone executables from the Releases page, next to this script."
    exit 1
fi

# After a download there may be no settings yet, so there is nothing to sync before the user has opened them
HAS_SETTINGS=true
if [ "$APP_DIR" != "$SCRIPT_DIR" ] && [ ! -f "${XDG_CONFIG_HOME:-$HOME/.config}/SteamBeautifier/config.json" ]; then
    HAS_SETTINGS=false
fi

show_first_step() {
    if [ "$HAS_SETTINGS" = false ]; then
        echo "Next, open \"Steam Beautifier Settings\" in the app menu, or run: \"$APP_DIR/steam_beautifier_config\""
    fi
}

if [ "$MODE" = menu ]; then
    show_first_step
    exit 0
fi

# Check this here too: the service would only report it in its log
if [ ! -f "$APP_DIR/steam_beautifier" ] && command -v python3 > /dev/null && ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Steam Beautifier needs Python 3.11 or newer, but found: $(python3 --version 2>&1)"
    exit 1
fi

remove_old_service

# Create systemd user service unit file
# KillMode=process keeps Steam running after the script that launched it finishes
mkdir -p "$SERVICE_DIR"
cat > "$SERVICE_DIR/steambeautifier.service" <<EOF
[Unit]
Description=Steam Beautifier
After=graphical-session.target

[Service]
Type=oneshot
WorkingDirectory=$APP_DIR
ExecStart=$START_COMMAND
KillMode=process

[Install]
WantedBy=graphical-session.target
EOF

# Enable and start the service
systemctl --user daemon-reload
systemctl --user enable steambeautifier.service
if [ "$HAS_SETTINGS" = true ]; then
    systemctl --user start --no-block steambeautifier.service
fi

echo "Installed. To see its output: journalctl --user -u steambeautifier.service"
show_first_step
