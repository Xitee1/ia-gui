"""Shared constants: collections, licenses, languages, identifier rules."""

import re

# (label, collection identifier, mediatype)
COLLECTIONS: list[tuple[str, str, str]] = [
    ("Community data", "opensource_media", "data"),
    ("Community texts", "opensource", "texts"),
    ("Community audio", "opensource_audio", "audio"),
    ("Community video", "opensource_movies", "movies"),
    ("Community software", "open_source_software", "software"),
    ("Community images", "opensource_image", "image"),
    ("Test collection (item is deleted after 30 days)", "test_collection", "data"),
]

# (label, licenseurl)
LICENSES: list[tuple[str, str]] = [
    ("No license selected", ""),
    ("CC0 1.0 Universal (public domain dedication)", "https://creativecommons.org/publicdomain/zero/1.0/"),
    ("CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"),
    ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
    ("CC BY-NC 4.0", "https://creativecommons.org/licenses/by-nc/4.0/"),
    ("CC BY-NC-SA 4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
    ("CC BY-ND 4.0", "https://creativecommons.org/licenses/by-nd/4.0/"),
    ("GPL-3.0", "https://www.gnu.org/licenses/gpl-3.0.html"),
    ("Public Domain Mark 1.0", "https://creativecommons.org/publicdomain/mark/1.0/"),
]

LANGUAGES: list[str] = [
    "",
    "German",
    "English",
    "French",
    "Spanish",
    "Italian",
    "Dutch",
    "Portuguese",
    "Russian",
    "Japanese",
    "Chinese",
]

# archive.org identifier rules: 5-100 chars, alphanumeric plus ._- , must start alphanumeric
IDENTIFIER_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{4,99}$")


def mediatype_for_collection(collection: str) -> str:
    """Return the mediatype implied by a known collection, defaulting to 'data'."""
    for _label, ident, mediatype in COLLECTIONS:
        if ident == collection:
            return mediatype
    return "data"


def slugify_identifier(title: str) -> str:
    """Suggest an archive.org identifier from a title."""
    slug = title.strip().lower()
    slug = re.sub(r"[^a-z0-9._-]+", "-", slug)
    slug = re.sub(r"-{2,}", "-", slug).strip("-._")
    return slug[:100]


def human_size(num_bytes: int | float | None, decimals: int = 1) -> str:
    """Format a byte count for display."""
    if num_bytes is None:
        return ""
    size = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.{decimals}f} {unit}"
        size /= 1024
    return ""
