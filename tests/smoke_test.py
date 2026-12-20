"""Offscreen smoke test: build the window, exercise flows, screenshot."""

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ia_gui import models  # noqa: E402
from ia_gui.models import HistoryEntry, ItemMetadata, UploadFile  # noqa: E402
from ia_gui.storage import Storage  # noqa: E402
from ia_gui.widgets.main_window import MainWindow  # noqa: E402

SHOT_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())

app = QApplication([])
# isolate QSettings so the test never touches the real app configuration
app.setOrganizationName("ia-gui-smoketest")
app.setApplicationName("ia-gui-smoketest")
tmp = tempfile.mkdtemp()
storage = Storage(Path(tmp) / "test.sqlite3")

# seed data resembling real use
meta = ItemMetadata(
    title="freeebuild",
    identifier="freeebuild",
    description="xitecraft.ml world download of the Freebuild server.",
    subjects=["minecraft", "xitecraft", "freebuild", "german"],
    collection="opensource_media",
    creator="Xitee",
    date="2019",
    language="German",
    license_url="https://creativecommons.org/publicdomain/zero/1.0/",
    custom={"server-version": "1.14.4"},
)
files = [
    UploadFile(path="/tmp/nonexistent/freeebuild.zip", remote_name="freeebuild.zip", size=2_600_000_000),
    UploadFile(path="/tmp/nonexistent/testbuilder.zip", remote_name="testbuilder.zip", size=28_000_000),
]
storage.upsert_history(
    HistoryEntry(
        identifier="freeebuild", title="freeebuild", status=models.STATUS_FAILED,
        detail="Connection reset by peer", files=files, meta=meta, total_bytes=2_628_000_000,
    )
)
storage.upsert_history(
    HistoryEntry(
        identifier="xitecraft-survival-world", title="xitecraft Survival World",
        status=models.STATUS_UPLOADED, files=[], meta=meta, total_bytes=8_400_000_000,
    )
)
storage.add_template("Minecraft server archive", meta)
storage.add_draft("testbuilder showcase", meta, files)

window = MainWindow(storage)
window.resize(1720, 900)  # wide, to verify the layout fills the space
window.show()

# patch QMessageBox so modal dialogs (unsaved-changes guard etc.) never block
import ia_gui.widgets.main_window as mw  # noqa: E402

captured = {"questions": []}
class FakeBox:
    StandardButton = mw.QMessageBox.StandardButton
    @staticmethod
    def warning(parent, title, text):
        captured["text"] = text
    @staticmethod
    def question(*a, **k):
        if len(a) > 1:
            captured["questions"].append(a[1])
        return mw.QMessageBox.StandardButton.Yes
mw.QMessageBox = FakeBox

# the three-way unsaved-changes dialog is a method; default answer: Discard
asked = []
window._ask_unsaved_choice = lambda what: (asked.append(what), "discard")[1]

# fill the form as if editing
window.editor.set_metadata(meta)
window.editor.set_files(files)
app.processEvents()
window.grab().save(str(SHOT_DIR / "shot_edit.png"))

# round-trip check
out = window.editor.metadata()
assert out.title == meta.title, out.title
assert out.identifier == "freeebuild"
assert out.subjects == meta.subjects, out.subjects
assert out.collection == "opensource_media", out.collection
assert out.language == "German"
assert out.license_url == meta.license_url
assert out.custom == {"server-version": "1.14.4"}, out.custom
assert [f.remote_name for f in window.editor.files.files()] == ["freeebuild.zip", "testbuilder.zip"]

# custom collection typed by hand
window.editor.collection_combo.setEditText("my-own-collection")
assert window.editor.metadata().collection == "my-own-collection"
window.editor.collection_combo.setCurrentIndex(1)

# view a history entry read-only
entries = window._merged_history()
failed_entry = next(e for e in entries if e.identifier == "freeebuild")
window._view_history_entry(failed_entry)
app.processEvents()
# leaving a dirty form for history must warn IMMEDIATELY (feedback round 4)
assert any("history item" in q for q in asked), asked
assert window.editor.is_read_only()
assert window.editor.banner.isVisible()
window.grab().save(str(SHOT_DIR / "shot_viewing.png"))

# back to editor restores the snapshot
window._exit_viewing(restore=True)
app.processEvents()
assert not window.editor.is_read_only()
assert window.editor.metadata().identifier == "freeebuild"

# template flow
templates = storage.list_templates()
window._apply_template(templates[0])
assert window.editor.save_template_button.isEnabled()

# draft flow
drafts = storage.list_drafts()
window._apply_draft(drafts[0])
app.processEvents()

# "Save as draft" in the unsaved-changes dialog updates the loaded draft, then navigates
window.editor.title_edit.setText("edited title for draft save")
window._ask_unsaved_choice = lambda what: "save"
window._apply_template(templates[0])
assert any(
    d.meta.title == "edited title for draft save" for d in storage.list_drafts()
), [d.meta.title for d in storage.list_drafts()]
window._ask_unsaved_choice = lambda what: (asked.append(what), "discard")[1]

# "Cancel" in the dialog aborts navigation
window.editor.title_edit.setText("cancel me")
window._ask_unsaved_choice = lambda what: "cancel"
window._apply_template(templates[0])
assert window.editor.title_edit.text() == "cancel me"
window._ask_unsaved_choice = lambda what: (asked.append(what), "discard")[1]

# new upload clears
window._new_upload()
assert window.editor.metadata().title == ""
assert window.editor.files.files() == []
assert not window.editor.save_template_button.isEnabled()

