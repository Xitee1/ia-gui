#!/usr/bin/env bash
# Build an .rpm around a PyInstaller one-dir bundle (requires fpm + rpmbuild).
# Usage (from the repository root): build-rpm.sh <version> [bundle-dir]
set -euo pipefail

VERSION="${1:?usage: build-rpm.sh <version> [bundle-dir]}"
BUNDLE="${2:-dist/ia-gui}"

MAINTAINER="${DEB_MAINTAINER:-$(git log -1 --format='%an <%ae>' 2>/dev/null \
  || echo 'unknown <unknown@invalid>')}"
HOMEPAGE="${DEB_HOMEPAGE:-https://github.com/${GITHUB_REPOSITORY:-unknown/ia-gui}}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
bash packaging/linux/stage.sh "$STAGE" "$BUNDLE"

fpm -s dir -t rpm -n ia-gui -v "$VERSION" \
  --license AGPL-3.0-or-later --architecture x86_64 \
  --maintainer "$MAINTAINER" --url "$HOMEPAGE" \
  --description "Native desktop uploader for the Internet Archive" \
  --chdir "$STAGE" opt usr

echo "built: $(ls ia-gui-*.rpm)"
