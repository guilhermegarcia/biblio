"""PDFs linked to entries: finding them, matching them to entries, moving new ones in.

Links live in each .bib file's sidecar (`Library.pdfs`: key → path relative to the PDF
folder, `pdf_dir` in the config), so the .bib itself never changes. No Textual here.

Cloud folders (Dropbox, iCloud Drive, OneDrive…) keep many files online only: on macOS
such a file is "dataless" and reading it downloads it. Scanning and matching use names
only; a file's contents are read only when the user asks (or the file is local).
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)  # macOS: the file's data is in the cloud


def online_only(path: Path) -> bool:
    """True for a cloud file whose data isn't on this machine (macOS); False elsewhere."""
    try:
        flags = getattr(os.stat(path), "st_flags", 0)
    except OSError:
        return False
    return bool(flags & DATALESS)


@dataclass(frozen=True)
class Located:
    """Where an entry's PDF is: the path, and whether it exists and is local."""

    rel: str
    path: Path
    exists: bool
    online_only: bool


def locate(root: Path | None, rel: str | None) -> Located | None:
    if root is None or not rel:
        return None
    path = root / rel
    exists = path.is_file()
    return Located(rel, path, exists, exists and online_only(path))
