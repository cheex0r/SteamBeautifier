#!/usr/bin/env bash

# The paths below are relative to this script
cd "$(dirname "$0")" || exit 1

# Function to detect Linux distribution
detect_linux_distribution() {
    if [ -f /etc/os-release ]; then
        # Source the os-release file
        . /etc/os-release
        if [ -n "$ID" ]; then
            echo "$ID"
        elif [ -n "$DISTRIB_ID" ]; then
            echo "$DISTRIB_ID"
        fi
    fi
}

# Install Python 3 based on the detected distribution
install_python() {
    local distribution=$(detect_linux_distribution)
    case "$distribution" in
        debian|ubuntu|linuxmint)
            echo "Installing Python 3 for Debian-based systems"
            sudo apt-get update
            sudo apt-get install -y python3
            ;;
        centos|rhel)
            echo "Installing Python 3 for Red Hat-based systems"
            sudo yum update
            sudo yum install -y python3
            ;;
        fedora)
            echo "Installing Python 3 for Fedora-based systems"
            sudo dnf update
            sudo dnf install -y python3
            ;;
        *)
            echo "Unsupported distribution: $distribution"
            exit 1
            ;;
    esac
}

# Check if Python 3 is installed
if ! command -v python3 &> /dev/null; then
    echo "Installing Python 3"
    install_python
fi

# The pinned dependencies need Python 3.11 or newer
is_supported_python() {
    "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2> /dev/null
}

if ! is_supported_python python3; then
    echo "Steam Beautifier needs Python 3.11 or newer, but found: $(python3 --version 2>&1)"
    echo "Install a newer Python, or use the standalone executable from the Releases page."
    exit 1
fi

# Create a virtual environment if there isn't one, if it uses a Python that is too old, or if
# an earlier attempt failed halfway (for example because the python3-venv package was missing)
if ! is_supported_python venv/bin/python || [ ! -f venv/bin/activate ] || ! venv/bin/python -m pip --version &> /dev/null; then
    python3 -m venv --clear venv || exit 1
fi

# Activate the virtual environment
source venv/bin/activate

# Install dependencies
if ! pip install -r requirements.txt; then
    echo "Could not install the dependencies."
    exit 1
fi

python3 src/main.py

# Deactivate the virtual environment when done
deactivate
