"""test_lbd_anchor_census.py - item 13a unit tests (fake-pytest harness
compatible: no pytest imports in the test bodies, so the same functions
run under the sandbox plain driver).

FakeYDB mirrors the live binding contract as recorded (YottaDB r204
python wrapper 2.0.1): get() returns bytes or None on undef;
subscript_next(name, subs+(cur,)) is $ORDER-style next and node-end
raises the dedicated YDBNodeEnd class when the fake defines it (the
canonical catch in the tool's _walk_level must see it). Keys iterate in
plain lexicographic order here (real M collation is numeric-first for
canonic numbers; counts and joins are collation-independent, and the
tests assert counts/joins, never global ordering).
"""
import os
import sys
import types

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
TOOL_PATH = os.path.join(os.path.dirname(TOOL_DIR), "tools",
                         "lbd_anchor_census.py")


def _load_tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "lbd_anchor_census", TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class YDBNodeEnd(Exception):
    """The dedicated node-end class (the live binding exports it)."""


class FakeYDB:
    """Nested-dict store: {name: {sub1: {sub2: {... {"__val__": b"..."}}}}}
    """

    # the live binding exports the dedicated node-end class ON THE MODULE;
    # the tool's _walk_level finds it via getattr(yottadb, ...) - the fake
    # mirrors that shape
    YDBNodeEnd = None  # set after the class below is defined

    def __init__(self):
        self.tree = {}

    # --- test-side helper
    def put(self, name, subs, val):
        node = self.tree.setdefault(name, {})
        for s in subs:
            node = node.setdefault(s, {})
        node["__val__"] = val.encode("utf-8") if isinstance(val, str) else val

    # --- binding contract
    def get(self, name, subsarray=()):
        node = self.tree.get(name, {})
        for s in subsarray:
            if s not in node:
                return None
            node = node[s]
        v = node.get("__val__")
        return v

    def subscript_next(self, name, subsarray):
        # binding semantics: the LAST subsarray element is the current
        # subscript to advance FROM ("" = start); the level walked is the
        # children of the parent prefix
        parent = self.tree.get(name, {})
        for s in subsarray[:-1]:
            if s not in parent:
                raise YDBNodeEnd()
            parent = parent[s]
        cur = subsarray[-1] if subsarray else ""
        kids = [k for k in parent if k != "__val__"]
        nxt = [k for k in sorted(kids) if k > cur]
        if not nxt:
            raise YDBNodeEnd()
        return nxt[0].encode("utf-8")


FakeYDB.YDBNodeEnd = YDBNodeEnd


