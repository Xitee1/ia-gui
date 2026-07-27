"""Desktop integration: launcher entry, icon, lookup helpers."""

from __future__ import annotations

import os
import shutil
import sys
from importlib import resources
from pathlib import Path

_ENTRY_NAME = "ia-gui.desktop"
_ICON_NAME = "ia-gui.svg"


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def icon_file() -> str:
    """Path of the bundled application icon."""
    return str(resources.files("ia_gui.data") / _ICON_NAME)


def desktop_entry_installed() -> bool:
    """True if an ia-gui.desktop is visible to the desktop environment."""
    candidates = [_data_home() / "applications" / _ENTRY_NAME]
    for base in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if base:
            candidates.append(Path(base) / "applications" / _ENTRY_NAME)
    return any(path.is_file() for path in candidates)


def _exec_command() -> str:
    """Command line the launcher should run — robust regardless of how the
    install command itself was invoked."""
    which = shutil.which("ia-gui")
    if which:
        parts = [which]
    else:
        candidate = Path(sys.argv[0])
        if candidate.name.startswith("ia-gui") and candidate.is_file():
            parts = [str(candidate.resolve())]
        else:
            parts = [sys.executable, "-m", "ia_gui"]
    return " ".join(f'"{part}"' if " " in part else part for part in parts)


def install_desktop_entry() -> Path:
    """Install the launcher entry and icon for the current user."""
    data = resources.files("ia_gui.data")

    icon_dir = _data_home() / "icons" / "hicolor" / "scalable" / "apps"
    icon_dir.mkdir(parents=True, exist_ok=True)
    (icon_dir / _ICON_NAME).write_bytes((data / _ICON_NAME).read_bytes())

    entry = (data / _ENTRY_NAME).read_text(encoding="utf-8")
    entry = entry.replace("{exec_path}", _exec_command())

    apps_dir = _data_home() / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    target = apps_dir / _ENTRY_NAME
    target.write_text(entry, encoding="utf-8")
    return target
