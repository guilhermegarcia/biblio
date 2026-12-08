"""Write new entries in the file's majority (BibDesk) style.

    @article{Garcia2019,
    	author       = {Garcia, Guilherme D.},
    	title        = {…},
    	year         = {2019}
    }

Tab indent, field names padded to 12 so `=` lines up, every value braced, no
comma after the last field. Only new entries (DOI, paste) are formatted: an entry
edited in Neovim is saved exactly as typed.
"""

from __future__ import annotations

import re

from .bibfile import Entry, parse_entry
from .text import authors, clean, plain, surname

ORDER = ["author", "editor", "title", "booktitle", "journal", "series", "edition", "volume",
         "number", "pages", "chapter", "school", "institution", "organization", "publisher",
         "address", "howpublished", "type", "month", "year", "note", "doi", "url", "isbn", "issn"]
DROP = {"abstract", "file", "keywords", "language", "copyright", "urldate", "issn"}  # crossref noise


def format_entry(etype: str, key: str, fields: list[tuple[str, str]]) -> str:
    lines = [f"@{etype.lower()}{{{key},"]
    for i, (name, value) in enumerate(fields):
        comma = "," if i < len(fields) - 1 else ""
        lines.append(f"\t{name:<12} = {{{value}}}{comma}")
    lines.append("}")
    return "\n".join(lines)


def normalize(entry: Entry, key: str | None = None) -> str:
    """Re-lay out a pasted or fetched entry: lower-case names, canonical order, braces."""
    seen: dict[str, str] = {}
    for f in entry.fields:
        name = f.name.lower()
        if name in DROP or name in seen:
            continue
        value = f.value.strip()
        if name == "pages":
            value = re.sub(r"\s*[-–—]+\s*", "--", value)
        if name == "month":
            continue  # crossref gives "jun" bare; the user's file rarely has months
        if name == "url" and "doi.org/" in value:
            continue  # the doi field says it already
        if value:
            seen[name] = value
    ranked = sorted(seen.items(), key=lambda kv: (ORDER.index(kv[0]) if kv[0] in ORDER else len(ORDER), kv[0]))
    return format_entry(entry.type, key or entry.key, ranked)


def make_key(entry: Entry, taken: set[str]) -> str:
    """The file's majority key style: SurnameYEAR, then a, b, c… when taken (Abondolo1998b)."""
    names = authors(entry.get("author")) or authors(entry.get("editor"))
    base = surname(names[0]) if names else clean(entry.get("title") or "anon").split(" ")[0]
    base = "".join(c for c in plain(base) if c.isascii() and c.isalnum())
    base = (base[:1].upper() + base[1:]) or "Anon"
    year = re.sub(r"\D", "", entry.get("year") or "")[:4]
    key = base + year
    if key not in taken:
        return key
    for letter in "bcdefghijklmnopqrstuvwxyz":
        if key + letter not in taken:
            return key + letter
    raise ValueError(f"no free key for {key}")


def prepare(text: str, taken: set[str], keep_key: bool = False) -> str:
    """Pasted or fetched BibTeX → a formatted entry.

    The key: with `keep_key` (a pasted entry: the user may have typed it), the entry's own
    key if it is usable and free; otherwise, and always for a DOI's, a fresh SurnameYEAR.
    """
    entry = parse_entry(text.strip())
    # A missing or odd key is fine, it gets a fresh one: R's citation() writes @Manual{,
    bad_key = entry.error == f"bad key {entry.key!r}"
    if (entry.error and not bad_key) or not entry.type:
        raise ValueError(entry.error or "not a BibTeX entry")
    if keep_key and not bad_key and entry.key not in taken:
        return normalize(entry, entry.key)
    return normalize(entry, make_key(entry, taken))