# validation blocks empty upload. On CI there is no ia.ini, and an
# unconfigured session would open the modal account dialog — fake a
# configured session and neuter the dialog so the test never blocks.
class _FakeSession:
    access_key = "x"
    secret_key = "y"

window._session = _FakeSession()
window._open_account_dialog = lambda: None
window._start_upload()
assert "Add at least one file." in captured.get("text", ""), captured

# uploading state toggles the button
window.editor.set_uploading(True)
assert window.editor.upload_button.text() == "Cancel upload"
window.editor.set_uploading(False)
assert window.editor.upload_button.text() == "Upload"

# --- html description handling ---
from ia_gui.textutil import html_to_text, text_to_ia_html  # noqa: E402

html_desc = (
    "<div><span>This archive is an FM RF capture of the analogue format VHS.</span></div>"
    "<div><br /></div><div>Format: VHS SP</div>"
    '<div>Youtube: <a href="https://youtu.be/abc">video</a></div>'
)
txt = html_to_text(html_desc)
assert "<" not in txt, txt
assert "FM RF capture" in txt and "Format: VHS SP" in txt, txt
assert "https://youtu.be/abc" in txt, txt
assert text_to_ia_html("a\nb & c") == "a<br />b &amp; c"
assert text_to_ia_html("<b>x</b>") == "<b>x</b>"
assert ItemMetadata(description="l1\nl2", collection="opensource_media").to_ia_dict()[
    "description"
] == "l1<br />l2"

window.editor.set_metadata(ItemMetadata(title="t", identifier="ident-x", description=html_desc))
shown = window.editor.description_edit.toPlainText()
assert "<div>" not in shown and "FM RF capture" in shown, shown

# --- license selector ---
ls = window.editor.license_selector
for url in (
    "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/publicdomain/mark/1.0/",
    "",
    "http://example.com/custom-license",
):
    ls.set_license_url(url)
    assert ls.license_url() == url, (url, ls.license_url())
ls.set_license_url("https://creativecommons.org/licenses/by-nd/3.0/")
assert ls.license_url() == "https://creativecommons.org/licenses/by-nd/4.0/", ls.license_url()
ls.set_license_url("https://creativecommons.org/licenses/by-sa/4.0/")
assert ls.license_url().endswith("/by-sa/4.0/")

window.editor.set_metadata(meta)
window.editor.set_files(
    files
    + [
        UploadFile(
            path="/tmp/nonexistent/x1.zip",
            remote_name="test/BedrockLauncher.2025.8.25.24.zip",
            size=66_500_000,
        ),
        UploadFile(
            path="/tmp/nonexistent/x2.zip",
            remote_name="test/tes2/5 Dinge Map SparkofPhoenix.zip",
            size=81_000_000,
        ),
    ]
)
app.processEvents()
window.grab().save(str(SHOT_DIR / "shot_edit2.png"))

# --- regression: rapid clicks on IA history entries must not abort ---
import time  # noqa: E402

import ia_gui.ia_client as iac  # noqa: E402

iac.fetch_item_details = lambda session, ident: (time.sleep(0.2), (None, []))[1]
if window._session is None:
    window._session = object()

# remote files of an IA entry are displayed read-only, without remove buttons
remote_entry = HistoryEntry(
    identifier="remote-item", title="Remote item", status="uploaded", source="ia",
    meta=ItemMetadata(title="Remote item", identifier="remote-item"),
    files=[
        UploadFile(path="", remote_name="tape.mkv", size=45_000_000_000, remote=True),
        UploadFile(path="", remote_name="notes.txt", size=1200, remote=True),
    ],
)
window._view_history_entry(remote_entry)
app.processEvents()
shown_files = window.editor.files.files()
assert [f.remote_name for f in shown_files] == ["tape.mkv", "notes.txt"]
assert all(f.remote for f in shown_files)
window._exit_viewing(restore=True)
app.processEvents()
ia_like = [
    HistoryEntry(identifier=f"rapid-{i}", title=f"Rapid {i}", status="uploaded", source="ia")
    for i in range(3)
]
for i in range(12):
    window._view_history_entry(ia_like[i % 3])
    app.processEvents()
assert len(window._workers) > 0  # slow fetches are stacked up, all still referenced
deadline = time.time() + 10
while window._workers and time.time() < deadline:
    app.processEvents()
    time.sleep(0.02)
assert not window._workers, f"{len(window._workers)} workers never finished"
window._exit_viewing(restore=True)
app.processEvents()
print("RAPID-CLICK REGRESSION PASSED")

# --- bug regressions: library selection + discard baseline ---
window._ask_unsaved_choice = lambda what: (asked.append(what), "discard")[1]
window._apply_draft(drafts[0])
app.processEvents()
assert window.library.drafts.list.selectedItems()
window._view_history_entry(ia_like[0])
app.processEvents()
# viewing history must clear the library selection highlight
assert not window.library.drafts.list.selectedItems()
window._exit_viewing(restore=True)
app.processEvents()
# ...and returning to the editor restores it
assert window.library.drafts.list.selectedItems()

# read-only mode must disable the custom-metadata add/remove buttons
rows_before = window.editor.custom_table.rowCount()
window.editor.set_read_only(True)
assert not window.editor._add_row.isEnabled()
window.editor._add_custom_row()
assert window.editor.custom_table.rowCount() == rows_before
window.editor.set_read_only(False)

