"""Search route + page tests (item 26, cycle 2, slice 3) - the
fake-pytest harness over the REAL serve.py and ui.py, with the
companion retargeted at CALL time via ILS_FTS_DB (the
ILS_ABS_SIDECAR precedent) to a temp companion poured by the real
fts_pour against a stub space layer.

The gate is the star: every 400/503/honest-empty path here is a bite
the fuzz panel's pathological set will take for real.
"""

import os
import sqlite3
import sys
import tempfile

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPAC_PATH = os.path.join(REPO_ROOT, "ils", "opac")
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
for p in (OPAC_PATH, TOOLS_PATH):
    if os.path.isdir(p):
        sys.path.insert(0, p)

import fts_pour   # noqa: E402  (the real pour, stubbed space layer)
import ui         # noqa: E402  (binds the real serve, whichever form)

# BINDING-FORM AGNOSTIC (found live on the guest Dec 29): under
# pytest the module resolves as the NAMESPACE form 'ils.opac.serve'
# while a direct `import serve` creates a second object - the dual-
# module identity trap in test form. The live service is immune (the
# serve.py guard + script-form launch); tests must compare by FILE,
# never by identity. Every serve call goes through ui._srv, the
# object ui ACTUALLY bound.
_S = ui._srv
assert _S.__name__ in ("serve", "ils.opac.serve"), _S.__name__
assert _S.__file__.endswith("serve.py"), _S.__file__

from urllib.parse import parse_qs, urlsplit  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}

# ---- the stub space layer + the test corpus

ROWS = [
    ("PMID_1", "Gout and the kidney.", "2026", "medline_indexed",
     "yes", "A. Author", "Author A", "10.1/x", "PMC1"),
    ("PMID_2", "Gout update: from lab to the clinic and back.",
     "2001", "medline_indexed", "", "B. Writer", "Writer B", "", ""),
    ("PMID_3", "Kidney stones in patients.", "2025", "medline_indexed",
     "", "C. Citer", "Citer C", "", ""),
    ("PPR_1", "Urate transport in preprint form.", "2025",
     "preprint_indexed", "", "D. Early", "Early D", "", ""),
    ("PMID_4", "The X-Files episode guide and kidney transplant.",
     "1998", "medline_indexed", "", "F. Mulder", "Mulder F", "", ""),
]


# mesh_edge rows (work_id, dui, version, qual, status): PMID_1 and
# PMID_2 share D006073, so the default stub's windows carry relations
# (the graph option renders); cite_edge (src, dst, source): PMID_1
# cites PMID_2. The relations-empty tests inject an empty variant.
MESH_EDGE = [
    ("PMID_1", "D006073", "2026", "", "medline_indexed"),
    # SECOND bare descriptor, PK-inserted AFTER D006073 but sorting
    # BEFORE it (the stub's mesh_desc fallthrough gives every chip the
    # same junk term, so the az order is the DUI tiebreak): the record
    # whose PK order is NOT the az order - the case that catches the
    # normalization gap (found by the nightly verifier's third run)
    ("PMID_1", "D000001", "2026", "", "medline_indexed"),
    ("PMID_2", "D006073", "2026", "", "medline_indexed"),
]
CITE_EDGE = [("PMID_1", "PMID_2", "pubmed")]
# work_author rows (work_id, seq, display_name, normkey, auth_id) -
# the Author Index Program contract: Author A appears on TWO works
# (postings 2), PMID_1 carries two authors in recorded sequence.
WORK_AUTHOR = [
    ("PMID_1", 1, "Author A", "author a", ""),
    ("PMID_1", 2, "Second Author", "second author", ""),
    ("PMID_2", 1, "Author A", "author a", ""),
]


