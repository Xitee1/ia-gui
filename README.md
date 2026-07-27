# ia-gui

A native desktop uploader for the [Internet Archive](https://archive.org), built with PySide6
and the [internetarchive](https://archive.org/developers/internetarchive/) Python library —
because the web uploader is not very reliable, especially for large uploads.

## Features

- Three-pane layout: upload history, upload editor, and a library of templates and drafts
- Drag & drop files or folders into the upload form
- Per-file upload progress, automatic retries, and resume of failed uploads
  (files already present on the item are skipped by checksum)
- Templates: reusable pre-filled forms — apply one, tweak it, save it back or save as new
- Drafts: work-in-progress uploads including the selected files
- Upload history combining uploads made by the app with items fetched from your
  archive.org account
- Identifier availability check and auto-suggestion from the title
- Custom metadata key/value pairs, same as the web uploader's "additional metadata"

## Installation

### Debian / Ubuntu

Download the `.deb` from the releases page and install it:

```sh
sudo apt install ./ia-gui_<version>_amd64.deb
```

The package bundles Python and Qt — no other dependencies needed. Releases
are built automatically by CI whenever a `v*` tag is pushed.

### Arch Linux (recommended: real pacman package)

```sh
cd packaging/arch
makepkg -si
```

This builds and installs `ia-gui` as a regular pacman package, including the
launcher entry and icon, using the system Qt (best KDE integration).
Update: pull changes, bump `pkgver`/`pkgrel` if needed, run `makepkg -si` again.
Uninstall: `sudo pacman -R ia-gui`.

### Any distro (uv / pipx)

```sh
uv tool install .            # installs the ia-gui command (isolated, on your PATH)
ia-gui --install-desktop-entry   # adds it to your application launcher
```

Then start it from your app launcher ("IA Uploader") or by running `ia-gui`.
To update after pulling changes: `uv tool install --reinstall .`
(`pipx install .` works the same way if you prefer pipx.)

Sign in once via *File → Account…* (credentials are handled by the `internetarchive`
library and stored in its own `ia.ini`; the app never stores your password).

## Development

```sh
uv pip install -e . --group dev
.venv/bin/ruff check src
```
