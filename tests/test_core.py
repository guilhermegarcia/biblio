import difflib

import pytest

from biblio.bibfile import DuplicateKey, ExternalChange, Library, parse, render
from biblio.checks import check_entry, check_library
from biblio.format import make_key, prepare
from biblio.doi import extract
from biblio.search import index, parse as parse_query, search
from biblio.text import clean, first_author, fold

from conftest import SAMPLE


def changed_lines(a: str, b: str) -> list[str]:
    return [l for l in difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))]


# ---------------------------------------------------------------- parsing

def test_roundtrip_sample():
    assert render(parse(SAMPLE)) == SAMPLE


def test_fields_both_styles(bibpath):
    lib = Library.open(bibpath)
    assert [e.key for e in lib.entries] == ["Hayes2009", "zsiga2013sounds", "Berm2001"]
    hayes, zsiga, berm = lib.entries
    assert hayes.get("volume") == "39"  # bare value
    assert hayes.get("title") == "A {M}aximum {E}ntropy Model of Phonotactics"
    assert zsiga.get("publisher") == "John Wiley \\& Sons"
    assert zsiga.get("year") == "2024"  # trailing comma style
    assert [e.line for e in lib.entries] == [3, 12, 20]


def test_unbalanced_entry_is_flagged_and_kept():
    text = "@article{bad,\n  title = {Oops,\n  year = {2001}\n\n@book{good,\n  title = {Fine}\n}\n"
    blocks = parse(text)
    assert render(blocks) == text
    bad, good = [b for b in blocks if not isinstance(b, str)]
    assert bad.error and not good.error and good.key == "good"


def test_real_file_roundtrip(realcopy):
    lib = Library.open(realcopy)
    assert render(lib.blocks) == realcopy.read_text(encoding="utf-8")
    assert len(lib.entries) > 1000  # the real library (5886 after the 2026-12-07 merge)
    assert not [e.key for e in lib.entries if e.error]


# ---------------------------------------------------------------- surgical writes

def test_replace_touches_only_that_entry(realcopy):
    lib = Library.open(realcopy)
    before = lib.text
    e = lib.entries[100]
    lib.replace(e.key, e.text.replace("}\n}", "},\n\tnote         = {test}\n}", 1)
                if e.text.endswith("}\n}") else e.text[:-1] + ",\n\tnote = {test}\n}")
    after = realcopy.read_text(encoding="utf-8")
    diff = changed_lines(before, after)
    assert 1 <= len(diff) <= 4 and any("test" in l for l in diff)
    lib.undo()
    assert realcopy.read_text(encoding="utf-8") == before


def test_delete_middle_first_last(bibpath):
    for key in ["zsiga2013sounds", "Hayes2009", "Berm2001"]:
        bibpath.write_text(SAMPLE, encoding="utf-8")
        lib = Library.open(bibpath)
        lib.delete(key)
        text = bibpath.read_text(encoding="utf-8")
        assert key not in text and "\n\n\n" not in text and text.endswith("}\n")
        assert len(Library.open(bibpath).entries) == 2
        lib.undo()
        assert bibpath.read_text(encoding="utf-8") == SAMPLE
        lib.redo()
        assert key not in bibpath.read_text(encoding="utf-8")


def test_delete_real_file_diff_is_the_entry(realcopy):
    lib = Library.open(realcopy)
    before = lib.text
    e = lib.entries[2000]
    lib.delete(e.key)
    diff = changed_lines(before, realcopy.read_text(encoding="utf-8"))
    assert all(l.startswith("-") for l in diff)
    assert len(diff) <= e.text.count("\n") + 2


def test_append_and_duplicate(bibpath):
    lib = Library.open(bibpath)
    lib.append("@misc{New2020,\n\ttitle        = {X}\n}")
    text = bibpath.read_text(encoding="utf-8")
    assert text.startswith(SAMPLE.rstrip() + "\n\n@misc{New2020") and text.endswith("}\n")
    with pytest.raises(DuplicateKey):
        lib.append("@misc{New2020, title = {Y}}")
    with pytest.raises(DuplicateKey):
        lib.replace("Berm2001", "@misc{Hayes2009, title = {Z}}")


def test_external_change_refuses_write(bibpath):
    lib = Library.open(bibpath)
    bibpath.write_text(SAMPLE + "\n% edited in nvim\n", encoding="utf-8")
    with pytest.raises(ExternalChange):
        lib.delete("Hayes2009")
    assert "% edited in nvim" in bibpath.read_text(encoding="utf-8")
    lib.reload()
    lib.delete("Hayes2009")  # fine after a reload


def test_file_mode_kept(bibpath):
    bibpath.chmod(0o600)
    lib = Library.open(bibpath)
    lib.delete("Hayes2009")
    assert bibpath.stat().st_mode & 0o777 == 0o600


# ---------------------------------------------------------------- text, format

def test_clean_and_fold():
    assert clean("Berm{\\'u}dez-Otero") == "Bermúdez-Otero"
    assert clean("Fran\\c{c}ois \\& {\\'\\i}ndice, S{\\o}ren, \\v{S}ar\\'{a}") == "François & índice, Søren, Šará"
    assert fold("S{\\o}ren Stra{\\ss}e") == "soren strasse"
    assert fold("{\\\"U}ber {S}ome Ç") == "uber some c"
    assert clean("pp.~12--15") == "pp. 12–15"


