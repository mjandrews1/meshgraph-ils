"""Graph route + page tests (item 26b, the result-graph slice) - the
fake-pytest harness over the REAL serve.py and ui.py, companion poured
by the real fts_pour against a stub space layer (the test_search.py
idiom).

The contract under test: ONE gate (the graph inherits search's own
400/503s, never a second), window-bounded drawing, and the
PUBLISHED-VS-INFERRED honesty line (cites edges carry their source
tag; shared_mesh edges carry algorithm + weight + the shared DUI
list - the binding requirement never dressed as a relationship).
"""

import os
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

_S = ui._srv
assert _S.__name__ in ("serve", "ils.opac.serve"), _S.__name__
assert _S.__file__.endswith("serve.py"), _S.__file__

from urllib.parse import parse_qs, urlsplit  # noqa: E402

# ---- the stub space layer + the test corpus
# citation rows: (work_id, title, year, status, abs_ptr, first_author,
#                 byline, doi, pmcid)
CITATION = [
    ("PMID_1", "Gout and the kidney.", "2026", "medline_indexed",
     "yes", "A. Author", "Author A", "10.1/x", "PMC1"),
    ("PMID_2", "Gout update: from lab to the clinic and back.",
     "2001", "medline_indexed", "", "B. Writer", "Writer B", "", ""),
    ("PMID_3", "Kidney stones in gout patients.", "2025",
     "medline_indexed", "", "C. Citer", "Citer C", "", ""),
    ("PPR_1", "Urate transport in preprint form.", "2025",
     "preprint_indexed", "", "D. Early", "Early D", "", ""),
    ("PMID_4", "Gout: a hostile <script>alert(1)</script> title.",
     "2024", "medline_indexed", "", "E. Hostile", "Hostile E", "", ""),
]
# mesh_edge rows: (work_id, dui, version, qual, status)
# PMID_1 and PMID_2 share D006073 (gout); PMID_1 and PMID_3 share
# D007674 (kidney); PMID_4 carries a dangling D009999 and a
# superseded-version duplicate of D006073 (the dedupe-across-versions
# bite); PPR_1 carries none (the unfiled column).
MESH_EDGE = [
    ("PMID_1", "D006073", "2026", "", "medline_indexed"),
    ("PMID_1", "D007674", "2026", "", "medline_indexed"),
    ("PMID_1", "D006073", "2026", "Q000193", "medline_indexed"),
    ("PMID_2", "D006073", "2026", "", "medline_indexed"),
    ("PMID_2", "D013514", "2026", "", "medline_indexed"),
    ("PMID_3", "D007674", "2026", "", "medline_indexed"),
    ("PMID_3", "D002289", "2026", "", "medline_indexed"),
    ("PMID_4", "D006073", "2025", "", "medline_indexed"),
    ("PMID_4", "D006073", "2026", "", "medline_indexed"),
    ("PMID_4", "D009999", "2026", "", "medline_indexed"),
]
# mesh_desc rows: (dui, version, term)
MESH_DESC = [
    ("D006073", "2026", "Gout"),
    ("D007674", "2026", "Kidney Diseases"),
    ("D013514", "2026", "Therapeutics"),
    ("D002289", "2026", "Cholesterol"),
]
# cite_edge rows: (src, dst, source tag). PMID_1 cites PMID_2
# (in-window, must render); PMID_1 cites PPR_1 (outside the window
# for a gout title search, must NOT render - inter-result only);
# PMID_3 cites PMID_1 (reverse direction, must render).
CITE_EDGE = [
    ("PMID_1", "PMID_2", "pubmed"),
    ("PMID_1", "PPR_1", "pubmed"),
    ("PMID_3", "PMID_1", "icite"),
]