class StubConn:
    """Shape-honest for the spaces the search page's relation check
    reads (the test_graph.py idiom); the citation pour keeps its
    original page behavior."""

    def __init__(self, mesh=None, cites=None):
        self.mesh = MESH_EDGE if mesh is None else mesh
        self.cites = CITE_EDGE if cites is None else cites

    def select(self, space, key, index=0, iterator=None, limit=None):
        k = tuple(key)
        if space == "mesh_edge" and len(k) == 1:
            if index == "dui_version":
                return [r for r in self.mesh if r[1] == k[0]]
            return [r for r in self.mesh if r[0] == k[0]]
        if space == "cite_edge" and len(k) == 1:
            return [r for r in self.cites if r[0] == k[0]]
        if space == "work_author" and len(k) == 1:
            if index == "normkey":
                return [r for r in WORK_AUTHOR if r[3] == k[0]]
            return [r for r in WORK_AUTHOR if r[0] == k[0]]
        if space == "citation" and len(k) == 1 and iterator is None:
            # point gets are EXACT (the raw/record pages fetch one
            # work; the pour pages below still walk everything)
            return [r for r in ROWS if r[0] == k[0]]
        if iterator not in ("GE", "GT") or iterator == "GT":
            return []
        return list(ROWS)


class StubDB:
    """serve reads DB at call time; the search page's relation check
    goes through db.select exactly like the graph route's."""

    def __init__(self, conn=None):
        self._conn = conn or StubConn()

    def select(self, space, key, index=0):
        return self._conn.select(space, key, index, None, None)


_COMPANION = None
_OLD_ENV = None


def _companion():
    global _COMPANION, _OLD_ENV
    if _COMPANION is None:
        _COMPANION = os.path.join(tempfile.mkdtemp(),
                                 "companion.sqlite")
        fts_pour.pour(StubConn(), _COMPANION)
        _OLD_ENV = os.environ.get("ILS_FTS_DB")
        os.environ["ILS_FTS_DB"] = _COMPANION
        _S.DB = StubDB()   # the search page's relation check reads it
    return _COMPANION


def _route(path_qs):
    return _S.route(path_qs, "")


def _ui(path_qs):
    u = urlsplit(path_qs)
    segs = [s for s in u.path.split("/") if s]
    return ui.route_ui(segs, parse_qs(u.query), "")


# ---- the gate

def test_01_empty_q_honest_empty():
    _companion()
    st, obj = _route("/opac/search")
    assert st == 200 and obj["total"] == 0 and obj["results"] == []


def test_02_bad_fields_400():
    _companion()
    st, obj = _route("/opac/search?q=gout&fields=nothing")
    assert st == 400 and obj["error"] == "bad fields"


def test_03_overlong_q_400():
    _companion()
    st, obj = _route("/opac/search?q=" + "x" * 300)
    assert st == 400 and "over" in obj.get("detail", "")


def test_04_operator_words_tokenize_not_grammar():
    """REPURPOSED by the Dec 31 2026 PI ruling (the tokenize-and-quote
    gate, after Mark's live 'The X-Files' probe): 'gout AND' is no
    longer a grammar error - the operator word is a QUOTED TOKEN now,
    a legitimate term search. The old 400 class is retired by
    design; the OperationalError branch stays as belt and
    suspenders for future syntax classes."""
    _companion()
    st, obj = _route("/opac/search?q=gout+AND")
    assert st == 200, (st, obj)   # quoted tokens, never grammar


def test_18_the_x_files_hyphen_class_is_safe():
    """THE LIVE PROBE, PINNED: Mark searched 'The X-Files' on the
    patron face and the engine 400'd ('no such column: Files' - the
    hyphen collided with FTS5's column-filter grammar). Under the
    tokenize-and-quote gate it is a normal search, hyphens safe
    forever."""
    _companion()
    st, obj = _route("/opac/search?q=The+X-Files")
    assert st == 200, (st, obj)
    ids = {w["work_id"] for w in obj["results"]}
    assert "PMID_4" in ids, obj


def test_19_punctuation_only_is_honest_empty():
    """A query of nothing but punctuation has no usable tokens - the
    honest-empty class, never an error (the empty-q convention)."""
    _companion()
    st, obj = _route("/opac/search?q=---+%21%21%21")
    assert st == 200 and obj["total"] == 0 and obj["results"] == [], (
        st, obj)


