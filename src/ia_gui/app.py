"""Application entry point."""

from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QApplication

from ia_gui import __version__
from ia_gui.storage import Storage
from ia_gui.widgets.main_window import MainWindow, default_db_path


def main() -> None:
    # pip-installed PySide6 cannot load KDE's plasma-integration, so file
    # dialogs would fall back to Qt's builtin widget dialog. Going through the
    # XDG desktop portal gives the native (Dolphin-style) KDE file dialogs.
    # Overridable via the environment; harmless where no portal is running.
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_QPA_PLATFORMTHEME", "xdgdesktopportal")
    app = QApplication(sys.argv)
    app.setOrganizationName("ia-gui")
    app.setApplicationName("ia-gui")
    app.setApplicationVersion(__version__)

    storage = Storage(default_db_path())
    window = MainWindow(storage)
    window.show()
    sys.exit(app.exec())
