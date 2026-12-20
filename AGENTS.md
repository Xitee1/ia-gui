# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```sh
uv venv && uv pip install -e . --group dev   # setup
.venv/bin/ruff check src                     # lint (line length 100; E501 ignores URL-ending lines)
.venv/bin/python tests/smoke_test.py         # the test suite (see below)
.venv/bin/ia-gui                             # run the app
```

The test suite is a single offscreen script with plain asserts (no pytest). It builds the real
MainWindow against a temp SQLite DB, exercises every flow, and saves screenshots (pass a directory
as argv[1] to inspect them — grab() right after show() catches unsettled layouts, so screenshots
are taken after extra processEvents). Modal dialogs must never open: the script monkeypatches
`mw.QMessageBox` and `window._ask_unsaved_choice`; any new dialog needs the same treatment or CI
hangs. QSettings are isolated via a test-only organization name — keep it that way, the real app
config lives in ~/.config/ia-gui/. If the machine has a real ia.ini, the test performs live
archive.org searches; that is expected.

Packaging: `packaging/linux/` stages one FHS tree from a PyInstaller bundle and wraps it as .deb, .rpm (fpm)
and AppImage (`DEB_TREE_ONLY=1` inspects the deb tree without dpkg-deb). The release workflow runs
on `v*` tags — workflows must exist in the tagged commit — and supports `workflow_dispatch` as a
dry run that uploads the packages as workflow artifacts instead of a release. Version lives in
both `pyproject.toml` and `src/ia_gui/__init__.py`.

macOS: build separate ZIPs for Apple silicon (`macos-arm64`) and Intel (`macos-x86_64`).
Each runner must match the architecture in the ZIP name. Check the extracted executable
with `lipo` and launch it with `packaging/macos/check-launch.swift` to verify a visible window.

Arch Linux: `packaging/arch/PKGBUILD` and `.SRCINFO` pin an example of a published release.
PR and manual Arch builds use `git archive` of the checkout as a local source and never
publish it. Only stable `vX.Y.Z` tag pushes call the AUR workflow from Release. Prerelease
tags skip the AUR job. For stable releases, `prepare-release.sh` verifies the version in the
downloaded tag archive and generates the license, SHA-256 and `.SRCINFO` in a separate
directory. Both paths test the installed version, launcher and icon in an Arch container.
After the other release jobs succeed, a separate job pushes
only the tested PKGBUILD and .SRCINFO to the AUR. Restrict the `aur` GitHub environment to
`v*` tags and store a dedicated AUR key as its `AUR_SSH_PRIVATE_KEY` secret. Register the
public key with the AUR maintainer account. Keep the SSH key out of the build job.
The separate `ia-gui-git` AUR repository tracks `main` at build time. Update its
recipe directly when packaging requirements change. Release jobs publish only `ia-gui`.

## Architecture

Qt-free core vs. Qt shell:

- `models.py` (dataclasses: ItemMetadata, UploadFile, Template, Draft, HistoryEntry),
  `storage.py` (SQLite in ~/.local/share/ia-gui: templates, drafts, local upload history),
  `ia_client.py` (internetarchive-v5 wrapper), `proxy.py`, `textutil.py` — none of these import Qt.
- `workers.py` bridges: `FnWorker` (generic call → result/error signals) and `UploadWorker`
  (QThread). All UI in `widgets/`, orchestrated by `MainWindow`; panels talk to it only via
  signals and know nothing of each other.

Rules that exist because their violation shipped a bug:

- **QThread lifetime**: every worker goes through `MainWindow._spawn()` (parented to the window,
  held in `self._workers` until `finished`). Never store a worker in a reassignable attribute —
  dropping the last reference to a running QThread aborts the process. Stale results are handled
  by guards in the callbacks (e.g. "is this still the viewed entry?"), not by cancellation.
  Quitting never waits on a thread with a timeout: `closeEvent` hides the window and
  `_worker_finished()` quits once the last worker has returned (a blocking request cannot be
  interrupted).
- **Styling**: never use `setEnabled(False)` to gray out text (unreadable on Breeze) — use the
  palette-derived helpers in `widgets/common.py` (`make_secondary`, `semantic_color`,
  `accent_button_css`, `card`). No hard-coded theme colors anywhere; the app must follow the
  system palette in light and dark. The only stylesheets are the accent Upload button and the
  file tree's hover rule.
- **Descriptions are HTML on archive.org**: `textutil.html_to_text` at the display boundary
  (`EditorPanel.set_metadata`), `text_to_ia_html` at the upload boundary
  (`ItemMetadata.to_ia_dict`). Everything in between is plain text.
- **Qt signal `int` is 32-bit**: byte counts cross 2 GiB, so they travel as `object` in signal
  signatures (`UploadWorker.file_progress`) — with a plain `int` parameter PySide prints a bare
  `OverflowError` per emit and silently drops the signal.

Manual proxies belong to the app's sessions. Apply the same route to sign-in and
`ArchiveSession`, including prepared S3 PUTs. Never change process environment variables
or fall back to a direct connection. QSettings holds only the non-secret `Proxy` fields.
Keep proxy passwords in the native password store and mock it in tests.

Upload reliability (`UploadWorker`): one `item.upload_file()` per file so each gets progress,
retries and status. Resume = compare local md5 against the item's existing files and skip matches
(checksum=False on the lib call; we do it ourselves). archive.org lists an accepted file only after
processing it, which can take hours under load. So every S3-accepted file of an unfinished upload is
stored with the md5 of the sent bytes (`accepted_files` table via `file_accepted`;
`_upload_finished` clears only the finished upload's files, so another selection's unconfirmed files
stay recorded; removing the history entry clears all). A resume does not send such a file again
while its md5 matches: after the other files it reads the file list once more (at most
`CONFIRM_WAIT_SECONDS` = 60 s after the first read, cancelable); files still missing stay
`FILE_UNCONFIRMED` and the run ends with `unconfirmed` → history status `unconfirmed`, never as
uploaded. Only name + md5 in the file list confirm a file — neither the S3 response nor the
documented task data ties an upload to its archive.php task, so tasks must not decide. A Metadata
API `{"error": ...}` response means the file list is unknown, not empty:
`ia_client.remote_file_md5s` raises (run fails, nothing sent), except errcode 101 "creation pending"
(new item, nothing listed yet). `UploadFile.remote_name` is normalized to `/` (Windows folder
uploads). Attempts per file include the first (QSettings `upload/attempts_per_file`, default 3); the
lib call runs with retries=0 so every PUT is one counted attempt and every pause is ours and
cancelable. All upload errors use the same delay per file, starting at 30 s and doubling up
to 10 min. The dialog uses the same initial delay and cap as the worker. Progress and
cancellation both live in `_ProgressFile`, a file wrapper whose `read()` reports bytes and raises
`UploadCanceled` when the flag is set. `_ProgressFile` must keep exposing `mode`, `name` and
`fileno` — requests introspects the body (`super_len` reads `.mode`); a missing attribute fails
every upload. `queue_derive` only on the last uploaded file. A running upload holds a sleep
inhibitor (`power.py`: logind block:sleep fd, PowerManagement fallback; best-effort no-op without
D-Bus) — acquired in `_launch_upload`, released in `_upload_done_common`, and by process exit if the
app dies.

The upload is decoupled from the editor: worker signals land in `MainWindow._on_upload_file_*`,
which feed the always-visible overall bar (`editor.upload_bar`) and the history card
(`PROGRESS_ROLE` painted by the delegate), and update the editor's file rows only while the
editor still shows the uploading item (`_upload_editor_live`; restored via
`_reapply_upload_rows` when the user returns). Navigation (history, drafts, templates) stays
fully usable during an upload — only starting a second one is blocked (guards in
`_start_upload`/`_launch_upload`).

Editor state machine (`MainWindow`): the form is either editing or viewing (read-only history
display). Entering viewing snapshots `(metadata, files)`; "Back to editor" restores it. The
unsaved-changes guard compares a fingerprint of the current form (or, while viewing, the snapshot)
against `self._baseline`, which is reset after every load/save/upload — and also on "Discard",
so the same discarded state is never asked about twice. Any new code path that fills or saves the
form must update `_baseline`, or the guard fires wrongly.

History panel content = local SQLite entries merged with lazily-paged results of an
`ia_client.account_uploads()` iterator (100 per page, "Load more" button). Local entries win on
identifier collision and carry local file paths (enabling retry/resume); IA-only entries fetch
their metadata and remote file list on first click and cache it on the entry object.

The three-line list rows are painted by `TwoLineDelegate` (widgets/common.py) from custom item
roles (TITLE/DETAIL/DETAIL2/DETAIL2_RIGHT/STATUS_KEY/PILL_TEXT) — update roles, not item text.
The file tree (`FilesSection`) keeps a flat `list[UploadFile]` as the source of truth (worker row
indices = list indices); the folder tree is only a view derived from `remote_name` paths.

File dialogs go through the XDG desktop portal (`QT_QPA_PLATFORMTHEME=xdgdesktopportal` set in
`app.py`) because pip-PySide6 cannot load plasma-integration; do not remove this when refactoring
startup.
