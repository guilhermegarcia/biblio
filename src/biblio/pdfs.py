"""PDFs linked to entries: finding them, matching them to entries, moving new ones in.

Links live in each .bib file's sidecar (`Library.pdfs`: key → path relative to the PDF
folder, `pdf_dir` in the config), so the .bib itself never changes. No Textual here.

Cloud folders (Dropbox, iCloud Drive, OneDrive…) keep many files online only: on macOS
such a file is "dataless" and reading it downloads it. Scanning and matching use names
only; a file's contents are read only when the user asks (or the file is local).

Matching reads the common ways people name papers:
    Hayes and Wilson (2008) - A Maximum Entropy Model of Phonotactics.pdf
    Hayes - 2008 - A Maximum Entropy Model.pdf        (Zotero / ZotFile)
    Hayes_2008_AMaximumEntropyModel.pdf
    Zuraw - Lexical vs. Free Variation (slides).pdf   (no year)
    Hayes2009.pdf                                     (the entry's key)
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shlex
import shutil
import stat
import sys
import unicodedata
import urllib.parse
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz, process

from . import doi as doi_
from .bibfile import Entry
from .text import authors, clean, fold, surname

DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)  # macOS: the file's data is in the cloud
# Windows (OneDrive, Dropbox…): offline, recall on open, recall on data access
CLOUD_ATTRIBUTES = 0x1000 | 0x40000 | 0x400000
CONFIDENT, MAYBE = "confident", "maybe"


def nfc(s: str) -> str:
    """One spelling for a path: macOS may hand back é as e + accent (NFD)."""
    return unicodedata.normalize("NFC", s)


def online_only(path: Path) -> bool:
    """True for a cloud file whose data isn't on this machine (macOS, Windows); False
    elsewhere (Linux has no common mark for it)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_flags", 0) & DATALESS
                or getattr(st, "st_file_attributes", 0) & CLOUD_ATTRIBUTES)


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


# ---------------------------------------------------------------- the folder

@dataclass(frozen=True)
class PdfFile:
    rel: str  # relative to the PDF folder, / separated, NFC
    path: Path
    online_only: bool


def scan(root: Path) -> list[PdfFile]:
    """Every PDF under `root` (hidden folders and files skipped). Names only: nothing is read."""
    out = []
    visited = set()  # folders by their real path: a linked folder is scanned once, a loop stops
    for folder, dirs, files in os.walk(root, followlinks=True):
        real = os.path.realpath(folder)
        if real in visited:
            dirs[:] = []
            continue
        visited.add(real)
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith(".") or not name.lower().endswith(".pdf"):
                continue
            path = Path(folder) / name
            out.append(PdfFile(nfc(path.relative_to(root).as_posix()), path, online_only(path)))
    return out


def seen_file(state: Path, root: Path) -> Path:
    """Where the PDFs already seen in `root` are listed (one file per PDF folder)."""
    tag = hashlib.sha1(str(root.expanduser().absolute()).encode("utf-8")).hexdigest()[:12]
    return state / f"pdfs-seen-{tag}.txt"


def load_seen(path: Path) -> set[str] | None:
    """The PDFs seen at the last scan; None if never scanned (a first run)."""
    try:
        return {line for line in path.read_text(encoding="utf-8").splitlines() if line}
    except (OSError, UnicodeDecodeError):
        return None


def save_seen(path: Path, rels: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(f"{r}\n" for r in sorted(rels)), encoding="utf-8")
    os.replace(tmp, path)


def is_ignored(rel: str, ignored: Iterable[str]) -> bool:
    """`ignored` holds files and folders (ending in /), relative to the PDF folder."""
    return any(rel == i or (i.endswith("/") and rel.startswith(i)) for i in ignored)


# ---------------------------------------------------------------- reading a file name

@dataclass(frozen=True)
class NameInfo:
    surnames: tuple[str, ...]  # normalized (see norm), first author first: "de lacy", "hayes"
    year: str | None
    title: str | None  # normalized
    stem: str  # the name without .pdf, as written


