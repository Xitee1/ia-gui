#!/usr/bin/env bash
# Assemble a Debian package around a PyInstaller one-dir bundle.
# Usage (from the repository root): build-deb.sh <version> [bundle-dir]
# Env: DEB_MAINTAINER, DEB_HOMEPAGE override the defaults;
#      DEB_TREE_ONLY=1 builds the package tree without calling dpkg-deb.
set -euo pipefail

VERSION="${1:?usage: build-deb.sh <version> [bundle-dir]}"
BUNDLE="${2:-dist/ia-gui}"
[[ -d "$BUNDLE" ]] || { echo "bundle not found: $BUNDLE (run PyInstaller first)" >&2; exit 1; }

MAINTAINER="${DEB_MAINTAINER:-$(git log -1 --format='%an <%ae>' 2>/dev/null \
  || echo 'unknown <unknown@invalid>')}"
HOMEPAGE="${DEB_HOMEPAGE:-https://github.com/${GITHUB_REPOSITORY:-unknown/ia-gui}}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/ia-gui_${VERSION}_amd64"

mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" \
  "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/scalable/apps" \
  "$PKG/usr/share/doc/ia-gui"

cp -a "$BUNDLE" "$PKG/opt/ia-gui"
ln -s /opt/ia-gui/ia-gui "$PKG/usr/bin/ia-gui"
sed 's|{exec_path}|/usr/bin/ia-gui|' src/ia_gui/data/ia-gui.desktop \
  > "$PKG/usr/share/applications/ia-gui.desktop"
cp src/ia_gui/data/ia-gui.svg "$PKG/usr/share/icons/hicolor/scalable/apps/ia-gui.svg"
cp LICENSE "$PKG/usr/share/doc/ia-gui/copyright"

cat > "$PKG/DEBIAN/control" <<EOF
Package: ia-gui
Version: ${VERSION}
Section: net
Priority: optional
Architecture: amd64
Maintainer: ${MAINTAINER}
Homepage: ${HOMEPAGE}
Depends: libc6, libgl1, libegl1, libfontconfig1, libxkbcommon0, libdbus-1-3, libglib2.0-0
Recommends: xdg-desktop-portal
Description: Native desktop uploader for the Internet Archive
 Upload items to archive.org with drafts, templates, upload history,
 per-file progress, automatic retries and checksum-based resume.
 The Qt runtime is bundled; no Python installation is required.
EOF

if [[ "${DEB_TREE_ONLY:-}" == "1" ]]; then
  echo "tree-only mode; package root: $PKG"
  find "$PKG" -maxdepth 5 -not -path "*/opt/ia-gui/*" | sort
  cat "$PKG/DEBIAN/control"
  exit 0
fi

dpkg-deb --build --root-owner-group "$PKG" "ia-gui_${VERSION}_amd64.deb"
echo "built: ia-gui_${VERSION}_amd64.deb"
