# ia-gui

A native desktop uploader for the [Internet Archive](https://archive.org), built with PySide6
and the [internetarchive](https://archive.org/developers/internetarchive/) Python library —
because the web uploader is not very reliable, especially for large uploads.

<img width="3840" height="2085" alt="Screenshot_20260727_185607" src="https://github.com/user-attachments/assets/a7986584-cd00-4df5-a894-679ac1b50736" />

## Features

- Three-pane layout: upload history, upload editor, and a library of templates and drafts
- Drag & drop files or folders into the upload form
- Per-file upload progress, automatic retries, and resume of failed uploads
  (files already present on the item are skipped by checksum; files archive.org accepted
  before an interruption are not sent again — if archive.org does not list them yet, the
  upload checks once more after a short wait and otherwise stays open to retry later)
- **File → Upload attempts** sets the maximum attempts per file from the next upload.
  The default of 3 allows up to 2 retries. Set 1 to disable retries.
  The first attempt for each file starts immediately. The retry delay starts at
  30 seconds and doubles with each retry, up to 10 minutes. You can cancel while waiting.
- Templates: reusable pre-filled forms — apply one, tweak it, save it back or save as new
- Drafts: work-in-progress uploads including the selected files
- Upload history combining uploads made by the app with items fetched from your
  archive.org account
- Identifier availability check and auto-suggestion from the title
- Custom metadata key/value pairs, same as the web uploader's "additional metadata"

## Installation

Prebuilt packages are on the
[releases page](https://github.com/Xitee1/ia-gui/releases). All of them bundle
Python and Qt, so nothing else is required:

| Package | For | Install |
|---|---|---|
| `ia-gui_<version>_amd64.deb` | Debian, Ubuntu, Mint, … | `sudo apt install ./ia-gui_<version>_amd64.deb` |
| `ia-gui-<version>-1.x86_64.rpm` | Fedora, openSUSE, … | `sudo dnf install ./ia-gui-<version>-1.x86_64.rpm` |
| `ia-gui-<version>-x86_64.AppImage` | any distribution | `chmod +x` and run — no installation |
| `ia-gui-<version>-macos-arm64.zip` | Mac with Apple silicon (M-series) | Extract the ZIP and open `ia-gui.app` |
| `ia-gui-<version>-macos-x86_64.zip` | Intel Mac | Extract the ZIP and open `ia-gui.app` |
| `ia-gui-<version>-windows-x64.zip` | Windows x64 | Extract the entire ZIP and run `ia-gui.exe` inside the `ia-gui` folder |

### Arch Linux

Choose one AUR package. Both use the system Python and Qt and include the
**IA Uploader** application menu entry and icon.

- [ia-gui-git](https://aur.archlinux.org/packages/ia-gui-git) builds the latest
  `main` branch. Install with `paru -S ia-gui-git` or `yay -S ia-gui-git`.
- [ia-gui](https://aur.archlinux.org/packages/ia-gui) tracks stable releases starting with 0.1.2.
  Install with `paru -S ia-gui` or `yay -S ia-gui`.

### Building from source

- **Arch Linux** (use a release tag and a new build directory):
  run `bash packaging/arch/prepare-release.sh v0.1.2 build/arch` from the
  checkout, replacing `v0.1.2` with the desired tag, then `cd build/arch && makepkg -si`.
- **Any distribution** (needs [uv](https://docs.astral.sh/uv/) or pipx):
  `uv tool install .` and then `ia-gui --install-desktop-entry` for the
  launcher entry. Update with `uv tool install --reinstall .`

Sign in once via *File → Account…* (credentials are handled by the `internetarchive`
library and stored in its own `ia.ini`; the app never stores your password).

## Development

```sh
uv pip install -e . --group dev
.venv/bin/ruff check src
```
