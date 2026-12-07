"""Fetch BibTeX for a DOI from doi.org (content negotiation; no account, no API key)."""

from __future__ import annotations

import re
import urllib.error
import urllib.request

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