NOTE = re.compile(r"\s*\([^()]*\)\s*$")  # a trailing (slides), (2nd ed.)
YEAR = r"(?P<year>\d{4})[a-z]?"
PATTERNS = [
    re.compile(rf"^(?P<authors>.+?) \({YEAR}\)(?:\s*-?\s*(?P<title>.+))?$"),  # Hayes (2008) - Title
    re.compile(rf"^(?P<authors>[^-]+?) - {YEAR} - (?P<title>.+)$"),  # Hayes - 2008 - Title
    re.compile(rf"^(?P<authors>[^_]+?)_{YEAR}_(?P<title>.+)$"),  # Hayes_2008_Title
    re.compile(r"^(?P<authors>[^-]+?) - (?P<title>.+)$"),  # Zuraw - Title
]
SPLIT_AUTHORS = re.compile(r",\s*|\s+and\s+|\s*&\s*")
CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


def norm(s: str) -> str:
    """For comparing names and titles: folded, punctuation gone, spaces collapsed."""
    return " ".join(re.sub(r"[^\w\s]|_", " ", fold(s)).split())


def squash(s: str) -> str:
    """For comparing surnames: D'Imperio = dimperio, de Lacy = delacy, Moore-Cantwell = moorecantwell."""
    return norm(s).replace(" ", "")


def parse_name(name: str) -> NameInfo:
    stem = nfc(name[:-4] if name.lower().endswith(".pdf") else name)
    for pattern in PATTERNS:
        m = pattern.match(stem)
        if not m:
            continue
        people = m.group("authors").replace(" et al.", "").replace(" et al", "")
        surnames = tuple(s for s in (norm(p) for p in SPLIT_AUTHORS.split(people)) if s)
        title = m.group("title")
        if title:
            while NOTE.search(title) and NOTE.sub("", title):
                title = NOTE.sub("", title)
            if "_" in title or (" " not in title and CAMEL.search(title)):
                title = CAMEL.sub(" ", title.replace("_", " "))
        return NameInfo(surnames, m.groupdict().get("year"), norm(title) if title else None, stem)
    return NameInfo((), None, None, stem)


# ---------------------------------------------------------------- matching

@dataclass
class Suggestion:
    entry: Entry
    score: int
    level: str  # CONFIDENT or MAYBE
    reason: str
    others: list[str] = field(default_factory=list)  # other keys that matched about as well
    twin: str = ""  # another PDF (its name) with a sure match for the same entry
    base: str = ""  # the level from the name alone, before the one-PDF-per-entry rule demoted it

    def __post_init__(self) -> None:
        self.base = self.base or self.level


@dataclass
class _Known:
    entry: Entry
    surnames: list[str]  # squashed; authors, else editors; first one first
    lasts: list[str]  # each surname's last word (a "First Last" name gives only Last)
    year: str
    title: str  # normalized, with the subtitle field if any


NUMBER = re.compile(r"\d+")


def _title_score(a: str, b: str) -> int:
    """How alike two normalized titles are, 0–100. Strict on purpose: one title's words
    inside the other's is not a match (`The Phonological Mind` vs a long paper title), but
    a missing subtitle is (`Good work if you can get it` vs `… - How to succeed in academia`).
    Volume and edition numbers must agree (`Accents of English 3` is not vol. 2)."""
    if not a or not b:
        return 0
    if a == b:
        return 100
    nums_a, nums_b = set(NUMBER.findall(a)), set(NUMBER.findall(b))
    cap = 70 if nums_a and nums_b and nums_a != nums_b else 100
    short, long_ = sorted((a, b), key=len)
    if len(short.split()) >= 3 and long_.startswith(short + " "):
        return min(cap, 95)
    return min(cap, round(max(fuzz.ratio(a, b), fuzz.token_sort_ratio(a, b))))


