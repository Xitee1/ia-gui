# ia-gui

A native desktop uploader for the [Internet Archive](https://archive.org), built with PySide6
and the [internetarchive](https://archive.org/developers/internetarchive/) Python library —
because the web uploader is not very reliable, especially for large uploads.

## Features

- Three-pane layout: upload history, upload editor, and a library of templates and drafts
- Drag & drop files or folders into the upload form
- Per-file upload progress, automatic retries, and resume of failed uploads
  (files already present on the item are skipped by checksum)
- Templates: reusable pre-filled forms — apply one, tweak it, save it back or save as new
- Drafts: work-in-progress uploads including the selected files
- Upload history combining uploads made by the app with items fetched from your
  archive.org account
- Identifier availability check and auto-suggestion from the title
- Custom metadata key/value pairs, same as the web uploader's "additional metadata"

## Running

```sh
uv venv
uv pip install -e .
.venv/bin/ia-gui
```

Sign in once via *File → Account…* (credentials are handled by the `internetarchive`
library and stored in its own `ia.ini`; the app never stores your password).

## Development

```sh
uv pip install -e . --group dev
.venv/bin/ruff check src
```
