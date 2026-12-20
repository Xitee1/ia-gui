"""Background workers. All network work happens off the GUI thread."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable

from PySide6.QtCore import QThread, Signal

from ia_gui import ia_client
from ia_gui.models import UploadFile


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
            self.error.emit(str(exc))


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


DEFAULT_ATTEMPTS_PER_FILE = 3
RETRY_WAIT_SECONDS = 10  # after a network or server error
# after "503 Slow Down" (archive.org overloaded); the last pause repeats
OVERLOAD_WAITS_SECONDS = (30, 60, 120, 300, 600)


def _is_overloaded(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None) == 503


def _wait_label(seconds: int) -> str:
    return f"{seconds // 60} min" if seconds >= 60 else f"{seconds} s"


class UploadWorker(QThread):
    """Upload files to one item, with per-file progress, retries and resume.

    Resume compares local md5 checksums with the item's file list and with
    `accepted` — files archive.org's S3 took in earlier runs, which stay
    missing from the file list until their archive.php task has run. An
    accepted file counts only while that task is still pending; afterwards
    the file list alone decides. Matching files are skipped, so re-running a
    failed upload continues where it stopped.
    """

    status_message = Signal(str)
    # byte counts are `object`: Qt's signal int is 32-bit and files exceed 2 GiB
    file_progress = Signal(int, object, object)  # row, bytes sent, bytes total
    file_status = Signal(int, str, str)  # row, FILE_* constant, detail
    # row, md5 of the sent bytes, archive.php task id (`object`: may exceed 32 bit)
    file_uploaded = Signal(int, str, object)
    finished_ok = Signal()
    failed = Signal(str)
    canceled = Signal()

    def __init__(
        self,
        session,
        identifier: str,
        metadata: dict,
        files: list[UploadFile],
        attempts: int = DEFAULT_ATTEMPTS_PER_FILE,
        accepted: dict[str, tuple[str, int]] | None = None,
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
            self.failed.emit(str(exc))

    def _run(self) -> None:
        item = self._session.get_item(self._identifier)

        remote_md5s: dict[str, str] = {}
        if item.exists:
            remote_md5s = ia_client.remote_file_md5s(self._session, self._identifier)
        if remote_md5s or self._accepted:
            self.status_message.emit("Checking which files are already uploaded…")

        pending_tasks: set[int] | None = None  # asked once, only if needed
        needs_upload: list[bool] = []
        for row, f in enumerate(self._files):
            if self._cancel:
                raise UploadCanceled
            remote = remote_md5s.get(f.remote_name)
            accepted_md5, task_id = self._accepted.get(f.remote_name, ("", 0))
            if remote or accepted_md5:
                self.file_status.emit(row, FILE_HASHING, "comparing checksums")
                local = ia_client.file_md5(f.path)
                if local == remote:
                    needs_upload.append(False)
                    self.file_status.emit(
                        row, FILE_SKIPPED, "identical file already on archive.org"
                    )
                    continue
                if local == accepted_md5:
                    if pending_tasks is None:
                        pending_tasks = self._pending_upload_tasks()
                    if task_id in pending_tasks:
                        needs_upload.append(False)
                        self.file_status.emit(
                            row,
                            FILE_SKIPPED,
                            "identical file already uploaded, archive.org is still processing it",
                        )
                        continue
            needs_upload.append(True)

        upload_rows = [row for row, needed in enumerate(needs_upload) if needed]
        if not upload_rows:
            self.status_message.emit("All files were already uploaded.")
            self.finished_ok.emit()
            return
        last_row = upload_rows[-1]

        for row in upload_rows:
            f = self._files[row]
            self._upload_one(item, row, f, queue_derive=(row == last_row))

        self.finished_ok.emit()

    def _pending_upload_tasks(self) -> set[int]:
        """If this cannot be checked, accepted files count as missing:
        uploading twice is safe, skipping a file that never arrived is not."""
        try:
            return ia_client.pending_upload_task_ids(self._session, self._identifier)
        except Exception:  # noqa: BLE001 - fall back to uploading
            return set()

    def _upload_one(self, item, row: int, f: UploadFile, queue_derive: bool) -> None:
        total = os.path.getsize(f.path)
        last_error = ""
        overloads = 0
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
            overloaded = False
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
                md5 = body.md5()
                # S3 queued an archive.php task for this file: the newest pending
                # one. Without it, a resume relies on the file list only.
                own_task = max(self._pending_upload_tasks(), default=None)
                if own_task is not None:
                    self.file_uploaded.emit(row, md5, own_task)
                self.file_progress.emit(row, total, total)
                self.file_status.emit(row, FILE_DONE, "")
                return
            except UploadCanceled:
                raise
            except Exception as exc:  # noqa: BLE001 - retried, then surfaced
                last_error = str(exc)
                overloaded = _is_overloaded(exc)
            finally:
                body.close()
            if attempt == self._attempts:
                break
            if overloaded:
                wait = OVERLOAD_WAITS_SECONDS[min(overloads, len(OVERLOAD_WAITS_SECONDS) - 1)]
                overloads += 1
            else:
                wait = RETRY_WAIT_SECONDS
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
