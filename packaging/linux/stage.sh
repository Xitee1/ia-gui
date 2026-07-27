#!/usr/bin/env bash
# Stage the FHS tree shared by the .deb and .rpm packages.
# Usage (from the repository root): stage.sh <dest-dir> [bundle-dir]
set -euo pipefail

DEST="${1:?usage: stage.sh <dest-dir> [bundle-dir]}"
BUNDLE="${2:-dist/ia-gui}"
[[ -d "$BUNDLE" ]] || { echo "bundle not found: $BUNDLE (run PyInstaller first)" >&2; exit 1; }

mkdir -p "$DEST/opt" "$DEST/usr/bin" \
  "$DEST/usr/share/applications" "$DEST/usr/share/icons/hicolor/scalable/apps" \
  "$DEST/usr/share/doc/ia-gui"

cp -a "$BUNDLE" "$DEST/opt/ia-gui"
ln -sf /opt/ia-gui/ia-gui "$DEST/usr/bin/ia-gui"
sed 's|{exec_path}|/usr/bin/ia-gui|' src/ia_gui/data/ia-gui.desktop \
  > "$DEST/usr/share/applications/ia-gui.desktop"
cp src/ia_gui/data/ia-gui.svg "$DEST/usr/share/icons/hicolor/scalable/apps/ia-gui.svg"
cp LICENSE "$DEST/usr/share/doc/ia-gui/copyright"
