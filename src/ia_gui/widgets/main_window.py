"""Main window: three-pane layout and all application flows."""

from __future__ import annotations

import contextlib
import json
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings, QThread, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStyle,
    QToolButton,
    QWidget,
)

from ia_gui import __version__, ia_client, models, workers
from ia_gui.constants import IDENTIFIER_RE, human_size
from ia_gui.models import Draft, HistoryEntry, ItemMetadata, Template, UploadFile
from ia_gui.power import SleepInhibitor
from ia_gui.storage import Storage
from ia_gui.widgets.account_dialog import AccountDialog
from ia_gui.widgets.common import make_secondary, themed_icon
from ia_gui.widgets.editor_panel import EditorPanel
from ia_gui.widgets.history_panel import HistoryPanel
from ia_gui.widgets.library_panel import LibraryPanel
from ia_gui.widgets.proxy_dialog import ProxyDialog, saved_proxy
from ia_gui.workers import FnWorker, UploadWorker


class MainWindow(QMainWindow):
    def __init__(self, storage: Storage):
        super().__init__()
        self.setWindowTitle("ia-gui — Internet Archive uploader")
        self.resize(1360, 880)

        self._storage = storage
        self._session = None
        self._ia_entries: list[HistoryEntry] = []
        self._uploads_iter = None
        self._selected_template: Template | None = None
        self._current_draft: Draft | None = None
        self._snapshot: tuple[ItemMetadata, list[UploadFile]] | None = None
        self._viewing: HistoryEntry | None = None
        self._upload_worker: UploadWorker | None = None
        self._uploading_identifier: str | None = None
        self._sleep_inhibitor = SleepInhibitor()
        # The upload is decoupled from the editor: these track its progress so
        # the user can keep working (browse history, edit drafts) meanwhile.
        self._upload_files: list[UploadFile] = []
        self._upload_total_bytes = 0
        self._upload_sent: dict[int, int] = {}  # row -> bytes sent
        self._upload_row_state: dict[int, tuple[str, str]] = {}  # row -> (status, detail)
        self._upload_editor_live = False  # editor still shows the uploading rows
        self._snapshot_upload_live = False
        self._upload_draft_id: int | None = None
        # upload speed: rolling window of (monotonic time, cumulative bytes)
        self._speed_window: deque[tuple[float, int]] = deque()
        self._speed_bytes = 0
        self._speed_row_sent: dict[int, int] = {}
        # Every running worker is kept here until its thread has finished;
        # dropping the last reference to a running QThread aborts the process.
        self._workers: set[QThread] = set()
        self._quitting = False  # window closed, waiting for running workers

        self.history = HistoryPanel()
        self.editor = EditorPanel()
        self.library = LibraryPanel()

        self._history_host = self._pad(self.history)
        self._library_host = self._pad(self.library)
        self._splitter = QSplitter()
        self._splitter.addWidget(self._history_host)
        self._splitter.addWidget(self._pad(self.editor))
        self._splitter.addWidget(self._library_host)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setCollapsible(1, False)
        self._splitter.setSizes([300, 730, 330])
        self.setCentralWidget(self._splitter)

        self._build_menu()
        for action in (self._history_action, self._library_action):
            button = QToolButton()
            button.setDefaultAction(action)
            button.setAutoRaise(True)
            self.statusBar().addWidget(button)
        # permanent widgets survive statusBar().showMessage(); a widget in the
        # temporary (left/center) area would be hidden by every status message
        self._speed_label = make_secondary(QLabel())
        self._speed_label.hide()
        self.statusBar().addPermanentWidget(self._speed_label)
        self._account_label = make_secondary(QLabel())
        self.statusBar().addPermanentWidget(self._account_label)

        self._ident_timer = QTimer(self)
        self._ident_timer.setSingleShot(True)
        self._ident_timer.setInterval(900)
        self._ident_timer.timeout.connect(self._auto_check_identifier)
        self.editor.identifier_edit.textEdited.connect(lambda _t: self._ident_timer.start())
        self.editor.title_edit.textEdited.connect(lambda _t: self._ident_timer.start())

        # panel signals
        self.history.new_upload_requested.connect(self._new_upload)
        self.history.entry_activated.connect(self._view_history_entry)
        self.history.refresh_requested.connect(self._refresh_ia_history)
        self.history.load_more_requested.connect(lambda: self._fetch_uploads_page(replace=False))
        self.history.remove_requested.connect(self._remove_history_entry)
        self.library.template_load_requested.connect(self._apply_template)
        self.library.template_delete_requested.connect(self._delete_template)
        self.library.template_rename_requested.connect(self._rename_template)
        self.library.draft_load_requested.connect(self._apply_draft)
        self.library.draft_delete_requested.connect(self._delete_draft)
        self.library.draft_rename_requested.connect(self._rename_draft)
        self.editor.files.open_requested.connect(self._open_upload_file)
        self.editor.upload_clicked.connect(self._start_upload)
        self.editor.cancel_clicked.connect(self._cancel_upload)
        self.editor.upload_bar.cancel_clicked.connect(self._cancel_upload)
        self.editor.save_draft_clicked.connect(self._save_draft)
        self.editor.save_template_clicked.connect(self._save_template)
        self.editor.save_new_template_clicked.connect(self._save_new_template)
        self.editor.check_identifier_clicked.connect(self._check_identifier)

        self._reload_library()
        self._reload_history_list()
        self._load_session()
        self._baseline = self._form_fingerprint()
        self._restore_window_state()
        if self._session is not None and ia_client.is_configured(self._session):
            QTimer.singleShot(0, self._refresh_ia_history)

    def _spawn(self, fn, on_result, on_error) -> FnWorker:
        """Run fn in a FnWorker whose lifetime is managed safely."""
        worker = FnWorker(fn, parent=self)
        self._workers.add(worker)
        worker.result.connect(on_result)
        worker.error.connect(on_error)
        worker.finished.connect(lambda w=worker: self._worker_finished(w))
        worker.start()
        return worker

    def _worker_finished(self, worker: QThread) -> None:
        self._workers.discard(worker)
        if self._quitting and not self._running_workers():
            QApplication.quit()

    def _running_workers(self) -> list[QThread]:
        return [w for w in self._workers if w.isRunning()]

    @staticmethod
    def _pad(widget: QWidget) -> QWidget:
        from PySide6.QtWidgets import QVBoxLayout

        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(widget)
        return host

    # ---------------- unsaved-changes tracking ----------------

    @staticmethod
    def _fingerprint(meta: ItemMetadata, files: list[UploadFile]) -> str:
        return meta.to_json() + "|" + json.dumps([[f.path, f.remote_name] for f in files])

    def _form_fingerprint(self) -> str:
        return self._fingerprint(self.editor.metadata(), self.editor.files.files())

    def _form_dirty(self) -> bool:
        """True if the editor (or, while viewing history, the state it will
        return to) differs from the last loaded/saved state."""
        if self._viewing is not None and self._snapshot is not None:
            current = self._fingerprint(*self._snapshot)
        else:
            current = self._form_fingerprint()
        return current != self._baseline

    def _confirm_replace(self, what: str) -> bool:
        if not self._form_dirty():
            return True
        if self._viewing is not None and self._snapshot is not None:
            meta, files = self._snapshot
        else:
            meta, files = self.editor.metadata(), self.editor.files.files()
        choice = self._ask_unsaved_choice(what)
        if choice == "save":
            return self._save_form_as_draft(meta, files)
        if choice == "discard":
            # Changes are written off — never ask about the same state again.
            self._baseline = self._fingerprint(meta, files)
            return True
        return False

    def _ask_unsaved_choice(self, what: str) -> str:
        """Three-way dialog; returns "save", "discard" or "cancel"."""
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved changes")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("The form has unsaved changes.")
        box.setInformativeText(f"Loading {what} will replace the current form.")
        save_label = "Save draft" if self._current_draft is not None else "Save as draft"
        save_button = box.addButton(save_label, QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            return "save"
        if clicked is discard_button:
            return "discard"
        return "cancel"

    # ---------------- menu / session ----------------

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        new_action = QAction("&New upload", self)
        new_action.setShortcut(QKeySequence.StandardKey.New)
        new_action.triggered.connect(self._new_upload)
        file_menu.addAction(new_action)
        file_menu.addSeparator()
        account_action = QAction("&Account…", self)
        account_action.triggered.connect(self._open_account_dialog)
        file_menu.addAction(account_action)
        proxy_action = QAction("&Proxy settings…", self)
        proxy_action.triggered.connect(self._edit_proxy)
        file_menu.addAction(proxy_action)
        attempts_action = QAction("Upload &attempts…", self)
        attempts_action.triggered.connect(self._edit_upload_attempts)
        file_menu.addAction(attempts_action)
        file_menu.addSeparator()
        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        view_menu = self.menuBar().addMenu("&View")
        self._history_action = QAction("Show &history panel", self)
        self._history_action.setCheckable(True)
        self._history_action.setChecked(True)
        self._history_action.setShortcut("Alt+1")
        self._history_action.setIcon(
            themed_icon("sidebar-collapse-left", QStyle.StandardPixmap.SP_ArrowLeft)
        )
        self._history_action.toggled.connect(self._history_host.setVisible)
        view_menu.addAction(self._history_action)
        self._library_action = QAction("Show &library panel", self)
        self._library_action.setCheckable(True)
        self._library_action.setChecked(True)
        self._library_action.setShortcut("Alt+2")
        self._library_action.setIcon(
            themed_icon("sidebar-collapse-right", QStyle.StandardPixmap.SP_ArrowRight)
        )
        self._library_action.toggled.connect(self._library_host.setVisible)
        view_menu.addAction(self._library_action)

        help_menu = self.menuBar().addMenu("&Help")
        docs_action = QAction("archive.org metadata documentation", self)
        docs_action.triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://archive.org/developers/metadata-schema/"))
        )
        help_menu.addAction(docs_action)
        about_action = QAction("&About", self)
        about_action.triggered.connect(
            lambda: QMessageBox.about(
                self,
                "About ia-gui",
                f"<b>ia-gui {__version__}</b><br>A native uploader for the Internet Archive,"
                "<br>built on the internetarchive Python library.",
            )
        )
        help_menu.addAction(about_action)

    def _edit_proxy(self) -> None:
        if self._upload_worker is not None:
            self.statusBar().showMessage("Wait for the upload to finish or cancel it first.", 8000)
            return
        dialog = ProxyDialog(self)
        accepted = dialog.exec()
        dialog.deleteLater()
        if not accepted:
            return
        self.statusBar().clearMessage()
        self._load_session()
        if self._session is not None and ia_client.is_configured(self._session):
            self._refresh_ia_history()

    def _load_session(self) -> None:
        # A paginated search holds its original session across pages.
        self._uploads_iter = None
        self.history.set_more_available(False)
        self.history.set_refreshing(False)
        self._session = None
        self._proxy_url = None
        try:
            proxy = saved_proxy()
            self._proxy_url = proxy.url(proxy.password())
        except ValueError as exc:
            self._account_label.setText("Offline — File → Proxy settings…")
            self.statusBar().showMessage(str(exc))
            return
        try:
            self._session = ia_client.load_session(self._proxy_url)
        except Exception as exc:  # noqa: BLE001 - config file may be broken
            self.statusBar().showMessage(f"Could not load archive.org session: {exc}", 10000)
        email = ia_client.account_email(self._session) if self._session else None
        if email and ia_client.is_configured(self._session):
            self._account_label.setText(f"Signed in as {email}")
        elif self._session is not None and ia_client.is_configured(self._session):
            self._account_label.setText("Signed in")
        else:
            self._account_label.setText("Not signed in — File → Account…")

    def _open_account_dialog(self) -> None:
        if self._session is None:
            self._load_session()
            if self._session is None:
                return
        proxy_url = self._proxy_url

        def sign_in(email, password, done, failed):
            worker = self._spawn(
                lambda: ia_client.configure(email, password, proxy_url), done, failed
            )
            worker.finished.connect(worker.deleteLater)  # release the login credentials

        dialog = AccountDialog(ia_client.account_email(self._session), self, sign_in=sign_in)
        accepted = dialog.exec()
        dialog.deleteLater()
        if accepted:
            self._load_session()
            self._refresh_ia_history()

    # ---------------- history ----------------

    def _merged_history(self) -> list[HistoryEntry]:
        local = self._storage.list_history()
        local_ids = {e.identifier for e in local}
        merged = local + [e for e in self._ia_entries if e.identifier not in local_ids]
        merged.sort(key=lambda e: (e.updated_at or "")[:19], reverse=True)
        return merged

    def _reload_history_list(self) -> None:
        self.history.populate(self._merged_history())

    def _refresh_ia_history(self) -> None:
        if self._session is None or not ia_client.is_configured(self._session):
            self.statusBar().showMessage("Sign in first: File → Account…", 6000)
            return
        email = ia_client.account_email(self._session)
        if not email:
            self.statusBar().showMessage(
                "Could not determine the account e-mail; sign in again via File → Account…", 8000
            )
            return
        self._uploads_iter = ia_client.account_uploads(self._session, email)
        self._fetch_uploads_page(replace=True)

    def _fetch_uploads_page(self, replace: bool) -> None:
        uploads = self._uploads_iter
        if uploads is None:
            return
        self.history.set_refreshing(True)
        self.statusBar().showMessage("Fetching your uploads from archive.org…")

        def done(entries: object, replace: bool = replace) -> None:
            if uploads is not self._uploads_iter:
                return
            self.history.set_refreshing(False)
            page: list[HistoryEntry] = list(entries)  # type: ignore[arg-type]
            self._ia_entries = page if replace else self._ia_entries + page
            self.history.set_more_available(len(page) >= ia_client.PAGE_SIZE)
            self._reload_history_list()
            self.statusBar().showMessage(
                f"Loaded {len(self._ia_entries)} items from your account", 6000
            )

        def failed(message: str) -> None:
            if uploads is self._uploads_iter:
                self.history.set_refreshing(False)
                self.statusBar().showMessage(f"Could not fetch account history: {message}", 10000)

        self._spawn(lambda: ia_client.next_uploads_page(uploads), done, failed)

    def _remove_history_entry(self, entry: HistoryEntry) -> None:
        self._storage.delete_history(entry.identifier)
        if self._viewing and self._viewing.identifier == entry.identifier:
            self._exit_viewing(restore=True)
        self._reload_history_list()

    def _view_history_entry(self, entry: HistoryEntry) -> None:
        if self._viewing is None:
            # Warn right when leaving an edited form, not on the next action.
            if not self._confirm_replace(f"history item “{entry.title}”"):
                self.history.clear_selection()
                return
            self._snapshot = (self.editor.metadata(), self.editor.files.files())
            self._snapshot_upload_live = self._upload_editor_live
            self._detach_upload_rows()
        self.library.clear_selection()
        self._viewing = entry
        self.editor.set_read_only(True)
        self.editor.files.reset_progress()

        if entry.meta is not None:
            self.editor.set_metadata(entry.meta)
            self.editor.set_files(entry.files)
        else:
            self.editor.set_metadata(ItemMetadata(title=entry.title, identifier=entry.identifier))
            self.editor.set_files([])
            if entry.source == "ia":
                self._fetch_entry_metadata(entry)

        uploading_now = (
            self._upload_worker is not None and entry.identifier == self._uploading_identifier
        )
        if uploading_now and entry.source == "local":
            # the local entry's rows match the worker's rows — show live state
            self._reapply_upload_rows()

        buttons: list[tuple[str, object]] = []
        if uploading_now:
            text = f"“{entry.title}” is uploading — overall progress is shown above."
            icon = "dialog-information"
        elif entry.status == models.STATUS_UPLOADED:
            text = f"Viewing “{entry.title}” from your history — the form is read-only."
            icon = "dialog-information"
            buttons.append(("Duplicate as new upload", lambda: self._duplicate_entry(entry)))
            buttons.append(
                (
                    "Open on archive.org",
                    lambda: QDesktopServices.openUrl(
                        QUrl(f"https://archive.org/details/{entry.identifier}")
                    ),
                )
            )
        elif entry.status in (
            models.STATUS_FAILED,
            models.STATUS_CANCELED,
            models.STATUS_UPLOADING,
            models.STATUS_UNCONFIRMED,
        ):
            reason = entry.detail or (
                "The upload was canceled."
                if entry.status == models.STATUS_CANCELED
                else "The upload did not finish."
            )
            if not reason.endswith((".", "!", "?")):
                reason += "."
            text = (
                f"“{entry.title}” is incomplete: {reason} "
                "Retrying resumes — files already sent are not sent again."
            )
            icon = "dialog-warning" if entry.status != models.STATUS_FAILED else "dialog-error"
            buttons.append(("Retry upload", lambda: self._retry_entry(entry)))
        else:
            text = f"Viewing “{entry.title}”."
            icon = "dialog-information"
        buttons.append(("Back to editor", lambda: self._exit_viewing(restore=True)))
        self.editor.banner.show_message(text, icon, buttons)

    def _fetch_entry_metadata(self, entry: HistoryEntry) -> None:
        session = self._session
        if session is None:
            return
        self.statusBar().showMessage(f"Loading item details of {entry.identifier}…")

        def apply(result: object, entry: HistoryEntry = entry) -> None:
            self.statusBar().clearMessage()
            meta, remote_files = result  # type: ignore[misc]
            if meta is None:
                return
            entry.meta = meta
            entry.files = remote_files
            if self._viewing is entry:
                self.editor.set_metadata(entry.meta)
                self.editor.set_files(entry.files)

        self._spawn(
            lambda: ia_client.fetch_item_details(session, entry.identifier),
            apply,
            lambda msg: self.statusBar().showMessage(f"Could not load item details: {msg}", 8000),
        )

    def _exit_viewing(self, restore: bool) -> None:
        self._viewing = None
        self.editor.banner.hide()
        self.editor.set_read_only(False)
        self.history.clear_selection()
        if restore and self._snapshot is not None:
            meta, files = self._snapshot
            self.editor.set_metadata(meta)
            self.editor.set_files(files)
            if self._snapshot_upload_live and self._upload_worker is not None:
                # back on the uploading form: re-attach live progress
                self._upload_editor_live = True
                self.editor.set_uploading(True)
                self._reapply_upload_rows()
        self._snapshot = None
        self._snapshot_upload_live = False
        self.editor.set_template_selected(
            self._selected_template.name if self._selected_template else None
        )
        self._reload_library()  # restore the template/draft selection highlight

    def _duplicate_entry(self, entry: HistoryEntry) -> None:
        meta = replace(entry.meta, identifier="") if entry.meta else ItemMetadata(title=entry.title)
        files = [f for f in entry.files if f.exists]
        self._exit_viewing(restore=False)
        self._detach_upload_rows()
        self._current_draft = None
        self.editor.set_metadata(meta)
        self.editor.set_files(files)
        self.statusBar().showMessage(
            "Metadata copied — pick a new identifier before uploading.", 8000
        )

    def _retry_entry(self, entry: HistoryEntry) -> None:
        if entry.meta is None:
            return
        missing = [f.remote_name for f in entry.files if not f.exists]
        if missing:
            QMessageBox.warning(
                self,
                "Files missing",
                "These files no longer exist on disk:\n\n" + "\n".join(missing),
            )
            return
        self._exit_viewing(restore=False)
        self.editor.set_metadata(entry.meta)
        self.editor.set_files(entry.files)
        self._launch_upload(entry.meta, entry.files)

    # ---------------- templates & drafts ----------------

    def _reload_library(self) -> None:
        self.library.populate_templates(
            self._storage.list_templates(),
            self._selected_template.id if self._selected_template else None,
        )
        self.library.populate_drafts(
            self._storage.list_drafts(),
            self._current_draft.id if self._current_draft else None,
        )

    def _apply_template(self, template: Template) -> None:
        if not self._confirm_replace(f"template “{template.name}”"):
            return
        if self._viewing is not None:
            self._exit_viewing(restore=True)
        self._selected_template = template
        self.editor.set_metadata(template.meta)  # keeps the current files
        self.editor.set_template_selected(template.name)
        self._baseline = self._form_fingerprint()
        self._reload_library()
        self.statusBar().showMessage(
            f"Template “{template.name}” applied — files were kept.", 6000
        )

    def _apply_draft(self, draft: Draft) -> None:
        if not self._confirm_replace(f"draft “{draft.name}”"):
            return
        if self._viewing is not None:
            self._exit_viewing(restore=False)
        self._detach_upload_rows()
        self._current_draft = draft
        self.editor.set_metadata(draft.meta)
        self.editor.set_files(draft.files)
        self._baseline = self._form_fingerprint()
        missing = [f.remote_name for f in draft.files if not f.exists]
        if missing:
            self.statusBar().showMessage(
                f"Draft loaded — {len(missing)} file(s) no longer exist on disk.", 8000
            )
        else:
            self.statusBar().showMessage(f"Draft “{draft.name}” loaded.", 6000)
        self._reload_library()

    def _save_draft(self) -> None:
        self._save_form_as_draft(self.editor.metadata(), self.editor.files.files())

    def _save_form_as_draft(self, meta: ItemMetadata, files: list[UploadFile]) -> bool:
        """Save or update a draft from the given form state; False if canceled."""
        if self._current_draft is not None:
            self._storage.update_draft(
                self._current_draft.id, self._current_draft.name, meta, files
            )
            self._current_draft = replace(self._current_draft, meta=meta, files=files)
            self.statusBar().showMessage(f"Draft “{self._current_draft.name}” updated.", 6000)
        else:
            default = meta.title or meta.identifier or "Untitled draft"
            name, ok = QInputDialog.getText(self, "Save draft", "Draft name:", text=default)
            if not ok or not name.strip():
                return False
            draft_id = self._storage.add_draft(name.strip(), meta, files)
            self._current_draft = Draft(
                id=draft_id, name=name.strip(), meta=meta, files=files, updated_at=""
            )
            self.statusBar().showMessage(f"Draft “{name.strip()}” saved.", 6000)
        self._baseline = self._fingerprint(meta, files)
        self._reload_library()
        return True

    def _save_template(self) -> None:
        if self._selected_template is None:
            return
        meta = self.editor.metadata()
        self._storage.update_template(self._selected_template.id, meta)
        self.statusBar().showMessage(f"Template “{self._selected_template.name}” updated.", 6000)
        self._baseline = self._form_fingerprint()
        self._reload_library()

    def _save_new_template(self) -> None:
        meta = self.editor.metadata()
        default = meta.title or "New template"
        name, ok = QInputDialog.getText(
            self, "Save as new template", "Template name:", text=default
        )
        if not ok or not name.strip():
            return
        template_id = self._storage.add_template(name.strip(), meta)
        self._selected_template = Template(
            id=template_id, name=name.strip(), meta=meta, updated_at=""
        )
        self.editor.set_template_selected(name.strip())
        self._baseline = self._form_fingerprint()
        self._reload_library()
        self.statusBar().showMessage(f"Template “{name.strip()}” saved.", 6000)

    def _delete_template(self, template: Template) -> None:
        self._storage.delete_template(template.id)
        if self._selected_template and self._selected_template.id == template.id:
            self._selected_template = None
            self.editor.set_template_selected(None)
        self._reload_library()

    def _rename_template(self, template: Template, name: str) -> None:
        self._storage.rename_template(template.id, name)
        if self._selected_template and self._selected_template.id == template.id:
            self._selected_template = replace(self._selected_template, name=name)
            self.editor.set_template_selected(name)
        self._reload_library()

    def _delete_draft(self, draft: Draft) -> None:
        self._storage.delete_draft(draft.id)
        if self._current_draft and self._current_draft.id == draft.id:
            self._current_draft = None
        self._reload_library()

    def _rename_draft(self, draft: Draft, name: str) -> None:
        self._storage.update_draft(draft.id, name, draft.meta, draft.files)
        if self._current_draft and self._current_draft.id == draft.id:
            self._current_draft = replace(self._current_draft, name=name)
        self._reload_library()

    def _new_upload(self) -> None:
        if not self._confirm_replace("an empty form"):
            return
        self._exit_viewing(restore=False)
        self._detach_upload_rows()
        self._selected_template = None
        self._current_draft = None
        self.editor.clear_form()
        self.editor.set_template_selected(None)
        self._baseline = self._form_fingerprint()
        self._reload_library()

    def _open_upload_file(self, f: UploadFile) -> None:
        """Open a file from the tree: local ones with the default app,
        remote ones on archive.org."""
        if f.remote:
            if self._viewing is not None:
                QDesktopServices.openUrl(
                    QUrl(
                        f"https://archive.org/download/"
                        f"{self._viewing.identifier}/{f.remote_name}"
                    )
                )
            return
        if f.exists:
            QDesktopServices.openUrl(QUrl.fromLocalFile(f.path))
        else:
            self.statusBar().showMessage(f"{f.remote_name}: file no longer exists on disk.", 6000)

    # ---------------- identifier check ----------------

    def _auto_check_identifier(self) -> None:
        """Debounced check while typing (title or identifier edits)."""
        if self.editor.is_read_only() or self._session is None:
            return
        identifier = self.editor.effective_identifier()
        if not identifier:
            self.editor.set_identifier_status("")
            return
        self._check_identifier(identifier)

    def _check_identifier(self, identifier: str) -> None:
        if not identifier:
            self.editor.set_identifier_status("enter a title or identifier first")
            return
        if not IDENTIFIER_RE.match(identifier):
            self.editor.set_identifier_status(
                "invalid — use a–z, 0–9, -._ (min. 5 characters, starting with a letter or digit)",
                "err",
            )
            return
        if self._session is None:
            self.editor.set_identifier_status("offline — could not check")
            return
        session = self._session
        self.editor.check_button.setEnabled(False)
        self.editor.set_identifier_status("checking…", "busy")

        def done(available: object, checked: str = identifier) -> None:
            self.editor.check_button.setEnabled(True)
            if checked != self.editor.effective_identifier():
                return  # user typed on; a newer check is scheduled
            if available:
                self.editor.set_identifier_status("available ✓", "ok")
            else:
                self.editor.set_identifier_status(
                    "already taken — uploading would add files to it", "warn"
                )

        self._spawn(
            lambda: ia_client.identifier_available(session, identifier),
            done,
            lambda msg: (
                self.editor.check_button.setEnabled(True),
                self.editor.set_identifier_status(f"check failed: {msg}"),
            ),
        )

    # ---------------- upload ----------------

    def _start_upload(self) -> None:
        if self._upload_worker is not None:
            self.statusBar().showMessage(
                "An upload is already running — cancel it or wait for it to finish.", 8000
            )
            return
        if self._session is None or not ia_client.is_configured(self._session):
            self._open_account_dialog()
            if self._session is None or not ia_client.is_configured(self._session):
                return
        meta = self.editor.metadata()
        files = self.editor.files.files()

        problems = []
        if not files:
            problems.append("Add at least one file.")
        missing = [f.remote_name for f in files if not f.exists]
        if missing:
            problems.append("Missing on disk: " + ", ".join(missing))
        if not meta.title:
            problems.append("A title is required.")
        if not meta.identifier:
            problems.append("An identifier is required (or set a title to derive one).")
        elif not IDENTIFIER_RE.match(meta.identifier):
            problems.append(
                "The identifier may only contain a–z, 0–9 and -._ "
                "and must be at least 5 characters."
            )
        if not meta.collection:
            problems.append("Pick a collection.")
        if problems:
            QMessageBox.warning(self, "Not ready to upload", "\n".join(problems))
            return

        self.editor.identifier_edit.setText(meta.identifier)
        known_locally = any(
            e.identifier == meta.identifier for e in self._storage.list_history()
        )
        if known_locally:
            self._launch_upload(meta, files)
            return

        # New identifier: warn before adding files to a foreign existing item.
        session = self._session
        self.editor.upload_button.setEnabled(False)
        self.statusBar().showMessage("Checking identifier…")

        def checked(available: object) -> None:
            self.editor.upload_button.setEnabled(True)
            self.statusBar().clearMessage()
            if not available:
                answer = QMessageBox.question(
                    self,
                    "Item already exists",
                    f"“{meta.identifier}” already exists on archive.org.\n\n"
                    "Your files would be added to that item (identical files are skipped). "
                    "Continue?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self._launch_upload(meta, files)

        def check_failed(msg: str) -> None:
            self.editor.upload_button.setEnabled(True)
            self.statusBar().clearMessage()
            answer = QMessageBox.question(
                self,
                "Could not check identifier",
                f"Could not check whether “{meta.identifier}” exists ({msg}).\n\nUpload anyway?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._launch_upload(meta, files)

        self._spawn(
            lambda: ia_client.identifier_available(session, meta.identifier),
            checked,
            check_failed,
        )

    def _launch_upload(self, meta: ItemMetadata, files: list[UploadFile]) -> None:
        if self._session is None:
            self._load_session()
            if self._session is None:
                return
        if self._upload_worker is not None:
            self.statusBar().showMessage(
                "An upload is already running — cancel it or wait for it to finish.", 8000
            )
            return
        entry = HistoryEntry(
            identifier=meta.identifier,
            title=meta.title or meta.identifier,
            status=models.STATUS_UPLOADING,
            files=files,
            meta=meta,
            total_bytes=sum(f.size for f in files),
        )
        self._storage.upsert_history(entry)
        self._reload_history_list()
        self._baseline = self._fingerprint(meta, files)

        self.editor.banner.hide()
        self.editor.files.reset_progress()
        self.editor.set_uploading(True)
        self._uploading_identifier = meta.identifier
        self._upload_files = list(files)
        self._upload_total_bytes = sum(f.size for f in files)
        self._upload_sent = {}
        self._upload_row_state = {}
        self._upload_editor_live = True
        self._upload_draft_id = self._current_draft.id if self._current_draft else None
        self._reset_speed(uploading=True)
        self.editor.upload_bar.start(meta.title or meta.identifier)

        worker = UploadWorker(
            self._session,
            meta.identifier,
            meta.to_ia_dict(),
            files,
            attempts=self._upload_attempts(),
            accepted=self._storage.accepted_files(meta.identifier),
            parent=self,
        )
        self._workers.add(worker)
        worker.finished.connect(lambda w=worker: self._worker_finished(w))
        worker.file_progress.connect(self._on_upload_file_progress)
        worker.file_status.connect(self._on_upload_file_status)
        worker.file_accepted.connect(self._on_upload_file_accepted)
        worker.status_message.connect(lambda msg: self.statusBar().showMessage(msg, 15000))
        worker.finished_ok.connect(self._upload_finished)
        worker.failed.connect(self._upload_failed)
        worker.unconfirmed.connect(self._upload_unconfirmed)
        worker.canceled.connect(self._upload_canceled)
        self._upload_worker = worker
        self._sleep_inhibitor.acquire(f"Uploading “{meta.identifier}” to archive.org")
        worker.start()
        self.statusBar().showMessage(f"Uploading to archive.org/details/{meta.identifier}…")

    # -- progress plumbing: the worker's signals land here, not in the editor,
    # so the editor may show something else while the upload keeps running.

    def _upload_rows_visible(self) -> bool:
        """True while the editor's file rows are the uploading item's rows."""
        if self._upload_editor_live:
            return True
        return (
            self._viewing is not None
            and self._viewing.source == "local"
            and self._viewing.identifier == self._uploading_identifier
        )

    def _on_upload_file_progress(self, row: int, sent: int, total: int) -> None:
        self._upload_sent[row] = sent
        self._record_speed(row, sent)
        if self._upload_rows_visible():
            self.editor.files.set_file_progress(row, sent, total)
        self._update_upload_bar()

    def _record_speed(self, row: int, sent: int) -> None:
        """Rolling upload speed over the last ~10s, shown in the status bar.
        Fed only by real progress deltas — md5-skipped files don't spike it,
        and a retry's seek(0) resets the row baseline without counting."""
        last = self._speed_row_sent.get(row, 0)
        if sent > last:
            self._speed_bytes += sent - last
        self._speed_row_sent[row] = sent
        now = time.monotonic()
        self._speed_window.append((now, self._speed_bytes))
        while self._speed_window and now - self._speed_window[0][0] > 10:
            self._speed_window.popleft()
        oldest_time, oldest_bytes = self._speed_window[0]
        if now - oldest_time >= 0.5:  # need a bit of data before showing a rate
            speed = (self._speed_bytes - oldest_bytes) / (now - oldest_time)
            self._speed_label.setText(f"↑ {human_size(round(speed))}/s")

    def _reset_speed(self, uploading: bool) -> None:
        self._speed_window.clear()
        self._speed_bytes = 0
        self._speed_row_sent = {}
        self._speed_label.setText("")
        self._speed_label.setVisible(uploading)

    def _on_upload_file_status(self, row: int, status: str, detail: str) -> None:
        self._upload_row_state[row] = (status, detail)
        if status in (workers.FILE_DONE, workers.FILE_SKIPPED) and row < len(self._upload_files):
            self._upload_sent[row] = self._upload_files[row].size
        if self._upload_rows_visible():
            self.editor.files.set_file_status(row, status, detail)
        self._update_upload_bar()

    def _on_upload_file_accepted(self, row: int, md5: str) -> None:
        # kept until the upload finishes, so a resume does not send the file again
        if self._uploading_identifier and row < len(self._upload_files):
            self._storage.record_accepted_file(
                self._uploading_identifier, self._upload_files[row].remote_name, md5
            )

    def _update_upload_bar(self) -> None:
        total = self._upload_total_bytes
        done = sum(self._upload_sent.values())
        count = len(self._upload_files)
        finished = sum(
            1
            for status, _detail in self._upload_row_state.values()
            if status in (workers.FILE_DONE, workers.FILE_SKIPPED)
        )
        detail = (
            f"{human_size(done, 2)} of {human_size(total)}"
            f" · file {min(finished + 1, count)}/{count}"
        )
        self.editor.upload_bar.set_progress(done, total, detail)
        if self._uploading_identifier:
            self.history.set_upload_progress(self._uploading_identifier, done, total)

    def _reapply_upload_rows(self) -> None:
        """Restore per-file progress/status after the uploading item's rows
        were rebuilt (returning to the form, or viewing the uploading entry)."""
        for row, f in enumerate(self._upload_files):
            status, detail = self._upload_row_state.get(row, ("", ""))
            if status == workers.FILE_DONE:
                self.editor.files.set_file_progress(row, f.size, f.size)
                self.editor.files.set_file_status(row, status, detail)
            elif status == workers.FILE_UPLOADING:
                self.editor.files.set_file_status(row, status, detail)
                self.editor.files.set_file_progress(row, self._upload_sent.get(row, 0), f.size)
            elif status:
                self.editor.files.set_file_status(row, status, detail)

    def _detach_upload_rows(self) -> None:
        """The editor stops showing the uploading item; the upload itself keeps
        running, reporting to the upload bar and the history entry."""
        if self._upload_editor_live:
            self._upload_editor_live = False
            self.editor.set_uploading(False)

    def _refresh_viewing_if(self, identifier: str) -> None:
        """If the user is viewing the entry that just ended, refresh its banner
        to the final state from storage."""
        if self._viewing is None or self._viewing.identifier != identifier:
            return
        fresh = next(
            (e for e in self._storage.list_history() if e.identifier == identifier), None
        )
        if fresh is not None:
            self._view_history_entry(fresh)

    def _upload_done_common(self) -> None:
        self._sleep_inhibitor.release()
        self.editor.upload_bar.hide()
        self._reset_speed(uploading=False)
        if self._upload_editor_live:
            self.editor.set_uploading(False)
        self._upload_editor_live = False
        self._upload_worker = None
        self._reload_history_list()

    def _upload_finished(self) -> None:
        identifier = self._uploading_identifier or ""
        self._storage.set_history_status(identifier, models.STATUS_UPLOADED)
        # only this upload's files: accepted files of another selection stay unconfirmed
        self._storage.clear_accepted_files(
            identifier, [f.remote_name for f in self._upload_files]
        )
        self._upload_done_common()
        self._refresh_viewing_if(identifier)
        self.statusBar().showMessage(f"Upload complete: archive.org/details/{identifier}", 15000)
        if self._current_draft is not None and self._current_draft.id == self._upload_draft_id:
            answer = QMessageBox.question(
                self,
                "Upload complete",
                f"“{identifier}” was uploaded.\n\nDelete the draft “{self._current_draft.name}”?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._storage.delete_draft(self._current_draft.id)
                self._current_draft = None
                self._reload_library()

    def _upload_failed(self, message: str) -> None:
        self._upload_incomplete(models.STATUS_FAILED, "failed", message, "dialog-error")

    def _upload_unconfirmed(self, count: int) -> None:
        message = f"archive.org does not list {count} file(s) accepted earlier yet"
        self._upload_incomplete(models.STATUS_UNCONFIRMED, "incomplete", message, "dialog-warning")

    def _upload_incomplete(self, status: str, outcome: str, message: str, icon: str) -> None:
        identifier = self._uploading_identifier or ""
        was_live = self._upload_editor_live
        self._storage.set_history_status(identifier, status, message)
        self._upload_done_common()
        if was_live:
            self.editor.banner.show_message(
                f"Upload {outcome}: {message} — “Upload” again to resume; files already sent "
                "are not sent again.",
                icon,
                [("Dismiss", self.editor.banner.hide)],
            )
        elif self._viewing is not None and self._viewing.identifier == identifier:
            self._refresh_viewing_if(identifier)
        else:
            self.statusBar().showMessage(
                f"Upload of “{identifier}” {outcome}: {message} — open it in History to retry.",
                15000,
            )

    def _upload_canceled(self) -> None:
        identifier = self._uploading_identifier or ""
        self._storage.set_history_status(
            identifier, models.STATUS_CANCELED, "Canceled — upload again to resume."
        )
        self._upload_done_common()
        self._refresh_viewing_if(identifier)
        self.statusBar().showMessage(
            "Upload canceled. Already transferred files stay on the item; upload again to resume.",
            10000,
        )

    @staticmethod
    def _upload_attempts() -> int:
        return QSettings().value(
            "upload/attempts_per_file", workers.DEFAULT_ATTEMPTS_PER_FILE, type=int
        )

    def _edit_upload_attempts(self) -> None:
        value, ok = QInputDialog.getInt(
            self,
            "Upload attempts",
            f"The retry delay starts at {workers.INITIAL_RETRY_SECONDS} seconds and doubles\n"
            f"with each retry, up to {workers.MAX_RETRY_SECONDS // 60} minutes.\n\n"
            "Attempts per file, including the first one\n"
            "(applies to the next upload)",
            self._upload_attempts(),
            1,
            99,
        )
        if ok:
            QSettings().setValue("upload/attempts_per_file", value)

    def _cancel_upload(self) -> None:
        if self._upload_worker is not None:
            self._upload_worker.cancel()
            self.statusBar().showMessage("Canceling upload…")

    # ---------------- shutdown ----------------

    def _restore_window_state(self) -> None:
        settings = QSettings()
        geometry = settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        splitter_state = settings.value("window/splitter")
        if splitter_state is not None:
            self._splitter.restoreState(splitter_state)
        self._history_action.setChecked(settings.value("panels/history", True, type=bool))
        self._library_action.setChecked(settings.value("panels/library", True, type=bool))

    def _save_window_state(self) -> None:
        settings = QSettings()
        settings.setValue("window/geometry", self.saveGeometry())
        settings.setValue("window/splitter", self._splitter.saveState())
        settings.setValue("panels/history", self._history_action.isChecked())
        settings.setValue("panels/library", self._library_action.isChecked())

    @staticmethod
    def _silence(*signals) -> None:
        for signal in signals:
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect()

    def closeEvent(self, event) -> None:
        if self._quitting:
            # already shut down, only waiting for running workers to return
            event.setAccepted(not self._running_workers())
            return
        if self._upload_worker is not None:
            answer = QMessageBox.question(
                self,
                "Upload running",
                "An upload is still running. Cancel it and quit?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            worker = self._upload_worker
            self._silence(
                worker.file_progress,
                worker.file_status,
                worker.file_accepted,
                worker.status_message,
                worker.finished_ok,
                worker.unconfirmed,
                worker.failed,
                worker.canceled,
            )
            worker.cancel()
            if self._uploading_identifier:
                self._storage.set_history_status(
                    self._uploading_identifier,
                    models.STATUS_CANCELED,
                    "Canceled on quit — upload again to resume.",
                )
        self._ident_timer.stop()
        for worker in list(self._workers):
            if isinstance(worker, FnWorker):
                self._silence(worker.result, worker.error)
        self._save_window_state()
        self._storage.close()
        self._quitting = True
        if not self._running_workers():
            event.accept()
            return
        # Destroying a running QThread aborts the process, and a blocking
        # network call cannot be interrupted. So the window goes away now and
        # _worker_finished() quits once the last worker has returned; the
        # internetarchive library's request timeouts bound that wait.
        event.ignore()
        self.hide()


def default_db_path() -> Path:
    from PySide6.QtCore import QStandardPaths

    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base) / "ia-gui.sqlite3"