class Matcher:
    """Suggests the entry a PDF belongs to, from its file name. Built once per scan."""

    def __init__(self, entries: Iterable[Entry]):
        self.known: list[_Known] = []
        self.by_surname: dict[str, list[int]] = {}
        self.by_key: dict[str, int] = {}
        self.by_doi: dict[str, int] = {}
        for e in entries:
            people = authors(e.get("author")) or authors(e.get("editor"))
            names = [squash(surname(p)) for p in people]
            names = [n for n in names if n]
            lasts = [squash(clean(p).split(",")[0].split()[-1]) if clean(p).split() else "" for p in people]
            title = norm(e.get("title") or "")
            if e.has("subtitle"):
                title += " " + norm(e.get("subtitle") or "")
            i = len(self.known)
            self.known.append(_Known(e, names, lasts, (e.get("year") or "").strip("{} "), title))
            self.by_key.setdefault(e.key, i)
            if d := doi_.extract(e.get("doi") or ""):
                self.by_doi.setdefault(d.lower(), i)
            for n in {*names, *(x for x in lasts if x)}:
                self.by_surname.setdefault(n, []).append(i)
        self.titles = [k.title for k in self.known]

    def suggest(self, name: str, doi: str | None = None) -> Suggestion | None:
        """The entry the PDF `name` seems to be; `doi`: one read from the PDF itself."""
        if doi and doi.lower() in self.by_doi:
            return Suggestion(self.known[self.by_doi[doi.lower()]].entry, 100, CONFIDENT, "its DOI")
        info = parse_name(name)
        if info.stem in self.by_key:
            return Suggestion(self.known[self.by_key[info.stem]].entry, 100, CONFIDENT, "named after the key")
        ranked: list[tuple[int, int, str, str]] = []  # (level rank, score, reason, index)
        for i in self._by_surnames(info):
            ranked.append(self._judge(info, i))
        if not ranked and info.title:
            ranked = self._title_only(info)
        ranked = [r for r in ranked if r[0] < 2]
        if not ranked:
            return None
        off = lambda r: self.known[r[3]].year != info.year  # another edition, or no year in the name
        ranked.sort(key=lambda r: (r[0], -r[1], off(r)))
        level, score, reason, i = ranked[0]
        # Another edition doesn't compete with the edition of the file's year: Goldsmith (2011) is
        # goldsmith2011handbook, not Goldsmith1995. Two entries of the same year do (duplicates?).
        others = [self.known[r[3]].entry.key for r in ranked[1:]
                  if r[0] == level and r[1] >= score - 3 and off(r) == off(ranked[0])]
        if others and level == 0:
            level = 1  # which one is meant: the user says (the UI lists `others`)
        return Suggestion(self.known[i].entry, score, CONFIDENT if level == 0 else MAYBE, reason, others)

    @staticmethod
    def _forms(name: str) -> set[str]:
        """A file's surname as the index knows names: whole (de lacy → delacy) and last word."""
        return {squash(name), squash(name.split()[-1])} - {""}

    def _by_surnames(self, info: NameInfo) -> list[int]:
        if not info.surnames:
            return []
        found = [i for form in self._forms(info.surnames[0]) for i in self.by_surname.get(form, [])]
        return list(dict.fromkeys(found))

    def _judge(self, info: NameInfo, i: int) -> tuple[int, int, str, int]:
        """(0 confident · 1 maybe · 2 no, score, reason, i) for entry i, whose authors include
        the file's first surname."""
        k = self.known[i]
        lead = bool(self._forms(info.surnames[0]) & {*k.surnames[:1], *k.lasts[:1]})
        title = _title_score(info.title or "", k.title)
        same_year = bool(info.year) and info.year == k.year
        near_year = bool(info.year) and k.year.isdigit() and abs(int(info.year) - int(k.year)) <= 30
        who = "first author" if lead else "an author"
        if info.title is None:
            if same_year and lead:
                return (0, 90, f"{who} and year", i)
            return (2, 0, "", i)
        if same_year and lead and title >= 85:
            return (0, title, f"{who}, year and title", i)
        if not info.year and lead and title >= 92:
            return (0, title, f"{who} and title (no year in the name)", i)
        if same_year and title >= 60:
            return (1, title, f"{who} and year; title {title}%", i)
        if near_year and lead and title == 100:  # the same book: another edition or a reprint
            return (0, title, f"{who} and title; another edition? ({k.year} in the entry)", i)
        if (near_year or not info.year) and title >= 85:
            year = f"year {k.year}" if info.year else "no year in the name"
            return (1, title, f"{who} and title; {year}", i)
        return (2, title, "", i)

    def _title_only(self, info: NameInfo) -> list[tuple[int, int, str, int]]:
        """No entry by that author: a long title that is almost the same, as a maybe."""
        if len(info.title.split()) < 4:
            return []
        hit = process.extractOne(info.title, self.titles, scorer=fuzz.ratio, score_cutoff=95)
        if not hit:
            return []
        _, score, i = hit
        k = self.known[i]
        if info.year and k.year and info.year != k.year:
            return []
        return [(1, round(score), "title only (the author's name differs)", i)]