# "Discard" writes the changes off: no second dialog for the same state
window.editor.title_edit.setText("discard me once")
before = len(asked)
window._view_history_entry(ia_like[1])
assert len(asked) == before + 1, asked
window._apply_draft(drafts[0])  # must not ask again
assert len(asked) == before + 1, asked
app.processEvents()
print("BUG REGRESSIONS PASSED")

# --- _ProgressFile must satisfy requests' body introspection (regression: .mode) ---
from requests.utils import super_len  # noqa: E402

from ia_gui import workers  # noqa: E402
from ia_gui.workers import _ProgressFile  # noqa: E402

body_file = Path(tmp) / "body.bin"
body_file.write_bytes(b"x" * 4096)
pf = _ProgressFile(str(body_file), callback=lambda s: None, cancel_check=lambda: False)
assert super_len(pf) == 4096, super_len(pf)
assert "b" in pf.mode
pf.read(1024)
pf.seek(0)
assert pf.tell() == 0
pf.close()

# time-based progress emission: first read reports immediately, then ~2-3/s
calls = []
pf = _ProgressFile(str(body_file), callback=calls.append, cancel_check=lambda: False)
pf.read(1024)
assert calls == [1024], calls
pf._last_emit = time.monotonic() + 999  # still inside the interval: throttled
pf.read(1024)
assert calls == [1024], calls
pf._last_emit = time.monotonic() - 1.0  # interval elapsed: reports again
pf.read(1024)
assert calls == [1024, 3072], calls
pf.read()  # rest of the file (may be throttled)
pf.read()  # EOF always reports the final total
assert calls[-1] == 4096, calls
pf.close()

from ia_gui.constants import human_size  # noqa: E402

assert human_size(1_150_000_000, 2) == "1.07 GiB", human_size(1_150_000_000, 2)
assert human_size(2_628_000_000) == "2.4 GiB"
print("PROGRESSFILE REGRESSION PASSED")

# --- regression: progress signals must carry >2 GiB byte counts ---
# Qt's signal int is 32-bit; with Signal(int, int, int) PySide prints bare
# "OverflowError" for every emit beyond 2 GiB and drops the signal.
received = []
big_worker = mw.UploadWorker(None, "overflow-check", {}, [], parent=window)
big_worker.file_progress.connect(lambda r, s, t: received.append((r, s, t)))
big_worker.file_progress.emit(0, 5_000_000_000, 6_000_000_000)
app.processEvents()
assert received == [(0, 5_000_000_000, 6_000_000_000)], received
print("BIG FILE SIGNAL PASSED")

# --- date entered as year / month / day fields ---
de = window.editor.date_edit
for value, expected in [
    ("2019-10-19", "2019-10-19"),
    ("2019", "2019"),
    ("2019-5", "2019-05"),
    ("", ""),
    ("2019-10-19 14:23:11", "2019-10-19"),  # time suffix dropped
    ("ca. 1950s", "ca. 1950s"),  # unparseable dates survive a view/save round-trip
]:
    de.set_date(value)
    assert de.date() == expected, (value, de.date())
de.set_date("2019-10-19")
assert window.editor.metadata().date == "2019-10-19"
print("DATE FIELDS PASSED")

# --- upload decoupled from the editor: progress bar + free navigation ---
window._ask_unsaved_choice = lambda what: "discard"
window._new_upload()
window.editor.set_metadata(meta)
window.editor.set_files(files)

class _FakeUploadWorker:
    canceled = False
    def cancel(self):
        self.canceled = True

fake_worker = _FakeUploadWorker()
window._upload_worker = fake_worker
window._uploading_identifier = "freeebuild"
window._upload_files = list(files)
window._upload_total_bytes = sum(f.size for f in files)
window._upload_sent = {}
window._upload_row_state = {}
window._upload_editor_live = True
window.editor.set_uploading(True)
window._reset_speed(uploading=True)
window.editor.upload_bar.start(meta.title)
window._on_upload_file_status(0, workers.FILE_UPLOADING, "")
window._on_upload_file_progress(0, 1_300_000_000, 2_600_000_000)
app.processEvents()
assert window.editor.upload_bar.isVisible()
assert window.editor.upload_bar._bar.value() == 495, window.editor.upload_bar._bar.value()
assert window._speed_label.isVisible()

# upload speed in the status bar: pretend the first bytes arrived 2s ago
window._speed_window.appendleft((time.monotonic() - 2.0, 0))
window._on_upload_file_progress(0, 1_400_000_000, 2_600_000_000)
speed_text = window._speed_label.text()
assert speed_text.startswith("↑") and speed_text.endswith("/s"), speed_text
detail_text = window.editor.upload_bar._detail.text()
assert detail_text.startswith("1.30 GiB of 2.4 GiB"), detail_text
app.processEvents()
window.grab().save(str(SHOT_DIR / "shot_uploading.png"))

# browsing history during the upload is allowed now; the uploading entry gets
# an informational banner (no "Retry"), and per-file progress is re-applied
window._view_history_entry(failed_entry)
app.processEvents()
assert window.editor.is_read_only()
assert "is uploading" in window.editor.banner._label.text()
assert window.editor.upload_bar.isVisible()
item0 = window.editor.files._items[0]
assert window.editor.files._tree.itemWidget(item0, 2) is not None  # live progress bar
window.grab().save(str(SHOT_DIR / "shot_viewing_while_uploading.png"))

# back to the editor re-attaches live progress
window._exit_viewing(restore=True)
app.processEvents()
assert window._upload_editor_live
assert window.editor.upload_button.text() == "Cancel upload"
item0 = window.editor.files._items[0]
assert window.editor.files._tree.itemWidget(item0, 2) is not None

