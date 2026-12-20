"""Background workers. All network work happens off the GUI thread."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable

from PySide6.QtCore import QThread, Signal
from requests.exceptions import ConnectionError as RequestConnectionError
from requests.exceptions import ProxyError

from ia_gui import ia_client
from ia_gui.models import UploadFile


def _error_message(exc: Exception) -> str:
    # Requests reports SOCKS connection failures as ordinary connection errors.
    if isinstance(exc, ProxyError) or (
        isinstance(exc, RequestConnectionError) and "SOCKS" in str(exc)
    ):
        return "Proxy connection failed. Check File → Proxy settings…"
    return str(exc)


class FnWorker(QThread):
    """Run a callable in a thread and emit its result or the error message."""

    result = Signal(object)
    error = Signal(str)

    def __init__(self, fn: Callable, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            self.result.emit(self._fn())
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            self.error.emit(_error_message(exc))


class UploadCanceled(Exception):
    pass


class _ProgressFile:
    """File wrapper that reports read progress while requests streams it."""

    # time-based, not byte-based: progress moves 2-3 times per second at any
    # upload speed instead of once per fixed byte step
    _EMIT_INTERVAL = 0.4  # seconds between progress callbacks

    def __init__(
        self, path: str, callback: Callable[[int], None], cancel_check: Callable[[], bool]
    ):
        self._fh = open(path, "rb")  # noqa: SIM115 - lifetime managed by close()
        self._callback = callback
        self._cancel_check = cancel_check
        self._sent = 0
        self._last_emit = 0.0  # monotonic; 0 = report on the first read
        self._md5 = hashlib.md5()  # of the bytes actually sent

    def read(self, size: int = -1) -> bytes:
        if self._cancel_check():
            raise UploadCanceled
        chunk = self._fh.read(size)
        self._sent += len(chunk)
        self._md5.update(chunk)
        now = time.monotonic()
        if not chunk or now - self._last_emit >= self._EMIT_INTERVAL:
            self._last_emit = now
            self._callback(self._sent)
        return chunk

    def seek(self, offset: int, whence: int = os.SEEK_SET):
        if offset == 0 and whence == os.SEEK_SET:
            self._sent = 0
            self._last_emit = 0.0
            self._md5 = hashlib.md5()
        return self._fh.seek(offset, whence)

    def md5(self) -> str:
        return self._md5.hexdigest()

    def tell(self) -> int:
        return self._fh.tell()

    def fileno(self) -> int:
        return self._fh.fileno()

    def close(self) -> None:
        self._fh.close()

    @property
    def closed(self) -> bool:
        return self._fh.closed

    @property
    def name(self) -> str:
        return self._fh.name

    @property
    def mode(self) -> str:
        # requests' super_len() reads body.mode; without it every upload fails.
        return self._fh.mode


FILE_HASHING = "hashing"
FILE_UPLOADING = "uploading"
FILE_DONE = "done"
FILE_SKIPPED = "skipped"
FILE_FAILED = "failed"
FILE_UNCONFIRMED = "unconfirmed"  # accepted in an earlier run, not listed on archive.org yet


DEFAULT_ATTEMPTS_PER_FILE = 3
INITIAL_RETRY_SECONDS = 30
MAX_RETRY_SECONDS = 10 * 60
# how long a resume waits at most before it reads the item's file list again
CONFIRM_WAIT_SECONDS = 60


def retry_delay(attempt: int) -> int:
    """Seconds to wait after a failed attempt, numbered from one for each file."""
    return min(INITIAL_RETRY_SECONDS * 2 ** (attempt - 1), MAX_RETRY_SECONDS)


def _wait_label(seconds: int) -> str:
    return f"{seconds // 60} min" if seconds >= 60 else f"{seconds} s"


class UploadWorker(QThread):
    """Upload files to one item, with per-file progress, retries and resume.

    Resume compares target name and local md5 with the item's file list:
    matching files are skipped, so re-running a failed upload continues where
    it stopped. archive.org lists an accepted file only after processing it,
    which can take hours under load. Files S3 accepted in an interrupted run
    (`accepted`: remote name -> md5 of the sent bytes) are therefore not sent
    again while unchanged: after the other files, the file list is read once
    more (at most CONFIRM_WAIT_SECONDS after the first read). Files it still
    lacks stay open and the run ends with `unconfirmed` instead of
    `finished_ok`.
    """

    status_message = Signal(str)
    # byte counts are `object`: Qt's signal int is 32-bit and files exceed 2 GiB
    file_progress = Signal(int, object, object)  # row, bytes sent, bytes total
    file_status = Signal(int, str, str)  # row, FILE_* constant, detail
    file_accepted = Signal(int, str)  # row, md5 of the sent bytes (S3 answered 200)
    finished_ok = Signal()
    unconfirmed = Signal(int)  # number of files archive.org has not listed yet
    failed = Signal(str)
    canceled = Signal()

    def __init__(
        self,
        session,
        identifier: str,
        metadata: dict,
        files: list[UploadFile],
        attempts: int = DEFAULT_ATTEMPTS_PER_FILE,
        accepted: dict[str, str] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._session = session
        self._identifier = identifier
        self._metadata = metadata
        self._files = files
        self._attempts = max(1, attempts)
        self._accepted = accepted or {}
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    # run() executes in the worker thread; only signals cross back to the GUI.
    def run(self) -> None:
        try:
            self._run()
        except UploadCanceled:
            self.canceled.emit()
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            self.failed.emit(_error_message(exc))

    def _run(self) -> None:
        item = self._session.get_item(self._identifier)

        remote_md5s: dict[str, str] = {}
        if item.exists:
            self.status_message.emit("Item exists — checking which files are already uploaded…")
            remote_md5s = ia_client.remote_file_md5s(self._session, self._identifier)
        confirm_deadline = time.monotonic() + CONFIRM_WAIT_SECONDS

        upload_rows: list[int] = []
        unconfirmed: dict[int, str] = {}  # row -> local md5
        for row, f in enumerate(self._files):
            if self._cancel:
                raise UploadCanceled
            remote = remote_md5s.get(f.remote_name)
            accepted = self._accepted.get(f.remote_name)
            if remote or accepted:
                self.file_status.emit(row, FILE_HASHING, "comparing checksums")
                local = ia_client.file_md5(f.path)
                if local == remote:
                    self.file_status.emit(row, FILE_SKIPPED, "already on archive.org")
                    continue
                if local == accepted:
                    unconfirmed[row] = local
                    self.file_status.emit(
                        row, FILE_UNCONFIRMED, "accepted earlier, checking again shortly"
                    )
                    continue
            upload_rows.append(row)

        for row in upload_rows:
            f = self._files[row]
            self._upload_one(item, row, f, queue_derive=(row == upload_rows[-1]))

        if unconfirmed:
            self.status_message.emit(
                f"Waiting for archive.org to list {len(unconfirmed)} file(s) accepted earlier…"
            )
            self._pause(confirm_deadline - time.monotonic())
            remote_md5s = ia_client.remote_file_md5s(self._session, self._identifier)
            for row, local in list(unconfirmed.items()):
                if remote_md5s.get(self._files[row].remote_name) == local:
                    del unconfirmed[row]
                    self.file_status.emit(row, FILE_SKIPPED, "already on archive.org")
                else:
                    self.file_status.emit(
                        row,
                        FILE_UNCONFIRMED,
                        "accepted earlier, not listed on archive.org yet — retry later to check",
                    )
            if unconfirmed:
                self.unconfirmed.emit(len(unconfirmed))
                return

        if not upload_rows:
            self.status_message.emit("All files were already uploaded.")
        self.finished_ok.emit()

    def _upload_one(self, item, row: int, f: UploadFile, queue_derive: bool) -> None:
        total = os.path.getsize(f.path)
        last_error = ""
        for attempt in range(1, self._attempts + 1):
            if self._cancel:
                raise UploadCanceled
            self.file_status.emit(
                row,
                FILE_UPLOADING,
                f"attempt {attempt}/{self._attempts}" if attempt > 1 else "",
            )
            body = _ProgressFile(
                f.path,
                callback=lambda sent, row=row, tot=total: self.file_progress.emit(row, sent, tot),
                cancel_check=lambda: self._cancel,
            )
            try:
                # retries=0: the library would otherwise repeat 503s itself,
                # with uncancelable sleeps that the attempt count doesn't show
                item.upload_file(
                    body,
                    key=f.remote_name,
                    metadata=self._metadata,
                    queue_derive=queue_derive,
                    verbose=False,
                    checksum=False,
                    retries=0,
                )
                self.file_accepted.emit(row, body.md5())
                self.file_progress.emit(row, total, total)
                self.file_status.emit(row, FILE_DONE, "")
                return
            except UploadCanceled:
                raise
            except Exception as exc:  # noqa: BLE001 - retried, then surfaced
                last_error = _error_message(exc)
            finally:
                body.close()
            if attempt == self._attempts:
                break
            wait = retry_delay(attempt)
            self.status_message.emit(
                f"{f.remote_name}: {last_error} — attempt {attempt + 1}/{self._attempts}"
                f" in {_wait_label(wait)}"
            )
            self._pause(wait)

        self.file_status.emit(row, FILE_FAILED, last_error)
        raise RuntimeError(f"{f.remote_name}: {last_error}")

    def _pause(self, seconds: int) -> None:
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            if self._cancel:
                raise UploadCanceled
            time.sleep(min(1.0, left))