# ---------------------------------------------------------------- the review list

@dataclass
class Item:
    """A PDF to link (`kind` new), or a link whose PDF is gone (`kind` broken)."""

    kind: str  # "new" or "broken"
    rel: str  # relative to the PDF folder (an outside file: its absolute path)
    path: Path
    online_only: bool = False
    suggestion: Suggestion | None = None
    orphan_of: str | None = None  # new: it was linked to this key, which no longer exists
    entry: Entry | None = None  # broken: the entry whose link points nowhere
    found: str | None = None  # broken: a PDF of the same name elsewhere in the folder
    doi: str | None = None  # read from the PDF itself
    outside: bool = False  # a file from outside the PDF folder (dropped): moved in when linked
    done: bool = False  # a dropped file set aside (x) in this session; links are read from the shelf
    copy: bool = False  # a sure match for an entry that already has a PDF: another copy of it
    fresh: bool = False  # in the folder since the last session (not in the seen list then)

    @property
    def level(self) -> str | None:
        return self.suggestion.level if self.suggestion else None

    @property
    def folder(self) -> str:
        return self.rel.rsplit("/", 1)[0] + "/" if "/" in self.rel else ""

    @property
    def name(self) -> str:
        return self.rel.rsplit("/", 1)[-1]


@dataclass
class Review:
    items: list[Item]
    total: int = 0  # PDFs in the folder
    linked: int = 0
    ignored: int = 0
    rules: dict[str, int] = field(default_factory=dict)  # each ignore rule → PDFs it hides now
    rels: list[str] = field(default_factory=list)  # every PDF in the folder, for live counts

    def counts_now(self, links: dict, ignored) -> tuple[int, int]:
        """(linked, ignored) among the scanned PDFs as the shelf stands now. `linked` and
        `ignored` are as of the scan: links and ignore rules made since don't change them."""
        linked = {nfc(rel) for rel, (e, _) in links.items() if e is not None}
        n_linked = sum(1 for rel in self.rels if rel in linked)
        n_ignored = sum(1 for rel in self.rels if rel not in linked and is_ignored(rel, ignored))
        return n_linked, n_ignored

    def count(self, level: str | None, kind: str = "new") -> int:
        """New PDFs at `level` (copies of linked works aside), or broken links."""
        return sum(1 for i in self.items if i.kind == kind and (kind != "new" or (i.level == level and not i.copy)))

    @property
    def new(self) -> int:
        return sum(1 for i in self.items if i.kind == "new" and not i.copy)

    @property
    def copies(self) -> int:
        return sum(1 for i in self.items if i.copy)

    @property
    def fresh(self) -> list[Item]:
        """New PDFs (not copies) added since the last session."""
        return [i for i in self.items if i.kind == "new" and i.fresh and not i.copy]

    @property
    def broken(self) -> int:
        return self.count(None, "broken")

    @property
    def foreign(self) -> bool:
        """Most links point to PDFs this folder doesn't have: the sidecar came with the .bib
        from another library (a coauthor's, another machine's). Not worth listing one by one."""
        return self.broken >= 10 and self.broken > self.linked


ORDER = {CONFIDENT: 0, MAYBE: 1, None: 3}


