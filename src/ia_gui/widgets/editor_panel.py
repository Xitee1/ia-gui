"""Center pane: the upload form."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QIntValidator, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ia_gui.constants import COLLECTIONS, LANGUAGES, slugify_identifier
from ia_gui.models import ItemMetadata, UploadFile
from ia_gui.textutil import html_to_text
from ia_gui.widgets.common import (
    accent_button_css,
    card,
    make_secondary,
    semantic_color,
    themed_icon,
)
from ia_gui.widgets.files_section import FilesSection
from ia_gui.widgets.license_selector import LicenseSelector


class _Banner(QFrame):
    """Contextual bar above the form (read-only notice, failure notice, …)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)
        self._icon = QLabel()
        layout.addWidget(self._icon)
        self._label = QLabel()
        self._label.setWordWrap(True)
        layout.addWidget(self._label, 1)
        self._buttons = QHBoxLayout()
        self._buttons.setSpacing(6)
        layout.addLayout(self._buttons)
        self.hide()

    _FALLBACKS = {
        "dialog-error": QStyle.StandardPixmap.SP_MessageBoxCritical,
        "dialog-warning": QStyle.StandardPixmap.SP_MessageBoxWarning,
        "dialog-information": QStyle.StandardPixmap.SP_MessageBoxInformation,
    }

    def show_message(self, text: str, icon_name: str, buttons: list[tuple[str, object]]) -> None:
        while self._buttons.count():
            widget = self._buttons.takeAt(0).widget()
            if widget:
                # hide immediately: a widget taken out of a layout stays
                # visible in its parent until the deferred delete runs
                widget.hide()
                widget.deleteLater()
        fallback = self._FALLBACKS.get(icon_name, QStyle.StandardPixmap.SP_MessageBoxInformation)
        self._icon.setPixmap(themed_icon(icon_name, fallback).pixmap(22, 22))
        self._label.setText(text)
        for label, callback in buttons:
            button = QPushButton(label)
            button.clicked.connect(callback)
            self._buttons.addWidget(button)
        self.show()


class _UploadBar(QFrame):
    """Overall upload progress, shown above the form while an upload runs —
    it stays visible when the user navigates elsewhere in the meantime."""

    cancel_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)
        self._label = QLabel()
        layout.addWidget(self._label)
        self._bar = QProgressBar()
        self._bar.setRange(0, 1000)
        self._bar.setMinimumWidth(160)
        layout.addWidget(self._bar, 1)
        self._detail = make_secondary(QLabel())
        layout.addWidget(self._detail)
        self._cancel = QPushButton("Cancel")
        self._cancel.clicked.connect(self.cancel_clicked)
        layout.addWidget(self._cancel)
        self.hide()

    def start(self, title: str) -> None:
        metrics = self._label.fontMetrics()
        self._label.setText(
            "Uploading " + metrics.elidedText(f"“{title}”", Qt.TextElideMode.ElideMiddle, 260)
        )
        self._label.setToolTip(title)
        self._bar.setValue(0)
        self._detail.setText("")
        self.show()

    def set_progress(self, done: int, total: int, detail: str) -> None:
        self._bar.setValue(round(done / total * 1000) if total else 0)
        self._detail.setText(detail)