def test_first_author(bibpath):
    hayes, zsiga, berm = Library.open(bibpath).entries
    assert first_author(hayes) == "Hayes & Wilson"
    assert first_author(berm) == "Bermúdez-Otero"


CROSSREF = ("@article{Nelson_Heinz_2025, title={The blueprint model of production}, volume={42}, "
            "DOI={10.1017/S0952675725100055}, journal={Phonology}, publisher={Cambridge University Press}, "
            "author={Nelson, Scott and Heinz, Jeffrey}, year={2025}, pages={e12}, month=jun }")


def test_prepare_crossref_bibtex():
    out = prepare(CROSSREF, taken={"Nelson2025"})
    assert out.splitlines()[0] == "@article{Nelson2025b,"
    assert "\tauthor       = {Nelson, Scott and Heinz, Jeffrey}," in out
    lines = out.splitlines()
    assert lines[-2] == "\tdoi          = {10.1017/S0952675725100055}"  # last: no comma
    names = [l.split("=")[0].strip() for l in lines[1:-1]]
    assert names == ["author", "title", "journal", "volume", "pages", "publisher", "year", "doi"]
    assert out.endswith("}\n}") and "month" not in out


def test_make_key_ascii():
    from biblio.bibfile import parse_entry
    e = parse_entry("@book{x, author = {Berm{\\'u}dez-Otero, Ricardo}, year = {2001}}")
    assert make_key(e, set()) == "BermudezOtero2001"


def test_doi_extract():
    assert extract("https://doi.org/10.1017/S0952675725100055.") == "10.1017/S0952675725100055"
    assert extract("doi:10.1162/ling.2008.39.3.379") == "10.1162/ling.2008.39.3.379"
    assert extract("not a doi") is None


# ---------------------------------------------------------------- checks

def test_checks(bibpath):
    lib = Library.open(bibpath)
    berm = lib.find("Berm2001")
    msgs = {i.message for i in check_entry(berm)}
    assert "missing booktitle, publisher" in msgs
    from biblio.bibfile import parse_entry
    e = parse_entry("@other{k, addresss = {X}, DOI = {1}, title = {T}, notes = {n}}")
    msgs = {i.message for i in check_entry(e)}
    assert "non-standard type @other" in msgs
    assert "field addresss: typo for address?" in msgs
    assert "field notes: typo for note?" in msgs
    assert "field name DOI not lower case" in msgs


def test_duplicates_found(tmp_path):
    text = SAMPLE + "\n@article{hayes2008max,\n\ttitle = {A maximum entropy model of phonotactics},\n\tyear = {2008}\n}\n"
    (tmp_path / "x.bib").write_text(text, encoding="utf-8")
    lib = Library.open(tmp_path / "x.bib")
    msgs = [i.message for i in check_library(lib) if i.key == "hayes2008max"]
    assert any("probable duplicate of Hayes2009" in m for m in msgs)


# ---------------------------------------------------------------- search

def test_query_parse():
    assert parse_query("a:hayes 'metrical ^Hay @Hayes2009") == [
        ("authors", "fuzzy", "hayes"), (None, "exact", "metrical"),
        ("key", "prefix", "hay"), ("key", "key", "Hayes2009")]


def test_search(bibpath):
    rows = index(Library.open(bibpath).entries)
    assert [e.key for e in search(rows, "")] == ["Berm2001", "zsiga2013sounds", "Hayes2009"]
    assert [e.key for e in search(rows, "bermudez")] == ["Berm2001"]  # accent folded
    assert [e.key for e in search(rows, "phonotactcs")] == ["Hayes2009"]  # typo
    assert [e.key for e in search(rows, "a:wilson")] == ["Hayes2009"]
    assert [e.key for e in search(rows, "@zsiga2013sounds")] == ["zsiga2013sounds"]
    assert search(rows, "y:2001 hayes") == []


# ---------------------------------------------------------------- duplicates: rules and sidecar

def _lib(text, tmp_path):
    p = tmp_path / "d.bib"
    p.write_text(text, encoding="utf-8")
    return Library.open(p)


def _dups(lib):
    return {frozenset((i.key, i.other)) for i in check_library(lib) if i.other and not i.accepted}


DUP_BASE = """@article{A1,
	author       = {Hayes, Bruce},
	title        = {Metrical stress theory and more},
	journal      = {Linguistic Inquiry},
	year         = {1995}
}

@article{A2,
	author       = {Hayes, B.},
	title        = {Metrical Stress Theory and More},
	journal      = {Linguistic Inquiry},
	year         = {1995}
}
"""


def test_true_duplicate_flagged(tmp_path):
    assert _dups(_lib(DUP_BASE, tmp_path)) == {frozenset({"A1", "A2"})}