# loading a draft detaches the editor from the upload but keeps it running
window._apply_draft(drafts[0])
app.processEvents()
assert not window._upload_editor_live
assert window.editor.upload_button.text() == "Upload"
assert window.editor.files._add_files.isEnabled()
assert window.editor.upload_bar.isVisible()

# a second upload cannot start while one runs
window._start_upload()
assert "already running" in window.statusBar().currentMessage()

# the bar's Cancel reaches the worker even when the editor shows a draft
window.editor.upload_bar._cancel.click()
assert fake_worker.canceled

# failure while the editor shows something else: status message, no banner —
# and every upload end path must drop the sleep inhibitor
class _FakeInhibitor:
    released = False
    def release(self):
        self.released = True

fake_inhibitor = _FakeInhibitor()
window._sleep_inhibitor = fake_inhibitor
window._upload_failed("Connection reset by peer")
app.processEvents()
assert window._upload_worker is None
assert not window.editor.upload_bar.isVisible()
assert not window.editor.banner.isVisible()
assert not window._speed_label.isVisible()
assert "failed" in window.statusBar().currentMessage()
assert fake_inhibitor.released
print("UPLOAD DECOUPLING PASSED")

# --- sleep inhibitor: acquire once, release closes the logind fd ---
from ia_gui.power import SleepInhibitor  # noqa: E402

inhibitor = SleepInhibitor()
lock_fd, other_end = os.pipe()  # stands in for the fd logind hands out
os.close(other_end)
inhibitor._logind_inhibit = lambda reason: lock_fd
inhibitor.acquire("test")
assert inhibitor.active
inhibitor._logind_inhibit = lambda reason: (_ for _ in ()).throw(AssertionError("re-acquired"))
inhibitor.acquire("test")  # already held: must not ask D-Bus again
inhibitor.release()
assert not inhibitor.active
try:
    os.fstat(lock_fd)
    raise AssertionError("release() left the inhibitor fd open")
except OSError:
    pass
inhibitor.release()  # double release is harmless

no_dbus = SleepInhibitor()
no_dbus._logind_inhibit = lambda reason: None
no_dbus._pm_inhibit = lambda reason: None
no_dbus.acquire("test")
assert not no_dbus.active  # no D-Bus anywhere: silent no-op
no_dbus.release()
print("SLEEP INHIBITOR PASSED")

# --- upload resume (issue #2): target names and content are compared reliably ---
import hashlib  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
from unittest import mock  # noqa: E402

from PySide6.QtCore import QSettings  # noqa: E402

# Windows folder uploads produced "dir/sub\file"; archive.org stores "dir/sub/file".
# New entries and stored drafts/history are normalized, so the comparison matches.
with mock.patch.object(models.os, "sep", "\\"):
    assert UploadFile(path="x", remote_name="world/region\\r.0.0.mca").remote_name == (
        "world/region/r.0.0.mca"
    )
    stored = json.dumps([{"path": "x", "remote_name": "world/region\\r.0.0.mca"}])
    assert HistoryEntry.files_from_json(stored)[0].remote_name == "world/region/r.0.0.mca"
# where "/" is the separator (Linux, macOS), a backslash is an ordinary character
with mock.patch.object(models.os, "sep", "/"):
    assert UploadFile(path="x", remote_name="odd\\name").remote_name == "odd\\name"


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


up_dir = Path(tmp) / "upload"
up_dir.mkdir()
contents = {"a.bin": b"a" * 3000, "b.bin": b"b" * 2000, "c.bin": b"c" * 1000}
for name, data in contents.items():
    (up_dir / name).write_bytes(data)
up_files = [UploadFile.from_path(str(up_dir / n)) for n in contents]


class _FakeClock:
    """Stands in for the time module inside workers: sleeps cost no real time."""

    def __init__(self):
        self.now = 0.0
        self.on_sleep = None

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.on_sleep:
            self.on_sleep()


class _HTTPError(Exception):
    def __init__(self, status):
        super().__init__(f"{status} Server Error")
        self.response = type("R", (), {"status_code": status})()


class _FakeItem:
    def __init__(self, files=None, exists=True, outcomes=None, clock=None, upload_seconds=0):
        self.exists = exists
        self.files = files or []
        self.outcomes = list(outcomes or [])  # per call: exception or None (= 200)
        self.calls = []  # (key, kwargs, clock time)
        self.clock = clock
        self.upload_seconds = upload_seconds  # virtual time one PUT takes
        self.item_metadata = {}  # the raw Metadata API response (only "error" matters here)

    # The file list may change between reads (archive.org lists accepted files
    # late): every read takes the next entry of `listings`, the last one stays.
    @property
    def files(self):
        return self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]

    @files.setter
    def files(self, value):
        self.listings = [value]

    def upload_file(self, body, key, **kwargs):
        self.calls.append((key, kwargs, self.clock.now if self.clock else 0))
        body.seek(0)
        body.read(100)  # requests may start over: seek(0) must reset the md5
        body.seek(0)
        while body.read(512):
            pass
        if self.clock:
            self.clock.now += self.upload_seconds
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None:
            raise outcome


class _FakeTask:
    def __init__(self, task_id, status="queued", cmd="archive.php"):
        self.task_dict = {"task_id": task_id, "status": status, "cmd": cmd}