def review(shelf, root: Path, files: list[PdfFile] | None = None, seen: set[str] | None = None) -> Review:
    """The PDFs under `root` that no entry links to and that aren't ignored, each with a
    suggestion; and the links whose PDF is gone. `shelf`: a Shelf. `seen`: the PDFs seen at
    the last session (None: none known); the others are `fresh` and listed first."""
    files = scan(root) if files is None else files
    links = {nfc(rel): value for rel, value in shelf.links.items()}
    ignored = set(shelf.ignored_pdfs)  # a copy: this runs in a thread while the app goes on
    rules = dict.fromkeys(sorted(ignored), 0)
    matcher = Matcher(shelf.entries)
    present = {f.rel for f in files}
    linked_keys = {(e.source, e.key) for rel, (e, _) in links.items() if e is not None and rel in present}
    by_name: dict[str, list[str]] = {}
    items: list[Item] = []
    n_linked = n_ignored = 0
    for f in files:
        link = links.get(f.rel)
        if link and link[0] is not None:
            n_linked += 1
            continue
        if is_ignored(f.rel, ignored):
            n_ignored += 1
            for rule in rules:
                if is_ignored(f.rel, (rule,)):
                    rules[rule] += 1
            continue
        by_name.setdefault(f.rel.rsplit("/", 1)[-1], []).append(f.rel)
        item = Item("new", f.rel, f.path, f.online_only, orphan_of=link[1] if link else None,
                    fresh=seen is not None and f.rel not in seen)
        item.suggestion = matcher.suggest(f.rel.rsplit("/", 1)[-1])
        items.append(item)
    for rel, (entry, _key) in sorted(links.items()):
        if entry is not None and rel not in present:
            same = by_name.get(rel.rsplit("/", 1)[-1], [])
            items.append(Item("broken", rel, root / rel, entry=entry, found=same[0] if same else None))
    _one_pdf_per_entry(items, linked_keys)
    for item in items:  # Phonology/X.pdf and Favorite readings/X.pdf: one link is enough
        s = item.suggestion
        item.copy = bool(s and s.base == CONFIDENT and (s.entry.source, s.entry.key) in linked_keys)
    items.sort(key=lambda i: (i.kind != "broken", not i.fresh, ORDER[i.level],
                              -(i.suggestion.score if i.suggestion else 0), i.rel.lower()))
    return Review(items, len(files), n_linked, n_ignored, rules, [f.rel for f in files])


def _one_pdf_per_entry(items: list[Item], linked: set) -> None:
    """Bulk linking takes only confident suggestions: keep those unambiguous. An entry that
    already has a PDF, or that two PDFs point to, is only a maybe."""
    best: dict[tuple, Item] = {}
    for item in items:
        s = item.suggestion
        if item.kind != "new" or s is None or s.level != CONFIDENT:
            continue
        ident = (s.entry.source, s.entry.key)
        if ident in linked:
            s.level, s.reason = MAYBE, s.reason + "; the entry already has a PDF"
        elif ident in best:
            other = best[ident]
            loser, winner = (item, other) if other.suggestion.score >= s.score else (other, item)
            loser.suggestion.level = MAYBE
            loser.suggestion.twin = winner.rel if winner.name == loser.name else winner.name
            if loser is other:
                best[ident] = item
        else:
            best[ident] = item


# ---------------------------------------------------------------- picking a PDF for an entry (L)

@dataclass
class Pick:
    file: PdfFile
    level: str | None  # how sure the name says it is this entry's: CONFIDENT, MAYBE or None


