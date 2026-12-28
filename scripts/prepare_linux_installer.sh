#!/usr/bin/env bash
# Writes the installer that a release offers as a single file. It downloads the package of that release if the app
# isn't next to it, and only accepts exactly this package.
# Usage: bash scripts/prepare_linux_installer.sh <version> <package> <output>

set -e

VERSION=$1 PACKAGE=$2 OUTPUT=$3
INSTALLER="$(cd "$(dirname "$0")/.." && pwd)/install_steambeautifier_linux.sh"

[[ $VERSION =~ ^[0-9]+(\.[0-9]+)+$ ]] || { echo "'$VERSION' is not a version number"; exit 1; }
CHECKSUM=$(sha256sum < "$PACKAGE" | cut -d ' ' -f 1)
MEGABYTES=$(($(stat -c %s "$PACKAGE") / 1000000 + 1))

sed -e "s/^PACKAGE_VERSION=\$/PACKAGE_VERSION=$VERSION/" \
    -e "s/^PACKAGE_SHA256=\$/PACKAGE_SHA256=$CHECKSUM/" \
    -e "s/^PACKAGE_MEGABYTES=\$/PACKAGE_MEGABYTES=$MEGABYTES/" "$INSTALLER" > "$OUTPUT"

# Without these lines the installer could not download anything
for line in "PACKAGE_VERSION=$VERSION" "PACKAGE_SHA256=$CHECKSUM" "PACKAGE_MEGABYTES=$MEGABYTES"; do
    grep -qx "$line" "$OUTPUT" || { echo "$INSTALLER has no place for $line"; exit 1; }
done