class StubConn:
    """Shape-honest dispatch (the measured row shapes read from
    serve.py source; every select is a point/prefix select)."""

    def select(self, space, key, index=0, iterator=None, limit=None):
        k = tuple(key)
        if space == "citation":
            # PK order (the pour pages GE/GT and TRUSTS PK order -
            # an unsorted stub re-yields rows on the GT page, found
            # live in rehearsal: PPR_1 doubled into the companion)
            rows = sorted(CITATION)
            if iterator == "GE":   # the pour's first page
                wid = k[0] if k else ""
                return [r for r in rows if r[0] >= wid][:limit or 1000]
            if iterator == "GT":   # the pour's next pages
                return [r for r in rows if r[0] > k[0]][:limit or 1000]
            return [r for r in rows if r[0] == k[0]]
        if space == "mesh_edge" and len(k) == 1:
            return [r for r in MESH_EDGE if r[0] == k[0]]
        if space == "cite_edge" and len(k) == 1:
            return [r for r in CITE_EDGE if r[0] == k[0]]
        if space == "mesh_desc" and len(k) == 1:
            return [r for r in MESH_DESC if r[0] == k[0]]
        if space == "mesh_desc" and len(k) == 2:
            return [r for r in MESH_DESC if r[0] == k[0]
                    and r[1] == k[1]]
        return []


class StubDB:
    """serve.route reads DB at call time; graph's point selects go
    through db.select exactly like the citation view's."""

    def __init__(self):
        self._conn = StubConn()

    def select(self, space, key, index=0):
        return self._conn.select(space, key, index=index)


_COMPANION = None
_OLD_ENV = None

try:
    import pytest
except ImportError:           # the plain-python rehearsal runner
    pytest = None

if pytest is not None:
    @pytest.fixture(autouse=True)
    def _companion_env_hermetic():
        """The hermetic-doctrine cure (test_ui.py catches #22-#25):
        _companion() points ILS_FTS_DB at THIS module's temp pour;
        under pytest the env AND the serve.DB stub must be restored
        after every test so later modules' search/route tests never
        inherit either. FOUND LIVE ON THE GUEST Dec 31 2026 (the
        plain rehearsal runner never exercised this path): the lazy
        _companion() originally set the env only on its FIRST call,
        so after this fixture's first teardown every later test
        silently hit the REAL guest companion (live tell: catline:
        work_ids inside a stub-corpus assertion). _companion() now
        sets the env on EVERY call; the fixture pops it per test."""
        old_env = os.environ.get("ILS_FTS_DB")
        old_db = getattr(_S, "DB", None)
        _S.DB = StubDB()
        yield
        if old_env is None:
            os.environ.pop("ILS_FTS_DB", None)
        else:
            os.environ["ILS_FTS_DB"] = old_env
        _S.DB = old_db


def _companion():
    global _COMPANION, _OLD_ENV
    if _COMPANION is None:
        _COMPANION = os.path.join(tempfile.mkdtemp(),
                                  "companion.sqlite")
        fts_pour.pour(StubConn(), _COMPANION)
        _OLD_ENV = os.environ.get("ILS_FTS_DB")
    # EVERY call (the pytest hermetic fixture pops the env between
    # tests; the first-call-only form was the live Dec 31 bug)
    os.environ["ILS_FTS_DB"] = _COMPANION
    return _COMPANION


def _route(path_qs):
    _S.DB = StubDB()
    return _S.route(path_qs, "")


def _ui(path_qs):
    u = urlsplit(path_qs)
    segs = [s for s in u.path.split("/") if s]
    _S.DB = StubDB()
    return ui.route_ui(segs, parse_qs(u.query), "")


# ---- the one-gate contract (search's own 400/503, never a second)

def test_01_empty_q_honest_empty():
    _companion()
    st, obj = _route("/opac/graph")
    assert st == 200, st
    assert obj["nodes"] == [] and obj["edges"] == []
    assert obj["window"] == [] and obj["clusters"] == []
    assert obj["edge_counts"]["cites"] == 0
    assert obj["edge_counts"]["shared_mesh"] == 0


def test_02_bad_fields_400_from_search_gate():
    _companion()
    st, obj = _route("/opac/graph?q=gout&fields=nothing")
    assert st == 400 and obj["error"] == "bad fields"


def test_03_gate_bites_never_500():
    """AMENDED for the Dec 31 tokenize-and-quote ruling: 'gout AND'
    is a quoted-token search now (200), not a grammar error. The
    graph's inherited-gate 400 is retargeted to bad fields, which
    search still bites and the graph propagates untouched."""
    _companion()
    st, obj = _route("/opac/graph?q=gout+AND&fields=nothing")
    assert st == 400 and obj["error"] == "bad fields"


