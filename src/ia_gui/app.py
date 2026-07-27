"""Application entry point."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from ia_gui import __version__
from ia_gui.storage import Storage
from ia_gui.widgets.main_window import MainWindow, default_db_path


def main() -> None:
    app = QApplication(sys.argv)
    app.setOrganizationName("ia-gui")
    app.setApplicationName("ia-gui")
    app.setApplicationVersion(__version__)

    storage = Storage(default_db_path())
    window = MainWindow(storage)
    window.show()
    sys.exit(app.exec())
