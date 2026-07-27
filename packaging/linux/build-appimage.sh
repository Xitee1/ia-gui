#!/usr/bin/env bash
# Build an AppImage around a PyInstaller one-dir bundle.
# Usage (from the repository root): build-appimage.sh <version> [bundle-dir]
# Env: APPIMAGETOOL (default: appimagetool), APPIMAGETOOL_FLAGS
set -euo pipefail

VERSION="${1:?usage: build-appimage.sh <version> [bundle-dir]}"
BUNDLE="${2:-dist/ia-gui}"
[[ -d "$BUNDLE" ]] || { echo "bundle not found: $BUNDLE (run PyInstaller first)" >&2; exit 1; }

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
APPDIR="$STAGE/AppDir"

mkdir -p "$APPDIR/opt"
cp -a "$BUNDLE" "$APPDIR/opt/ia-gui"
sed 's|{exec_path}|ia-gui|' src/ia_gui/data/ia-gui.desktop > "$APPDIR/ia-gui.desktop"
cp src/ia_gui/data/ia-gui.svg "$APPDIR/ia-gui.svg"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/opt/ia-gui/ia-gui" "$@"
EOF
chmod +x "$APPDIR/AppRun"

TOOL="${APPIMAGETOOL:-appimagetool}"
OUT="ia-gui-${VERSION}-x86_64.AppImage"
# shellcheck disable=SC2086
ARCH=x86_64 "$TOOL" ${APPIMAGETOOL_FLAGS:-} "$APPDIR" "$OUT"
echo "built: $OUT"
