"""Several files as one library: writes go to the entry's own file, byte-exact."""

import pytest

from biblio.bibfile import DuplicateKey
from biblio.checks import check_library
from biblio.shelf import Shelf

from conftest import SAMPLE

OTHER = """\
@book{Other2020,
	author       = {Doe, Jane},
	title        = {Another book},
	publisher    = {Press},
	year         = {2020}
}

@misc{Hayes2009,
	title        = {Same key as in refs.bib},
	year         = {2009}
}
"""


@pytest.fixture
def shelf(bibpath):
    other = bibpath.with_name("other.bib")
    other.write_text(OTHER, encoding="utf-8")
    return Shelf.open([bibpath, other])


def test_merged_view(shelf):
    assert shelf.several
    assert len(shelf.entries) == 5
    assert shelf.find("Other2020").source.name == "other.bib"
    assert shelf.find("Hayes2009").source.name == "refs.bib"  # first file first
    assert shelf.find("Hayes2009", shelf.libraries[1].path).type == "misc"


def test_write_touches_only_the_entry_file(shelf):
    a, b = shelf.libraries
    b_before = b.path.read_bytes()
    shelf.delete("Berm2001")
    assert b.path.read_bytes() == b_before
    assert "Berm2001" not in a.path.read_text()
    a_before = a.path.read_bytes()
    shelf.replace("Hayes2009", "@misc{Hayes2009,\n\ttitle = {Edited},\n\tyear = {2009}\n}", b.path)
    assert a.path.read_bytes() == a_before
    assert "Edited" in b.path.read_text()


def test_append_goes_to_the_first_file_and_keys_are_global(shelf):
    shelf.append("@misc{New2024,\n\ttitle = {N},\n\tyear = {2024}\n}")
    assert "New2024" in shelf.libraries[0].path.read_text()
    with pytest.raises(DuplicateKey):
        shelf.append("@misc{Other2020,\n\ttitle = {N},\n\tyear = {2024}\n}")  # in the other file


def test_undo_follows_one_history(shelf, bibpath):
    a, b = shelf.libraries
    shelf.delete("Other2020")
    shelf.delete("Berm2001")
    shelf.undo()
    assert bibpath.read_text() == SAMPLE  # the last change (refs.bib) undone first
    assert "Other2020" not in b.path.read_text()
    shelf.undo()
    assert b.path.read_text() == OTHER
    assert not shelf.can_undo
    shelf.redo()
    assert "Other2020" not in b.path.read_text()


def test_checks_span_files(shelf):
    issues = check_library(shelf)
    dup = [i for i in issues if i.check == "duplicate-key"]
    assert len(dup) == 1 and "refs.bib:" in dup[0].message and "other.bib:" in dup[0].message


def test_accept_goes_to_the_entry_sidecar(shelf):
    a, b = shelf.libraries
    shelf.accept("Other2020", "no-doi", b.path)
    assert b.sidecar.exists() and not a.sidecar.exists()
    assert ("Other2020", "no-doi") in shelf.accepted
    shelf.unaccept("Other2020", "no-doi")
    assert not b.sidecar.exists()