def find_files(files: list[PdfFile], query: str, entry: Entry | None = None) -> list[Pick]:
    """The PDFs for `L` (pick one for an entry), best first. Fuzzy like the main search:
    terms ANDed against the path (folder included); `'term` exact; terms of ≤ 5 letters
    exact. PDFs whose name fits `entry` (as `P` would match them) come first, typed or not;
    with no query, the rest follow by how close their name is to the entry's."""
    matcher = Matcher([entry]) if entry is not None else None
    target = ""
    if entry is not None:
        people = authors(entry.get("author")) or authors(entry.get("editor"))
        target = norm(" ".join((surname(people[0]) if people else "",
                                (entry.get("year") or "").strip("{} "), entry.get("title") or "")))
    hay = [norm(f.rel) for f in files]
    names = [norm(Path(f.rel).name) for f in files]
    alive = list(range(len(files)))
    scores = [0.0] * len(files)
    for raw in query.split():
        exact = raw.startswith("'") and len(raw) > 1
        text = norm(raw[1:] if exact else raw)
        if not text:
            continue
        keep = []
        if exact or len(text) <= 5:
            keep = [i for i in alive if text in hay[i]]
            for i in keep:
                scores[i] += 100 + (20 if text in names[i] else 0)
        else:
            choices = [hay[i] for i in alive]
            for _, score, j in process.extract(text, choices, scorer=fuzz.partial_ratio,
                                               score_cutoff=85 if len(text) <= 8 else 80, limit=None):
                i = alive[j]
                keep.append(i)
                scores[i] += score + (15 if text in names[i] else 0)
        alive = keep
    levels: dict[int, str] = {}
    if matcher is not None:
        for i in alive:
            if s := matcher.suggest(Path(files[i].rel).name):
                levels[i] = s.level
    rank = {CONFIDENT: 0, MAYBE: 1}
    if query.strip():
        alive.sort(key=lambda i: (rank.get(levels.get(i), 2), -scores[i], files[i].rel))
    else:
        close = {i: fuzz.token_sort_ratio(target, names[i]) for i in alive} if target else {}
        alive.sort(key=lambda i: (rank.get(levels.get(i), 2), -close.get(i, 0), files[i].rel))
    return [Pick(files[i], levels.get(i)) for i in alive]


# ---------------------------------------------------------------- searching Crossref (s in P)

def crossref_query(name: str) -> str:
    """What to ask Crossref for a PDF: its authors, year and title, from the file name."""
    info = parse_name(name)
    words = [*info.surnames, info.year or "", info.title or ""]
    query = " ".join(w for w in words if w)
    return query or info.stem


def rank_hits(name: str, hits: list) -> list:
    """Crossref's hits (doi.Hit) for the PDF `name`, best first: the title as the file gives
    it, then the year, then the first author; Crossref's order breaks ties (a chapter of a
    handbook often comes before the handbook)."""
    info = parse_name(name)
    lead = {squash(info.surnames[0]), squash(info.surnames[0].split()[-1])} if info.surnames else set()

    def score(i_hit):
        i, h = i_hit
        title = _title_score(info.title, norm(h.title)) if info.title else 0
        same_year = bool(info.year) and h.year == info.year
        first = bool(lead) and bool(h.authors) and squash(h.authors[0]) in lead
        return (-title, not same_year, not first, i)
    return [h for _, h in sorted(enumerate(hits), key=score)]


def hit_fits(name: str, hit) -> bool:
    """A hit that agrees with the file name: first author, year and title (as for sure matches)."""
    info = parse_name(name)
    if not (info.surnames and info.title and hit.authors):
        return False
    lead = {squash(info.surnames[0]), squash(info.surnames[0].split()[-1])}
    return (squash(hit.authors[0]) in lead and (not info.year or hit.year == info.year)
            and _title_score(info.title, norm(hit.title)) >= 85)


# ---------------------------------------------------------------- reading a PDF, dropped files

def doi_in_pdf(path: Path, pages: int = 2) -> str | None:
    """A DOI from the PDF itself: its metadata, then the text of its first pages. Reads the
    file: a cloud file that is online only gets downloaded. None if there's none (or the
    file can't be read)."""
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # its warnings would draw over the TUI
    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        for value in (reader.metadata or {}).values():
            if isinstance(value, str) and (found := doi_.extract(value)):
                return found
        root = reader.trailer["/Root"]
        if "/Metadata" in root:  # XMP: prism:doi, dc:identifier
            xmp = root["/Metadata"].get_object().get_data().decode("utf-8", "replace")
            if found := doi_.extract(xmp):
                return found.split("<")[0]
        for page in reader.pages[:pages]:
            if found := doi_.extract(page.extract_text() or ""):
                return found
    except Exception:  # noqa: BLE001 — any broken PDF: no DOI
        return None
    return None