class _FakeIASession:
    def __init__(self, item, tasks=None):
        self.item = item
        self.tasks = tasks or []  # the item's catalog tasks
        self.task_queries = 0

    def get_item(self, identifier):
        return self.item

    def get_tasks(self, identifier, params=None):
        self.task_queries += 1
        return self.tasks


def run_worker(item, files=None, attempts=3, accepted=None, tasks=None, clock=None,
               on_sleep=None):
    session = _FakeIASession(item, tasks)
    worker = workers.UploadWorker(
        session, "resume-test", {}, files or up_files, attempts=attempts, accepted=accepted
    )
    log = {"status": {}, "accepted": {}, "messages": [], "end": None, "session": session}
    worker.file_status.connect(lambda r, st, d: log["status"].__setitem__(r, (st, d)))
    worker.file_accepted.connect(lambda r, m: log["accepted"].__setitem__(r, m))
    worker.status_message.connect(log["messages"].append)
    worker.finished_ok.connect(lambda: log.__setitem__("end", "ok"))
    worker.unconfirmed.connect(lambda n: log.__setitem__("end", f"unconfirmed {n}"))
    worker.failed.connect(lambda m: log.__setitem__("end", "failed: " + m))
    worker.canceled.connect(lambda: log.__setitem__("end", "canceled"))
    clock = clock or _FakeClock()
    if on_sleep:
        clock.on_sleep = lambda: on_sleep(worker, clock)
    workers.time = clock
    try:
        worker.run()  # synchronously: signals are delivered directly
    finally:
        workers.time = time
    return worker, log


# first upload to an item that already has files: same name + content is skipped,
# a changed file with the same name is uploaded again
item = _FakeItem(files=[
    {"name": "a.bin", "md5": _md5(contents["a.bin"])},
    {"name": "b.bin", "md5": _md5(b"older content")},
])
_w, log = run_worker(item)
assert log["end"] == "ok", log
assert log["status"][0] == (workers.FILE_SKIPPED, "already on archive.org")
assert [c[0] for c in item.calls] == ["b.bin", "c.bin"], item.calls
# every file S3 accepts is reported with the md5 of the bytes sent
assert log["accepted"] == {1: _md5(contents["b.bin"]), 2: _md5(contents["c.bin"])}, log
assert all(c[1]["retries"] == 0 for c in item.calls)  # the library never retries itself
assert [c[1]["queue_derive"] for c in item.calls] == [False, True]

# the same with a Windows folder name stored by an older version
with mock.patch.object(models.os, "sep", "\\"):
    win_file = UploadFile(path=str(up_dir / "a.bin"), remote_name="world/region\\a.bin")
item = _FakeItem(files=[{"name": "world/region/a.bin", "md5": _md5(contents["a.bin"])}])
_w, log = run_worker(item, files=[win_file])
assert log["end"] == "ok" and item.calls == [], (log, item.calls)

# From the PUT to the next start (issue #2). archive.org lists an accepted file late,
# and nothing ties an upload to its archive.php task, so tasks never decide: a file
# counts as done only when the item's file list has the same name and md5.
a_md5 = _md5(contents["a.bin"])
listed_a = {"name": "a.bin", "md5": a_md5}
listed_b = {"name": "b.bin", "md5": _md5(contents["b.bin"])}
two = up_files[:2]
foreign = [_FakeTask(70)]  # existed before the PUT and is still the only task after it
parallel = [_FakeTask(70), _FakeTask(71, "running"), _FakeTask(72, cmd="derive.php")]

# a is accepted, then b runs into the rate limit: the run fails, a is remembered
clock = _FakeClock()
item = _FakeItem(exists=False, outcomes=[None, _HTTPError(503), _HTTPError(503)], clock=clock)
_w, log = run_worker(item, files=two, attempts=2, clock=clock, tasks=foreign)
assert log["end"].startswith("failed: b.bin: 503"), log
assert log["accepted"] == {0: a_md5}, log
storage.record_accepted_file("resume-test", "a.bin", log["accepted"][0])
accepted = storage.accepted_files("resume-test")
assert accepted == {"a.bin": a_md5}

# resume, late confirmation: a is not sent again; b is uploaded meanwhile, then the
# file list is read again (at most 60 s after the first read) and now has a
for tasks in (foreign, parallel):
    clock = _FakeClock()
    item = _FakeItem(files=[], clock=clock)
    item.listings = [[], [listed_a, listed_b]]
    _w, log = run_worker(item, files=two, accepted=accepted, clock=clock, tasks=tasks)
    assert log["end"] == "ok", log
    assert [c[0] for c in item.calls] == ["b.bin"], item.calls
    assert clock.now == workers.CONFIRM_WAIT_SECONDS == 60, clock.now
    assert log["status"][0] == (workers.FILE_SKIPPED, "already on archive.org"), log["status"]
    assert log["session"].task_queries == 0
# a long upload of b already covers the wait: no extra pause
clock = _FakeClock()
item = _FakeItem(files=[], clock=clock, upload_seconds=100)
item.listings = [[], [listed_a, listed_b]]
_w, log = run_worker(item, files=two, accepted=accepted, clock=clock)
assert log["end"] == "ok" and clock.now == 100, (log, clock.now)

