#!/usr/bin/env bash
# Build a .deb around a PyInstaller one-dir bundle.
# Usage (from the repository root): build-deb.sh <version> [bundle-dir]
# Env: DEB_MAINTAINER, DEB_HOMEPAGE override the defaults;
#      DEB_TREE_ONLY=1 builds the package tree without calling dpkg-deb.
set -euo pipefail

VERSION="${1:?usage: build-deb.sh <version> [bundle-dir]}"
BUNDLE="${2:-dist/ia-gui}"

MAINTAINER="${DEB_MAINTAINER:-$(git log -1 --format='%an <%ae>' 2>/dev/null \
  || echo 'unknown <unknown@invalid>')}"
HOMEPAGE="${DEB_HOMEPAGE:-https://github.com/${GITHUB_REPOSITORY:-unknown/ia-gui}}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/ia-gui_${VERSION}_amd64"

bash packaging/linux/stage.sh "$PKG" "$BUNDLE"
mkdir -p "$PKG/DEBIAN"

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