def dropped_paths(text: str) -> list[Path] | None:
    """The PDFs a terminal pasted when files were dropped on it (`/a/b\\ c.pdf '/d e.pdf'`,
    or file:// links), or None if the text isn't only existing PDF files."""
    windows = sys.platform == "win32"
    try:  # one path per line works too: newlines are spaces here
        words = shlex.split(text, posix=not windows)  # posix mode would eat C:\\'s backslashes
    except ValueError:
        return None
    if windows:
        words = [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "\"'" else w for w in words]
    paths = []
    for word in words:
        if word.startswith("file://"):
            word = urllib.parse.unquote(urllib.parse.urlparse(word).path)
        path = Path(word).expanduser()
        if path.suffix.lower() != ".pdf" or not path.is_file():
            return None
        paths.append(path)
    return paths or None


def items_for(paths: list[Path], shelf, root: Path, read: bool = True) -> list[Item]:
    """Review items for dropped files: inside the PDF folder as they are, outside ones to be
    moved in. `read`: look for a DOI inside each local file. Already linked files are left out."""
    matcher = Matcher(shelf.entries)
    linked = {rel for rel, (e, _) in shelf.links.items() if e is not None}
    items = []
    for path in paths:
        resolved = path.resolve()
        inside = resolved.is_relative_to(root.resolve())
        rel = nfc(resolved.relative_to(root.resolve()).as_posix()) if inside else str(path)
        if inside and rel in linked:
            continue
        local = not online_only(path)
        found = doi_in_pdf(path) if read and local else None
        item = Item("new", rel, path if not inside else root / rel, not local, doi=found, outside=not inside)
        item.suggestion = matcher.suggest(path.name, found)
        items.append(item)
    return items


# ---------------------------------------------------------------- new files: name and move

UNSAFE = re.compile(r'[<>"|?*\\\x00-\x1f]')  # not allowed in Windows names (or awkward anywhere)


def people(entry: Entry) -> str:
    """Hayes · Hayes and Wilson · Nasukawa et al. (authors, else editors)."""
    names = [surname(p) for p in (authors(entry.get("author")) or authors(entry.get("editor")))]
    names = [n for n in names if n]
    if len(names) > 2:
        return f"{names[0]} et al."
    return " and ".join(names) or "Anonymous"


def target_name(entry: Entry, template: str) -> str:
    """The file name a PDF moved into the folder gets: `template` filled for `entry`."""
    title = clean(entry.get("title") or "")
    if entry.has("subtitle"):
        title += ": " + clean(entry.get("subtitle") or "")
    title = title.replace(": ", " - ").replace(":", " -").replace("/", "-")
    values = {"{authors}": people(entry), "{year}": (entry.get("year") or "").strip("{} ") or "n.d.",
              "{title}": title, "{key}": entry.key}
    name = template
    for slot, value in values.items():
        name = name.replace(slot, value)
    name = " ".join(UNSAFE.sub("", name.replace("/", "-")).split()).strip(" .") or entry.key
    while len(name.encode("utf-8")) > 200:  # file names stop at 255 bytes
        name = name[:-1]
    return name.rstrip(" .-") + ".pdf"


def move_into(src: Path, root: Path, folder: str, name: str) -> str:
    """Move `src` to `root/folder/name` (a free name: `name (2).pdf` if taken). Returns its
    path relative to `root`. The folder must be inside `root`; it's created if new."""
    dest_dir = (root / folder).resolve()
    if not dest_dir.is_relative_to(root.resolve()):
        raise ValueError(f"{folder} is outside the PDF folder")
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    dest = dest_dir / f"{stem}.pdf"
    n = 2
    while dest.exists():
        dest = dest_dir / f"{stem} ({n}).pdf"
        n += 1
    shutil.move(src, dest)
    return nfc(dest.relative_to(root.resolve()).as_posix())


def ambiguity(s: Suggestion) -> str:
    """What else fits, for a person to choose: other entries, or another PDF of this entry."""
    notes = []
    if s.others:
        more = f" and {len(s.others) - 3} more" if len(s.others) > 3 else ""
        notes.append("also fits " + ", ".join(s.others[:3]) + more)
    if s.twin:
        notes.append(f"{s.twin} fits this entry too")
    return "; ".join(notes)