class DateEdit(QWidget):
    """Date as separate year / month / day fields (like the archive.org
    uploader), producing YYYY, YYYY-MM or YYYY-MM-DD. Values that do not fit
    that shape (e.g. "ca. 1950s") are kept verbatim until a field is edited."""

    # leading YYYY[-MM[-DD]], tolerating a time suffix ("2019-10-19 14:23:11")
    _PATTERN = re.compile(r"\s*(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?([T\s].*)?$")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._raw: str | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        def field(placeholder: str, digits: int) -> QLineEdit:
            edit = QLineEdit()
            edit.setPlaceholderText(placeholder)
            edit.setMaxLength(digits)
            edit.setValidator(QIntValidator(0, 10**digits - 1, edit))
            edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
            edit.setMinimumHeight(30)
            edit.setFixedWidth(edit.fontMetrics().horizontalAdvance("0" * digits) + 26)
            edit.textEdited.connect(self._edited)
            row.addWidget(edit)
            return edit

        self.year = field("YYYY", 4)
        row.addWidget(make_secondary(QLabel("–")))
        self.month = field("MM", 2)
        row.addWidget(make_secondary(QLabel("–")))
        self.day = field("DD", 2)
        row.addStretch(1)
        self.year.textEdited.connect(lambda t: self.month.setFocus() if len(t) == 4 else None)
        self.month.textEdited.connect(lambda t: self.day.setFocus() if len(t) == 2 else None)
        self.setToolTip("Leave month or day empty for a partial date.")

    def date(self) -> str:
        if self._raw is not None:
            return self._raw
        year = self.year.text().strip()
        if not year:
            return ""
        out = year
        month = self.month.text().strip()
        if month:
            out += "-" + month.zfill(2)
            day = self.day.text().strip()
            if day:
                out += "-" + day.zfill(2)
        return out

    def set_date(self, value: str) -> None:
        self._raw = None
        match = self._PATTERN.match(value) if value.strip() else None
        if value.strip() and match is None:
            self._raw = value  # returned as-is by date() until a field is edited
            self.setToolTip(f"Date kept verbatim (not YYYY-MM-DD): {value}")
        else:
            self.setToolTip("Leave month or day empty for a partial date.")
        year, month, day = match.groups()[:3] if match else ("", "", "")
        self.year.setText(year or "")
        self.month.setText(month.zfill(2) if month else "")
        self.day.setText(day.zfill(2) if day else "")

    def setReadOnly(self, read_only: bool) -> None:  # matches QLineEdit's API
        for edit in (self.year, self.month, self.day):
            edit.setReadOnly(read_only)

    def _edited(self, _text: str) -> None:
        self._raw = None
        self.setToolTip("Leave month or day empty for a partial date.")