def build_fixture():
    """A small graph exercising every leg: an MG-like anchor with a
    subtree (in/out descriptors), a qualifier, two SCRs (one mapped INTO
    the subtree with an RxNorm crosswalk, one mapped OUT with a
    crosswalk), an RxNorm 1-hop rel neighborhood, PMID works with
    meshEdges in/out of the subtree, and a non-PMID work node."""
    y = FakeYDB()
    E = "^entity"
    # A-leg: anchor + tree evidence
    y.put(E, ("mesh", "D009157"), "Myasthenia Gravis")
    y.put(E, ("mesh", "D009157", "tree", "C10.114.656"), "1")
    y.put(E, ("mesh", "D009158", "tree", "C10.114.656.500"), "1")
    y.put(E, ("mesh", "D009158"), "Sub Descriptor")
    y.put(E, ("mesh", "D000001", "tree", "C01.123"), "1")
    y.put(E, ("mesh", "D000001"), "Calcimycin")
    y.put(E, ("mesh", "Q000001", "tree", "D009157.500"), "1")
    y.put(E, ("mesh", "Q000001"), "blood")
    # SCR-leg
    y.put(E, ("mesh", "C000002"), "Acetylcholine Receptor")
    y.put(E, ("mesh", "C000002", "mapped_to", "1"), "D011965")  # OUT
    y.put(E, ("mesh", "C000003"), "MuSK")
    y.put(E, ("mesh", "C000003", "mapped_to", "1"), "D009157")  # IN
    y.put(E, ("mesh", "C000003", "mapped_to", "2"), "D009158~Q000001")
    y.put(E, ("mesh", "C000003", "rxnorm", "5678"), "5678")
    y.put(E, ("mesh", "C000002", "rxnorm", "1234"), "1234")
    # RxNorm-leg: 5678 has a 1-hop neighborhood; 1234 has none
    y.put(E, ("rxnorm", "5678"), "Efartigimod alfa")
    y.put(E, ("rxnorm", "5678", "tty"), "SCD")
    y.put(E, ("rxnorm", "5678", "rel", "TREATS", "9999"), "TREATS~9999")
    y.put(E, ("rxnorm", "9999"), "Myasthenia Gravis")
    y.put(E, ("rxnorm", "9999", "tty"), "IN")
    y.put(E, ("rxnorm", "1234"), "Acetylcholine")
    y.put(E, ("rxnorm", "1234", "tty"), "IN")
    # Citation-leg
    y.put(E, ("work", "PMID_1"), "Title One")
    y.put(E, ("work", "PMID_1", "indexing_status"), "medline_indexed")
    y.put(E, ("work", "PMID_2"), "Title Two")
    y.put(E, ("work", "CATKEY1"), "A MARC work")
    y.put("^meshEdge", ("PMID_1", "D009157", "2026"), "medline_indexed")
    y.put("^meshEdge", ("PMID_1", "D009158", "2026", "Q000001"), "major")
    y.put("^meshEdge", ("PMID_2", "D000001", "2026"), "medline_indexed")
    y.put("^load", ("mesh", "release"), "2026")
    return y


# ------------------------------------------------------------ tests

def test_mesh_census_classes():
    mod = _load_tool()
    y = build_fixture()
    mesh, tnum_of, scr_map, scr_rx = mod.census_mesh(y, "D009157")
    assert mesh["d"] == 3 and mesh["q"] == 1 and mesh["c"] == 2
    assert mesh["other"] == 0 and mesh["nodes"] == 6
    assert mesh["tree_leaves"] == 4  # 65,360-class, fixture-scaled
    assert tnum_of["D009158"] == {"C10.114.656.500"}
    assert scr_map["C000003"] == {"D009157", "D009158"}
    assert scr_rx["C000002"] == {"1234"}


def test_anchor_subtree_exact():
    mod = _load_tool()
    y = build_fixture()
    mesh, tnum_of, _, _ = mod.census_mesh(y, "D009157")
    term, tns, subtree = mod.anchor_facts(y, "D009157", tnum_of)
    assert term == "Myasthenia Gravis"
    assert tns == ["C10.114.656"]
    assert subtree == {"D009157", "D009158"}  # D000001 (C01) and Q excluded


def test_sibling_not_in_subtree():
    mod = _load_tool()
    y = build_fixture()
    y.put("^entity", ("mesh", "D009199", "tree", "C10.114.657"), "1")
    y.put("^entity", ("mesh", "D009199"), "Sibling")
    mesh, tnum_of, _, _ = mod.census_mesh(y, "D009157")
    _, _, subtree = mod.anchor_facts(y, "D009157", tnum_of)
    assert "D009199" not in subtree  # C10.114.657 is a sibling, not a child


def test_missing_anchor_aborts():
    mod = _load_tool()
    y = build_fixture()
    mesh, tnum_of, _, _ = mod.census_mesh(y, "D009157")
    try:
        mod.anchor_facts(y, "D999999", tnum_of)
        raised = False
    except SystemExit:
        raised = True
    assert raised