# resume, confirmation stays out: a stays open and visible, is not sent again, and
# the run does not report success
clock = _FakeClock()
item = _FakeItem(files=[], clock=clock)
_w, log = run_worker(item, files=two, accepted=accepted, clock=clock, tasks=parallel)
assert log["end"] == "unconfirmed 1", log
assert [c[0] for c in item.calls] == ["b.bin"], item.calls
assert log["status"][0] == (
    workers.FILE_UNCONFIRMED,
    "accepted earlier, not listed on archive.org yet — retry later to check",
), log["status"]
assert log["session"].task_queries == 0
# ... also if archive.org lists an older version under the same name
item = _FakeItem(files=[{"name": "a.bin", "md5": _md5(b"older version")}])
_w, log = run_worker(item, files=[up_files[0]], accepted=accepted)
assert log["end"] == "unconfirmed 1" and item.calls == [], (log, item.calls)

# a later check: archive.org lists a by now -> skipped at once, no pause
clock = _FakeClock()
item = _FakeItem(files=[listed_a, listed_b], clock=clock)
_w, log = run_worker(item, files=two, accepted=accepted, clock=clock)
assert log["end"] == "ok" and item.calls == [] and clock.now == 0, (log, clock.now)

# cancel during the wait: canceled, a still not sent
clock = _FakeClock()
item = _FakeItem(files=[], clock=clock)
_w, log = run_worker(
    item, files=[up_files[0]], accepted=accepted, clock=clock,
    on_sleep=lambda w, c: w.cancel() if c.now >= 5 else None,
)
assert log["end"] == "canceled" and item.calls == [] and clock.now <= 6, (log, clock.now)

# a file changed locally since it was accepted is uploaded again, without waiting
clock = _FakeClock()
item = _FakeItem(files=[], clock=clock)
_w, log = run_worker(item, files=[up_files[0]], accepted={"a.bin": _md5(b"earlier content")},
                     clock=clock)
assert log["end"] == "ok" and [c[0] for c in item.calls] == ["a.bin"] and clock.now == 0, log

# an independent new upload (nothing accepted before) uploads normally, without waiting
clock = _FakeClock()
item = _FakeItem(files=[], clock=clock)
_w, log = run_worker(item, files=two, clock=clock, tasks=foreign)
assert log["end"] == "ok" and [c[0] for c in item.calls] == ["a.bin", "b.bin"], log
assert clock.now == 0 and log["session"].task_queries == 0

# archive.org answers with an error instead of the item: its file list is unknown, not
# empty -> nothing is sent and the run fails (before, every file was sent again)
item = _FakeItem(files=[listed_a])
item.item_metadata = {"error": "item cannot be served", "errcode": 102}
_w, log = run_worker(item, files=two)
assert log["end"] == (
    "failed: archive.org could not list the files of resume-test: item cannot be served"
), log
assert item.calls == []
# "creation pending" (101) and a legitimately empty list are no errors: a stays open,
# b is uploaded
for response in ({"error": "creation pending", "errcode": 101}, {"metadata": {}, "files": []}):
    item = _FakeItem(files=[])
    item.item_metadata = response
    _w, log = run_worker(item, files=two, accepted=accepted)
    assert log["end"] == "unconfirmed 1" and [c[0] for c in item.calls] == ["b.bin"], log

# accepted files are stored per item; finishing clears only the finished files, removing
# the history entry drops all of the item's records
storage.record_accepted_file("resume-test", "a.bin", "111")
storage.record_accepted_file("resume-test", "a.bin", "222")
storage.record_accepted_file("resume-test", "b.bin", "555")
storage.record_accepted_file("other-item", "a.bin", "333")
assert storage.accepted_files("resume-test") == {"a.bin": "222", "b.bin": "555"}
storage.clear_accepted_files("resume-test", ["b.bin", "never-recorded.bin"])
assert storage.accepted_files("resume-test") == {"a.bin": "222"}
storage.clear_accepted_files("resume-test", ["a.bin"])
assert storage.accepted_files("resume-test") == {}
storage.record_accepted_file("resume-test", "a.bin", "444")
storage.upsert_history(HistoryEntry(identifier="resume-test", title="t", status="failed"))
storage.delete_history("resume-test")
assert storage.accepted_files("resume-test") == {}
assert storage.accepted_files("other-item") == {"a.bin": "333"}
print("UPLOAD RESUME PASSED")

# --- retries (issue #3): all errors follow the same backoff per file ---
one = [up_files[0]]
clock = _FakeClock()
item = _FakeItem(
    outcomes=[ConnectionError("reset"), _HTTPError(503), ConnectionError("reset"), _HTTPError(500)],
    clock=clock,
)
_w, log = run_worker(item, files=one, attempts=5, clock=clock)
assert log["end"] == "ok", log
assert [c[2] for c in item.calls] == [0, 30, 90, 210, 450], item.calls
for attempt, wait in enumerate(["30 s", "1 min", "2 min", "4 min"], start=2):
    assert any(f"attempt {attempt}/5 in {wait}" in m for m in log["messages"]), log["messages"]

# a new file starts immediately and its first retry waits 30 seconds again
clock = _FakeClock()
item = _FakeItem(
    outcomes=[ConnectionError("reset"), _HTTPError(503), None, _HTTPError(500), None],
    clock=clock,
)
_w, log = run_worker(item, files=two, attempts=3, clock=clock)
assert log["end"] == "ok", log
assert [c[2] for c in item.calls] == [0, 30, 90, 90, 120], item.calls

# the pause sequence ends at 10 minutes and repeats; after the last attempt it fails
clock = _FakeClock()
item = _FakeItem(outcomes=[_HTTPError(503)] * 8, clock=clock)
_w, log = run_worker(item, files=one, attempts=8, clock=clock)
times = [c[2] for c in item.calls]
assert [b - a for a, b in itertools.pairwise(times)] == [30, 60, 120, 240, 480, 600, 600], times
assert clock.now == times[-1], clock.now
assert log["end"].startswith("failed: a.bin: 503"), log
assert log["status"][0][0] == workers.FILE_FAILED

