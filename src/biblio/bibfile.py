"""Lossless BibTeX parsing and surgical writes.

The file is split into blocks: entries (`Entry`) and the raw text between them
(`str`). Joining the blocks gives back the file byte for byte, so a change to one
entry touches only that entry's text and git diffs stay small.

No Textual here: the TUI, the CLI and the tests all use this module.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ENTRY_START = re.compile(r"@[ \t]*([A-Za-z][\w-]*)[ \t]*([{(])")
NEXT_ENTRY = re.compile(r"\n[ \t]*@[ \t]*[A-Za-z]")
FIELD_NAME = re.compile(r"\s*([A-Za-z][\w:.+-]*)\s*=\s*")
SPECIAL = {"comment", "preamble", "string"}


@dataclass(slots=True)  # there are tens of thousands
class Field:
    name: str  # as written (case kept: `DOI` stays `DOI`)
    raw: str  # value as written: `{Foo}`, `"Foo"`, `2015`, `{A} # {B}`

    @property
    def value(self) -> str:
        """The value without its outer braces or quotes."""
        return unwrap(self.raw)


@dataclass(slots=True)
class Entry:
    type: str  # lower case: article, book…
    key: str
    fields: list[Field]
    text: str  # the exact source text, from @ to the closing brace
    error: str | None = None  # set when the entry couldn't be parsed cleanly
    line: int = 0  # 1-based line of the @ in the file (set by Library)
    source: Path | None = field(default=None, compare=False, repr=False)  # the file (set by Library)

    def get(self, name: str) -> str | None:
        name = name.lower()
        for f in self.fields:
            if f.name.lower() == name:
                return f.value
        return None

    def has(self, name: str) -> bool:
        value = self.get(name)
        return value is not None and value.strip() != ""


Block = Entry | str


def unwrap(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and ((raw[0] == "{" and raw[-1] == "}" and _balanced_outer(raw)) or
                          (raw[0] == '"' and raw[-1] == '"')):
        return raw[1:-1]
    return raw


def _balanced_outer(raw: str) -> bool:
    """True when the first brace closes at the very end ({a}{b} is not one group)."""
    depth = 0
    for i, ch in enumerate(raw):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i == len(raw) - 1
    return False


def _match_close(text: str, start: int, limit: int, open_ch: str) -> int:
    """Index of the delimiter closing the one at `start`, or -1 before `limit`."""
    close_ch = "}" if open_ch == "{" else ")"
    depth = 0
    for i in range(start, limit):
        ch = text[i]
        if ch == "{" or (open_ch == "(" and ch == "("):
            depth += 1
        elif ch == "}" or (open_ch == "(" and ch == ")"):
            depth -= 1
            if depth == 0:
                return i if ch == close_ch else -1
    return -1


def parse(text: str) -> list[Block]:
    blocks: list[Block] = []
    pos = 0
    while True:
        m = ENTRY_START.search(text, pos)
        if not m:
            break
        start = m.start()
        nxt = NEXT_ENTRY.search(text, m.end())
        limit = nxt.start() + 1 if nxt else len(text)
        end = _match_close(text, m.end() - 1, limit, m.group(2))
        if start > pos:
            blocks.append(text[pos:start])
        if end == -1:
            # Unbalanced: keep the text up to the next entry, flagged, untouched.
            body = text[start:limit].rstrip()
            end = start + len(body) - 1
            entry = parse_entry(body, strict=False)
            entry.error = entry.error or "unbalanced braces"
        else:
            entry = parse_entry(text[start:end + 1])
        blocks.append(entry)
        pos = end + 1
    if pos < len(text):
        blocks.append(text[pos:])
    return blocks


def parse_entry(text: str, strict: bool = True) -> Entry:
    """Parse one `@type{key, field = value, …}` block (the whole text, @ to close)."""
    m = ENTRY_START.match(text.lstrip())
    if not m:
        return Entry("", "", [], text, error="not an entry")
    etype = m.group(1).lower()
    body_start = text.index(m.group(2), text.index("@")) + 1
    body = text[body_start:-1] if strict else text[body_start:]
    if etype in SPECIAL:
        return Entry(etype, "", [], text)
    comma = body.find(",")
    key = (body if comma == -1 else body[:comma]).strip()
    fields: list[Field] = []
    error = None
    if comma != -1:
        try:
            fields = _parse_fields(body[comma + 1:])
        except ValueError as e:
            error = str(e)
    if not key or re.search(r"[\s{}\"]", key):
        error = error or f"bad key {key!r}"
    return Entry(etype, key, fields, text, error)


def _parse_fields(s: str) -> list[Field]:
    fields: list[Field] = []
    i, n = 0, len(s)
    while i < n:
        while i < n and (s[i].isspace() or s[i] == ","):
            i += 1
        if i >= n:
            break
        m = FIELD_NAME.match(s, i)
        if not m:
            raise ValueError(f"can't read a field at {s[i:i + 30]!r}")
        name = sys.intern(m.group(1))  # one "author" for the whole library, not one for each entry
        i = m.end()
        start = i
        depth = 0
        in_quotes = False
        while i < n:
            ch = s[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    raise ValueError(f"unbalanced braces in {name}")
            elif ch == '"' and depth == 0 and s[i - 1] != "\\":
                in_quotes = not in_quotes
            elif ch == "," and depth == 0 and not in_quotes:
                break
            i += 1
        if depth != 0 or in_quotes:
            raise ValueError(f"unbalanced braces in {name}")
        raw = s[start:i].strip()
        if not raw:
            raise ValueError(f"empty value for {name}")
        fields.append(Field(name, raw))
    return fields


def repr_toml(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render(blocks: list[Block]) -> str:
    return "".join(b.text if isinstance(b, Entry) else b for b in blocks)


# ---------------------------------------------------------------- the file on disk

class ExternalChange(Exception):
    """The file changed on disk since it was loaded (edited in Neovim, a git checkout…)."""


class DuplicateKey(Exception):
    pass


@dataclass
class Library:
    path: Path
    text: str = ""
    blocks: list[Block] = field(default_factory=list)
    _digest: str = ""
    distinct: set[frozenset[str]] = field(default_factory=set)  # from the sidecar file
    accepted: set[tuple[str, str]] = field(default_factory=set)  # (key, check) the user said are fine
    pdfs: dict[str, str] = field(default_factory=dict)  # key → its PDF, relative to the PDF folder
    ignored_pdfs: set[str] = field(default_factory=set)  # PDFs (or folders, ending in /) never to link
    _undo: list[str] = field(default_factory=list)
    _redo: list[str] = field(default_factory=list)

    @classmethod
    def open(cls, path: str | os.PathLike) -> Library:
        lib = cls(Path(path).expanduser())
        lib.reload()
        return lib

    # ------------------------------------------------------------ reading
    # ------------------------------------------------------------ sidecar
    @property
    def sidecar(self) -> Path:
        """Biblio's notes about the file, next to it: references.bib → references.bib.biblio."""
        return self.path.with_name(self.path.name + ".biblio")

    def _load_sidecar(self) -> None:
        self.distinct, self.accepted, self.pdfs, self.ignored_pdfs = set(), set(), {}, set()
        if not self.sidecar.exists():
            return
        data = tomllib.loads(self.sidecar.read_text(encoding="utf-8"))
        for item in data.get("distinct", []):
            keys = item.get("keys", [])
            if len(keys) == 2:
                self.distinct.add(frozenset(keys))
        for item in data.get("accepted", []):
            if "check" in item:
                self.accepted.add((item.get("key", ""), item["check"]))
        self.pdfs = {k: v for k, v in data.get("pdfs", {}).items() if isinstance(v, str) and v}
        self.ignored_pdfs = {p for p in data.get("ignored-pdfs", {}).get("paths", []) if isinstance(p, str) and p}

    def _save_sidecar(self) -> None:
        if not (self.distinct or self.accepted or self.pdfs or self.ignored_pdfs):
            self.sidecar.unlink(missing_ok=True)
            return
        lines = [
            "# Biblio's notes about " + self.path.name + " (https://github.com/guilhermegarcia/biblio).",
            "# [[distinct]]: entries that look alike but are intentionally separate.",
            "# [[accepted]]: a warning the user checked and accepted (one check on one entry).",
            "# [pdfs]: entry key = its PDF, relative to pdf_dir in Biblio's config.toml.",
            "# [ignored-pdfs]: PDFs (and folders, ending in /) not to offer for linking.",
            "",
        ]
        for pair in sorted(sorted(p) for p in self.distinct):
            lines += ["[[distinct]]", f"keys = [{', '.join(repr_toml(k) for k in pair)}]", ""]
        for key, check in sorted(self.accepted):
            lines += ["[[accepted]]", f"key = {repr_toml(key)}", f"check = {repr_toml(check)}", ""]
        if self.pdfs:  # tables after the arrays of tables: TOML reads them in any order
            lines += ["[pdfs]"] + [f"{repr_toml(k)} = {repr_toml(v)}" for k, v in sorted(self.pdfs.items())] + [""]
        if self.ignored_pdfs:
            lines += ["[ignored-pdfs]", "paths = ["] + [f"  {repr_toml(p)}," for p in sorted(self.ignored_pdfs)]
            lines += ["]", ""]
        self.sidecar.write_text("\n".join(lines), encoding="utf-8")

    def mark_distinct(self, a: str, b: str) -> None:
        """Remember that `a` and `b` are different works (no more duplicate warning)."""
        self.distinct.add(frozenset((a, b)))
        self._save_sidecar()

    def unmark_distinct(self, a: str, b: str) -> None:
        self.distinct.discard(frozenset((a, b)))
        self._save_sidecar()

    def accept(self, key: str, check: str) -> None:
        """The user checked this warning on this entry and it is fine."""
        self.accepted.add((key, check))
        self._save_sidecar()

    def unaccept(self, key: str, check: str) -> None:
        self.accepted.discard((key, check))
        self._save_sidecar()

    def link_pdfs(self, links: dict[str, str]) -> None:
        """Link entries to PDFs (key → path relative to the PDF folder), one write for all.
        A link from a key that no longer exists to one of these PDFs is dropped."""
        keys = self.keys()
        taken = set(links.values())
        for key in [k for k, rel in self.pdfs.items() if rel in taken and k not in keys]:
            del self.pdfs[key]
        self.pdfs.update(links)
        self._save_sidecar()

    def link_pdf(self, key: str, rel: str) -> None:
        self.link_pdfs({key: rel})

    def unlink_pdf(self, key: str) -> None:
        if self.pdfs.pop(key, None) is not None:
            self._save_sidecar()

    def ignore_pdf(self, rel: str) -> None:
        """Never offer this PDF (or folder, ending in /) for linking."""
        self.ignored_pdfs.add(rel)
        self._save_sidecar()

    def unignore_pdf(self, rel: str) -> None:
        self.ignored_pdfs.discard(rel)
        self._save_sidecar()

    def reload(self) -> None:
        self._load_sidecar()
        raw = self.path.read_bytes()
        self._set(raw.decode("utf-8"), hashlib.sha256(raw).hexdigest())
        self._undo.clear()
        self._redo.clear()

    def _set(self, text: str, digest: str | None = None) -> None:
        self.text = text
        self.blocks = parse(text)
        self._digest = digest or hashlib.sha256(text.encode("utf-8")).hexdigest()
        line = 1
        for b in self.blocks:
            if isinstance(b, Entry):
                b.line = line
                b.source = self.path
                line += b.text.count("\n")
            else:
                line += b.count("\n")

    @property
    def entries(self) -> list[Entry]:
        return [b for b in self.blocks if isinstance(b, Entry) and b.type not in SPECIAL]

    def find(self, key: str) -> Entry | None:
        for e in self.entries:
            if e.key == key:
                return e
        return None

    def keys(self) -> set[str]:
        return {e.key for e in self.entries}

    def changed_on_disk(self) -> bool:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return True
        return hashlib.sha256(raw).hexdigest() != self._digest

    # ------------------------------------------------------------ writing
    def _commit(self, new_text: str) -> None:
        """Write `new_text` atomically, refusing if the file changed behind our back."""
        if self.changed_on_disk():
            raise ExternalChange(str(self.path))
        mode = self.path.stat().st_mode & 0o7777
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(new_text)
            os.chmod(tmp, mode)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._set(new_text)

    def _apply(self, new_text: str) -> None:
        old = self.text
        self._commit(new_text)
        self._undo.append(old)
        self._redo.clear()

    def _index(self, key: str) -> int:
        for i, b in enumerate(self.blocks):
            if isinstance(b, Entry) and b.key == key and b.type not in SPECIAL:
                return i
        raise KeyError(key)

    def replace(self, key: str, entry_text: str) -> Entry:
        """Replace one entry's text (as typed: no reformatting). Returns the new entry."""
        new = parse_entry(entry_text.strip())
        if new.error:
            raise ValueError(new.error)
        if new.key != key and new.key in self.keys():
            raise DuplicateKey(new.key)
        i = self._index(key)
        blocks = list(self.blocks)
        blocks[i] = new
        self._apply(render(blocks))
        if new.key != key and key in self.pdfs and new.key not in self.pdfs:
            self.link_pdf(new.key, self.pdfs.pop(key))  # the PDF follows a new key
        return self.find(new.key)

    def delete(self, key: str) -> None:
        i = self._index(key)
        blocks = list(self.blocks)
        prev = blocks[i - 1] if i > 0 and isinstance(blocks[i - 1], str) else None
        nxt = blocks[i + 1] if i + 1 < len(blocks) and isinstance(blocks[i + 1], str) else None
        last = not any(isinstance(b, Entry) for b in blocks[i + 1:])
        lo = i - 1 if prev is not None else i
        hi = i + 2 if nxt is not None else i + 1
        prev, nxt = prev or "", nxt or ""
        if last:
            glue = prev.rstrip() + nxt  # keep the file's ending ("}\n")
        else:
            glue = prev + nxt.lstrip()  # drop one separator
        blocks[lo:hi] = [glue] if glue else []
        self._apply(render(blocks))

    def append(self, entry_text: str) -> Entry:
        new = parse_entry(entry_text.strip())
        if new.error:
            raise ValueError(new.error)
        if new.key in self.keys():
            raise DuplicateKey(new.key)
        body = self.text.rstrip()
        sep = "\n\n" if body else ""
        self._apply(body + sep + new.text + "\n")
        return self.find(new.key)

    # ------------------------------------------------------------ history
    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        if not self._undo:
            return
        current = self.text
        self._commit(self._undo[-1])
        self._undo.pop()
        self._redo.append(current)

    def redo(self) -> None:
        if not self._redo:
            return
        current = self.text
        self._commit(self._redo[-1])
        self._redo.pop()
        self._undo.append(current)