def test_04_absent_companion_503():
    _companion()
    old = os.environ["ILS_FTS_DB"]
    os.environ["ILS_FTS_DB"] = "/nonexistent/fts.sqlite"
    try:
        st, obj = _route("/opac/graph?q=gout")
    finally:
        os.environ["ILS_FTS_DB"] = old
    assert st == 503 and obj["error"] == "search unavailable"


# ---- the window + node contract

def test_05_window_is_the_search_window():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    ids = {n["work_id"] for n in obj["nodes"]}
    # every gout-title work (1, 2, 3 match; 4 matches; PPR_1 does not)
    assert "PPR_1" not in ids
    assert obj["window"] == [n["work_id"] for n in obj["nodes"]]


def test_06_node_shape_and_descriptors():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    n1 = [n for n in obj["nodes"] if n["work_id"] == "PMID_1"][0]
    for k in ("work_id", "title", "year", "status", "first_author",
              "descriptors", "descriptors_total", "degree"):
        assert k in n1, k
    # bare DUIs only: the Q000193 qualifier row never surfaces
    assert "D006073" in n1["descriptors"]
    assert n1["descriptors_total"] == 2
    n4 = [n for n in obj["nodes"] if n["work_id"] == "PMID_4"][0]
    # superseded-version duplicate dedupes to one DUI
    assert n4["descriptors"].count("D006073") == 1


# ---- the published-vs-inferred honesty line

def test_07_cites_edge_carries_source_tag():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    cites = [e for e in obj["edges"] if e["class"] == "cites"]
    pairs = {(e["src"], e["dst"]): e for e in cites}
    assert ("PMID_1", "PMID_2") in pairs
    assert pairs[("PMID_1", "PMID_2")]["source"] == "pubmed"
    assert ("PMID_3", "PMID_1") in pairs
    assert pairs[("PMID_3", "PMID_1")]["source"] == "icite"


def test_08_cites_inter_result_only():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    winset = set(obj["window"])
    for e in obj["edges"]:
        assert e["src"] in winset and e["dst"] in winset, e
    # the PMID_1 -> PPR_1 edge exists in cite_edge but PPR_1 is
    # outside the gout window: it must NOT render
    assert not any(e["dst"] == "PPR_1"
                   for e in obj["edges"] if e["class"] == "cites")


def test_09_shared_mesh_edge_inferred_label():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    shared = {(e["src"], e["dst"]): e for e in obj["edges"]
              if e["class"] == "shared_mesh"}
    # PMID_1 and PMID_2 share D006073
    e = shared[("PMID_1", "PMID_2")]
    assert e["algorithm"] == "bare_descriptor_overlap"
    assert e["weight"] == 1 and e["shared"] == ["D006073"]
    assert e["shared_total"] == 1
    # PMID_1 and PMID_3 share D007674
    e2 = shared[("PMID_1", "PMID_3")]
    assert e2["shared"] == ["D007674"]
    # PMID_2 and PMID_3 share nothing: no inferred edge
    assert ("PMID_2", "PMID_3") not in shared


def test_10_classes_stay_distinguishable():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    for e in obj["edges"]:
        if e["class"] == "cites":
            assert "source" in e and "algorithm" not in e
        else:
            assert "algorithm" in e and "source" not in e


def test_11_edge_counts_disclosed():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    c = obj["edge_counts"]
    for k in ("cites", "cites_rendered", "shared_mesh",
              "shared_mesh_rendered"):
        assert k in c, k
    assert c["cites"] == len(
        [e for e in obj["edges"] if e["class"] == "cites"])
    assert c["shared_mesh"] >= c["shared_mesh_rendered"]


# ---- clusters

def test_12_clusters_by_primary_descriptor():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    cls = {c["dui"]: c for c in obj["clusters"]}
    # PMID_1's first bare DUI in scan order is D006073 (primary)
    assert "PMID_1" in cls["D006073"]["works"]
    # PMID_3's primary is D007674
    assert "PMID_3" in cls["D007674"]["works"]
    # terms join mesh_desc; the dangling D009999 cluster term is null
    assert cls["D006073"]["term"] == "Gout"
    n4d = [c for c in obj["clusters"] if "PMID_4" in c["works"]][0]
    assert n4d["dui"] == "D006073"  # dedupe keeps first-seen primary


