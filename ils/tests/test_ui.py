"""ui.py tests (item 26, cycle 1) - the human face.

House dialect (test_opac_service.py): REPO_ROOT-derived paths, direct
imports (no package). On the guest the REAL serve.py is imported and
monkeypatched (pure stdlib, verified); in flat rehearsal staging a
fake serve module is injected before ui's fallback import (the
fake-YDB idiom) - ui._srv is patched in BOTH cases, so the fakes ride
whichever module ui actually bound.

The fakes carry the MEASURED output shapes read from serve.py source
(Dec 28): browse/tree/facet/citation/abstract/serial/about contracts.

Runs two ways: pytest on the guest (test_-prefixed functions are
collected); plain `python3 test_ui.py` in rehearsal (main() harness).
REHEARSED Dec 28 2026: 29 passed, 0 failed (after one py_compile
catch: a mixed-quote literal in ui.home() - the instrument working).
"""

import os
import sys

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPAC_PATH = os.path.join(REPO_ROOT, "ils", "opac")

if os.path.isfile(os.path.join(OPAC_PATH, "serve.py")):
    sys.path.insert(0, OPAC_PATH)          # guest: the real serve.py
else:                                       # flat rehearsal staging
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import types
    _fake = types.ModuleType("serve")
    _fake.DB = None
    sys.modules["serve"] = _fake

import ui                                    # noqa: E402

_S = ui._srv                                 # whichever module ui bound


# ------------------------------------------------- measured-shape fakes

def _fake_browse(db, dui, version):
    if dui == "D009157":
        return 200, {"version": "2026",
                     "results": [{"dui": "D009157", "version": "2026",
                                 "term": "Myasthenia Gravis",
                                 "tree": ["C10.114", "C10.114.600"]}]}
    return 200, {"version": "", "results": []}


def _fake_tree(db, tnum, version):
    if tnum == "!!":
        return 400, {"error": "bad tree number"}
    return 200, {"root": tnum, "version": "2026",
                 "results": [{"dui": "D009157", "tree_no": tnum,
                              "term": "Myasthenia Gravis"}]}


def _fake_facet(db, dui, version, status, qual=""):
    if qual == "!!!":
        return 400, {"error": "bad qualifier"}
    if dui == "D009157":
        return 200, {
            "dui": dui, "version": "2026", "status_filter": "default-indexed",
            "qual_filter": qual, "sort": "year_desc",
            "results": [
                {"work_id": "PMID:1", "first_author": "A. Author",
                 "title": "A <script>alert(1)</script> title",
                 "status": "mesh-indexed", "year": "2026"},
                {"work_id": "PMID:2", "first_author": "B. Writer",
                 "title": "Plain title", "status": "stub",
                 "year": ""}]}
    return 200, {"dui": dui, "version": "", "status_filter": "",
                 "qual_filter": "", "sort": "year_desc", "results": []}


def _fake_citation(db, work_id, meshsort=""):
    if meshsort not in ("", "dn", "az"):
        return 400, {"error": "bad meshsort"}
    if work_id == "PMID:2":
        return 200, {"work_id": "PMID:2", "results": []}
    return 200, {"work_id": "PMID:1", "results": [{
        "work_id": "PMID:1", "title": "The anchor paper",
        "year": "2026", "indexing_status": "mesh-indexed",
        "abs_ptr": "yes", "first_author": "A. Author",
        "byline": "Author A; Writer B",
        "doi": "10.1/x", "pmcid": "PMC1",
        "descriptors": [
            {"dn": 1, "dui": "D009157", "version": "2026",
             "status": "mesh-indexed", "term": "Myasthenia Gravis"},
            {"dn": 2, "dui": "D000000", "version": "2026",
             "status": "stub", "term": None}],
        "meshsort": meshsort or "dn",
        "citations": [{"work_id": "PMID:2", "title": "Cited work",
                       "year": "2025", "first_author": "C. Citer"}],
        "citations_total": 30,
        "cited_by": [], "cited_by_total": 0}]}


def _fake_abstract(work_id):
    if work_id == "PMID:2":
        return 200, {"work_id": "PMID:2", "abstract": ""}
    if work_id == "PMID:3":
        return 503, {"error": "abstracts unavailable"}
    return 200, {"work_id": "PMID:1",
                 "abstract": "Line one.\nLine two."}


def _fake_serial(db, form):
    if form == "0000-0000":
        return 404, {"error": "serial not found"}
    return 200, {"key": "0001-0001", "title": "The Journal",
                 "succession": [{"seq": "1", "tag": "continued",
                                 "to": "0002-0002", "title": "The Later"}],
                 "titles": ["The Journal", "The Later"],
                 "conflict": [{"cid": "c1", "title": "Other"}],
                 "form_conflict": [{"cid": "c2", "title": "Third",
                                    "target": "0003-0003"}]}


