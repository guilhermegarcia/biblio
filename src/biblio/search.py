"""fzf-like search over the library.

Query syntax (terms are ANDed, like fzf):
    hayes 2009        fuzzy, against key + authors + title + year + journal
    a:hayes           author (or editor)       t:metrical   title
    y:2009            year (y:200 = 2000s)     j:phonology  journal / booktitle
    k:Hayes           key                      'exact       exact substring, no fuzz
    ^Hay              key starts with          @Hayes2009   exactly this key (as cited in Typst)
    +pdf              has a PDF                -pdf         has none
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from .bibfile import Entry
from .text import first_author, fold

FIELDS = {"a": "authors", "t": "title", "y": "year", "j": "journal", "k": "key"}
EXACT_UP_TO = 5  # terms this short must match exactly (a typo in 5 letters is another word)


def cutoff(term: str) -> float:
    """partial_ratio a fuzzy term must reach: about one typo per 6–8 letters."""
    return 85 if len(term) <= 8 else 80


TERM = re.compile(r"""(\S+?:)?("[^"]*"|\S+)""")


@dataclass(slots=True)
class Row:
    entry: Entry
    key: str
    authors: str
    title: str
    year: str
    journal: str
    haystack: str
    lead: str  # first author's surname, folded: matches here rank first
    pdf: bool = False  # linked to a PDF (+pdf / -pdf)


def index(entries: list[Entry], has_pdf: Callable[[Entry], bool] | None = None) -> list[Row]:
    rows = []
    for e in entries:
        authors = fold(e.get("author") or e.get("editor") or "")
        title = fold(e.get("title") or "")
        year = (e.get("year") or "").strip("{} ")
        journal = fold(e.get("journal") or e.get("booktitle") or "")
        key = e.key.lower()
        lead = fold(first_author(e).split(" ")[0])
        rows.append(Row(e, key, authors, title, year, journal,
                        " ".join((key, authors, title, year, journal)), lead,
                        bool(has_pdf and has_pdf(e))))
    return rows


def parse(query: str) -> list[tuple[str | None, str, str]]:
    """'a:hayes 'metrical ^Hay' → [(field, mode, text)], mode ∈ fuzzy/exact/prefix/key/has/not."""
    terms = []
    for m in TERM.finditer(query.strip()):
        field_, text = m.group(1), m.group(2).strip('"')
        name = FIELDS.get(field_[:-1].lower()) if field_ else None
        if field_ and name is None:  # "http:" or an unknown prefix: plain text
            text, name = field_ + text, None
        if not field_ and text.lower() in ("+pdf", "-pdf"):
            terms.append(("pdf", "has" if text[0] == "+" else "not", ""))
        elif text.startswith("@") and len(text) > 1:
            terms.append(("key", "key", text[1:]))
        elif text.startswith("^") and len(text) > 1:
            terms.append(("key", "prefix", fold(text[1:])))
        elif text.startswith("'") and len(text) > 1:
            terms.append((name, "exact", fold(text[1:])))
        elif text:
            terms.append((name, "fuzzy", fold(text)))
    return terms


def _bonus(row: Row, text: str) -> int:
    """Rank the user's likely target first: first author, then key, then any author."""
    if row.lead.startswith(text):
        return 40
    if row.key.startswith(text):
        return 30
    if text in row.authors:
        return 10
    return 0


def search(rows: list[Row], query: str, limit: int | None = None) -> list[Entry]:
    terms = parse(query)
    if not terms:
        out = [r.entry for r in reversed(rows)]  # newest (end of file) first
        return out[:limit] if limit else out
    candidates = rows
    scores = [0.0] * len(rows)
    alive = list(range(len(rows)))
    for name, mode, text in terms:
        keep = []
        if mode in ("has", "not"):
            keep = [i for i in alive if rows[i].pdf == (mode == "has")]
        elif mode == "key":
            keep = [i for i in alive if rows[i].entry.key == text]
            if not keep:  # @Hayes, no such key: the keys that start with it, as ^Hayes
                folded = fold(text)
                keep = [i for i in alive if rows[i].key.startswith(folded)]
        elif mode == "prefix":
            keep = [i for i in alive if rows[i].key.startswith(text)]
        elif mode == "exact" or name == "year" or len(text) <= EXACT_UP_TO:
            attr = name or "haystack"
            keep = [i for i in alive if text in getattr(rows[i], attr)]
            for i in keep:
                scores[i] += 100 + _bonus(rows[i], text)
        else:
            attr = name or "haystack"
            choices = [getattr(candidates[i], attr) for i in alive]
            for _, score, j in process.extract(text, choices, scorer=fuzz.partial_ratio,
                                               score_cutoff=cutoff(text), limit=None):
                i = alive[j]
                keep.append(i)
                scores[i] += score + (15 if text in choices[j] else 0) + _bonus(rows[i], text)
        alive = keep
        if not alive:
            return []
    alive.sort(key=lambda i: (-scores[i], -i))  # best first; ties: newest first
    out = [rows[i].entry for i in alive]
    return out[:limit] if limit else out