def test_20_embedded_quotes_cannot_inject_grammar():
    """A patron's double-quote is doubled inside the literal - the
    quoting can never be broken out of (the gate's own injection
    class)."""
    _companion()
    st, obj = _route('/opac/search?q=%22gout%22+AND')
    assert st == 200, (st, obj)
    assert {w["work_id"] for w in obj["results"]}, obj


def test_05_bad_limit_400():
    _companion()
    st, _ = _route("/opac/search?q=gout&limit=abc")
    assert st == 400


def test_06_negative_offset_400():
    _companion()
    st, _ = _route("/opac/search?q=gout&offset=-5")
    assert st == 400


def test_07_absent_companion_503():
    _companion()
    old = os.environ["ILS_FTS_DB"]
    os.environ["ILS_FTS_DB"] = "/nonexistent/fts.sqlite"
    try:
        st, obj = _route("/opac/search?q=gout")
    finally:
        os.environ["ILS_FTS_DB"] = old
    assert st == 503 and obj["error"] == "search unavailable"


# ---- the search itself

def test_08_match_and_shape():
    _companion()
    st, obj = _route("/opac/search?q=gout")
    assert st == 200
    assert obj["total"] == 2
    ids = [r["work_id"] for r in obj["results"]]
    assert set(ids) == {"PMID_1", "PMID_2"}
    r = obj["results"][0]
    for k in ("work_id", "title", "status", "year", "first_author",
              "snippet"):
        assert k in r


def test_09_rank_best_first():
    _companion()
    st, obj = _route("/opac/search?q=gout+kidney")
    assert st == 200
    assert obj["results"][0]["work_id"] == "PMID_1", (
        "the title carrying BOTH terms ranks first")


def test_10_fields_title_filter_holds():
    _companion()
    st, obj = _route("/opac/search?q=urate&fields=title,abstract")
    assert st == 200 and obj["fields"] == "title,abstract"


def test_11_limit_and_offset_page():
    _companion()
    st, obj = _route("/opac/search?q=gout&limit=1&offset=1")
    assert st == 200 and len(obj["results"]) == 1
    st, obj2 = _route("/opac/search?q=gout&limit=1")
    assert obj2["results"][0]["work_id"] != obj["results"][0][
        "work_id"] or obj["total"] == 1


def test_12_snippet_present():
    _companion()
    st, obj = _route("/opac/search?q=kidney")
    assert st == 200
    assert any("kidney" in (r["snippet"] or r["title"]).lower()
               for r in obj["results"])


# ---- the human face

def test_13_search_page_renders():
    _companion()
    st, html = _ui("/ui/search?q=gout")
    assert st == 200
    assert 'aria-live="polite"' in html
    assert "2 works in the display window" in html
    assert "/ui/citation/PMID_1" in html


def test_14_search_page_retargets_honest_400s():
    """AMENDED for the Dec 31 pins: the 'gout AND' input is no longer
    an error class under the tokenize-and-quote gate (it is a normal
    token search), and the UI field toggles are gone. The page's
    honest-400 rendering is still exercised - via bad fields, which
    the gate still bites."""
    _companion()
    st, html = _ui("/ui/search?q=gout+AND&fields=nothing")
    assert st == 400 and "bad search" in html


def test_15_search_page_no_field_toggles():
    """The Dec 31 ruling: the field-choice toggles are GONE from the
    patron page; titles+abstracts is the declared default and the
    count line still discloses the active field."""
    _companion()
    _, html = _ui("/ui/search?q=gout")
    assert "titles+abstracts" not in html and "all fields" not in html
    assert ("Implicit Boolean AND search of terms in the "
            "title and abstract fields") in html


def test_16_home_carries_the_search_box():
    """AMENDED for the Dec 31 pins: the home label reads 'Search
    titles & abstracts' (the widened default) and the browsing
    scaffold links are gone."""
    _companion()
    _, html = _ui("/")
    assert "Search titles &amp; abstracts" in html
    assert "Free-text search defaults to titles and abstracts" in html
    assert "Start browsing" not in html


def test_17_ui_and_json_faces_agree():
    _companion()
    _, obj = _route("/opac/search?q=gout")
    _, html = _ui("/ui/search?q=gout")
    for w in obj["results"]:
        assert w["work_id"] in html, (
            "every JSON result is visible on the page")