# a single attempt fails right away, without a pause
clock = _FakeClock()
item = _FakeItem(outcomes=[_HTTPError(503)], clock=clock)
_w, log = run_worker(item, files=one, attempts=1, clock=clock)
assert len(item.calls) == 1 and clock.now == 0 and log["end"].startswith("failed"), log

# the real library with retries=0 turns S3's "503 Slow Down" into exactly one failed
# request per attempt (transport faked: no network)
import io  # noqa: E402

import requests  # noqa: E402
from internetarchive.item import Item  # noqa: E402
from internetarchive.session import ArchiveSession  # noqa: E402

real_session = ArchiveSession(config={"s3": {"access": "a", "secret": "b"}}, config_file=os.devnull)
real_session.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network access"))
sends = []


def _fake_send(prepared, **kwargs):
    sends.append(prepared.url)
    response = requests.Response()
    response.status_code = 503 if len(sends) == 1 else 200
    response.raw = io.BytesIO(b"")
    response.url = prepared.url
    return response


real_session.send = _fake_send
real_item = Item(
    real_session, "resume-test", item_metadata={"metadata": {"identifier": "resume-test"}}
)
clock = _FakeClock()
_w, log = run_worker(real_item, files=one, attempts=2, clock=clock)
assert log["end"] == "ok", log
assert sends == ["https://s3.us.archive.org/resume-test/a.bin"] * 2, sends
assert clock.now == 30, clock.now
assert any("attempt 2/2 in 30 s" in m for m in log["messages"]), log["messages"]

# cancel during a pause stops within a second, without another attempt
clock = _FakeClock()
item = _FakeItem(outcomes=[_HTTPError(503)] * 3, clock=clock)
_w, log = run_worker(
    item, files=one, attempts=3, clock=clock,
    on_sleep=lambda w, c: w.cancel() if c.now >= 5 else None,
)
assert log["end"] == "canceled", log
assert len(item.calls) == 1 and clock.now <= 6, (item.calls, clock.now)

# the attempts setting: default 3, stored in QSettings, passed to the worker
QSettings().remove("upload/attempts_per_file")
assert window._upload_attempts() == 3


with mock.patch.object(mw.QInputDialog, "getInt", return_value=(6, True)) as dialog:
    window._edit_upload_attempts()
    _, _, label, current, minimum, maximum = dialog.call_args.args
    assert (current, minimum, maximum) == (3, 1, 99)
    assert "30 seconds" in label and "doubles" in label and "10 minutes" in label, label
with mock.patch.object(mw.QInputDialog, "getInt", return_value=(1, False)):
    window._edit_upload_attempts()
assert window._upload_attempts() == 6
assert QSettings().value("upload/attempts_per_file", type=int) == 6

launched = {}


class _NoStartWorker(workers.UploadWorker):
    def start(self):
        launched["attempts"] = self._attempts
        launched["accepted"] = dict(self._accepted)


class _QuietInhibitor:
    def acquire(self, reason):
        pass

    def release(self):
        pass


window._sleep_inhibitor = _QuietInhibitor()
window._current_draft = None
storage.record_accepted_file("freeebuild", "freeebuild.zip", "abc")
mw.UploadWorker = _NoStartWorker
window._launch_upload(meta, files)
assert launched == {"attempts": 6, "accepted": {"freeebuild.zip": "abc"}}, launched
# S3 accepted a file -> stored for a resume, also one started from the history
window._on_upload_file_accepted(1, "def")
assert storage.accepted_files("freeebuild") == {"freeebuild.zip": "abc", "testbuilder.zip": "def"}
# archive.org did not confirm everything: incomplete, records kept, retry offered
window._upload_unconfirmed(1)
assert window._upload_worker is None
entry = next(e for e in storage.list_history() if e.identifier == "freeebuild")
assert entry.status == models.STATUS_UNCONFIRMED, entry.status
assert entry.detail == "archive.org does not list 1 file(s) accepted earlier yet", entry.detail
assert storage.accepted_files("freeebuild") == {"freeebuild.zip": "abc", "testbuilder.zip": "def"}
assert "Upload incomplete: archive.org does not list" in window.editor.banner._label.text()
window._view_history_entry(entry)
assert "files already sent are not sent again" in window.editor.banner._label.text()
window._exit_viewing(restore=True)
# a finished upload clears the records of its own files only: a file accepted in an
# upload with another selection of the same item stays unconfirmed
storage.record_accepted_file("freeebuild", "other-selection.zip", "123")
window._launch_upload(meta, files)
assert launched["accepted"] == {
    "freeebuild.zip": "abc", "testbuilder.zip": "def", "other-selection.zip": "123"
}
window._upload_finished()
assert storage.accepted_files("freeebuild") == {"other-selection.zip": "123"}
mw.UploadWorker = workers.UploadWorker
QSettings().remove("upload/attempts_per_file")
print("UPLOAD RETRIES PASSED")

# --- proxy routing (issue #1): real library through a fake transport ---
from ia_gui.proxy import Proxy  # noqa: E402
from ia_gui.widgets.proxy_dialog import ProxyDialog, saved_proxy  # noqa: E402

