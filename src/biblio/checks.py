"""Entry checks: missing required fields, suspect field names, likely duplicates."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from rapidfuzz import fuzz

from .bibfile import Entry, Library
from .text import fold

ERROR, WARNING, INFO = "error", "warning", "info"
SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}

# BibTeX's required fields. A tuple means "one of these".
REQUIRED: dict[str, list[str | tuple[str, ...]]] = {
    "article": ["author", "title", "journal", "year"],
    "book": [("author", "editor"), "title", "publisher", "year"],
    "inbook": [("author", "editor"), "title", ("chapter", "pages"), "publisher", "year"],
    "incollection": ["author", "title", "booktitle", "publisher", "year"],
    "inproceedings": ["author", "title", "booktitle", "year"],
    "conference": ["author", "title", "booktitle", "year"],
    "proceedings": ["title", "year"],
    "phdthesis": ["author", "title", "school", "year"],
    "mastersthesis": ["author", "title", "school", "year"],
    "techreport": ["author", "title", "institution", "year"],
    "manual": ["title"],
    "unpublished": ["author", "title", "note"],
    "misc": [],
    "booklet": ["title"],
}
STANDARD_FIELDS = {
    "address", "annote", "author", "booktitle", "chapter", "crossref", "edition", "editor",
    "howpublished", "institution", "journal", "key", "month", "note", "number", "organization",
    "pages", "publisher", "school", "series", "title", "type", "volume", "year",
    # common extras that Typst (hayagriva), biblatex and BibDesk understand
    "doi", "url", "isbn", "issn", "abstract", "keywords", "language", "urldate", "eprint",
    "file", "translator", "subtitle", "date", "location", "version", "issue", "numpages",
    "eid", "lccn", "pmid", "archiveprefix", "primaryclass", "edition", "langid",
}
KNOWN_TYPOS = {"addresss": "address", "notes": "note", "langage": "language",
               "pubisher": "publisher", "jounal": "journal", "booktile": "booktitle",
               "editors": "editor", "authors": "author"}
BIBDESK = {"owner", "date-added", "date-modified", "bdsk-url-1", "bdsk-url-2", "bdsk-file-1"}


@dataclass(frozen=True)
class Issue:
    key: str
    severity: str
    message: str
    line: int = 0


def _close_to(name: str, target: str) -> bool:
    """Edit distance ≤ 1 (one letter added, dropped or changed)."""
    if abs(len(name) - len(target)) > 1 or name == target:
        return False
    return fuzz.ratio(name, target) >= 100 * (1 - 2 / (len(name) + len(target))) - 0.01


def check_entry(e: Entry) -> list[Issue]:
    out: list[Issue] = []

    def add(sev: str, msg: str) -> None:
        out.append(Issue(e.key, sev, msg, e.line))

    if e.error:
        add(ERROR, f"can't parse: {e.error}")
        return out
    rules = REQUIRED.get(e.type)
    if rules is None:
        add(WARNING, f"non-standard type @{e.type}")
    else:
        missing = []
        for rule in rules:
            names = rule if isinstance(rule, tuple) else (rule,)
            if not any(e.has(n) for n in names):
                missing.append(" or ".join(names))
        if missing:
            add(ERROR, "missing " + ", ".join(missing))
    seen: set[str] = set()
    for f in e.fields:
        low = f.name.lower()
        if low in seen:
            add(ERROR, f"field {low} given twice")
        seen.add(low)
        if f.name != low:
            add(WARNING, f"field name {f.name} not lower case")
        if low in KNOWN_TYPOS:
            add(WARNING, f"field {low}: typo for {KNOWN_TYPOS[low]}?")
        elif low not in STANDARD_FIELDS and low not in BIBDESK:
            near = next((s for s in sorted(STANDARD_FIELDS) if _close_to(low, s)), None)
            if near:
                add(WARNING, f"field {low}: typo for {near}?")
    year = e.get("year")
    if year is not None and not re.fullmatch(r"\{?\d{4}\}?[a-z]?", year.strip()):
        add(WARNING, f"year {year!r} is not 4 digits")
    if e.type == "article" and not e.has("doi"):
        add(INFO, "article without a DOI")
    if seen & BIBDESK:
        add(INFO, "BibDesk leftovers: " + ", ".join(sorted(seen & BIBDESK)))
    return out


def check_library(lib: Library) -> list[Issue]:
    issues: list[Issue] = []
    entries = lib.entries
    first = lib.text.split("\n", 1)[0]
    if first and not first.lstrip().startswith(("%", "@")) and "%" in first:
        issues.append(Issue("", WARNING, f"line 1 starts with stray text before the comment: {first[:20]!r}…", 1))
    by_key: dict[str, list[Entry]] = defaultdict(list)
    for e in entries:
        by_key[e.key].append(e)
        issues.extend(check_entry(e))
    for key, group in by_key.items():
        if len(group) > 1:
            lines = ", ".join(str(e.line) for e in group)
            issues.append(Issue(key, ERROR, f"duplicate key (lines {lines})", group[0].line))
    issues.extend(duplicates(entries))
    issues.sort(key=lambda i: (SEVERITY_ORDER[i.severity], i.line))
    return issues


def duplicates(entries: list[Entry]) -> list[Issue]:
    """Same DOI, or same year and (almost) the same title."""
    out: list[Issue] = []
    by_doi: dict[str, list[Entry]] = defaultdict(list)
    by_year: dict[str, list[tuple[str, Entry]]] = defaultdict(list)
    for e in entries:
        doi = (e.get("doi") or "").strip().lower().removeprefix("https://doi.org/")
        if doi:
            by_doi[doi].append(e)
        title = fold(e.get("title") or "")
        if len(title) >= 12:
            by_year[(e.get("year") or "").strip("{} ")].append((title, e))
    flagged: set[tuple[str, str]] = set()
    for doi, group in by_doi.items():
        for other in group[1:]:
            pair = (group[0].key, other.key)
            flagged.add(pair)
            out.append(Issue(other.key, WARNING, f"same DOI as {group[0].key}", other.line))
    for year, items in by_year.items():
        items.sort(key=lambda te: te[0])
        for (t1, e1), (t2, e2) in zip(items, items[1:]):
            if e1.key != e2.key and (e1.key, e2.key) not in flagged and (e2.key, e1.key) not in flagged:
                if fuzz.ratio(t1, t2) >= 95:
                    out.append(Issue(e2.key, WARNING, f"probable duplicate of {e1.key} (same title and year)", e2.line))
    return out
