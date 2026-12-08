"""Entry checks: missing required fields, suspect field names, likely duplicates."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rapidfuzz import fuzz

from .bibfile import Entry, Library
from .text import fold

if TYPE_CHECKING:
    from .shelf import Shelf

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
    other: str = ""  # for a duplicate warning: the other entry's key
    check: str = ""  # stable id of the check (what an "accepted" mark refers to)
    accepted: bool = False  # the user said this one is fine (sidecar)
    file: str = ""  # the .bib file it is in (several files: each has its own)


def _close_to(name: str, target: str) -> bool:
    """Edit distance ≤ 1 (one letter added, dropped or changed)."""
    if abs(len(name) - len(target)) > 1 or name == target:
        return False
    return fuzz.ratio(name, target) >= 100 * (1 - 2 / (len(name) + len(target))) - 0.01


def check_entry(e: Entry, accepted: set[tuple[str, str]] | None = None) -> list[Issue]:
    """The entry's issues; those in `accepted` ((key, check) pairs) are marked accepted."""
    out: list[Issue] = []
    accepted = accepted or set()

    def add(sev: str, msg: str, check: str) -> None:
        ok = sev != ERROR and (e.key, check) in accepted  # errors can't be accepted
        out.append(Issue(e.key, sev, msg, e.line, check=check, accepted=ok, file=_file(e)))

    if e.error:
        add(ERROR, f"can't parse: {e.error}", "unparseable")
        return out
    rules = REQUIRED.get(e.type)
    if rules is None:
        add(WARNING, f"non-standard type @{e.type}", "type")
    else:
        missing = []
        for rule in rules:
            names = rule if isinstance(rule, tuple) else (rule,)
            if not any(e.has(n) for n in names):
                missing.append(" or ".join(names))
        if missing:
            add(ERROR, "missing " + ", ".join(missing), "missing")
    seen: set[str] = set()
    for f in e.fields:
        low = f.name.lower()
        if low in seen:
            add(ERROR, f"field {low} given twice", f"field-twice:{low}")
        seen.add(low)
        if f.name != low:
            add(WARNING, f"field name {f.name} not lower case", f"field-case:{low}")
        if low in KNOWN_TYPOS:
            add(WARNING, f"field {low}: typo for {KNOWN_TYPOS[low]}?", f"field-typo:{low}")
        elif low not in STANDARD_FIELDS and low not in BIBDESK:
            near = next((s for s in sorted(STANDARD_FIELDS) if _close_to(low, s)), None)
            if near:
                add(WARNING, f"field {low}: typo for {near}?", f"field-typo:{low}")
    year = e.get("year")
    if year is not None and not re.fullmatch(r"\{?\d{4}\}?[a-z]?", year.strip()):
        add(WARNING, f"year {year!r} is not 4 digits", "year")
    if e.type == "article" and not e.has("doi"):
        add(INFO, "article without a DOI", "no-doi")
    if seen & BIBDESK:
        add(INFO, "BibDesk leftovers: " + ", ".join(sorted(seen & BIBDESK)), "bibdesk")
    return out


def _file(e: Entry) -> str:
    return str(e.source) if e.source else ""


def check_library(lib: Library | Shelf) -> list[Issue]:
    """Every issue in one file, or across all the files of a shelf (a key used in two
    files is a duplicate key; a work in two files is a probable duplicate)."""
    libraries = getattr(lib, "libraries", [lib])
    several = len(libraries) > 1
    issues: list[Issue] = []
    for one in libraries:
        first = one.text.split("\n", 1)[0]
        if first and not first.lstrip().startswith(("%", "@")) and "%" in first:
            issues.append(Issue("", WARNING, f"line 1 starts with stray text before the comment: {first[:20]!r}…",
                                1, check="file-header", accepted=("", "file-header") in one.accepted,
                                file=str(one.path)))
    entries = lib.entries
    accepted = lib.accepted
    by_key: dict[str, list[Entry]] = defaultdict(list)
    for e in entries:
        by_key[e.key].append(e)
        issues.extend(check_entry(e, accepted))
    for key, group in by_key.items():
        if len(group) > 1:
            if several and len({e.source for e in group}) > 1:
                where = ", ".join(f"{e.source.name}:{e.line}" for e in group)
            else:
                where = "lines " + ", ".join(str(e.line) for e in group)
            issues.append(Issue(key, ERROR, f"duplicate key ({where})", group[0].line,
                                check="duplicate-key", file=_file(group[0])))
    issues.extend(duplicates(entries, lib.distinct))
    order = {str(one.path): n for n, one in enumerate(libraries)}
    issues.sort(key=lambda i: (SEVERITY_ORDER[i.severity], order.get(i.file, 0), i.line))
    return issues


THESIS = {"phdthesis", "mastersthesis"}
PUBLISHED = {"article", "book", "incollection", "inbook", "inproceedings", "conference", "proceedings"}
MANUSCRIPT = re.compile(r"\bms\b|manuscript|under (review|revision)|submitted|lingbuzz|in preparation"
                        r"|optimality archive|\broa\b", re.I)
PART = re.compile(r"\b(?:part|vol\.?|volume|book)\s+([ivxlc]+|\d+)\b", re.I)
TRAILING_NUMBER = re.compile(r"\b([ivx]{1,4}|\d{1,2})\s*$", re.I)


