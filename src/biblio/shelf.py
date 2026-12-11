"""Several .bib files seen as one library.

Search, checks and the list see every entry; each write goes to the file the entry
came from, through that file's own `Library` (so surgical writes, the external-change
guard and the sidecar stay per file). New entries go to the first file, the main one.
Undo and redo follow one history across files.

A key can exist in two files (a document citing both would see a clash, so checks
flag it): writes take the entry's `source` to know which one is meant.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from .bibfile import DuplicateKey, Entry, Library, parse_entry


class Shelf:
    def __init__(self, libraries: list[Library]):
        if not libraries:
            raise ValueError("a shelf needs at least one .bib file")
        self.libraries = libraries
        self._history: list[Library] = []  # the file each undoable change went to
        self._future: list[Library] = []

    @classmethod
    def open(cls, paths: Iterable[str | os.PathLike]) -> Shelf:
        return cls([Library.open(p) for p in paths])

    # ------------------------------------------------------------ reading
    @property
    def main(self) -> Library:
        """The first file: new entries go there."""
        return self.libraries[0]

    @property
    def path(self) -> Path:
        return self.main.path

    @property
    def several(self) -> bool:
        return len(self.libraries) > 1

    @property
    def entries(self) -> list[Entry]:
        return [e for lib in self.libraries for e in lib.entries]

    def keys(self) -> set[str]:
        return {k for lib in self.libraries for k in lib.keys()}

    def library(self, source: str | os.PathLike | None) -> Library | None:
        if source is None:
            return None
        source = Path(source)
        return next((lib for lib in self.libraries if lib.path == source), None)

    def find(self, key: str, source: str | os.PathLike | None = None) -> Entry | None:
        lib = self.library(source)
        for candidate in [lib] if lib else self.libraries:
            if (e := candidate.find(key)) is not None:
                return e
        return None

    def _owner(self, key: str, source: str | os.PathLike | None) -> Library:
        e = self.find(key, source)
        if e is None or e.source is None:
            raise KeyError(key)
        return self.library(e.source)

    @property
    def accepted(self) -> set[tuple[str, str]]:
        return set().union(*(lib.accepted for lib in self.libraries))

    @property
    def distinct(self) -> set[frozenset[str]]:
        return set().union(*(lib.distinct for lib in self.libraries))

    # ------------------------------------------------------------ sidecar marks
    def accept(self, key: str, check: str, source: str | os.PathLike | None = None) -> None:
        lib = self.library(source) or (self._owner(key, None) if key else self.main)
        lib.accept(key, check)

    def unaccept(self, key: str, check: str, source: str | os.PathLike | None = None) -> None:
        for lib in self.libraries:
            if (key, check) in lib.accepted:
                lib.unaccept(key, check)

    def mark_distinct(self, a: str, b: str, source: str | os.PathLike | None = None) -> None:
        (self.library(source) or self._owner(a, None)).mark_distinct(a, b)

    def unmark_distinct(self, a: str, b: str) -> None:
        for lib in self.libraries:
            if frozenset((a, b)) in lib.distinct:
                lib.unmark_distinct(a, b)

    # ------------------------------------------------------------ PDFs (in the sidecars)
    def pdf_of(self, entry: Entry) -> str | None:
        """The entry's PDF (relative to the PDF folder), from its own file's sidecar."""
        lib = self.library(entry.source) or self.main
        return lib.pdfs.get(entry.key)

    def link_pdf(self, key: str, rel: str, source: str | os.PathLike | None = None) -> None:
        self._owner(key, source).link_pdf(key, rel)

    def link_pdfs(self, links: list[tuple[Entry, str]]) -> None:
        """Several links at once: one sidecar write per file."""
        by_lib: dict[int, dict[str, str]] = {}
        for entry, rel in links:
            lib = self.library(entry.source) or self.main
            by_lib.setdefault(id(lib), {})[entry.key] = rel
        for lib in self.libraries:
            if id(lib) in by_lib:
                lib.link_pdfs(by_lib[id(lib)])

    def unlink_pdf(self, key: str, source: str | os.PathLike | None = None) -> None:
        self._owner(key, source).unlink_pdf(key)

    @property
    def links(self) -> dict[str, tuple[Entry | None, str]]:
        """Every link, by PDF path: (its entry, or None if no such key any more (an orphan), key)."""
        out: dict[str, tuple[Entry | None, str]] = {}
        for lib in self.libraries:
            entries = {e.key: e for e in lib.entries}
            for key, rel in dict(lib.pdfs).items():  # a copy: read from a thread too
                if rel not in out or out[rel][0] is None:
                    out[rel] = (entries.get(key), key)
        return out

    @property
    def ignored_pdfs(self) -> set[str]:
        return self.main.ignored_pdfs

    def ignore_pdf(self, rel: str) -> None:
        self.main.ignore_pdf(rel)

    def unignore_pdf(self, rel: str) -> None:
        self.main.unignore_pdf(rel)

    # ------------------------------------------------------------ writing
    def _did(self, lib: Library) -> None:
        self._history.append(lib)
        self._future.clear()

    def replace(self, key: str, entry_text: str, source: str | os.PathLike | None = None) -> Entry:
        new = parse_entry(entry_text.strip())
        if not new.error and new.key != key and new.key in self.keys():
            raise DuplicateKey(new.key)
        lib = self._owner(key, source)
        entry = lib.replace(key, entry_text)
        self._did(lib)
        return entry

    def delete(self, key: str, source: str | os.PathLike | None = None) -> None:
        lib = self._owner(key, source)
        lib.delete(key)
        self._did(lib)

    def append(self, entry_text: str, source: str | os.PathLike | None = None) -> Entry:
        new = parse_entry(entry_text.strip())
        if not new.error and new.key in self.keys():
            raise DuplicateKey(new.key)
        lib = self.library(source) or self.main
        entry = lib.append(entry_text)
        self._did(lib)
        return entry

    @property
    def can_undo(self) -> bool:
        return bool(self._history)

    @property
    def can_redo(self) -> bool:
        return bool(self._future)

    def undo(self) -> None:
        if not self._history:
            return
        lib = self._history[-1]
        lib.undo()  # may raise ExternalChange: the history is then left as it was
        self._future.append(self._history.pop())

    def redo(self) -> None:
        if not self._future:
            return
        lib = self._future[-1]
        lib.redo()
        self._history.append(self._future.pop())

    def reload(self) -> None:
        for lib in self.libraries:
            lib.reload()
        self._history.clear()
        self._future.clear()