def _fake_about():
    return 200, {"acknowledgment": "Data derived from U.S. NLM products.",
                 "notice": "Refreshed on a schedule.",
                 "sources": [
                     {"source": "pubmed", "cadence": "weekly",
                      "last_success": 1798500000},
                     {"source": "mesh", "cadence": "annual",
                      "last_success": None}]}


# CATCH #24 (Dec 29 2026, the full-suite audit): these installs were
# ONCE at module level unconditionally - seven route functions
# rebound to fakes at COLLECTION time, never restored, so every serve
# consumer collected in the same pytest run served fake shapes (25
# opac_service tests failed in full company while passing alone; the
# 1.17s repro was full collection + -k two tests). CATCH #25 (the
# first cure attempt): this file is DUAL-RUNNER (pytest on the guest,
# plain python3 in rehearsal) and never imported pytest - the
# autouse-fixture cure must be conditional. The hermetic doctrine
# (catches #21-#25): under pytest, install per-test and restore; in
# the lone rehearsal process (no strangers to poison) the module-
# level install stays, exactly the old behavior, safe there.
try:
    import pytest
except ImportError:           # the plain-python rehearsal runner
    pytest = None

if pytest is not None:
    _REAL_ROUTES = {}

    @pytest.fixture(autouse=True)
    def _measured_shape_fakes():
        """Serve the measured-shape fakes to THIS file's tests only,
        and give the real route functions back afterwards - the same
        save/restore contract test_needles.py enforces (catch #23)."""
        names = ("browse", "tree", "facet", "citation",
                 "abstract", "serial", "about")
        for n in names:
            if n not in _REAL_ROUTES:
                _REAL_ROUTES[n] = getattr(_S, n)
        for n, fake in (("browse", _fake_browse),
                        ("tree", _fake_tree),
                        ("facet", _fake_facet),
                        ("citation", _fake_citation),
                        ("abstract", _fake_abstract),
                        ("serial", _fake_serial),
                        ("about", _fake_about)):
            setattr(_S, n, fake)
        yield
        for n in names:
            setattr(_S, n, _REAL_ROUTES[n])
else:
    _S.browse = _fake_browse
    _S.tree = _fake_tree
    _S.facet = _fake_facet
    _S.citation = _fake_citation
    _S.abstract = _fake_abstract
    _S.serial = _fake_serial
    _S.about = _fake_about


def _page(path_qs):
    from urllib.parse import parse_qs, urlsplit
    u = urlsplit(path_qs)
    segs = [s for s in u.path.split("/") if s]
    return ui.route_ui(segs, parse_qs(u.query), "")


# ---- home

def test_01_home_renders():
    st, html = _page("/")
    assert st == 200
    assert "MeshGraph ILS" in html and "D006073" in html


def test_02_home_honest_search_disclosure():
    _, html = _page("/")
    assert "Search titles" in html  # the search box is live
    assert "Free-text search is live: titles today" in html


def test_03_no_htmx_tag_when_asset_absent():
    _, html = _page("/")
    assert "htmx.min.js" not in html


# ---- mesh

def test_04_mesh_page_composes_browse_and_facet():
    st, html = _page("/ui/mesh/D009157")
    assert st == 200
    assert "Myasthenia Gravis" in html
    assert "C10.114" in html
    assert "2 in the display window" in html


def test_05_mesh_escapes_hostile_title():
    _, html = _page("/ui/mesh/D009157")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_06_mesh_absent_404():
    st, html = _page("/ui/mesh/D999999")
    assert st == 404 and "descriptor not found" in html


# ---- tree

def test_07_tree_rows_linked():
    st, html = _page("/ui/tree/C10")
    assert st == 200
    assert '/ui/mesh/D009157' in html and "C10" in html


def test_08_tree_bad_number_400():
    st, html = _page("/ui/tree/!!")
    assert st == 400 and "bad tree number" in html


def test_09_tree_parent_crumb():
    _, html = _page("/ui/tree/C10.114")
    assert "parent" in html and "/ui/tree/C10" in html


# ---- facet

def test_10_facet_page_and_live_region():
    st, html = _page("/ui/facet/D009157")
    assert st == 200
    assert 'aria-live="polite"' in html
    assert "2 works in the display window" in html
    assert "default-indexed" in html