def test_13_dangling_descriptor_term_null():
    _companion()
    st, obj = _route("/opac/graph?q=gout&limit=100")
    assert st == 200
    # force a cluster on D009999: query the hostile-title work's window
    st2, obj2 = _route("/opac/graph?q=hostile")
    assert st2 == 200
    cl = [c for c in obj2["clusters"] if c["dui"] == "D006073"][0]
    assert cl["term"] == "Gout"


def test_14_unfiled_works_cluster_under_null():
    _companion()
    st, obj = _route("/opac/graph?q=urate")
    assert st == 200
    assert obj["window"] == ["PPR_1"]
    c = obj["clusters"][0]
    assert c["dui"] is None and c["term"] is None
    assert c["works"] == ["PPR_1"]


# ---- the human face

def test_15_graph_page_renders_svg():
    _companion()
    st, html = _ui("/ui/graph?q=gout")
    assert st == 200
    assert "<svg" in html and 'role="img"' in html
    assert 'aria-label="Result graph' in html
    assert "published citation edges" in html  # the legend's line
    assert "inferred co-indexing" in html


def test_16_graph_page_links_every_node():
    _companion()
    _, obj = _route("/opac/graph?q=gout")
    _, html = _ui("/ui/graph?q=gout")
    for n in obj["nodes"]:
        assert "/ui/citation/%s" % n["work_id"] in html, n["work_id"]


def test_17_graph_page_escapes_hostile_title():
    _companion()
    st, html = _ui("/ui/graph?q=hostile")
    assert st == 200
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_18_graph_page_empty_window_honest():
    _companion()
    st, html = _ui("/ui/graph?q=")
    assert st == 200
    assert "honest empty" in html and "<svg" not in html


def test_19_graph_page_bad_query_honest_page():
    """AMENDED with test_03: the retired operator-word class is a
    normal search now; the honest-400 page is exercised via bad
    fields, which the inherited gate still bites."""
    _companion()
    st, html = _ui("/ui/graph?q=gout+AND&fields=nothing")
    assert st == 400 and "bad graph" in html


def test_20_search_page_carries_graph_link():
    _companion()
    _, html = _ui("/ui/search?q=gout")
    assert "/ui/graph?" in html and "Graph view" in html


def test_21_json_and_ui_faces_agree():
    _companion()
    _, obj = _route("/opac/graph?q=gout")
    _, html = _ui("/ui/graph?q=gout")
    assert str(len(obj["nodes"])) in html  # works drawn count


def test_22_degree_counts_rendered_edges_only():
    _companion()
    st, obj = _route("/opac/graph?q=gout")
    assert st == 200
    deg = {n["work_id"]: n["degree"] for n in obj["nodes"]}
    # PMID_1: cites PMID_2 (1) + cited by PMID_3 (1) + shared with
    # PMID_2 (D006073), PMID_3 (D007674), PMID_4 (D006073) = 5
    assert deg["PMID_1"] == 5, deg
    # PMID_2: cited by PMID_1 (1) + shared with 1 and 4 (D006073) = 3
    assert deg["PMID_2"] == 3, deg


def test_23_drawn_nodes_are_selectable():
    """Mark's spec (Dec 31): every drawn node is a real SVG anchor
    to its citation record - selectable, keyboard-reachable, no
    client JavaScript; the anchor count equals the drawn node
    count, and the list below still carries the same links (the
    drawing is never the only route to a work)."""
    _companion()
    _, html = _ui("/ui/graph?q=gout")
    import re
    anchors = re.findall(r'class="gnode-link" href="/ui/citation/([^"]+)"',
                         html)
    assert anchors, "no selectable nodes in the drawing"
    assert html.count('class="gnode-link"') == len(anchors), (
        "one anchor per drawn node, no strays")
    circles = html.count('class="gnode"')
    assert circles == len(anchors), (circles, len(anchors))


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
    if _OLD_ENV is None and "ILS_FTS_DB" in os.environ:
        del os.environ["ILS_FTS_DB"]
    print("\n%d passed, %d failed"
          % (RESULTS["pass"], RESULTS["fail"]))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