@pytest.mark.parametrize("old,new", [
    ("author       = {Hayes, B.}", "author       = {Marantz, Alec}"),       # no shared author
    ("and More}", "and More II}"),                                          # part numbers
    ("@article{A2", "@phdthesis{A2"),                                       # thesis vs article
    ("@article{A2,", "@unpublished{A2,\n\tnote         = {Ms., UCLA},"),   # manuscript vs published
])
def test_different_works_not_flagged(tmp_path, old, new):
    i = DUP_BASE.index("@article{A2")
    text = DUP_BASE[:i] + DUP_BASE[i:].replace(old, new, 1)
    assert _dups(_lib(text, tmp_path)) == set()


def test_different_dois_and_reprint_not_flagged(tmp_path):
    a = DUP_BASE.replace("year         = {1995}\n}", "year         = {1995},\n\tdoi          = {10.1/a}\n}", 1)
    i = a.index("@article{A2")
    b = a[:i] + a[i:].replace("year         = {1995}\n}", "year         = {1995},\n\tdoi          = {10.1/b}\n}")
    assert _dups(_lib(b, tmp_path)) == set()
    same_doi_reprint = a[:i] + a[i:].replace("year         = {1995}\n}", "year         = {2001},\n\tdoi          = {10.1/a}\n}")
    assert _dups(_lib(same_doi_reprint, tmp_path)) == set()


def test_sidecar_marks_distinct(tmp_path):
    lib = _lib(DUP_BASE, tmp_path)
    lib.mark_distinct("A2", "A1")
    assert _dups(lib) == set()
    assert lib.sidecar.name == "d.bib.biblio"
    assert 'keys = ["A1", "A2"]' in lib.sidecar.read_text()
    assert _dups(Library.open(lib.path)) == set()  # read back on open
    assert lib.path.read_text(encoding="utf-8") == DUP_BASE  # the .bib itself untouched


@pytest.mark.parametrize("publisher,thesis", [
    ("University of Manchester", True), ("Manchester: University of Manchester", True),
    ("ProQuest", True), ("Honolulu: University of Hawaii Press", False),
    ("Rutgers University Center for Cognitive Science", False), ("MIT Press", False),
])
def test_book_that_is_a_thesis(publisher, thesis):
    from biblio.bibfile import parse_entry
    from biblio.checks import _thesis
    assert _thesis(parse_entry(f"@book{{k, title = {{T}}, publisher = {{{publisher}}}}}")) is thesis


def test_accepted_warning_via_sidecar(tmp_path):
    text = "@other{k1,\n\ttitle        = {T},\n\taddresss     = {X}\n}\n"
    lib = _lib(text, tmp_path)
    checks = {i.check for i in check_library(lib)}
    assert {"type", "field-typo:addresss"} <= checks
    lib.accept("k1", "type")
    issues = check_library(Library.open(lib.path))  # read back from the sidecar
    by = {i.check: i for i in issues}
    assert by["type"].accepted and not by["field-typo:addresss"].accepted
    assert '[[accepted]]\nkey = "k1"\ncheck = "type"' in lib.sidecar.read_text()
    lib.unaccept("k1", "type")
    assert not lib.sidecar.exists()  # nothing left to remember


def test_errors_cannot_be_accepted(tmp_path):
    lib = _lib("@article{k2,\n\ttitle        = {T}\n}\n", tmp_path)
    lib.accept("k2", "missing")
    assert [i for i in check_library(lib) if i.check == "missing"][0].accepted is False


def test_at_key_falls_back_to_prefix(bibpath):
    from biblio.search import index, search
    rows = index(Library.open(bibpath).entries)
    assert [e.key for e in search(rows, "@Hayes2009")] == ["Hayes2009"]
    assert [e.key for e in search(rows, "@Hayes")] == ["Hayes2009"]       # no key Hayes: prefix
    assert [e.key for e in search(rows, "@hay")] == ["Hayes2009"]         # case and accents ignored
    assert search(rows, "@Nobody") == []


R_CITATION = """  @Manual{,
    title = {tibble: Simple Data Frames},
    author = {Kirill Müller and Hadley Wickham},
    year = {2026},
    note = {R package version 3.3.1},
    url = {https://CRAN.R-project.org/package=tibble},
    doi = {10.32614/CRAN.package.tibble},
  }"""


def test_prepare_accepts_an_empty_key():
    """R's citation() writes @Manual{, : the key is replaced anyway."""
    from biblio.format import prepare
    out = prepare(R_CITATION, set())
    assert out.startswith("@manual{Muller2026,")
    assert "tibble: Simple Data Frames" in out
    with pytest.raises(ValueError):
        prepare("@misc{,\n  title = {unbalanced\n}", set())  # a broken field is still an error


def test_prepare_keeps_a_pasted_key_when_free():
    from biblio.format import prepare
    mine = R_CITATION.replace("@Manual{,", "@Manual{tibble,")
    assert prepare(mine, set(), keep_key=True).startswith("@manual{tibble,")
    assert prepare(mine, {"tibble"}, keep_key=True).startswith("@manual{Muller2026,")  # taken
    assert prepare(R_CITATION, set(), keep_key=True).startswith("@manual{Muller2026,")  # none
    assert prepare(mine, set()).startswith("@manual{Muller2026,")  # a DOI's: always fresh
