#!/usr/bin/env bash
# Only publish generated metadata. Never source the PKGBUILD with SSH access.
set -euo pipefail

recipe=${1:?Usage: publish.sh recipe-directory}
version=$(sed -n 's/^pkgver=//p' "$recipe/PKGBUILD")
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
grep -Fxq 'pkgbase = ia-gui' "$recipe/.SRCINFO"
grep -Fxq $'\tpkgver = '"$version" "$recipe/.SRCINFO"
if [[ -n ${GITHUB_REF_NAME:-} && $GITHUB_REF_NAME != "v$version" ]]; then
    echo "The recipe does not match the release tag." >&2
    exit 1
fi

repo=$(mktemp -d)
git clone ssh://aur@aur.archlinux.org/ia-gui.git "$repo"
if [[ -f $repo/.SRCINFO ]]; then
    current=$(awk '$1 == "pkgver" {print $3}' "$repo/.SRCINFO")
    [[ $current =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
    if [[ $(printf '%s\n' "$current" "$version" | sort -V | head -1) != "$current" ]]; then
        echo "Refusing to replace ia-gui $current with $version." >&2
        exit 1
    fi
fi
cp "$recipe/PKGBUILD" "$recipe/.SRCINFO" "$repo/"
cd "$repo"
git add PKGBUILD .SRCINFO
if git diff --cached --quiet; then
    echo "ia-gui $version is already up to date."
    exit 0
fi
if [[ ${current:-} == "$version" ]]; then
    echo "This version already exists with different metadata." >&2
    exit 1
fi
git -c user.name=Xitee -c user.email=Xitee1@users.noreply.github.com \
    commit -m "Update ia-gui to $version"
git push origin HEAD:master
