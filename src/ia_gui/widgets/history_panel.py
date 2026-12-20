"""Left pane: upload history (local uploads merged with the IA account)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ia_gui import models
from ia_gui.constants import human_size
from ia_gui.models import HistoryEntry
from ia_gui.widgets.common import (
    DETAIL2_RIGHT_ROLE,
    DETAIL2_ROLE,
    DETAIL_ROLE,
    PILL_TEXT_ROLE,
    PROGRESS_ROLE,
    STATUS_KEY_ROLE,
    TITLE_ROLE,
    TwoLineDelegate,
    make_heading,
    themed_icon,
)

_STATUS_PILLS = {
    models.STATUS_UPLOADED: ("✓ uploaded", "ok"),
    models.STATUS_UPLOADING: ("↑ uploading", "busy"),
    models.STATUS_FAILED: ("✕ failed", "err"),
    models.STATUS_CANCELED: ("⏸ canceled", "warn"),
    models.STATUS_UNCONFIRMED: ("… unconfirmed", "warn"),
}


class HistoryPanel(QWidget):
    new_upload_requested = Signal()
    entry_activated = Signal(object)  # HistoryEntry
    refresh_requested = Signal()
    load_more_requested = Signal()
    remove_requested = Signal(object)  # HistoryEntry

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        new_button = QPushButton(
            themed_icon("list-add", QStyle.StandardPixmap.SP_FileDialogNewFolder), "New upload"
        )
        new_button.setMinimumHeight(34)
        new_button.setToolTip("Start a new, empty upload (Ctrl+N)")
        new_button.clicked.connect(self.new_upload_requested)
        layout.addWidget(new_button)

        header = QHBoxLayout()
        header.addWidget(make_heading(QLabel("History")))
        header.addStretch(1)
        self._refresh = QToolButton()
        self._refresh.setIcon(themed_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload))
        self._refresh.setToolTip("Fetch your uploads from archive.org")
        self._refresh.setAutoRaise(True)
        self._refresh.clicked.connect(self.refresh_requested)
        header.addWidget(self._refresh)
        layout.addLayout(header)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Search uploads…")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumHeight(30)
        self._search.textChanged.connect(self._apply_filter)
        layout.addWidget(self._search)

        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        self._list.setItemDelegate(TwoLineDelegate(self._list))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setUniformItemSizes(True)
        self._list.itemClicked.connect(self._item_clicked)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self._list, 1)

        self._load_more = QPushButton("Load more from archive.org")
        self._load_more.hide()
        self._load_more.clicked.connect(self.load_more_requested)
        layout.addWidget(self._load_more)

    def set_refreshing(self, refreshing: bool) -> None:
        self._refresh.setEnabled(not refreshing)
        self._load_more.setEnabled(not refreshing)

    def set_more_available(self, available: bool) -> None:
        self._load_more.setVisible(available)

    def populate(self, entries: list[HistoryEntry]) -> None:
        selected = self.selected_identifier()
        self._list.clear()
        for entry in entries:
            item = QListWidgetItem()
            date = (entry.updated_at or "")[:10]
            size = human_size(entry.total_bytes) if entry.total_bytes else ""
            item.setText(entry.title)
            item.setData(TITLE_ROLE, entry.title)
            item.setData(DETAIL_ROLE, entry.identifier)
            item.setData(DETAIL2_ROLE, date)
            item.setData(DETAIL2_RIGHT_ROLE, size)
            pill_text, status_key = _STATUS_PILLS.get(entry.status, ("", ""))
            item.setData(PILL_TEXT_ROLE, pill_text)
            item.setData(STATUS_KEY_ROLE, status_key)
            tooltip = (
                f"{entry.title}\narchive.org/details/{entry.identifier}\nStatus: {entry.status}"
            )
            if entry.detail:
                tooltip += f"\n{entry.detail}"
            tooltip += (
                "\nFetched from your archive.org account"
                if entry.source == "ia"
                else "\nUploaded with ia-gui"
            )
            item.setToolTip(tooltip)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self._list.addItem(item)
        self._apply_filter()
        if selected:
            self.select_identifier(selected)

    def set_upload_progress(self, identifier: str, done_bytes: int, total_bytes: int) -> None:
        """Paint overall progress onto the entry's card while it uploads.
        Cleared automatically on the next populate()."""
        permille = round(done_bytes / total_bytes * 1000) if total_bytes else 0
        for row in range(self._list.count()):
            item = self._list.item(row)
            entry = item.data(Qt.ItemDataRole.UserRole)
            if entry.identifier == identifier:
                item.setData(PROGRESS_ROLE, permille)
                return

    def selected_identifier(self) -> str | None:
        item = self._list.currentItem()
        entry = item.data(Qt.ItemDataRole.UserRole) if item else None
        return entry.identifier if entry else None

    def select_identifier(self, identifier: str) -> None:
        for row in range(self._list.count()):
            entry = self._list.item(row).data(Qt.ItemDataRole.UserRole)
            if entry.identifier == identifier:
                self._list.setCurrentRow(row)
                return

    def clear_selection(self) -> None:
        self._list.clearSelection()
        self._list.setCurrentItem(None)

    # ---------------- internals ----------------

    def _item_clicked(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry:
            self.entry_activated.emit(entry)

    def _apply_filter(self) -> None:
        needle = self._search.text().strip().lower()
        for row in range(self._list.count()):
            item = self._list.item(row)
            entry = item.data(Qt.ItemDataRole.UserRole)
            haystack = f"{entry.title} {entry.identifier}".lower()
            item.setHidden(bool(needle) and needle not in haystack)

    def _context_menu(self, pos) -> None:
        item = self._list.itemAt(pos)
        if not item:
            return
        entry: HistoryEntry = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        open_action = menu.addAction("Open on archive.org")
        remove_action = None
        if entry.source == "local":
            remove_action = menu.addAction("Remove from history")
        chosen = menu.exec(self._list.mapToGlobal(pos))
        if chosen is open_action:
            QDesktopServices.openUrl(QUrl(f"https://archive.org/details/{entry.identifier}"))
        elif remove_action is not None and chosen is remove_action:
            self.remove_requested.emit(entry)
