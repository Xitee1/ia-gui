#!/usr/bin/env bash
# Generate a recipe for a release tag or test a checkout archive on stdin.
set -euo pipefail

tag=${1:?Usage: prepare-release.sh vX.Y.Z output-directory [--from-stdin]}
out=${2:?Missing output directory}
if [[ ! $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "Expected a stable vX.Y.Z tag, got $tag" >&2
    exit 1
fi

version=${tag#v}
archive="ia-gui-$version.tar.gz"
mkdir -p "$(dirname "$out")"
mkdir "$out"
cp "$(dirname "$0")/PKGBUILD" "$out/"
cd "$out"
if [[ ${3:-} == --from-stdin ]]; then
    cat > "$archive"
    # A checkout is local to this build. Never fetch a same-version release.
    sed -i "s/^source=.*/source=('$archive')/" PKGBUILD
else
    curl --fail --location --silent --show-error --retry 3 \
        "https://github.com/Xitee1/ia-gui/archive/refs/tags/$tag.tar.gz" -o "$archive"
fi
checksum=$(sha256sum "$archive" | cut -d ' ' -f1)

# The first releases used MIT. Read the metadata from the actual source
# archive, and never put unvalidated text from the archive into a PKGBUILD.
license=$(bsdtar -xOf "$archive" "ia-gui-$version/pyproject.toml" | python -c '
import sys, tomllib
project = tomllib.load(sys.stdin.buffer)["project"]
if project["name"] != "ia-gui" or project["version"] != sys.argv[1]:
    sys.exit("Source metadata does not match the release tag")
print(project["license"])
' "$version")
case "$license" in
    MIT|AGPL-3.0-or-later) ;;
    *) echo "Unexpected project license: $license" >&2; exit 1 ;;
esac
sed -i -e "s/^pkgver=.*/pkgver=$version/" \
       -e "s/^license=.*/license=('$license')/" \
       -e "s/^sha256sums=.*/sha256sums=('$checksum')/" PKGBUILD
makepkg --printsrcinfo > .SRCINFO
