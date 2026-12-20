"""SQLite persistence for templates, drafts and local upload history."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from ia_gui.models import Draft, HistoryEntry, ItemMetadata, Template

_SCHEMA = """
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    files_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    identifier TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    total_bytes INTEGER NOT NULL DEFAULT 0,
    files_json TEXT NOT NULL DEFAULT '[]',
    meta_json TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
-- files archive.org's S3 accepted (HTTP 200): md5 of the sent bytes and the
-- archive.php task that adds the file to the item, which can take hours
CREATE TABLE IF NOT EXISTS uploaded_files (
    identifier TEXT NOT NULL,
    remote_name TEXT NOT NULL,
    md5 TEXT NOT NULL,
    task_id INTEGER NOT NULL,
    uploaded_at TEXT NOT NULL,
    PRIMARY KEY (identifier, remote_name)
);
"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Storage:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(db_path))
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # ---------------- templates ----------------

    def list_templates(self) -> list[Template]:
        rows = self._db.execute("SELECT * FROM templates ORDER BY name COLLATE NOCASE").fetchall()
        return [
            Template(
                id=r["id"],
                name=r["name"],
                meta=ItemMetadata.from_json(r["meta_json"]),
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def add_template(self, name: str, meta: ItemMetadata) -> int:
        cur = self._db.execute(
            "INSERT INTO templates (name, meta_json, updated_at) VALUES (?, ?, ?)",
            (name, meta.to_json(), _now()),
        )
        self._db.commit()
        return cur.lastrowid

    def update_template(
        self, template_id: int, meta: ItemMetadata, name: str | None = None
    ) -> None:
        if name is None:
            self._db.execute(
                "UPDATE templates SET meta_json = ?, updated_at = ? WHERE id = ?",
                (meta.to_json(), _now(), template_id),
            )
        else:
            self._db.execute(
                "UPDATE templates SET name = ?, meta_json = ?, updated_at = ? WHERE id = ?",
                (name, meta.to_json(), _now(), template_id),
            )
        self._db.commit()

    def rename_template(self, template_id: int, name: str) -> None:
        self._db.execute(
            "UPDATE templates SET name = ?, updated_at = ? WHERE id = ?",
            (name, _now(), template_id),
        )
        self._db.commit()

    def delete_template(self, template_id: int) -> None:
        self._db.execute("DELETE FROM templates WHERE id = ?", (template_id,))
        self._db.commit()

    # ---------------- drafts ----------------

    def list_drafts(self) -> list[Draft]:
        rows = self._db.execute("SELECT * FROM drafts ORDER BY updated_at DESC").fetchall()
        return [
            Draft(
                id=r["id"],
                name=r["name"],
                meta=ItemMetadata.from_json(r["meta_json"]),
                files=HistoryEntry.files_from_json(r["files_json"]),
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def add_draft(self, name: str, meta: ItemMetadata, files: list) -> int:
        cur = self._db.execute(
            "INSERT INTO drafts (name, meta_json, files_json, updated_at) VALUES (?, ?, ?, ?)",
            (name, meta.to_json(), json.dumps([asdict(f) for f in files]), _now()),
        )
        self._db.commit()
        return cur.lastrowid

    def update_draft(self, draft_id: int, name: str, meta: ItemMetadata, files: list) -> None:
        self._db.execute(
            "UPDATE drafts SET name = ?, meta_json = ?, files_json = ?, updated_at = ?"
            " WHERE id = ?",
            (name, meta.to_json(), json.dumps([asdict(f) for f in files]), _now(), draft_id),
        )
        self._db.commit()

    def delete_draft(self, draft_id: int) -> None:
        self._db.execute("DELETE FROM drafts WHERE id = ?", (draft_id,))
        self._db.commit()

    # ---------------- history ----------------

    def list_history(self) -> list[HistoryEntry]:
        rows = self._db.execute("SELECT * FROM history ORDER BY updated_at DESC").fetchall()
        entries = []
        for r in rows:
            meta = None
            if r["meta_json"]:
                try:
                    meta = ItemMetadata.from_json(r["meta_json"])
                except ValueError:
                    meta = None
            entries.append(
                HistoryEntry(
                    identifier=r["identifier"],
                    title=r["title"],
                    status=r["status"],
                    source="local",
                    detail=r["detail"],
                    total_bytes=r["total_bytes"],
                    updated_at=r["updated_at"],
                    files=HistoryEntry.files_from_json(r["files_json"]),
                    meta=meta,
                )
            )
        return entries

    def upsert_history(self, entry: HistoryEntry) -> None:
        self._db.execute(
            """
            INSERT INTO history (identifier, title, status, detail, total_bytes,
                                 files_json, meta_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(identifier) DO UPDATE SET
                title = excluded.title, status = excluded.status, detail = excluded.detail,
                total_bytes = excluded.total_bytes, files_json = excluded.files_json,
                meta_json = excluded.meta_json, updated_at = excluded.updated_at
            """,
            (
                entry.identifier,
                entry.title,
                entry.status,
                entry.detail,
                entry.total_bytes,
                entry.files_json(),
                entry.meta.to_json() if entry.meta else "",
                _now(),
            ),
        )
        self._db.commit()

    def set_history_status(self, identifier: str, status: str, detail: str = "") -> None:
        self._db.execute(
            "UPDATE history SET status = ?, detail = ?, updated_at = ? WHERE identifier = ?",
            (status, detail, _now(), identifier),
        )
        self._db.commit()

    def delete_history(self, identifier: str) -> None:
        self._db.execute("DELETE FROM history WHERE identifier = ?", (identifier,))
        self._db.execute("DELETE FROM uploaded_files WHERE identifier = ?", (identifier,))
        self._db.commit()

    # ---------------- uploaded files ----------------

    def record_uploaded_file(
        self, identifier: str, remote_name: str, md5: str, task_id: int
    ) -> None:
        self._db.execute(
            """
            INSERT INTO uploaded_files (identifier, remote_name, md5, task_id, uploaded_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(identifier, remote_name) DO UPDATE SET
                md5 = excluded.md5, task_id = excluded.task_id,
                uploaded_at = excluded.uploaded_at
            """,
            (identifier, remote_name, md5, task_id, _now()),
        )
        self._db.commit()

    def uploaded_files(self, identifier: str) -> dict[str, tuple[str, int]]:
        """Map of remote file name -> (md5, archive.php task id) of accepted files."""
        rows = self._db.execute(
            "SELECT remote_name, md5, task_id FROM uploaded_files WHERE identifier = ?",
            (identifier,),
        ).fetchall()
        return {r["remote_name"]: (r["md5"], r["task_id"]) for r in rows}
