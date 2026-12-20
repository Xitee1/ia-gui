"""Data models for item metadata, templates, drafts and upload history."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ia_gui.constants import mediatype_for_collection
from ia_gui.textutil import text_to_ia_html


@dataclass
class ItemMetadata:
    """Metadata of one archive.org item, as edited in the form."""

    title: str = ""
    identifier: str = ""
    description: str = ""
    subjects: list[str] = field(default_factory=list)
    collection: str = ""
    creator: str = ""
    date: str = ""
    language: str = ""
    license_url: str = ""
    custom: dict[str, str] = field(default_factory=dict)

    def to_ia_dict(self) -> dict:
        """Build the metadata dict passed to the internetarchive library."""
        md: dict = {"mediatype": mediatype_for_collection(self.collection)}
        if self.title:
            md["title"] = self.title
        if self.description:
            md["description"] = text_to_ia_html(self.description)
        if self.subjects:
            md["subject"] = self.subjects
        if self.collection:
            md["collection"] = self.collection
        if self.creator:
            md["creator"] = self.creator
        if self.date:
            md["date"] = self.date
        if self.language:
            md["language"] = self.language
        if self.license_url:
            md["licenseurl"] = self.license_url
        for key, value in self.custom.items():
            if key and key not in md:
                md[key] = value
        return md

    @classmethod
    def from_ia_dict(cls, md: dict) -> ItemMetadata:
        """Build from an item's metadata as returned by archive.org."""

        def first(value) -> str:
            if isinstance(value, list):
                return str(value[0]) if value else ""
            return str(value) if value is not None else ""

        def as_list(value) -> list[str]:
            if isinstance(value, list):
                return [str(v) for v in value]
            if value in (None, ""):
                return []
            return [s.strip() for s in str(value).split(";") if s.strip()]

        known = {
            "title", "identifier", "description", "subject", "collection", "creator",
            "date", "language", "licenseurl", "mediatype",
        }
        ignored = {
            "publicdate", "addeddate", "uploader", "curation", "backup_location",
            "scanner", "collection_added", "identifier-access", "identifier-ark",
        }
        custom = {
            k: first(v) for k, v in md.items()
            if k not in known and k not in ignored and not k.startswith("boxid")
        }
        description_raw = md.get("description")
        if isinstance(description_raw, list):
            description = "\n\n".join(str(v) for v in description_raw)
        else:
            description = str(description_raw) if description_raw is not None else ""

        return cls(
            title=first(md.get("title")),
            identifier=first(md.get("identifier")),
            description=description,
            subjects=as_list(md.get("subject")),
            collection=first(md.get("collection")),
            creator=first(md.get("creator")),
            date=first(md.get("date")),
            language=first(md.get("language")),
            license_url=first(md.get("licenseurl")),
            custom=custom,
        )

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> ItemMetadata:
        data = json.loads(raw)
        data.setdefault("subjects", [])
        data.setdefault("custom", {})
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class UploadFile:
    """One file of an upload — local (path set) or only on archive.org (remote)."""

    path: str
    remote_name: str
    size: int = 0
    remote: bool = False
    mtime: float = 0.0  # only meaningful for remote files; local mtime is read live

    def __post_init__(self) -> None:
        # archive.org keys always use "/". On Windows, folder uploads produce
        # "dir/sub\\file" (and older drafts/history stored such names); the
        # library uploads them as "dir/sub/file", so compare and store that form.
        self.remote_name = self.remote_name.replace(os.sep, "/")

    @classmethod
    def from_path(cls, path: str, remote_name: str | None = None) -> UploadFile:
        p = Path(path)
        size = p.stat().st_size if p.is_file() else 0
        return cls(path=str(p), remote_name=remote_name or p.name, size=size)

    @property
    def exists(self) -> bool:
        return Path(self.path).is_file()


@dataclass
class Template:
    """A reusable, pre-filled metadata form."""

    id: int
    name: str
    meta: ItemMetadata
    updated_at: str


@dataclass
class Draft:
    """A work-in-progress upload: metadata plus selected files."""

    id: int
    name: str
    meta: ItemMetadata
    files: list[UploadFile]
    updated_at: str


# History entry status values
STATUS_UPLOADING = "uploading"
STATUS_UPLOADED = "uploaded"
STATUS_FAILED = "failed"
STATUS_CANCELED = "canceled"
STATUS_UNCONFIRMED = "unconfirmed"  # every file sent, some not listed by archive.org yet


@dataclass
class HistoryEntry:
    """One row in the history panel.

    source is "local" for uploads made (or attempted) by this app and "ia" for
    items fetched from the archive.org account.
    """

    identifier: str
    title: str
    status: str
    source: str = "local"
    detail: str = ""
    total_bytes: int = 0
    updated_at: str = ""
    files: list[UploadFile] = field(default_factory=list)
    meta: ItemMetadata | None = None

    def files_json(self) -> str:
        return json.dumps([asdict(f) for f in self.files])

    @staticmethod
    def files_from_json(raw: str) -> list[UploadFile]:
        try:
            return [UploadFile(**d) for d in json.loads(raw)]
        except (ValueError, TypeError):
            return []
