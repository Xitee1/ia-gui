"""File selection area: a Dolphin-like folder tree with drag & drop,
per-file progress and system file icons.

Internally the files stay a flat list (upload order, worker row indices);
the tree is only a view built from the remote names' folder structure.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QDateTime, QFileInfo, QLocale, Qt, Signal
from PySide6.QtGui import QBrush, QIcon, QPainter, QPalette
from PySide6.QtWidgets import (
    QFileDialog,
    QFileIconProvider,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QStyle,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ia_gui import workers
from ia_gui.constants import human_size
from ia_gui.models import UploadFile
from ia_gui.widgets.common import make_secondary, themed_icon

_INDEX_ROLE = Qt.ItemDataRole.UserRole + 1
_DATE_ROLE = Qt.ItemDataRole.UserRole + 2

_STATUS_ICONS = {
    workers.FILE_DONE: ("dialog-ok-apply", QStyle.StandardPixmap.SP_DialogApplyButton),
    workers.FILE_SKIPPED: ("dialog-ok", QStyle.StandardPixmap.SP_DialogOkButton),
    workers.FILE_FAILED: ("dialog-error", QStyle.StandardPixmap.SP_MessageBoxCritical),
    workers.FILE_UNCONFIRMED: ("dialog-warning", QStyle.StandardPixmap.SP_MessageBoxWarning),
}

_STATUS_TEXT = {
    workers.FILE_HASHING: "Comparing checksums…",
    workers.FILE_UPLOADING: "Uploading…",
    workers.FILE_DONE: "Uploaded",
    workers.FILE_SKIPPED: "Skipped — identical file already on archive.org",
    workers.FILE_FAILED: "Failed",
    workers.FILE_UNCONFIRMED: "Not confirmed by archive.org yet",
}


class _DropTree(QTreeWidget):
    paths_dropped = Signal(list)
    open_key_pressed = Signal()
    delete_key_pressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.setMinimumHeight(120)
        self.setAlternatingRowColors(True)
        self.setIndentation(16)
        # Dolphin-like hover highlight. Breeze's own item hover is invisible,
        # so paint it explicitly — color derived from the theme's highlight.
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        highlight = self.palette().color(QPalette.ColorRole.Highlight)
        self.setStyleSheet(
            "QTreeView::item:hover:!selected { background-color:"
            f" rgba({highlight.red()}, {highlight.green()}, {highlight.blue()}, 0.16); }}"
        )

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.open_key_pressed.emit()
        elif event.key() == Qt.Key.Key_Delete:
            self.delete_key_pressed.emit()
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:
        if self.isEnabled() and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if self.isEnabled() and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.paths_dropped.emit(paths)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.topLevelItemCount() == 0:
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            hint = (
                "Drop files or folders here,\nor use the buttons below."
                if self.acceptDrops()
                else "No files to show."
            )
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, hint)


class FilesSection(QWidget):
    """The whole files block: folder tree, add buttons, total size."""

    files_changed = Signal()
    open_requested = Signal(object)  # UploadFile

    def __init__(self, parent=None):
        super().__init__(parent)
        self._files: list[UploadFile] = []
        self._locked = False
        self._items: dict[int, QTreeWidgetItem] = {}
        self._remove_buttons: list[QToolButton] = []
        self._icons = QFileIconProvider()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._tree = _DropTree()
        self._tree.setHeaderLabels(["Name", "Size", "Modified", ""])
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._tree.setColumnWidth(2, 150)
        self._tree.setColumnWidth(3, 34)
        self._tree.paths_dropped.connect(self.add_paths)
        self._tree.itemDoubleClicked.connect(self._open_item)
        self._tree.open_key_pressed.connect(
            lambda: self._open_item(self._tree.currentItem(), 0)
        )
        self._tree.delete_key_pressed.connect(self._remove_selected)
        layout.addWidget(self._tree, 1)

        buttons = QHBoxLayout()
        self._add_files = QPushButton(
            themed_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton), "Add files…"
        )
        self._add_files.setMinimumHeight(30)
        self._add_files.clicked.connect(self._pick_files)
        self._add_folder = QPushButton(
            themed_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon), "Add folder…"
        )
        self._add_folder.setMinimumHeight(30)
        self._add_folder.clicked.connect(self._pick_folder)
        buttons.addWidget(self._add_files)
        buttons.addWidget(self._add_folder)
        buttons.addStretch(1)
        self._total = make_secondary(QLabel(""))
        buttons.addWidget(self._total)
        layout.addLayout(buttons)

    # ---------------- data ----------------

    def files(self) -> list[UploadFile]:
        return list(self._files)

    def set_files(self, files: list[UploadFile]) -> None:
        self._files = list(files)
        self._rebuild()

    def clear(self) -> None:
        self.set_files([])

    def add_paths(self, paths: list[str]) -> None:
        if self._locked:
            return
        existing = {f.path for f in self._files}
        for raw in paths:
            path = Path(raw)
            if path.is_dir():
                for root, dirs, names in os.walk(path):
                    dirs.sort()
                    for name in sorted(names):
                        full = Path(root) / name
                        remote = f"{path.name}/{full.relative_to(path)}"
                        if str(full) not in existing:
                            existing.add(str(full))
                            self._files.append(UploadFile.from_path(str(full), remote))
            elif path.is_file() and str(path) not in existing:
                existing.add(str(path))
                self._files.append(UploadFile.from_path(str(path)))
        self._rebuild()

    def total_bytes(self) -> int:
        return sum(f.size for f in self._files)

    # ---------------- upload feedback ----------------

    def set_file_progress(self, row: int, sent: int, total: int) -> None:
        item = self._items.get(row)
        if item is None:
            return
        bar = self._tree.itemWidget(item, 2)
        if bar is None:
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setMaximumHeight(14)
            self._tree.setItemWidget(item, 2, bar)
        bar.setValue(round(sent / total * 1000) if total else 0)

    def set_file_status(self, row: int, status: str, detail: str) -> None:
        item = self._items.get(row)
        if item is None:
            return
        tooltip = _STATUS_TEXT.get(status, status)
        if detail:
            tooltip += f"\n{detail}"
        item.setToolTip(2, tooltip)
        if status == workers.FILE_HASHING:
            item.setText(2, "checking…")
        elif status == workers.FILE_UPLOADING:
            item.setText(2, "")
        elif status == workers.FILE_DONE and self._tree.itemWidget(item, 2) is not None:
            self._tree.itemWidget(item, 2).setValue(1000)
        else:
            self._tree.removeItemWidget(item, 2)
            item.setText(2, item.data(2, _DATE_ROLE) or "")
            icon_name, fallback = _STATUS_ICONS[status]
            item.setIcon(2, themed_icon(icon_name, fallback))

    def reset_progress(self) -> None:
        for item in self._items.values():
            self._tree.removeItemWidget(item, 2)
            item.setIcon(2, QIcon())
            item.setText(2, item.data(2, _DATE_ROLE) or "")
            item.setToolTip(2, "")

    # ---------------- state ----------------

    def set_locked(self, locked: bool) -> None:
        self._locked = locked
        self._add_files.setEnabled(not locked)
        self._add_folder.setEnabled(not locked)
        self._tree.setAcceptDrops(not locked)
        for button in self._remove_buttons:
            button.setEnabled(not locked)

    # ---------------- internals ----------------

    def _rebuild(self) -> None:
        self._tree.clear()
        self._items = {}
        self._remove_buttons = []

        root: dict = {"dirs": {}, "files": []}
        for index, f in enumerate(self._files):
            parts = f.remote_name.split("/")
            node = root
            for part in parts[:-1]:
                node = node["dirs"].setdefault(part, {"dirs": {}, "files": []})
            node["files"].append((index, f, parts[-1]))

        folder_icon = self._icons.icon(QFileIconProvider.IconType.Folder)
        generic_icon = self._icons.icon(QFileIconProvider.IconType.File)
        muted = self.palette().color(QPalette.ColorRole.Text)
        muted.setAlphaF(0.7)
        muted_brush = QBrush(muted)

        def add_item(parent: QTreeWidgetItem | None, item: QTreeWidgetItem) -> None:
            if parent is None:
                self._tree.addTopLevelItem(item)
            else:
                parent.addChild(item)

        def set_date(item: QTreeWidgetItem, timestamp: float) -> None:
            text = self._date_text(timestamp)
            item.setText(2, text)
            item.setData(2, _DATE_ROLE, text)
            item.setForeground(2, muted_brush)

        def build(node: dict, parent: QTreeWidgetItem | None) -> tuple[int, bool, list[int], float]:
            total = 0
            has_remote = False
            indices: list[int] = []
            newest = 0.0
            for name in sorted(node["dirs"], key=str.lower):
                item = QTreeWidgetItem([name])
                item.setIcon(0, folder_icon)
                add_item(parent, item)
                sub_total, sub_remote, sub_indices, sub_newest = build(node["dirs"][name], item)
                item.setText(1, human_size(sub_total))
                item.setTextAlignment(
                    1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                item.setForeground(1, muted_brush)
                set_date(item, sub_newest)
                if sub_indices and not sub_remote:
                    self._add_remove_button(item, sub_indices, "Remove folder from upload")
                total += sub_total
                has_remote |= sub_remote
                indices += sub_indices
                newest = max(newest, sub_newest)
            for index, f, basename in sorted(node["files"], key=lambda t: t[2].lower()):
                label = basename
                if not f.remote and not f.exists:
                    label += "  (file not found)"
                item = QTreeWidgetItem([label])
                if f.remote:
                    item.setIcon(0, generic_icon)
                    item.setToolTip(0, "Stored on archive.org — double-click to open in browser.")
                elif f.exists:
                    item.setIcon(0, self._icons.icon(QFileInfo(f.path)))
                    item.setToolTip(0, f"{f.path}\nDouble-click to open.")
                else:
                    item.setIcon(0, generic_icon)
                    item.setToolTip(0, f"{f.path}\n\nThis file no longer exists on disk.")
                item.setData(0, _INDEX_ROLE, index)
                item.setText(1, human_size(f.size))
                item.setTextAlignment(
                    1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                item.setForeground(1, muted_brush)
                timestamp = self._mtime_of(f)
                set_date(item, timestamp)
                add_item(parent, item)
                self._items[index] = item
                if not f.remote:
                    self._add_remove_button(item, [index], "Remove from upload")
                total += f.size
                has_remote |= f.remote
                indices.append(index)
                newest = max(newest, timestamp)
            return total, has_remote, indices, newest

        build(root, None)
        self._tree.expandAll()

        count = len(self._files)
        self._total.setText(
            f"{count} file{'s' if count != 1 else ''} · {human_size(self.total_bytes())}"
            if count
            else ""
        )
        self.files_changed.emit()

    @staticmethod
    def _mtime_of(f: UploadFile) -> float:
        if f.remote:
            return f.mtime
        try:
            return Path(f.path).stat().st_mtime
        except OSError:
            return 0.0

    @staticmethod
    def _date_text(timestamp: float) -> str:
        if not timestamp:
            return ""
        return QLocale().toString(
            QDateTime.fromSecsSinceEpoch(int(timestamp)), QLocale.FormatType.ShortFormat
        )

    def _open_item(self, item: QTreeWidgetItem | None, _column: int = 0) -> None:
        if item is None:
            return
        index = item.data(0, _INDEX_ROLE)
        if index is None:
            return  # folder: double-click toggles expansion natively
        if 0 <= index < len(self._files):
            self.open_requested.emit(self._files[index])

    def _remove_selected(self) -> None:
        """Delete key: remove all selected files (and folders' contents)."""
        if self._locked:
            return
        indices: set[int] = set()

        def collect(item: QTreeWidgetItem) -> None:
            index = item.data(0, _INDEX_ROLE)
            if index is not None:
                indices.add(index)
            for child_row in range(item.childCount()):
                collect(item.child(child_row))

        for item in self._tree.selectedItems():
            collect(item)
        if indices:
            self._remove_indices(sorted(indices))

    def _add_remove_button(self, item: QTreeWidgetItem, indices: list[int], tooltip: str) -> None:
        button = QToolButton()
        button.setIcon(themed_icon("list-remove", QStyle.StandardPixmap.SP_DialogCloseButton))
        button.setAutoRaise(True)
        button.setToolTip(tooltip)
        button.setEnabled(not self._locked)
        button.clicked.connect(lambda _=False, indices=list(indices): self._remove_indices(indices))
        self._remove_buttons.append(button)
        self._tree.setItemWidget(item, 3, button)

    def _remove_indices(self, indices: list[int]) -> None:
        if self._locked:
            return
        for index in sorted(set(indices), reverse=True):
            if 0 <= index < len(self._files):
                del self._files[index]
        self._rebuild()

    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files to upload")
        if paths:
            self.add_paths(paths)

    def _pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Add folder to upload")
        if path:
            self.add_paths([path])
