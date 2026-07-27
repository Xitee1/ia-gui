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

print("ALL SMOKE TESTS PASSED")

# proper shutdown path
window.close()
app.processEvents()
print("CLEAN SHUTDOWN OK")
