#!/usr/bin/env bash
set -e

# "sh" is another shell on many systems, and this script needs bash
if [ -z "$BASH_VERSION" ]; then
    exec bash "$0" "$@"
fi

# Adds Steam Beautifier to the app menu, and starts it with your device.
#   --no-autostart  Only adds it to the app menu
#   --uninstall     Removes both again. Your settings and the app itself stay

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

# Get the current directory
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

OLD_SERVICE_PATH="/etc/systemd/system/steambeautifier.service"
SERVICE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
MENU_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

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
    echo "Your settings and the app in $SCRIPT_DIR are still there."
    exit 0
fi

if [ -f "$SCRIPT_DIR/steam_beautifier" ]; then
    # The standalone executable is next to this script. Browsers download it without this permission
    chmod +x "$SCRIPT_DIR"/steam_beautifier*
    START_COMMAND="\"$SCRIPT_DIR/steam_beautifier\""
else
    START_COMMAND="/usr/bin/env bash \"$SCRIPT_DIR/start_steambeautifier_linux.sh\""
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
    [ -f "$SCRIPT_DIR/$executable" ] || return 0
    mkdir -p "$MENU_DIR"
    {
        echo "[Desktop Entry]"
        echo "Type=Application"
        echo "Name=$name"
        echo "Comment=$comment"
        if [ "$in_terminal" = true ]; then
            echo "Exec=sh -c $(quote_for_exec "$RUN_AND_WAIT") sh $(quote_for_exec "$SCRIPT_DIR/$executable")"
        else
            echo "Exec=$(quote_for_exec "$SCRIPT_DIR/$executable")"
        fi
        echo "Path=$(escape_value "$SCRIPT_DIR")"
        echo "Terminal=$in_terminal"
        echo "Categories=Utility;"
        # The icons come with the download for Linux, but not with the single files of a release
        if [ -f "$SCRIPT_DIR/assets/$executable.png" ]; then
            echo "Icon=$(escape_value "$SCRIPT_DIR/assets/$executable.png")"
        fi
    } > "$MENU_DIR/$entry.desktop"
}

if [ -f "$SCRIPT_DIR/steam_beautifier" ]; then
    # The app shows its progress in a terminal. The settings have their own window
    add_menu_entry steam-beautifier "Steam Beautifier" "Sync your artwork and open Steam" steam_beautifier true
    add_menu_entry steam-beautifier-settings "Steam Beautifier Settings" "Change the settings of Steam Beautifier" steam_beautifier_config false
    echo "Added to the app menu."
elif [ "$MODE" = menu ]; then
    echo "The app menu needs the standalone executables from the Releases page, next to this script."
    exit 1
fi

if [ "$MODE" = menu ]; then
    exit 0
fi

# Check this here too: the service would only report it in its log
if [ ! -f "$SCRIPT_DIR/steam_beautifier" ] && command -v python3 > /dev/null && ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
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
WorkingDirectory=$SCRIPT_DIR
ExecStart=$START_COMMAND
KillMode=process

[Install]
WantedBy=graphical-session.target
EOF

# Enable and start the service
systemctl --user daemon-reload
systemctl --user enable steambeautifier.service
systemctl --user start --no-block steambeautifier.service

echo "Installed. To see its output: journalctl --user -u steambeautifier.service"
