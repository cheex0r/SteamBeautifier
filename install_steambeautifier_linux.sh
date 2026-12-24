#!/usr/bin/env bash
set -e

# Runs as the current user: the app doesn't need root, and reads this user's configuration
if [ "$EUID" -eq 0 ]; then
    echo "Please run this script as your normal user, without sudo."
    exit 1
fi

# Get the current directory
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ -f "$SCRIPT_DIR/steam_beautifier" ]; then
    # The standalone executable is next to this script. Browsers download it without this permission
    chmod +x "$SCRIPT_DIR"/steam_beautifier*
    START_COMMAND="\"$SCRIPT_DIR/steam_beautifier\""
else
    START_COMMAND="/usr/bin/env bash \"$SCRIPT_DIR/start_steambeautifier_linux.sh\""
fi

# Check this here too: the service would only report it in its log
if [ ! -f "$SCRIPT_DIR/steam_beautifier" ] && command -v python3 > /dev/null && ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Steam Beautifier needs Python 3.11 or newer, but found: $(python3 --version 2>&1)"
    exit 1
fi

OLD_SERVICE_PATH="/etc/systemd/system/steambeautifier.service"
SERVICE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

# Earlier versions installed a service that ran as root. Remove it.
if [ -f "$OLD_SERVICE_PATH" ]; then
    echo "Removing the old system-wide service (needs sudo)"
    sudo systemctl disable --now steambeautifier.service || true
    sudo rm -f "$OLD_SERVICE_PATH"
    sudo systemctl daemon-reload
fi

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
