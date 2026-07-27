"""Right pane: templates and drafts."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyle,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ia_gui.models import Draft, Template
from ia_gui.widgets.common import DETAIL_ROLE, TITLE_ROLE, TwoLineDelegate, themed_icon


class _LibraryList(QWidget):
    """One tab: a list plus Load/Delete buttons and a hint line."""

    load_requested = Signal(object)
    delete_requested = Signal(object)
    rename_requested = Signal(object, str)

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self._kind = kind
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.setItemDelegate(TwoLineDelegate(self.list))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        self.list.itemDoubleClicked.connect(self._load_item)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.list, 1)

        hint = QLabel(f"Double-click a {kind} to fill the form.")
        hint.setEnabled(False)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        load = QPushButton(
            themed_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton), "Load"
        )
        load.clicked.connect(lambda: self._load_item(self.list.currentItem()))
        buttons.addWidget(load)
        delete = QPushButton(
            themed_icon("edit-delete", QStyle.StandardPixmap.SP_TrashIcon), "Delete"
        )
        delete.clicked.connect(self._delete_item)
        buttons.addWidget(delete)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def populate(self, entries: list, selected_id: int | None = None) -> None:
        self.list.clear()
        for entry in entries:
            item = QListWidgetItem()
            item.setText(entry.name)
            item.setData(TITLE_ROLE, entry.name)
            item.setData(DETAIL_ROLE, self._second_line(entry))
            item.setToolTip(entry.name)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.list.addItem(item)
            if selected_id is not None and entry.id == selected_id:
                self.list.setCurrentItem(item)

    def _second_line(self, entry) -> str:
        date = entry.updated_at[:10] if entry.updated_at else ""
        if isinstance(entry, Draft):
            count = len(entry.files)
            files = f"{count} file{'s' if count != 1 else ''}" if count else "no files"
            return f"{files} · {date}"
        parts = []
        if entry.meta.collection:
            parts.append(entry.meta.collection)
        if entry.meta.subjects:
            parts.append(f"{len(entry.meta.subjects)} tags")
        parts.append(date)
        return " · ".join(parts)

    def _load_item(self, item: QListWidgetItem | None) -> None:
        if item:
            self.load_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def _delete_item(self) -> None:
        item = self.list.currentItem()
        if not item:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        answer = QMessageBox.question(
            self,
            f"Delete {self._kind}",
            f"Delete {self._kind} “{entry.name}”? This cannot be undone.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_requested.emit(entry)

    def _context_menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if not item:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        load_action = menu.addAction("Load into form")
        rename_action = menu.addAction("Rename…")
        delete_action = menu.addAction("Delete…")
        chosen = menu.exec(self.list.mapToGlobal(pos))
        if chosen is load_action:
            self.load_requested.emit(entry)
        elif chosen is rename_action:
            name, ok = QInputDialog.getText(
                self, f"Rename {self._kind}", "New name:", text=entry.name
            )
            if ok and name.strip():
                self.rename_requested.emit(entry, name.strip())
        elif chosen is delete_action:
            self._delete_item()


class LibraryPanel(QWidget):
    template_load_requested = Signal(object)  # Template
    template_delete_requested = Signal(object)
    template_rename_requested = Signal(object, str)
    draft_load_requested = Signal(object)  # Draft
    draft_delete_requested = Signal(object)
    draft_rename_requested = Signal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        header = QLabel("Library")
        font = header.font()
        font.setBold(True)
        header.setFont(font)
        layout.addWidget(header)

        self._tabs = QTabWidget()
        self.templates = _LibraryList("template")
        self.drafts = _LibraryList("draft")
        self._tabs.addTab(self.templates, "Templates")
        self._tabs.addTab(self.drafts, "Drafts")
        layout.addWidget(self._tabs, 1)

        self.templates.load_requested.connect(self.template_load_requested)
        self.templates.delete_requested.connect(self.template_delete_requested)
        self.templates.rename_requested.connect(self.template_rename_requested)
        self.drafts.load_requested.connect(self.draft_load_requested)
        self.drafts.delete_requested.connect(self.draft_delete_requested)
        self.drafts.rename_requested.connect(self.draft_rename_requested)

    def populate_templates(self, templates: list[Template], selected_id: int | None = None) -> None:
        self.templates.populate(templates, selected_id)

    def populate_drafts(self, drafts: list[Draft], selected_id: int | None = None) -> None:
        self.drafts.populate(drafts, selected_id)

    def show_drafts_tab(self) -> None:
        self._tabs.setCurrentWidget(self.drafts)