def _parts(title: str) -> set[str]:
    """Explicit part numbers: 'Part II', 'vol. 2', or a numeral ending the title."""
    title = fold(title).strip(" .")
    found = {m.lower() for m in PART.findall(title)}
    m = TRAILING_NUMBER.search(title)
    if m and len(title.split()) > 1:
        found.add(m.group(1).lower())
    return found


def _same_person(a: str, b: str) -> bool:
    ta = set(re.split(r"[\s-]+", re.sub(r"[\[\]{}.]", "", a))) - {""}
    tb = set(re.split(r"[\s-]+", re.sub(r"[\[\]{}.]", "", b))) - {""}
    if ta & tb:
        return True  # van der Hulst / Hulst, Hooper-Bybee / [Bybee], R Core Team / Team
    return fuzz.ratio(a, b) >= 85  # Temblay / Tremblay


def _surnames(e: Entry) -> set[str]:
    from .text import authors, surname
    return {fold(surname(a)) for a in authors(e.get("author")) or authors(e.get("editor"))}


def _year(e: Entry) -> int | None:
    m = re.search(r"\d{4}", e.get("year") or "")
    return int(m.group(0)) if m else None


UNIVERSITY_ONLY = re.compile(r"proquest.*|(?:the )?university of [a-z ,-]+|[a-z ,-]+ university")


def _thesis(e: Entry) -> bool:
    """A thesis, or a 'book' that is really one (published by a university or ProQuest, not a press)."""
    if e.type in THESIS:
        return True
    publisher = fold(e.get("publisher") or "").split(":")[-1].strip(" .")
    return e.type == "book" and bool(UNIVERSITY_ONLY.fullmatch(publisher)) and "press" not in publisher


def _mentions_manuscript(e: Entry) -> bool:
    where = " ".join(e.get(f) or "" for f in ("note", "howpublished", "journal"))
    return bool(MANUSCRIPT.search(where))


def _manuscript(e: Entry) -> bool:
    """Unpublished, or a ms./archive copy (no pages: a paper with pages was published)."""
    if e.type == "unpublished":
        return True
    return e.type in {"misc", "article", "techreport"} and _mentions_manuscript(e) and not e.has("pages")


def _published(e: Entry) -> bool:
    """Clearly a publication: a published type, not pointing to a ms. or archive copy."""
    return e.type in PUBLISHED and not _manuscript(e) and (e.has("pages") or not _mentions_manuscript(e))


def _container(e: Entry) -> str:
    return fold(e.get("journal") or e.get("booktitle") or "")


def _first_page(e: Entry) -> str:
    return re.split(r"\D+", (e.get("pages") or "").strip())[0]


def different_works(a: Entry, b: Entry) -> bool:
    """Same title (and year or DOI), but evidently not the same publication."""
    sa, sb = _surnames(a), _surnames(b)
    if sa and sb and not any(_same_person(x, y) for x in sa for y in sb):
        return True  # Chomsky's book vs Marantz's chapter of the same name
    da = (a.get("doi") or "").lower().removeprefix("https://doi.org/").strip()
    db = (b.get("doi") or "").lower().removeprefix("https://doi.org/").strip()
    if da and db and da != db:
        return True
    ya, yb = _year(a), _year(b)
    if ya and yb and abs(ya - yb) > 2:
        return True  # an original and its reprint
    if _parts(a.get("title") or "") != _parts(b.get("title") or ""):
        return True  # Part I vs Part II
    if _thesis(a) != _thesis(b):
        return True  # the thesis and the book or article made from it
    if (_manuscript(a) and _published(b)) or (_manuscript(b) and _published(a)):
        return True  # a manuscript and its published version
    pa, pb = _first_page(a), _first_page(b)
    ca, cb = _container(a), _container(b)
    if pa and pb and pa != pb and ca and cb and fuzz.token_set_ratio(ca, cb) < 80:
        return True  # the same paper in two different volumes
    return False


def duplicates(entries: list[Entry], distinct: set[frozenset[str]] | None = None) -> list[Issue]:
    """Same DOI, or same year and (almost) the same title, unless evidently different works
    or marked distinct by the user (the sidecar file)."""
    distinct = distinct or set()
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
    seen: set[frozenset[str]] = set()

    def flag(a: Entry, b: Entry, message: str) -> None:
        pair = frozenset((a.key, b.key))
        if a.key == b.key or pair in seen:
            return
        seen.add(pair)
        if different_works(a, b):
            return
        if a.source and b.source and a.source != b.source:
            message += f" in {a.source.name}"
        out.append(Issue(b.key, WARNING, message, b.line, other=a.key, check="duplicate",
                         accepted=pair in distinct, file=_file(b)))

    for doi, group in by_doi.items():
        for other in group[1:]:
            flag(group[0], other, f"same DOI as {group[0].key}")
    for year, items in by_year.items():
        items.sort(key=lambda te: te[0])
        for (t1, e1), (t2, e2) in zip(items, items[1:]):
            if fuzz.ratio(t1, t2) >= 95:
                flag(e1, e2, f"probable duplicate of {e1.key} (same title and year)")
    return out