assert Proxy().url("") is None
assert Proxy("http", "proxy.example", 8080).url("") == "http://proxy.example:8080"
assert Proxy("https", "::1", 443).url("") == "https://[::1]:443"
proxy_calls = []
proxy_secret = "a/b:@?#"
proxy_url = "socks5h://user%40test:a%2Fb%3A%40%3F%23@proxy.example:1080"


def _proxy_send(adapter, request, **kwargs):
    assert kwargs["proxies"] == {"http": proxy_url, "https": proxy_url}
    assert "Proxy-Authorization" not in request.headers
    proxy_calls.append(request.method)
    if "xauthn" in request.url:
        payload = {
            "success": True,
            "values": {
                "s3": {"access": "a", "secret": "b"},
                "cookies": {"logged-in-user": "example", "logged-in-sig": "test"},
                "screenname": "example",
            },
        }
    elif "scrape" in request.url:
        payload = {"total": 1, "items": [{"identifier": "proxy-test"}]}
    else:
        payload = {}
    response = requests.Response()
    response.status_code = 200
    response.request = request
    response.url = request.url
    response.raw = io.BytesIO(json.dumps(payload).encode())
    return response


with (
    mock.patch("ia_gui.proxy._password_store") as store,
    mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://wrong.invalid", "NO_PROXY": "*"}),
    mock.patch.object(requests.adapters.HTTPAdapter, "send", _proxy_send),
    mock.patch.object(iac, "write_config_file") as write_config,
    mock.patch.object(
        iac.ia,
        "get_session",
        side_effect=lambda: ArchiveSession(
            config={"s3": {"access": "a", "secret": "b"}}, config_file=os.devnull
        ),
    ),
):
    QSettings().remove("proxy")
    dialog = ProxyDialog()
    dialog._type.setCurrentText("SOCKS5")
    dialog._host.setText("http://proxy.example:1080")
    dialog._save()
    assert not dialog.result() and saved_proxy() == Proxy()
    dialog._host.setText("proxy.example")
    dialog._port.setValue(1080)
    dialog._username.setText("user@test")
    dialog._password.setText(proxy_secret)
    dialog._save()
    assert dialog.result()
    proxy = saved_proxy()
    assert "password" not in QSettings().value("proxy")
    assert proxy_secret not in repr(QSettings().value("proxy"))
    store.return_value.set_password.assert_called_once_with(
        proxy.service, "user@test", proxy_secret
    )
    store.return_value.get_password.return_value = proxy_secret
    dialog = ProxyDialog()
    assert dialog._password.text() == proxy_secret
    dialog._host.setText("other.example")
    assert not dialog._password.text()
    dialog.reject()
    assert saved_proxy() == proxy

    window._load_session()
    assert not window._session.trust_env
    assert window._proxy_url == proxy_url
    iac.configure("user@example.org", "test", window._proxy_url)
    assert write_config.call_count == 1 and proxy_secret not in repr(write_config.call_args)
    results = iac.next_uploads_page(iac.account_uploads(window._session, "user@example.org"))
    assert results[0].identifier == "proxy-test"
    assert iac.identifier_available(window._session, "proxy-test")
    worker = workers.UploadWorker(window._session, "proxy-test", {}, one, attempts=1)
    worker._run()
    assert proxy_calls[1] in ("GET", "POST")  # search method depends on the library version
    assert proxy_calls == ["POST", mock.ANY, "GET", "GET", "PUT"], proxy_calls
    assert os.environ["HTTPS_PROXY"] == "http://wrong.invalid"

    with mock.patch.object(
        requests.adapters.HTTPAdapter, "send", side_effect=requests.exceptions.ProxyError(proxy_url)
    ) as refused:
        errors = []
        worker.failed.connect(errors.append)
        worker.run()
        assert refused.call_count == 1 and "Proxy settings" in errors[0]
        assert proxy_secret not in errors[0] and proxy_url not in errors[0]

    # A missing or locked keyring must never silently select the system route.
    store.return_value.get_password.return_value = None
    window._load_session()
    assert window._session is None
    store.return_value.get_password.side_effect = RuntimeError("locked")
    window._load_session()
    assert window._session is None
    dialog = ProxyDialog()
    dialog._type.setCurrentText("System default")
    dialog._save()
    window._load_session()
    assert window._session.trust_env and not window._session.proxies
    QSettings().remove("proxy")
print("PROXY SETTINGS PASSED")

print("ALL SMOKE TESTS PASSED")

# proper shutdown path
# --- regression: quitting while a network request hangs must not abort ---
# closeEvent used to wait 3s for workers, then let Qt destroy the still running
# QThread: "QThread: Destroyed while thread is still running", exit code 134.
# Now the window goes away at once and the app quits when the request returns.
import threading  # noqa: E402
from types import SimpleNamespace  # noqa: E402

quit_calls = []
mw.QApplication = SimpleNamespace(quit=lambda: quit_calls.append(time.monotonic()))
release = threading.Event()
hanging = window._spawn(lambda: release.wait(30), lambda r: None, lambda msg: None)
started = time.monotonic()
window.close()  # the shutdown path, exactly like File -> Quit
app.processEvents()
assert time.monotonic() - started < 1.0, "close() blocked on the running worker"
assert not window.isVisible()
assert hanging.isRunning() and hanging in window._workers
assert not quit_calls, "quit before the worker returned"
release.set()
deadline = time.time() + 10
while not quit_calls and time.time() < deadline:
    app.processEvents()
    time.sleep(0.02)
assert quit_calls, "app never quit after the worker returned"
assert not window._running_workers()
print("QUIT WITH PENDING REQUEST PASSED")
