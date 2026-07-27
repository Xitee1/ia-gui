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
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ia_gui import models
from ia_gui.constants import human_size
from ia_gui.models import HistoryEntry
from ia_gui.widgets.common import DETAIL_ROLE, TITLE_ROLE, TwoLineDelegate, themed_icon

_STATUS_ICONS = {
    models.STATUS_UPLOADED: ("dialog-ok-apply", QStyle.StandardPixmap.SP_DialogApplyButton),
    models.STATUS_UPLOADING: ("view-refresh", QStyle.StandardPixmap.SP_BrowserReload),
    models.STATUS_FAILED: ("dialog-error", QStyle.StandardPixmap.SP_MessageBoxCritical),
    models.STATUS_CANCELED: ("dialog-warning", QStyle.StandardPixmap.SP_MessageBoxWarning),
}


class HistoryPanel(QWidget):
    entry_activated = Signal(object)  # HistoryEntry
    refresh_requested = Signal()
    remove_requested = Signal(object)  # HistoryEntry

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        header = QHBoxLayout()
        title = QLabel("History")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        header.addWidget(title)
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

    def set_refreshing(self, refreshing: bool) -> None:
        self._refresh.setEnabled(not refreshing)

    def populate(self, entries: list[HistoryEntry]) -> None:
        selected = self.selected_identifier()
        self._list.clear()
        for entry in entries:
            item = QListWidgetItem()
            date = (entry.updated_at or "")[:10]
            size = human_size(entry.total_bytes) if entry.total_bytes else ""
            second = " · ".join(p for p in (entry.identifier, date, size) if p)
            item.setText(entry.title)
            item.setData(TITLE_ROLE, entry.title)
            item.setData(DETAIL_ROLE, second)
            icon_name, fallback = _STATUS_ICONS.get(entry.status, ("", None))
            if icon_name:
                item.setIcon(themed_icon(icon_name, fallback))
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