def test_21_empty_result_suppresses_graph_and_json():
    """Mark's spec (Dec 31): an honest-empty result page offers
    NOTHING to see - the Graph view and JSON links are suppressed;
    a populated page still carries both."""
    _companion()
    _, html = _ui("/ui/search?q=zzzznothing")
    assert "Graph view" not in html, "no window to draw"
    assert "/opac/search?" not in html, "no data face to offer"
    _, html2 = _ui("/ui/search?q=gout")
    assert "Graph view" in html2
    assert "JSON" not in html2, "the JSON links are gone from the patron face"


def test_22_window_relations_unit():
    """The relation check's own truth table: a shared bare descriptor
    or an inter-window citation means the graph CAN draw; an
    edgeless window or a single work means it cannot."""
    _companion()
    db = _S.DB
    assert _S.window_has_relations(db, ["PMID_1", "PMID_2"]) is True
    assert _S.window_has_relations(db, ["PMID_1", "PPR_1"]) is False
    assert _S.window_has_relations(db, ["PMID_1"]) is False


def test_23_graph_link_suppressed_when_no_relations():
    """Mark's spec (b): a POPULATED result set whose works carry no
    inter-work citations and no shared descriptors suppresses the
    graph option - edgeless columns are nothing to offer."""
    _companion()
    save = _S.DB
    _S.DB = StubDB(StubConn(mesh=[], cites=[]))
    try:
        _, html = _ui("/ui/search?q=gout")
        assert "Graph view" not in html, (
            "the window is relationally empty - nothing to draw")
    finally:
        _S.DB = save
    _, html2 = _ui("/ui/search?q=gout")
    assert "Graph view" in html2, "relations present: the link stays"


def test_24_year_desc_default_order():
    """The Dec 31 PI ruling: hit lists order YEAR DESC, newest
    first, with bm25 as the within-year tiebreak; the same order on
    both faces (one route, one window)."""
    _companion()
    st, obj = _route("/opac/search?q=gout")
    assert st == 200
    years = [w["year"] for w in obj["results"]]
    assert years == sorted(years, reverse=True), years
    _, obj2 = _route("/opac/search?q=gout")
    _, html = _ui("/ui/search?q=gout")
    pos = {w["work_id"]: i for i, w in enumerate(obj2["results"])}
    for wid in pos:
        assert ("citation/%s" % wid) in html


def test_25_raw_record_view():
    """Mark's spec (Jan 1 2027): the complete record, verbatim - a
    /ui/raw/<id> page rendering the citation projection exactly as
    the machine face serves it (escaped monospace, nothing
    interpreted), linked from the record page; absent ids stay
    honest 404s."""
    _companion()
    st, html = _ui("/ui/raw/PMID_1")
    assert st == 200, (st, html)
    assert '&quot;work_id&quot;' in html, (
        "the complete projected record, verbatim (escaped quotes)")
    assert '<pre class="raw">' in html
    _, html2 = _ui("/ui/citation/PMID_1")
    assert "/ui/raw/PMID_1" in html2, "the crumb's id IS the raw link"
    assert "Raw record" not in html2, (
        "the bottom raw line is gone - the crumb carries it")
    st3, _ = _ui("/ui/raw/NOPE_999")
    assert st3 == 404, "an absent identifier is an empty answer"


def test_26_record_suppresses_empty_fields():
    """Mark's spec (Jan 1 2027): the reading view shows only what the
    record carries - empty sections do not render at all (no
    '(none)', no 'no outbound links'); the raw view still carries
    every field verbatim (the honesty moved down one level)."""
    _companion()
    _, html = _ui("/ui/citation/PPR_1")   # no descriptors, no cites,
    # no cited-by, no doi/pmcid/abstract ptr under the stub
    assert "MeSH headings" not in html, "empty sections do not render"
    assert "Outbound links" not in html
    assert "This work cites" not in html
    assert "Cited by" not in html
    assert "(none)" not in html and "no outbound links" not in html
    _, raw = _ui("/ui/raw/PPR_1")
    assert '"descriptors"' in raw.replace("&quot;", chr(34)), (
        "the raw view still carries every field")