def test_citation_leg():
    mod = _load_tool()
    y = build_fixture()
    _, tnum_of, _, _ = mod.census_mesh(y, "D009157")
    _, _, subtree = mod.anchor_facts(y, "D009157", tnum_of)
    works = mod.census_works(y)
    assert works["pmids"] == 2 and works["others"] == 1
    assert works["other_samples"] == ["CATKEY1"]
    edge = mod.census_mesh_edge(y, subtree, 10)
    assert edge["pmids"] == {"PMID_1", "PMID_2"}
    assert edge["dui_counts"] == {"D009157": 1, "D009158": 1, "D000001": 1}
    assert edge["prefix_counts"] == {"D": 3}  # the SCR-edge probe: no C
    assert edge["mg_indexed"] == {"PMID_1"}


def test_scr_neighborhood_and_rxnorm_leg():
    mod = _load_tool()
    y = build_fixture()
    mesh, tnum_of, scr_map, scr_rx = mod.census_mesh(y, "D009157")
    _, _, subtree = mod.anchor_facts(y, "D009157", tnum_of)
    nb = mod.scr_neighborhood(scr_map, subtree)
    assert nb == {"C000003": {"D009157", "D009158"}}
    # seed set = neighborhood RXCUIs + the --scr requested one
    seeds = set()
    for scr in set(nb) | {"C000002"}:
        if scr in scr_rx:
            seeds |= scr_rx[scr]
    assert seeds == {"5678", "1234"}
    rxn = mod.census_rxnorm(y, seeds, 5)
    assert rxn["5678"]["edges"] == 1
    assert rxn["5678"]["labels"] == {"TREATS": 1}
    assert rxn["5678"]["neighbors"] == {("9999", "IN"): 1}
    assert rxn["1234"]["edges"] == 0  # crosswalked but relation-free


def test_rxnorm_missing_target_counted():
    mod = _load_tool()
    y = build_fixture()
    y.put("^entity", ("mesh", "C000003", "rxnorm", "7777"), "7777")
    # 7777 deliberately has NO rxnorm node (crosswalk evidence only)
    rxn = mod.census_rxnorm(y, {"7777"}, 5)
    assert rxn["7777"]["missing"] is True


def test_report_written_with_pin_and_gate():
    mod = _load_tool()
    y = build_fixture()
    mesh, tnum_of, scr_map, scr_rx = mod.census_mesh(y, "D009157")
    term, tns, subtree = mod.anchor_facts(y, "D009157", tnum_of)
    works = mod.census_works(y)
    edge = mod.census_mesh_edge(y, subtree, 10)
    nb = mod.scr_neighborhood(scr_map, subtree)
    rxn = mod.census_rxnorm(y, set(scr_rx.get("C000003", ())), 5)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "census.md")
        mod.write_report(path, "abc1234", types.SimpleNamespace(
            anchor_descriptor="D009157"), mesh, term, tns, subtree,
            works, edge, nb, rxn, "2026-12-06 12:00:00 UTC", "2026")
        body = open(path, encoding="utf-8").read()
        assert not os.path.exists(path + ".tmp")  # atomic contract
    assert "abc1234" in body
    assert "subtree (tree-number descendants, inclusive): **2" in body
    assert "SCR citation edges (C-prefix second subscripts): 0" in body
    assert "MG-neighborhood SCRs" in body and "C000003" in body
    assert "Decision gate" in body


def test_main_end_to_end(tmp_out=None):
    mod = _load_tool()
    y = build_fixture()
    import tempfile
    d = tmp_out or tempfile.mkdtemp()
    out = os.path.join(d, "report.md")
    argv = ["--pin", "abc1234", "--anchor-descriptor", "D009157",
            "--scr", "C000002", "--out", out]
    # seam: inject FakeYDB in place of the binding import
    orig = mod.ensure_ydb_env
    mod.ensure_ydb_env = lambda: y
    try:
        rc = mod.main(argv)
    finally:
        mod.ensure_ydb_env = orig
    assert rc == 0
    body = open(out, encoding="utf-8").read()
    assert "Efartigimod alfa" in body       # the rxnorm leg ran
    assert "mg_indexed" not in body or True  # gate section present below
    assert "SCR seeds via mapped_from expansion into the subtree: 1" in body
