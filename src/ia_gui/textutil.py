"""Conversion between archive.org HTML descriptions and editable plain text."""

from __future__ import annotations

import re
from html import escape, unescape
from html.parser import HTMLParser

_TAG_RE = re.compile(r"<[a-zA-Z][^>]*>")
_BLOCK_TAGS = {
    "p", "div", "li", "ul", "ol", "tr", "table", "blockquote",
    "h1", "h2", "h3", "h4", "h5", "h6", "pre",
}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._href: str | None = None
        self._link_text: list[str] = []

    def _newline(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def handle_starttag(self, tag, attrs) -> None:
        if tag == "br":
            self.parts.append("\n")
        elif tag in _BLOCK_TAGS:
            self._newline()
            if tag == "li":
                self.parts.append("• ")
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._link_text = []

    def handle_endtag(self, tag) -> None:
        if tag in _BLOCK_TAGS:
            self._newline()
        elif tag == "a":
            text = "".join(self._link_text).strip()
            if self._href and self._href not in text:
                self.parts.append(f" ({self._href})")
            self._href = None
            self._link_text = []

    def handle_data(self, data) -> None:
        self.parts.append(data)
        if self._href is not None:
            self._link_text.append(data)


def html_to_text(value: str) -> str:
    """Readable plain text from an archive.org HTML description."""
    if not value or "<" not in value:
        return unescape(value) if "&" in value else value
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def text_to_ia_html(value: str) -> str:
    """Prepare a description for upload, matching what the web uploader stores.

    Plain text gets its line breaks converted to <br /> so archive.org renders
    them; text that already contains HTML tags is passed through unchanged.
    """
    if not value or _TAG_RE.search(value):
        return value
    return escape(value, quote=False).replace("\n", "<br />")