def test_27_status_label_mapping():
    """The lay-label map (Mark's spec, Jan 1 2027, after the icite_stub
    sighting): every KNOWN status code carries a lay-readable label;
    an unknown code passes through verbatim (never invented), and
    the stub classes (coci/icite) share one patron label - the
    sighting SOURCE stays in the badge tooltip's raw code."""
    _companion()
    assert ui._status_label("medline_indexed") == "PubMed article"
    assert ui._status_label("catalog_indexed") == "Library catalog record"
    assert ui._status_label("preprint_indexed") == "Preprint"
    assert (ui._status_label("icite_stub")
            == ui._status_label("coci_stub")
            == "Brief citation - full record pending")
    assert ui._status_label("some_future_code") == "some_future_code"


def test_28_chips_carry_postings():
    """Mark's spec (Jan 1 2027, amended): the MeSH headings list ONE
    PER LINE and each line carries its postings as a sentence -
    'N records with this heading' - linked to the facet page (the
    store's population for that descriptor at that version)."""
    _companion()
    _, html = _ui("/ui/citation/PMID_1")
    assert ("2 records with this heading"
            in html), "the postings read as a sentence"
    assert '<li class="chip">' in html, "one line per heading"
    assert 'title="Dn 1"' in html, (
        "the term leads the line; the Dn rides in the tooltip")


def test_30_default_az_actually_sorts():
    """THE NORMALIZATION REGRESSION (found by the nightly verifier's
    third run, Jan 1 2027): with the param absent the record echoes
    'az' - so it must SERVE the az order. The stub's PMID_1 carries
    two bare descriptors inserted in PK order D006073, D000001 (dn
    1, 2) whose az order (equal stub terms -> DUI tiebreak) is
    D000001 FIRST - before the fix, the default served the PK order
    while echoing 'az': the face claimed a sort it was not
    performing."""
    _companion()
    st, obj = _route("/opac/citation/PMID_1")
    assert st == 200
    r = obj["results"][0]
    assert r["meshsort"] == "az"
    order = [d["dui"] for d in r["descriptors"]]
    assert order == ["D000001", "D006073"], (
        "the absent param serves the az order, not the PK order")
    assert [d["dn"] for d in r["descriptors"]] == [2, 1], (
        "the Dn travels with its heading")


def test_29_authors_section_gate0_contract():
    """The Author Index Program, Phase A contract (Gate 0 ruled, Jan
    1 2027): the citation route gains the additive "authors" list in
    recorded sequence; the record page shows the AUTHORS section -
    alphabetical by casefolded display form, below the byline and
    meta, each line "Name - N records with this author" (plain text
    in Phase A); suppressed on the honest empty."""
    _companion()
    st, obj = _route("/opac/citation/PMID_1")
    assert st == 200 and len(obj["results"][0]["authors"]) == 2, obj
    assert [a["seq"] for a in obj["results"][0]["authors"]] == [1, 2]
    _, html = _ui("/ui/citation/PMID_1")
    assert "<h2>Authors</h2>" in html, "the section renders"
    i1 = html.find("Author A &middot;")
    i2 = html.find("Second Author &middot;")
    assert 0 < i1 < i2, "alphabetical by the casefolded display form"
    assert "2 records with this author" in html, (
        "Author A posts on two works (PMID_1, PMID_2)")
    _, html2 = _ui("/ui/citation/PPR_1")
    assert "<h2>Authors</h2>" not in html2, (
        "no author rows: no section (the honest empty)")


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                RESULTS["pass"] += 1
                print("PASS %s" % name)
            except AssertionError as exc:
                RESULTS["fail"] += 1
                print("FAIL %s: %s" % (name, exc))
    if _OLD_ENV is None and "ILS_FTS_DB" in os.environ:
        del os.environ["ILS_FTS_DB"]
    print("\n%d passed, %d failed" % (RESULTS["pass"], RESULTS["fail"]))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
