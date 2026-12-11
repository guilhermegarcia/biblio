import os
import shutil
from pathlib import Path

import pytest

from biblio import config

# A real library to round-trip (a copy of it): $BIBLIO_TEST_FILE, else the user's configured file.
_files = config.load().files
_real = os.environ.get("BIBLIO_TEST_FILE") or (_files[0] if _files else None)
REAL = Path(_real).expanduser() if _real else None

# Both styles found in the user's file, a header comment, bare values and nested braces.
SAMPLE = """\
%% A header comment

@article{Hayes2009,
	author       = {Hayes, Bruce and Wilson, Colin},
	title        = {A {M}aximum {E}ntropy Model of Phonotactics},
	journal      = {Linguistic Inquiry},
	year         = {2008},
	volume       = 39,
	doi          = {10.1162/ling.2008.39.3.379}
}

@book{zsiga2013sounds,
  address = {Chichester, UK},
  author = {Zsiga, Elizabeth C},
  publisher = {John Wiley \\& Sons},
  title = {The sounds of language: An introduction to phonetics and phonology},
  year = {2024},
}

@incollection{Berm2001,
	author       = {Berm{\\'u}dez-Otero, Ricardo},
	title        = {Underlyingly nonmoraic coda consonants},
	year         = {2001},
	pages        = {65--106}
}
"""


@pytest.fixture(autouse=True)
def _state_in_tmp(tmp_path, monkeypatch):
    """Biblio's machine-local state (PDFs seen) goes to the test's temp folder."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


@pytest.fixture
def bibpath(tmp_path: Path) -> Path:
    p = tmp_path / "refs.bib"
    p.write_text(SAMPLE, encoding="utf-8")
    return p


@pytest.fixture
def realcopy(tmp_path: Path) -> Path:
    if REAL is None or not REAL.exists():
        pytest.skip("no real library: set $BIBLIO_TEST_FILE or `files` in the config")
    p = tmp_path / "references.bib"
    shutil.copyfile(REAL, p)
    return p
