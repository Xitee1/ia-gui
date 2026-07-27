"""File selection area: drag & drop list with per-file progress."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ia_gui import workers
from ia_gui.constants import human_size
from ia_gui.models import UploadFile
from ia_gui.widgets.common import themed_icon

_STATUS_ICONS = {
    workers.FILE_HASHING: ("edit-find", QStyle.StandardPixmap.SP_BrowserReload),
    workers.FILE_UPLOADING: ("go-up", QStyle.StandardPixmap.SP_ArrowUp),
    workers.FILE_DONE: ("dialog-ok-apply", QStyle.StandardPixmap.SP_DialogApplyButton),
    workers.FILE_SKIPPED: ("dialog-ok", QStyle.StandardPixmap.SP_DialogOkButton),
    workers.FILE_FAILED: ("dialog-error", QStyle.StandardPixmap.SP_MessageBoxCritical),
}

_STATUS_TEXT = {
    workers.FILE_HASHING: "Comparing checksums…",
    workers.FILE_UPLOADING: "Uploading…",
    workers.FILE_DONE: "Uploaded",
    workers.FILE_SKIPPED: "Skipped — identical file already on archive.org",
    workers.FILE_FAILED: "Failed",
}


class _DropList(QListWidget):
    paths_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(96)
        self.setAlternatingRowColors(True)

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
        if self.count() == 0:
            painter = QPainter(self.viewport())
            color = self.palette().placeholderText().color()
            painter.setPen(color)
            hint = (
                "Drop files or folders here,\nor use the buttons below."
                if self.acceptDrops()
                else "No files to show."
            )
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, hint)


class _FileRow(QWidget):
    remove_clicked = Signal()

    def __init__(self, upload_file: UploadFile, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(8)
        self._status_icon = QLabel()
        self._status_icon.setFixedSize(QSize(16, 16))
        top.addWidget(self._status_icon)

        name = QLabel(upload_file.remote_name)
        if upload_file.remote:
            name.setToolTip("Stored on archive.org — no local copy known.")
        elif upload_file.exists:
            name.setToolTip(upload_file.path)
        else:
            name.setText(upload_file.remote_name + "  (file not found)")
            name.setToolTip(f"{upload_file.path}\n\nThis file no longer exists on disk.")
        top.addWidget(name, 1)

        size = QLabel(human_size(upload_file.size))
        size.setEnabled(False)  # renders in the theme's subdued text color
        top.addWidget(size)

        self._remove = QToolButton()
        self._remove.setIcon(themed_icon("list-remove", QStyle.StandardPixmap.SP_DialogCloseButton))
        self._remove.setAutoRaise(True)
        self._remove.setToolTip("Remove from upload")
        self._remove.clicked.connect(self.remove_clicked)
        if upload_file.remote:
            self._remove.hide()
        top.addWidget(self._remove)
        layout.addLayout(top)

        self._bar = QProgressBar()
        self._bar.setRange(0, 1000)
        self._bar.setMaximumHeight(14)
        self._bar.hide()
        layout.addWidget(self._bar)

    def set_removable(self, removable: bool) -> None:
        self._remove.setEnabled(removable)

    def set_progress(self, sent: int, total: int) -> None:
        self._bar.show()
        self._bar.setValue(round(sent / total * 1000) if total else 0)

    def set_status(self, status: str, detail: str) -> None:
        icon_name, fallback = _STATUS_ICONS[status]
        self._status_icon.setPixmap(themed_icon(icon_name, fallback).pixmap(16, 16))
        tooltip = _STATUS_TEXT[status]
        if detail:
            tooltip += f"\n{detail}"
        self._status_icon.setToolTip(tooltip)
        if status == workers.FILE_DONE:
            self._bar.show()
            self._bar.setValue(1000)

    def clear_status(self) -> None:
        self._status_icon.clear()
        self._status_icon.setToolTip("")
        self._bar.hide()
        self._bar.setValue(0)


class FilesSection(QWidget):
    """The whole files block: drop list, add buttons, total size."""

    files_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._files: list[UploadFile] = []
        self._locked = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._list = _DropList()
        self._list.paths_dropped.connect(self.add_paths)
        layout.addWidget(self._list)

        buttons = QHBoxLayout()
        self._add_files = QPushButton(
            themed_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton), "Add files…"
        )
        self._add_files.clicked.connect(self._pick_files)
        self._add_folder = QPushButton(
            themed_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon), "Add folder…"
        )
        self._add_folder.clicked.connect(self._pick_folder)
        buttons.addWidget(self._add_files)
        buttons.addWidget(self._add_folder)
        buttons.addStretch(1)
        self._total = QLabel("")
        self._total.setEnabled(False)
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
        widget = self._row_widget(row)
        if widget:
            widget.set_progress(sent, total)

    def set_file_status(self, row: int, status: str, detail: str) -> None:
        widget = self._row_widget(row)
        if widget:
            widget.set_status(status, detail)

    def reset_progress(self) -> None:
        for row in range(self._list.count()):
            widget = self._row_widget(row)
            if widget:
                widget.clear_status()

    # ---------------- state ----------------

    def set_locked(self, locked: bool) -> None:
        self._locked = locked
        self._add_files.setEnabled(not locked)
        self._add_folder.setEnabled(not locked)
        self._list.setAcceptDrops(not locked)
        for row in range(self._list.count()):
            widget = self._row_widget(row)
            if widget:
                widget.set_removable(not locked)

    # ---------------- internals ----------------

    def _row_widget(self, row: int) -> _FileRow | None:
        item = self._list.item(row)
        return self._list.itemWidget(item) if item else None

    def _rebuild(self) -> None:
        self._list.clear()
        for index, f in enumerate(self._files):
            item = QListWidgetItem()
            widget = _FileRow(f)
            widget.remove_clicked.connect(lambda index=index: self._remove_at(index))
            widget.set_removable(not self._locked)
            item.setSizeHint(widget.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, widget)
        count = len(self._files)
        self._total.setText(
            f"{count} file{'s' if count != 1 else ''} · {human_size(self.total_bytes())}"
            if count
            else ""
        )
        self.files_changed.emit()

    def _remove_at(self, index: int) -> None:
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
