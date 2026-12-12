"""Fetch BibTeX for a DOI from doi.org (content negotiation), and search Crossref for works
without a known DOI. No account, no API key."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import NAME, __version__

DOI = re.compile(r"10\.\d{4,9}/\S+")


def extract(text: str) -> str | None:
    """A DOI from what the user pasted: a bare DOI, a doi.org link, 'doi:…'."""
    m = DOI.search(text.strip())
    return m.group(0).rstrip(".,;)") if m else None


def fetch(doi: str, timeout: float = 15) -> str:
    req = urllib.request.Request(
        f"https://doi.org/{doi}",
        headers={"Accept": "application/x-bibtex; charset=utf-8",
                 "User-Agent": f"{NAME}/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as e:
        raise LookupError(f"doi.org: {e.code} for {doi}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise LookupError(f"doi.org unreachable: {e}") from e
    if not body.startswith("@"):
        raise LookupError(f"doi.org gave no BibTeX for {doi}")
    return body


# ---------------------------------------------------------------- searching Crossref

CROSSREF = "https://api.crossref.org/works"


@dataclass
class Hit:
    """One Crossref record: enough to recognize the work."""
    doi: str
    title: str
    authors: list[str]  # surnames, in order
    year: str
    container: str  # journal, book series or proceedings
    kind: str  # Crossref's type: journal-article, book, book-chapter…


def search(query: str, rows: int = 10, timeout: float = 15) -> list[Hit]:
    """Works that Crossref finds for free text (authors, year, title: as a file name gives
    them). Sends only `query`; no account, no API key."""
    params = urllib.parse.urlencode({
        "query.bibliographic": query, "rows": rows,
        "select": "DOI,title,subtitle,author,editor,issued,container-title,type",
    })
    req = urllib.request.Request(f"{CROSSREF}?{params}", headers={"User-Agent": f"{NAME}/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        raise LookupError(f"Crossref: {e.code}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise LookupError(f"Crossref unreachable: {e}") from e
    except ValueError as e:
        raise LookupError("Crossref gave an answer that isn't JSON") from e
    return [hit for item in data.get("message", {}).get("items", []) if (hit := _hit(item))]


def _hit(item: dict) -> Hit | None:
    if not item.get("DOI"):
        return None
    title = " ".join((item.get("title") or [""])[0].split())
    if sub := (item.get("subtitle") or [""])[0]:
        title += ": " + " ".join(sub.split())
    people = item.get("author") or item.get("editor") or []
    authors = [p.get("family") or p.get("name") or "" for p in people]
    parts = (item.get("issued") or {}).get("date-parts") or [[None]]
    year = str(parts[0][0]) if parts and parts[0] and parts[0][0] else ""
    container = (item.get("container-title") or [""])[0]
    return Hit(item["DOI"], title or "(no title)", [a for a in authors if a], year, container,
               item.get("type", ""))