class EditorPanel(QWidget):
    upload_clicked = Signal()
    cancel_clicked = Signal()
    save_draft_clicked = Signal()
    save_template_clicked = Signal()
    save_new_template_clicked = Signal()
    check_identifier_clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._read_only = False
        self._uploading = False
        self._ident_status = ""
        self._ident_kind = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self.banner = _Banner()
        outer.addWidget(self.banner)
        self.upload_bar = _UploadBar()
        outer.addWidget(self.upload_bar)

        # metadata form left, files right — like the archive.org uploader
        content = QHBoxLayout()
        content.setSpacing(12)
        outer.addLayout(content, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        form_host = QWidget()
        scroll.setWidget(form_host)
        content.addWidget(scroll, 3)

        column = QVBoxLayout(form_host)
        column.setContentsMargins(0, 2, 8, 6)
        column.setSpacing(14)

        accent = self.palette().color(QPalette.ColorRole.Highlight).name()

        def req_label(text: str) -> QLabel:
            label = QLabel(f"{text} <span style='color:{accent}'>*</span>")
            label.setToolTip("Required")
            return label

        def form_layout() -> QFormLayout:
            form = QFormLayout()
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
            form.setContentsMargins(0, 0, 0, 0)
            form.setVerticalSpacing(10)
            form.setHorizontalSpacing(16)
            return form

        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)

        # ----- files (right column) -----
        files_card, files_layout = card("Files", "drag & drop")
        files_card.setMinimumWidth(300)
        self.files = FilesSection()
        files_layout.addWidget(self.files, 1)
        content.addWidget(files_card, 2)

        # ----- required metadata -----
        required_card, required_layout = card("Required")
        form = form_layout()
        required_layout.addLayout(form)

        self.title_edit = QLineEdit()
        self.title_edit.setMinimumHeight(30)
        self.title_edit.setPlaceholderText("Item title")
        self.title_edit.textChanged.connect(self._title_changed)
        form.addRow(req_label("Title"), self.title_edit)

        ident_row = QHBoxLayout()
        self.identifier_edit = QLineEdit()
        self.identifier_edit.setMinimumHeight(30)
        self.identifier_edit.setFont(mono)
        self.identifier_edit.setPlaceholderText("leave empty to derive from title")
        self.identifier_edit.textChanged.connect(self._identifier_changed)
        ident_row.addWidget(self.identifier_edit, 1)
        self.check_button = QToolButton()
        self.check_button.setText("Check")
        self.check_button.setToolTip("Check whether this identifier is still available")
        self.check_button.clicked.connect(
            lambda: self.check_identifier_clicked.emit(self.effective_identifier())
        )
        ident_row.addWidget(self.check_button)
        ident_host = QWidget()
        ident_column = QVBoxLayout(ident_host)
        ident_column.setContentsMargins(0, 0, 0, 0)
        ident_column.setSpacing(2)
        ident_column.addLayout(ident_row)
        self.identifier_note = QLabel()
        self.identifier_note.setTextFormat(Qt.TextFormat.RichText)
        ident_column.addWidget(self.identifier_note)
        form.addRow(req_label("Identifier"), ident_host)

        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("What is this item? Where does it come from?")
        self.description_edit.setMinimumHeight(120)
        self.description_edit.setMaximumHeight(240)
        form.addRow(req_label("Description"), self.description_edit)

        self.subjects_edit = QLineEdit()
        self.subjects_edit.setMinimumHeight(30)
        self.subjects_edit.setPlaceholderText("comma-separated, e.g. minecraft, backup, german")
        form.addRow(req_label("Subject tags"), self.subjects_edit)

        self.collection_combo = QComboBox()
        self.collection_combo.setEditable(True)
        self.collection_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.collection_combo.addItem("", "")
        for label, ident, _mediatype in COLLECTIONS:
            self.collection_combo.addItem(label, ident)
        self.collection_combo.setMinimumHeight(30)
        self.collection_combo.lineEdit().setPlaceholderText(
            "pick one, or type a collection identifier"
        )
        form.addRow(req_label("Collection"), self.collection_combo)
        column.addWidget(required_card)

        # ----- optional metadata -----
        optional_card, optional_layout = card("Optional")
        optional_form = form_layout()
        optional_layout.addLayout(optional_form)

        self.creator_edit = QLineEdit()
        self.creator_edit.setMinimumHeight(30)
        self.creator_edit.setPlaceholderText("Creator of the content")
        optional_form.addRow("Creator", self.creator_edit)

        self.date_edit = DateEdit()
        optional_form.addRow("Date", self.date_edit)

        self.language_combo = QComboBox()
        self.language_combo.setMinimumHeight(30)
        self.language_combo.setEditable(True)
        self.language_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.language_combo.addItems(LANGUAGES)
        optional_form.addRow("Language", self.language_combo)

        self.license_selector = LicenseSelector()
        optional_form.addRow("License", self.license_selector)
        column.addWidget(optional_card)

        # ----- custom metadata -----
        custom_card, custom_layout = card(
            "Additional metadata", "any key : value pair the item should carry"
        )
        self.custom_table = QTableWidget(0, 2)
        self.custom_table.setHorizontalHeaderLabels(["Key", "Value"])
        self.custom_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.custom_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.custom_table.verticalHeader().hide()
        self.custom_table.setMinimumHeight(70)
        self.custom_table.setMaximumHeight(160)
        custom_layout.addWidget(self.custom_table)
        custom_buttons = QHBoxLayout()
        self._add_row = QToolButton()
        self._add_row.setIcon(themed_icon("list-add", QStyle.StandardPixmap.SP_FileDialogNewFolder))
        self._add_row.setToolTip("Add metadata field")
        self._add_row.clicked.connect(self._add_custom_row)
        self._remove_row = QToolButton()
        self._remove_row.setIcon(
            themed_icon("list-remove", QStyle.StandardPixmap.SP_DialogCloseButton)
        )
        self._remove_row.setToolTip("Remove selected metadata field")
        self._remove_row.clicked.connect(self._remove_custom_row)
        custom_buttons.addWidget(self._add_row)
        custom_buttons.addWidget(self._remove_row)
        custom_buttons.addStretch(1)
        custom_layout.addLayout(custom_buttons)
        column.addWidget(custom_card)
        column.addStretch(1)

        # ----- actions -----
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.setContentsMargins(0, 6, 0, 0)
        self.save_draft_button = QPushButton(
            themed_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton), "Save draft"
        )
        self.save_draft_button.clicked.connect(self.save_draft_clicked)
        actions.addWidget(self.save_draft_button)

        self.save_template_button = QPushButton("Save template")
        self.save_template_button.setEnabled(False)
        self.save_template_button.setToolTip("Select a template first")
        self.save_template_button.clicked.connect(self.save_template_clicked)
        actions.addWidget(self.save_template_button)

        self.save_new_template_button = QPushButton("Save as new template")
        self.save_new_template_button.clicked.connect(self.save_new_template_clicked)
        actions.addWidget(self.save_new_template_button)

        actions.addStretch(1)
        self.upload_button = QPushButton(
            themed_icon("go-up", QStyle.StandardPixmap.SP_ArrowUp), "Upload"
        )
        self.upload_button.setDefault(True)
        self.upload_button.setStyleSheet(accent_button_css(self))
        self.upload_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upload_button.clicked.connect(self._upload_or_cancel)
        actions.addWidget(self.upload_button)
        for button in (
            self.save_draft_button,
            self.save_template_button,
            self.save_new_template_button,
            self.upload_button,
        ):
            button.setMinimumHeight(32)
        outer.addLayout(actions)

        self._identifier_changed()

    # ---------------- metadata in/out ----------------

    def metadata(self) -> ItemMetadata:
        collection_text = self.collection_combo.currentText().strip()
        index = self.collection_combo.currentIndex()
        if not collection_text:
            collection = ""
        elif index >= 0 and collection_text == self.collection_combo.itemText(index):
            collection = self.collection_combo.itemData(index)
        else:
            collection = collection_text
        custom: dict[str, str] = {}
        for row in range(self.custom_table.rowCount()):
            key_item = self.custom_table.item(row, 0)
            value_item = self.custom_table.item(row, 1)
            key = key_item.text().strip() if key_item else ""
            if key:
                custom[key] = value_item.text().strip() if value_item else ""
        return ItemMetadata(
            title=self.title_edit.text().strip(),
            identifier=self.effective_identifier(),
            description=self.description_edit.toPlainText().strip(),
            subjects=[s.strip() for s in self.subjects_edit.text().split(",") if s.strip()],
            collection=collection or "",
            creator=self.creator_edit.text().strip(),
            date=self.date_edit.date(),
            language=self.language_combo.currentText().strip(),
            license_url=self.license_selector.license_url(),
            custom=custom,
        )

    def set_metadata(self, meta: ItemMetadata) -> None:
        self.title_edit.setText(meta.title)
        self.identifier_edit.setText(meta.identifier)
        self.description_edit.setPlainText(html_to_text(meta.description))
        self.subjects_edit.setText(", ".join(meta.subjects))
        index = self.collection_combo.findData(meta.collection)
        if index >= 0:
            self.collection_combo.setCurrentIndex(index)
        else:
            self.collection_combo.setEditText(meta.collection)
        self.creator_edit.setText(meta.creator)
        self.date_edit.set_date(meta.date)
        self.language_combo.setEditText(meta.language)
        self.license_selector.set_license_url(meta.license_url)
        self.custom_table.setRowCount(0)
        for key, value in meta.custom.items():
            row = self.custom_table.rowCount()
            self.custom_table.insertRow(row)
            self.custom_table.setItem(row, 0, QTableWidgetItem(key))
            self.custom_table.setItem(row, 1, QTableWidgetItem(value))
        for edit in (self.title_edit, self.subjects_edit, self.creator_edit):
            edit.setCursorPosition(0)
        self.set_identifier_status("")

    def set_files(self, files: list[UploadFile]) -> None:
        self.files.set_files(files)

    def clear_form(self) -> None:
        self.set_metadata(ItemMetadata())
        self.files.clear()
        self.banner.hide()

    def effective_identifier(self) -> str:
        return self.identifier_edit.text().strip() or slugify_identifier(self.title_edit.text())

    # ---------------- states ----------------

    def set_read_only(self, read_only: bool) -> None:
        self._read_only = read_only
        for edit in (
            self.title_edit,
            self.identifier_edit,
            self.subjects_edit,
            self.creator_edit,
            self.date_edit,
        ):
            edit.setReadOnly(read_only)
        self.description_edit.setReadOnly(read_only)
        for combo in (self.collection_combo, self.language_combo):
            combo.setEnabled(not read_only)
        self.license_selector.setEnabled(not read_only)
        self.custom_table.setEnabled(not read_only)
        self._add_row.setEnabled(not read_only)
        self._remove_row.setEnabled(not read_only)
        self.check_button.setEnabled(not read_only)
        self.files.set_locked(read_only)
        for button in (
            self.save_draft_button,
            self.save_new_template_button,
            self.upload_button,
        ):
            button.setEnabled(not read_only)
        if read_only:
            self.save_template_button.setEnabled(False)

    def is_read_only(self) -> bool:
        return self._read_only

    def set_uploading(self, uploading: bool) -> None:
        """While uploading, the Upload button turns into Cancel."""
        self._uploading = uploading
        if uploading:
            self.upload_button.setText("Cancel upload")
            self.upload_button.setIcon(
                themed_icon("process-stop", QStyle.StandardPixmap.SP_BrowserStop)
            )
            self.files.set_locked(True)
        else:
            self.upload_button.setText("Upload")
            self.upload_button.setIcon(themed_icon("go-up", QStyle.StandardPixmap.SP_ArrowUp))
            if not self._read_only:
                self.files.set_locked(False)

    def set_template_selected(self, name: str | None) -> None:
        self.save_template_button.setEnabled(name is not None and not self._read_only)
        self.save_template_button.setToolTip(
            f"Update template “{name}”" if name else "Select a template first"
        )

    def set_identifier_status(self, text: str, kind: str = "") -> None:
        """kind: "" (neutral), "ok", "warn", "err" or "busy" — colors the text."""
        self._ident_status = text
        self._ident_kind = kind
        self._identifier_changed()

    # ---------------- internals ----------------

    def _upload_or_cancel(self) -> None:
        if self._uploading:
            self.cancel_clicked.emit()
        else:
            self.upload_clicked.emit()

    def _title_changed(self) -> None:
        if not self.identifier_edit.text():
            self._identifier_changed()

    def _identifier_changed(self) -> None:
        ident = self.effective_identifier()
        c = self.palette().color(QPalette.ColorRole.WindowText)
        neutral = f"rgba({c.red()},{c.green()},{c.blue()},0.66)"
        parts = []
        if ident:
            parts.append(f"<span style='color:{neutral}'>archive.org/details/{ident}</span>")
        if self._ident_status:
            color = semantic_color(self._ident_kind, self).name() if self._ident_kind else neutral
            parts.append(f"<span style='color:{color}'>{self._ident_status}</span>")
        self.identifier_note.setText("&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts))

    def _add_custom_row(self) -> None:
        if self._read_only:
            return
        row = self.custom_table.rowCount()
        self.custom_table.insertRow(row)
        self.custom_table.setItem(row, 0, QTableWidgetItem(""))
        self.custom_table.setItem(row, 1, QTableWidgetItem(""))
        self.custom_table.editItem(self.custom_table.item(row, 0))

    def _remove_custom_row(self) -> None:
        if self._read_only:
            return
        row = self.custom_table.currentRow()
        if row >= 0:
            self.custom_table.removeRow(row)