def test_11_facet_partial_is_fragment():
    st, frag = _page("/ui/facet/D009157/results")
    assert st == 200
    assert "<html" not in frag and 'id="results"' in frag


def test_12_facet_bad_qual_400():
    st, html = _page("/ui/facet/D009157?qual=%21%21%21")
    assert st == 400 and "bad qualifier" in html


# ---- citation

def test_13_citation_record_card():
    st, html = _page("/ui/citation/PMID:1")
    assert st == 200
    assert "The anchor paper" in html and "Author A; Writer B" in html
    assert "https://doi.org/10.1/x" in html
    assert "pmc:PMC1" in html
    assert "/ui/abstract/PMID:1" in html


def test_14_citation_chip_emdash_and_dangling():
    _, html = _page("/ui/citation/PMID:1")
    assert "1 &mdash; Myasthenia Gravis" in html
    assert "(dangling descriptor, term unresolved)" in html


def test_15_citation_cites_totals():
    _, html = _page("/ui/citation/PMID:1")
    assert "showing 1 of 30" in html


def test_16_citation_absent_404():
    st, html = _page("/ui/citation/PMID:2")
    assert st == 404 and "no record" in html


def test_17_citation_bad_meshsort_400():
    st, _ = _page("/ui/citation/PMID:1?meshsort=zz")
    assert st == 400


# ---- abstract

def test_18_abstract_paragraphs():
    st, html = _page("/ui/abstract/PMID:1")
    assert st == 200
    assert "Line one." in html and "Line two." in html


def test_19_abstract_honest_empty():
    st, html = _page("/ui/abstract/PMID:2")
    assert st == 200 and "carries no abstract" in html


def test_20_abstract_sidecar_down_503():
    st, html = _page("/ui/abstract/PMID:3")
    assert st == 503 and "sidecar" in html


# ---- serial

def test_21_serial_record():
    st, html = _page("/ui/serial/1111-1111")
    assert st == 200
    assert "The Journal" in html and "The Later" in html
    assert "ISSN key conflicts" in html
    assert "Form conflicts" in html


def test_22_serial_404():
    st, _ = _page("/ui/serial/0000-0000")
    assert st == 404


# ---- about

def test_23_about_compliance_surface():
    st, html = _page("/ui/about")
    assert st == 200
    assert "Data derived from U.S. NLM products." in html
    assert "Refreshed on a schedule." in html


def test_24_about_renders_epoch_and_null():
    _, html = _page("/ui/about")
    assert "2026" in html  # 1798500000 -> a 2026 date
    assert "no successful refresh recorded yet" in html


# ---- static

def test_25_static_css_serves():
    st, body, ctype = ui.route_ui(["ui", "static", "style.css"], {}, "")
    assert st == 200 and b"MeshGraph ILS" in body
    assert "text/css" in ctype


def test_26_static_traversal_blocked():
    st, _, _ = ui.route_ui(
        ["ui", "static", "..", "ui.py"], {}, "")
    assert st == 404


def test_27_static_extension_gate():
    st, _, _ = ui.route_ui(["ui", "static", "readme.txt"], {}, "")
    assert st == 404


# ---- router

def test_28_unknown_404():
    st, _ = _page("/ui/nothing/here")
    assert st == 404


def test_29_everything_escaped_in_status():
    _, html = _page("/ui/citation/<img>")
    assert "<img>" not in html


# ---- the dual-import identity contract (found live Dec 28: the
# script-form service made ui bind a SHADOW serve module whose DB was
# None; JSON pages 200, UI pages 500. The cure: serve.py registers
# itself under "serve" at module load. These pin the contract.)

def test_30_serve_identity_no_shadow():
    # BINDING-FORM AGNOSTIC (hardened Dec 29 after the guest showed
    # the namespace form 'ils.opac.serve' vs the direct 'serve'
    # split in test contexts): compare by file, never by identity.
    _S = ui._srv
    assert _S.__name__ in ("serve", "ils.opac.serve"), _S.__name__
    assert _S.__file__.endswith("serve.py"), _S.__file__


def test_31_dual_import_guard_present():
    with open(os.path.join(OPAC_PATH, "serve.py"), encoding="utf-8") as f:
        src = f.read()
    assert 'sys.modules.setdefault("serve"' in src


# ------------------------------------------------- rehearsal main()

def main():
    RESULTS = {"pass": 0, "fail": 0}
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                RESULTS["pass"] += 1
                print("PASS %s" % name)
            except AssertionError as exc:
                RESULTS["fail"] += 1
                print("FAIL %s: %s" % (name, exc))
    print("\n%d passed, %d failed" % (RESULTS["pass"], RESULTS["fail"]))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
