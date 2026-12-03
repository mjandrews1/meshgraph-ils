"""test_marc_loader.py - parse-contract tests for the CatLine/SerLine loader.

The fixture is REAL MARCXML carved byte-exact from live NLM lease files
(Dec 1 2026: serfilebase.2026, catplusbase1of4.2026, and the
serfile.20261101 monthly; see the fixture header for provenance), not a
hand-typed imitation. It encodes the live-census facts this slice is
built on: the $a!=$l ISSN redirect, the $a-only and no-022 serials, the
Serfile/CatfilePlus 001 overlap (0402304, first record of BOTH base
files, leader 's' inside catplus), IDXDEL in the monthly, multi-level
corporate headings, and ind2=2 MeSH headings.

The loader is imported lazily by file path (spec_from_file_location)
so test collection is safe on any machine without YottaDB bindings or
the guest env: nothing here touches the engine or the network. Engine
behavior (the ^entity/^issn/^suc/^meshEdge/^record writes, the
version-in-force gate, the churn gates, the citation join) is exercised
where those exist: in the guest, by the live load run.
"""
import gzip
import importlib.util
import io
import os

import pytest

pytestmark = pytest.mark.phase2

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
LOADER_PATH = os.path.join(ILS_DIR, "load", "marc_loader.py")
FIXTURE = os.path.join(TESTS_DIR, "fixtures", "marc_sample.xml")

# Fixture expectations, pinned against the real records. (001, shape)
SERLINE = {  # --source serline: applies as serials
    "100968281": dict(leader_serial=True, issn_l="0022-8621",
                      raw_issns=["0022-8621"], lccn="33024045",
                      collection="NOC", n_agents=3, n_headings=0,
                      succession=[("780", "0275-2700"), ("785", "0149-9114")]),
    "9918804182806676": dict(leader_serial=True, issn_l="1783-3914",
                             raw_issns=["2032-7072", "1783-3914"],
                             lccn="2013257000", collection="AUTH",
                             n_agents=1, n_headings=3, succession=[]),
    "0221331": dict(leader_serial=True, issn_l=None, raw_issns=["0543-7369"],
                    lccn=None, collection="WDN", n_agents=1, n_headings=2,
                    succession=[]),
    "101581930": dict(leader_serial=True, issn_l=None, raw_issns=[],
                      lccn="08004539", collection="AUTH", n_agents=3,
                      n_headings=5,
                      succession=[("780", None), ("785", None)]),
    "0402304": dict(leader_serial=True, issn_l=None, raw_issns=["0413-3951"],
                    lccn=None, collection="AUTH", n_agents=0, n_headings=2,
                    succession=[]),
}
CATLINE = {  # --source catline: applies as works
    "101258277": dict(lccn="2005028374", isbn="9781930538160",
                      collection="AUTH", n_agents=2, n_headings=5),
    "9918332783906676": dict(lccn=None, isbn=None, collection="HSTAR",
                             n_agents=1, n_headings=5),
    "101301923": dict(lccn=None, isbn=None, collection="KIE",
                      n_agents=1, n_headings=6),
    "0060754": dict(lccn=None, isbn=None, collection="WDN",
                    n_agents=1, n_headings=1),
}
SERLINE_SKIPS = {  # every leader-non-'s' record in the fixture, by reason
    "ownership": {"101258277", "9918332783906676", "101301923", "0060754"},
    "idxdel": {"9919083871106676"}}
CATLINE_SKIPS = {  # every leader-'s' record in the fixture, by reason
    "ownership": {"0402304", "100968281", "9918804182806676",
                  "0221331", "101581930"},
    "idxdel": {"9919083871106676"}}


def _loader():
    spec = importlib.util.spec_from_file_location("marc_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(mod, source):
    with open(FIXTURE, "rb") as f:
        return list(mod.iter_records(f, source))


def _expect_value_error(fn, needle=""):
    try:
        fn()
    except ValueError as exc:
        if needle and needle not in str(exc):
            raise AssertionError("wrong ValueError: %r" % exc)
        return
    raise AssertionError("expected ValueError (trusted source must abort loudly)")


def _synth(*fields, leader="00763cas a2200289   4500", cid="1000001"):
    """Minimal real-shaped MARCXML record for the abort contract tests."""
    out = ['<record xmlns="http://www.loc.gov/MARC21/slim">',
           "<leader>%s</leader>" % leader,
           '<controlfield tag="001">%s</controlfield>' % cid]
    for tag, ind1, ind2, subs in fields:
        body = "".join('<subfield code="%s">%s</subfield>' % (c, v)
                       for c, v in subs)
        out.append('<datafield tag="%s" ind1="%s" ind2="%s">%s</datafield>'
                    % (tag, ind1, ind2, body))
    out.append("</record>")
    return "".join(out)


def _stream(mod, xml, source="serline"):
    return list(mod.iter_records(io.BytesIO(xml.encode("utf-8")), source))


# ------------------------------------------------------------- parse contract

def test_fixture_parses_exact_serline():
    mod = _loader()
    got = _run(mod, "serline")
    oks = {p["cid"]: p for s, k, p in got if s == "ok"}
    assert len(got) == 10
    assert set(oks) == set(SERLINE)
    assert sum(1 for s, k, p in got if s == "ok") == 5
    for cid, exp in SERLINE.items():
        rec = oks[cid]
        assert rec["kind"] == "serial", cid
        assert rec["issn_l"] == exp["issn_l"], cid
        assert rec["raw_issns"] == exp["raw_issns"], cid
        assert rec["lccn"] == exp["lccn"], cid
        assert rec["collection"] == exp["collection"], cid
        assert len(rec["agents"]) == exp["n_agents"], cid
        assert len(rec["headings"]) == exp["n_headings"], cid
        assert [(t, x) for t, x, w, tt in rec["succession"]] == exp["succession"], cid


def test_fixture_parses_exact_catline():
    mod = _loader()
    got = _run(mod, "catline")
    oks = {p["cid"]: p for s, k, p in got if s == "ok"}
    assert sum(1 for s, k, p in got if s == "ok") == 4
    assert set(oks) == set(CATLINE)
    for cid, exp in CATLINE.items():
        rec = oks[cid]
        assert rec["kind"] == "work", cid
        assert rec["lccn"] == exp["lccn"], cid
        assert rec["isbn"] == exp["isbn"], cid
        assert rec["collection"] == exp["collection"], cid
        assert len(rec["agents"]) == exp["n_agents"], cid
        assert len(rec["headings"]) == exp["n_headings"], cid


def test_fixture_skips_by_reason():
    mod = _loader()
    for source, exp_skips in (("serline", SERLINE_SKIPS), ("catline", CATLINE_SKIPS)):
        skips = {}
        for s, kind, cid in _run(mod, source):
            if s == "skip":
                # skip yields ("skip", reason, cid): the reason is precise
                # (IDXDEL fires before the ownership check)
                skips.setdefault(kind, set()).add(cid)
        assert skips == exp_skips, (source, skips)


def test_leader_source_ownership_rule():
    mod = _loader()
    # 0402304: leader 's', first record of BOTH base files (live census).
    # serline owns it; catline skips it. The 27,544-record overlap can
    # never double-apply because each line applies only its own leader.
    ser = {p["cid"]: p for s, k, p in _run(mod, "serline") if s == "ok"}
    cat = {p["cid"]: p for s, k, p in _run(mod, "catline") if s == "ok"}
    assert "0402304" in ser and "0402304" not in cat
    assert "0060754" in cat and "0060754" not in ser
    assert mod._route_record("00763cas a2200289   4500", "serline") == "serial"
    assert mod._route_record("00763cas a2200289   4500", "catline") is None
    assert mod._route_record("01378pam a22003614a 4500", "catline") == "work"
    assert mod._route_record("01378pam a22003614a 4500", "serline") is None


def test_record_key_shapes_anti_fix():
    mod = _loader()
    ser = {p["cid"]: p for s, k, p in _run(mod, "serline") if s == "ok"}
    cat = {p["cid"]: p for s, k, p in _run(mod, "catline") if s == "ok"}
    # serial keys: ISSN-L form or LOCAL cid form; NEVER a raw $a ISSN
    assert mod.record_key(ser["100968281"], "serline") == "0022-8621"
    assert mod.record_key(ser["9918804182806676"], "serline") == "1783-3914"
    assert mod.record_key(ser["0221331"], "serline") == "serline:0221331"
    assert mod.record_key(ser["101581930"], "serline") == "serline:101581930"
    # work keys: source-scoped ALWAYS; the LCCN is never a key
    assert mod.record_key(cat["101258277"], "catline") == "catline:101258277"
    assert not any(mod.record_key(r, "catline") == r["lccn"]
                   for r in cat.values() if r["lccn"])


def test_agents_typed_evidence_no_identity():
    mod = _loader()
    cat = {p["cid"]: p for s, k, p in _run(mod, "catline") if s == "ok"}
    a = {(k, h): role for k, h, role in cat["101258277"]["agents"]}
    assert a == {("person", "Wendler, M. Cecilia."): "added",
                 ("corporate", "Sigma Theta Tau International."): "added"}
    # multi-level corporate heading: $a + every $b
    b = {h for k, h, r in cat["101301923"]["agents"]}
    assert b == {"United States. Congress. Senate."}
    # main vs added roles; dates $d and qualifier $c stay in the heading
    ser = {p["cid"]: p for s, k, p in _run(mod, "serline") if s == "ok"}
    a2 = {(k, h): role for k, h, role in ser["100968281"]["agents"]}
    assert ("person", "Mechem, Kirke, 1889-") in a2
    assert ("corporate", "Kansas State Historical Society.") in a2
    a3 = {(k, h): role for k, h, role in ser["0221331"]["agents"]}
    # LIVE-BYTES FACT: NLM MARCXML carries NFD (decomposed) Unicode -
    # the fixture's "México" is e + combining accent, not NFC. Evidence
    # is stored byte-faithful; no silent unicode normalization.
    import unicodedata
    assert a3 == {("corporate",
                   unicodedata.normalize("NFD", "Colegio de México.")): "main"}


def test_headings_ind2_gate_and_resolution():
    mod = _loader()
    ser = {p["cid"]: p for s, k, p in _run(mod, "serline") if s == "ok"}
    # ind2=2 only; the 650[12] 'Vital Statistics' of 101581930 counts,
    # ind1 is irrelevant. Item-13 shape: per-field ($a, ($x, ...)) pairs;
    # these fixture fields carry no $x, so the tuple is empty.
    assert ser["101581930"]["headings"] == [
        ("Vital Statistics", ()), ("Demography", ()), ("Italy", ()),
        ("Statistics", ()), ("Tables", ())]
    assert ser["0402304"]["headings"] == [("Pediatrics", ()), ("Periodical", ())]
    # resolution is exact-match on the trimmed term, never a guess
    rev = {"Software": "D012984", "Demography": "D003733"}
    assert mod.resolve_heading("Software.", rev) == "D012984"
    assert mod.resolve_heading("Demography", rev) == "D003733"
    assert mod.resolve_heading("Periodical", rev) is None
    assert mod.trim_heading(" Statistics. ") == "Statistics"


def test_subdivisions_pair_per_field_real_bytes():
    # Item 13: $x rides the $a it subdivides, in subfield order, real
    # fixture bytes. 101301923 carries the trailing-period variant
    # ('legislation & jurisprudence.') next to clean siblings in the
    # SAME record - the live evidence for trim_qualifier's punct
    # handling.
    mod = _loader()
    cat = {p["cid"]: p for s, k, p in _run(mod, "catline") if s == "ok"}
    assert cat["9918332783906676"]["headings"] == [
        ("COVID-19", ("economics",)), ("Poverty", ("economics",)),
        ("Vulnerable Populations", ("legislation & jurisprudence",)),
        ("United States", ()), ("Technical Report", ())]
    assert cat["101301923"]["headings"] == [
        ("Genetic Privacy", ("legislation & jurisprudence",)),
        ("Genetic Testing", ("legislation & jurisprudence.",)),
        ("Insurance, Health", ("legislation & jurisprudence",)),
        ("Prejudice", ()), ("United States", ()), ("Legislation", ())]


def test_qualifier_map_contrast_and_resolution():
    # The deliberate item-13 contrast: descriptor map exact-cased
    # (trim_heading NEVER lowercases), qualifier map LOWERCASE-keyed
    # (live NLM fact: all 76 authority terms lowercase, MARC $x
    # capitalizes, e.g. 'History' vs 'history').
    mod = _loader()
    qrev = {"economics": "Q000191", "history": "Q000266"}
    assert mod.resolve_qualifier("Economics", qrev) == "Q000191"
    assert mod.resolve_qualifier(" History. ", qrev) == "Q000266"
    assert mod.resolve_qualifier("drug therapy", qrev) is None
    assert mod.trim_qualifier(" Legislation & Jurisprudence.") == \
        "legislation & jurisprudence"
    # and the contrast: trim_heading keeps the case
    assert mod.trim_heading("History.") == "History"


def test_record_node_value_and_cross_source_guard():
    mod = _loader()
    assert mod.record_value_or_guard(None, "serline", "2026-12-01", "X") == \
        "marcxml~serline~2026-12-01~X"
    old = b"marcxml~serline~2026-11-30~X"
    assert mod.record_value_or_guard(old, "serline", "2026-12-01", "X") == \
        "marcxml~serline~2026-12-01~X"  # same source: churn-gated update
    try:
        mod.record_value_or_guard(b"marcxml~catline~2026-11-30~X",
                                  "serline", "2026-12-01", "X")
        raise AssertionError("cross-source re-own must abort")
    except RuntimeError as exc:
        assert "trusted-source violation" in str(exc)


def test_succession_counterpart_resolution_pure():
    # Policy-shape rework (linking slice, Dec 2 2026): the $x leg reads
    # the engine through resolve_issn_form (direct key > redirect,
    # globals-only), so the pure in-memory issn_map is gone; the same
    # facts live in the fake engine as they do in the real globals.
    mod = _loader()
    ydb = FakeYDB()
    lccn_map = {"2015243375": "serline:100968281"}
    # $x resolves direct-key (the policy): the form IS a serial key
    ydb.set("^entity", ("serial", "0149-9114"), "Annals of internal medicine")
    assert mod.resolve_counterpart("0149-9114", None, lccn_map, ydb) == "0149-9114"
    # $x via a redirect (not the key form itself; a LOCAL key target)
    ydb.set("^issn", ("0543-7369",), "serline:0221331")
    assert mod.resolve_counterpart("0543-7369", None, lccn_map, ydb) == \
        "serline:0221331"
    # no $x: DLC $w resolves by LCCN (the run-scoped leg)
    assert mod.resolve_counterpart(None, "(DLC)   2015243375", lccn_map, ydb) == \
        "serline:100968281"
    # OCoLC $w is NOT resolvable here; neither is title-only
    assert mod.resolve_counterpart(None, "(OCoLC)921387401", lccn_map, ydb) is None
    assert mod.resolve_counterpart(None, None, lccn_map, ydb) is None
    # unshaped $x never resolves
    assert mod.resolve_counterpart("(OCoLC)1755021", None, lccn_map, ydb) is None


def test_norm_helpers_real_bytes():
    mod = _loader()
    assert mod.norm_issn(" 0022-8621 ") == "0022-8621"
    assert mod.norm_issn("1526-632x") == "1526-632X"
    assert mod.norm_issn("(DNLM)C29360000(s)") is None
    assert mod.norm_issn(None) is None
    assert mod.norm_lccn("  2005028374") == "2005028374"
    assert mod.norm_lccn("   33024045 ") == "33024045"
    assert mod.norm_dlc_w("(DLC)   2015243375") == "2015243375"
    assert mod.norm_dlc_w("(OCoLC)3578697") is None
    # 245 $a + $b, trailing catalog punctuation stripped, period kept
    assert mod.clean_title("The heART of nursing :",
                           "expressions of creative art in nursing /") == \
        "The heART of nursing : expressions of creative art in nursing"
    assert mod.clean_title("The Kansas historical quarterly.", None) == \
        "The Kansas historical quarterly."


def test_gzip_stream_accepted():
    mod = _loader()
    buf = io.BytesIO()
    with open(FIXTURE, "rb") as f:
        with gzip.GzipFile(fileobj=buf, mode="wb") as z:
            z.write(f.read())
    buf.seek(0)
    with gzip.GzipFile(fileobj=buf) as z:
        got = list(mod.iter_records(z, "serline"))
    assert sum(1 for s, k, p in got if s == "ok") == 5


def test_source_file_missing_root_close_counted_not_fatal():
    """LIVE FACT (Dec 3 2026): catplusbase4of4.2026.marcxml.xml - the NLM
    lease file itself, byte-exact against the server Content-Length -
    ends after a complete </record> with no closing root tag. Every
    record parses and is yielded FIRST; the stream then yields the
    eof-no-root-close marker instead of raising (counted by main,
    WARNed, never an abort)."""
    mod = _loader()
    xml = ('<collection xmlns="http://www.loc.gov/MARC21/slim">'
           + _synth(("245", "0", "0", [("a", "T.")]),
                    leader="00763cam a2200289   4500")
           + _synth(("245", "0", "0", [("a", "T2.")]), cid="1000002",
                    leader="00763cam a2200289   4500"))
    rows = list(mod.iter_records(io.BytesIO(xml.encode("utf-8")), "catline"))
    assert [r[0] for r in rows] == ["ok", "ok", "eof"]
    assert [r[2]["cid"] for r in rows[:2]] == ["1000001", "1000002"]
    assert rows[2][1] == "eof-no-root-close"
    assert "no element found" in rows[2][2]


def test_mid_record_truncation_still_aborts():
    """A stream cut INSIDE a record (damaged file, incomplete download)
    stays a trusted-source abort: only the clean-boundary,
    missing-root-close shape is softened. The cut removes exactly the
    final </record>, so the tail ends at a datafield close."""
    import xml.etree.ElementTree as ET
    mod = _loader()
    full = _synth(("245", "0", "0", [("a", "T.")]),
                  ("650", " ", "2", [("a", "Cognition"), ("x", "physiology")]))
    xml = ('<collection xmlns="http://www.loc.gov/MARC21/slim">'
           + full[:full.rindex("</record>")])
    try:
        list(mod.iter_records(io.BytesIO(xml.encode("utf-8")), "catline"))
        raise AssertionError("mid-record truncation must abort")
    except ET.ParseError:
        pass


def test_qualifier_leaf_writes_and_evidence():
    # Item 13 write path over the fake engine: bare edge first, depth-4
    # leaf value "unrated" (named constant - MARC has no major-topic
    # concept), unresolved $x kept as typed evidence with the dui it
    # hung on, nonallowable pairs counted never dropped.
    mod = _loader()
    ydb = FakeYDB()
    recs = _stream(mod, _synth(
        ("245", " ", " ", [("a", "Qualified work.")]),
        ("650", " ", "2", [("a", "Myasthenia Gravis"),
                            ("x", "drug therapy"),
                            ("x", "not a real subdivision")]),
        leader="00763cam a2200289   4500"), source="catline")
    assert recs[0][0] == "ok"
    payload = recs[0][2]
    rev = {"Myasthenia Gravis": "D009157"}
    qrev = {"drug therapy": "Q000178"}
    st = mod.apply_record(payload, "catline", ydb, rev, qrev,
                          "2026", "2026-12-02")
    key = "catline:%s" % payload["cid"]
    # bare descriptor edge first, value = catalog_indexed (unchanged)
    assert ydb.get("^meshEdge", (key, "D009157", "2026")) == b"catalog_indexed"
    # depth-4 qualifier leaf: verdict "unrated", status NOT duplicated
    assert ydb.get("^meshEdge", (key, "D009157", "2026", "Q000178")) == \
        b"unrated"
    assert st["edges"] == 1 and st["qual_edges"] == 1
    # the unresolvable $x is typed evidence carrying its dui, never dropped
    assert ydb.get("^entity",
                   ("work", key, "unresolved_subdivision", "2")) == \
        b"D009157~not a real subdivision"
    assert st["unresolved_sub"] == 1
    # no adjacency loaded: the resolved pair is non-allowable - kept,
    # counted, never dropped
    assert st["nonallowable"] == 1
    # adjacency present -> not counted
    ydb.set("^entity", ("mesh", "D009157", "qual", "Q000178"),
            "drug therapy")
    recs2 = _stream(mod, _synth(
        ("245", " ", " ", [("a", "Qualified work.")]),
        ("650", " ", "2", [("a", "Myasthenia Gravis"), ("x", "Drug Therapy.")]),
        leader="00763cam a2200289   4500", cid="1000002"), source="catline")
    st2 = mod.apply_record(recs2[0][2], "catline", ydb, rev, qrev,
                           "2026", "2026-12-02")
    assert st2["nonallowable"] == 0 and st2["unresolved_sub"] == 0
    assert ydb.get("^meshEdge",
                   ("catline:1000002", "D009157", "2026", "Q000178")) == \
        b"unrated"


def test_unresolved_heading_with_x_is_evidence_never_leaf():
    # The parent-by-construction contract: a leaf is only possible when
    # BOTH $a and $x resolved; an unresolvable $a makes the whole
    # field evidence ("unresolved~<raw x>"), never a leaf on a DUI that
    # does not exist.
    mod = _loader()
    ydb = FakeYDB()
    recs = _stream(mod, _synth(
        ("245", " ", " ", [("a", "Genre-ish work.")]),
        ("650", " ", "2", [("a", "Not In Mesh"), ("x", "drug therapy")]),
        leader="00763cam a2200289   4500"), source="catline")
    st = mod.apply_record(recs[0][2], "catline", ydb, {}, {"drug therapy": "Q000178"},
                          "2026", "2026-12-02")
    assert st["edges"] == 0 and st["qual_edges"] == 0
    assert st["unresolved"] == 1 and st["unresolved_sub"] == 1
    key = "catline:%s" % recs[0][2]["cid"]
    assert ydb.get("^entity",
                   ("work", key, "unresolved_subdivision", "1")) == \
        b"unresolved~drug therapy"


def test_churn_gate():
    mod = _loader()
    assert mod._needs_write(None, "x") is True
    assert mod._needs_write(b"x", "x") is False
    assert mod._needs_write(b"y", "x") is True


def test_walk_level_real_binding_node_end():
    mod = _loader()
    # LIVE GUEST FACT (Dec 1 2026 smoke, YottaDB r204 python wrapper
    # 2.0.1): subscript_next raises the wrapper's DEDICATED YDBNodeEnd
    # at end-of-level, which is NOT a YDBError subclass — the original
    # `except yottadb.YDBError` never fired and the reverse-map walk
    # crashed on the very first guest smoke. The fake reproduces the
    # real semantics exactly (bytes keys, dedicated standalone class).
    class RealLikeYDB:
        class YDBNodeEnd(Exception):
            pass

        def __init__(self, keys):
            self.keys = sorted(keys)

        def subscript_next(self, name, subs):
            cur = subs[-1]
            cur = cur.decode("utf-8") if isinstance(cur, bytes) else str(cur)
            for k in self.keys:
                if k > cur:
                    return k.encode("utf-8")
            raise self.YDBNodeEnd()

        def get(self, name, subs):
            return {"D012984": "Software", "D003733": "Demography",
                    "Q000191": "economics"}[subs[1]].encode("utf-8")

    ydb = RealLikeYDB(["D012984", "D003733", "Q000191"])
    assert list(mod._walk_level(ydb, "^entity", ("mesh",))) == \
        ["D003733", "D012984", "Q000191"]
    rev, collisions = mod.build_mesh_reverse_map(ydb)
    assert rev == {"Software": "D012984", "Demography": "D003733"}
    assert collisions == []
    # item-13 D/Q gate: the qualifier node shares the "mesh" family but
    # MUST stay out of the descriptor map (lowercase "economics" would
    # otherwise shadow real heading lookups)
    assert "economics" not in rev
    qrev, qcollisions = mod.build_qual_reverse_map(ydb)
    assert qrev == {"economics": "Q000191"}
    assert qcollisions == []

    # fake/older bindings signal via YDBError with code, no dedicated class
    class CodeSignalYDB:
        class YDBError(Exception):
            def __init__(self, code):
                self.code = code

        def __init__(self, keys):
            self.keys = sorted(keys)

        def subscript_next(self, name, subs):
            cur = subs[-1]
            cur = cur.decode("utf-8") if isinstance(cur, bytes) else str(cur)
            for k in self.keys:
                if k > cur:
                    return k.encode("utf-8")
            raise self.YDBError(150156048)

    assert list(mod._walk_level(CodeSignalYDB(["a", "b"]), "^entity", ("mesh",))) == ["a", "b"]

    # foreign failures still propagate, never swallowed
    class BoomYDB:
        def subscript_next(self, name, subs):
            raise RuntimeError("engine exploded")

    try:
        list(mod._walk_level(BoomYDB(), "^entity", ("mesh",)))
        raise AssertionError("foreign engine error must propagate")
    except RuntimeError:
        pass


# ------------------------------------------------------- abort + skip contract

def test_malformed_leader_aborts():
    mod = _loader()
    _expect_value_error(
        lambda: _stream(mod, _synth(leader="short")), "well-formed leader")


def test_missing_001_aborts():
    mod = _loader()
    xml = ('<record xmlns="http://www.loc.gov/MARC21/slim">'
           "<leader>00763cas a2200289   4500</leader>"
           '<datafield tag="245" ind1="0" ind2="0">'
           '<subfield code="a">T.</subfield></datafield></record>')
    _expect_value_error(lambda: _stream(mod, xml), "without 001")


def test_missing_title_aborts():
    mod = _loader()
    _expect_value_error(
        lambda: _stream(mod, _synth()), "without 245 title")


def test_heading_without_subfield_a_is_evidence_never_abort():
    # LIVE DATA FACT (catplusbase chunk 2 load, Dec 3 2026, record
    # 9918351159906676): a secondary-level 650 ind1=2 ind2=2 can carry
    # ONLY $x (the previous heading subdivided again, $a not restated).
    # No $a -> no DUI -> no edge possible: the field is counted
    # missing_heading evidence and the record still loads (the 022
    # dirty-$l precedent).
    mod = _loader()
    ydb = FakeYDB()
    recs = _stream(mod, _synth(("245", "0", "0", [("a", "T.")]),
                               ("650", "2", "2", [("x", "no $a")]),
                               leader="00763cam a2200289   4500"),
                   source="catline")
    assert len(recs) == 1 and recs[0][0] == "ok"
    rec = recs[0][2]
    assert rec["headings"] == []
    assert rec["missing_headings"] == ["650~x:no $a"]
    st = mod.apply_record(rec, "catline", ydb, {}, {}, "2026", "2026-12-03")
    assert st["edges"] == 0 and st["qual_edges"] == 0
    assert st["missing"] == 1
    key = "catline:%s" % rec["cid"]
    assert ydb.get("^entity",
                   ("work", key, "missing_heading", "1")) == b"650~x:no $a"


def test_malformed_issn_l_counted_not_fatal():
    mod = _loader()
    # LIVE DATA FACT (full serfilebase.2026 load, Dec 1 2026, record
    # 101539225): the real base carries dirty 022$l values ('235-0186',
    # mis-hyphenated). Abort-on-dirty-$l would kill a 150k-record load
    # on real data, so dirty $l is counted + WARN + local-key fallback,
    # and a later well-formed $l in the same record still takes over.
    xml = _synth(("245", "0", "0", [("a", "T.")]),
                 ("022", " ", " ", [("a", "0022-8621"), ("l", "(DNLM)JUNK")]))
    got = _stream(mod, xml)
    assert len(got) == 1 and got[0][0] == "ok"
    rec = got[0][2]
    assert rec["issn_l"] is None and rec["bad_issn_l"] == 1
    assert mod.record_key(rec, "serline") == "serline:1000001"
    # recovery: a well-formed $l later in the same record wins
    xml2 = _synth(("245", "0", "0", [("a", "T.")]),
                  ("022", " ", " ", [("l", "(DNLM)JUNK")]),
                  ("022", " ", " ", [("l", "0022-8621")]))
    got2 = _stream(mod, xml2)
    assert got2[0][2]["issn_l"] == "0022-8621"
    assert got2[0][2]["bad_issn_l"] == 1


def test_dirty_raw_issn_counted_not_fatal():
    mod = _loader()
    xml = _synth(("245", "0", "0", [("a", "T.")]),
                 ("022", " ", " ",
                  [("a", "0022-8621"), ("a", "(DNLM)C29360000(s)")]))
    got = _stream(mod, xml)
    assert len(got) == 1 and got[0][0] == "ok"
    assert got[0][2]["bad_issn"] == 1
    assert got[0][2]["raw_issns"] == ["0022-8621"]


def test_duplicate_cid_within_stream_aborts():
    mod = _loader()
    xml = ('<collection xmlns="http://www.loc.gov/MARC21/slim">'
           + _synth(("245", "0", "0", [("a", "T.")]))
           + _synth(("245", "0", "0", [("a", "T2.")]))
           + "</collection>")
    _expect_value_error(lambda: _stream(mod, xml), "duplicate 001")


def test_idxdel_and_ownership_skip_reasons():
    mod = _loader()
    # IDXDEL fires first: the reason is precise even when the monthly
    # record is ALSO ownership-mismatched (dam inside a serline load)
    xml = _synth(("245", "0", "0", [("a", "T.")]),
                 ("999", " ", " ", [("a", "IDXDEL")]),
                 leader="01072dam a22003373i 4500")
    got = _stream(mod, xml, "serline")
    assert got == [("skip", "idxdel", "1000001")]
    # ownership skip, same shape without IDXDEL
    xml2 = _synth(("245", "0", "0", [("a", "T.")]),
                  ("999", " ", " ", [("a", "WDN")]),
                  leader="01072dam a22003373i 4500")
    assert _stream(mod, xml2, "serline") == [("skip", "ownership", "1000001")]


# ---------------------------------------------------- linking-slice policy
#
# Item 11 (Dec 2 2026, Mark's confirmed decision): every ISSN form
# resolves DIRECT SERIAL-KEY EXISTENCE FIRST, then the ^issn redirect,
# against the persistent globals alone (never a run's in-memory maps).
# The policy helper (marc_loader.resolve_issn_form) is pinned here
# with a minimal in-memory engine, so the join, the succession
# counterpart resolution, and the OPAC serial route all read ONE
# priority and can never disagree. Live shape comments cite the Dec 1
# diagnostic (diag_join_split.py) and its baseline: 3,884 colliding
# forms, mismatch classes 1,252/1,565/156 over 21,019 joined works.


class FakeYDB:
    """Minimal engine for the policy tests: get/set/subscript_next
    over {(name, subs): bytes}; node-end signals via the canonical
    message form (the loader's _walk_level accepts class-or-message).
    Values are stored as bytes exactly like the binding, so the
    churn gate (_needs_write) behaves as it does live."""

    def set(self, name, subs, value):
        self.nodes[(name, tuple(subs))] = value.encode("utf-8")

    def get(self, name, subs):
        return self.nodes.get((name, tuple(subs)))

    def delete_node(self, name, subs):
        # binding-faithful delete_node: removes the exact value node
        # (no subtree); the tombstone ledger is value-only.
        self.nodes.pop((name, tuple(subs)), None)

    def subscript_next(self, name, subs):
        # YDB $ORDER semantics (the Dec 1 FakeYDB lesson): a subscript
        # level EXISTS if ANY descendant node exists, so any node whose
        # tuple extends the level contributes its level+1 subscript.
        cur = subs[-1]
        level = tuple(subs[:-1])
        depth = len(level)
        nxt = None
        for (n, s) in self.nodes:
            if n != name or len(s) <= depth \
                    or tuple(s[:depth]) != level:
                continue
            cand = s[depth]
            if cand <= cur:
                continue
            if nxt is None or cand < nxt:
                nxt = cand
        if nxt is None:
            raise Exception("%YDB-E-NODEEND")  # noqa: TRY003 - fake
        return nxt.encode("utf-8")

    nodes = {}

    def __init__(self):
        self.nodes = {}


def test_resolve_issn_form_policy_direct_key_beats_redirect():
    mod = _loader()
    ydb = FakeYDB()
    # The live 0032-5821 shape: predecessor keyed by the colliding
    # form, successor carrying it as an 022 variant (redirect).
    ydb.set("^entity", ("serial", "0032-5821"), "Le Poumon et le coeur.")
    ydb.set("^issn", ("0032-5821",), "0761-8417")
    assert mod.resolve_issn_form(ydb, "0032-5821") == "0032-5821"
    # redirect-only form follows the redirect
    ydb.set("^issn", ("0275-2700",), "0022-8621")
    assert mod.resolve_issn_form(ydb, "0275-2700") == "0022-8621"
    # normalization happens inside the policy helper
    assert mod.resolve_issn_form(ydb, " 0032-5821 ") == "0032-5821"
    # non-ISSN-shaped and unknown forms resolve nothing
    assert mod.resolve_issn_form(ydb, "1") is None
    assert mod.resolve_issn_form(ydb, "0000-0000") is None


def test_join_colliding_form_resolves_to_the_direct_key():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^entity", ("serial", "0032-5821"), "Le Poumon et le coeur.")
    ydb.set("^entity", ("serial", "0761-8417"), "Successor title")
    ydb.set("^issn", ("0032-5821",), "0761-8417")
    ydb.set("^entity", ("work", "PMID_1", "issn_linking"), "0032-5821")
    joined, unjoinable, writes, skips = mod.join_citations(ydb)
    assert (joined, unjoinable, writes, skips) == (1, 0, 1, 0)
    assert ydb.get("^entity", ("work", "PMID_1", "serial")) == b"0032-5821"
    # the join is reproducible from globals alone: a second pass is a
    # pure no-op (the churn gate skips the unchanged value)
    joined2, unjoinable2, writes2, skips2 = mod.join_citations(ydb)
    assert (joined2, unjoinable2, writes2, skips2) == (1, 0, 0, 1)


def test_join_redirect_only_form_and_raw_fallback():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^entity", ("serial", "0022-8621"), "Journal title")
    ydb.set("^issn", ("0275-2700",), "0022-8621")
    # linking preferred when it resolves
    ydb.set("^issn", ("1744-9979",), "1091-6660")
    ydb.set("^entity", ("serial", "1091-6660"), "Apheresis")
    ydb.set("^entity", ("work", "PMID_2", "issn_linking"), "1744-9979")
    ydb.set("^entity", ("work", "PMID_2", "raw_issn"), "0275-2700")
    # no linking: raw forms tried in stored order (dirty values skipped)
    ydb.set("^entity", ("work", "PMID_3", "raw_issn"), "not-issn,0275-2700")
    joined, unjoinable, writes, skips = mod.join_citations(ydb)
    assert (joined, unjoinable, writes, skips) == (2, 0, 2, 0)
    assert ydb.get("^entity", ("work", "PMID_2", "serial")) == b"1091-6660"
    assert ydb.get("^entity", ("work", "PMID_3", "serial")) == b"0022-8621"


def test_join_unjoinable_counted_never_guessed():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^entity", ("work", "PMID_4", "issn_linking"), "0000-0000")
    ydb.set("^entity", ("work", "PMID_5", "raw_issn"), "1111-2222")
    joined, unjoinable, writes, skips = mod.join_citations(ydb)
    assert (joined, unjoinable, writes, skips) == (0, 2, 0, 0)
    assert ydb.get("^entity", ("work", "PMID_4", "serial")) is None


def test_join_churn_gate_rewrites_changed_values_only():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^entity", ("serial", "0032-5821"), "Predecessor")
    ydb.set("^issn", ("0275-2700",), "0032-5821")
    # a stale join value from the file-order era: the policy re-run
    # must REWRITE it (this is the ~1,408-work live flip)
    ydb.set("^entity", ("work", "PMID_6", "issn_linking"), "0275-2700")
    ydb.set("^entity", ("work", "PMID_6", "serial"), "0761-8417")
    joined, unjoinable, writes, skips = mod.join_citations(ydb)
    assert (joined, unjoinable, writes, skips) == (1, 0, 1, 0)
    assert ydb.get("^entity", ("work", "PMID_6", "serial")) == b"0032-5821"


def test_counterpart_policy_direct_key_then_lccn_leg():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^entity", ("serial", "0165-5728"), "Journal of neuroimmunology")
    ydb.set("^issn", ("0165-5728",), "0169-5088")
    # $x colliding form: the policy resolves the DIRECT key, not the
    # redirect (the old first-writer order could go either way)
    assert mod.resolve_counterpart("0165-5728", "", {}, ydb) == "0165-5728"
    # $x redirect-only form follows the redirect
    ydb.set("^entity", ("serial", "0169-5088"), "Successor")
    assert mod.resolve_counterpart("0169-5088", "", {}, ydb) == "0169-5088"
    # $x unresolvable -> the run-scoped DLC-LCCN leg answers
    lccn_map = {"2015243375": "0022-3050"}
    assert mod.resolve_counterpart(
        "0000-0000", "(DLC)   2015243375", lccn_map, ydb) == "0022-3050"
    # without an engine the $x leg resolves nothing (pure call)
    assert mod.resolve_counterpart("0165-5728", "", {}, None) is None


def test_resolve_successions_writes_policy_edges():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^entity", ("serial", "0032-5821"), "Le Poumon et le coeur.")
    ydb.set("^entity", ("serial", "0761-8417"), "Successor")
    ydb.set("^issn", ("0032-5821",), "0761-8417")
    # a successor's 780 names the predecessor by its colliding ISSN:
    # the succession edge must point at the DIRECT key (the policy),
    # never at the redirect target the same form carries
    cand = [("0761-8417", "780", "0032-5821", "", "Le Poumon et le coeur.")]
    resolved, unresolved, writes, skips = mod.resolve_successions(
        cand, {}, ydb)
    assert (resolved, unresolved, writes, skips) == (1, 0, 1, 0)
    assert ydb.get("^suc", ("0761-8417", "1")) == b"780~0032-5821~Le Poumon et le coeur"


# ------------------------------------------- refresh slice (item 12, Dec 2 2026)
# IDXDEL tombstone ledger (Mark's confirmed decision): first-sighting
# ^load("idxdel", c_id) = asof, entities/edges NEVER touched, deferred
# for records never loaded, revival clears, shared-$l merges counted
# and never split.


def test_idxdel_tombstone_first_sighting_then_repeat():
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^record", ("marc", "1000001"),
            "marcxml~serline~2026-11-30~1000001")
    # first sighting: ledger entry written, entities untouched
    assert mod.tombstone_idxdel(ydb, "1000001", "2026-12-01") == "tombstoned"
    assert ydb.get("^load", ("idxdel", "1000001")) == b"2026-12-01"
    # the monthlies repeat the same 753 IDXDEL lines every month:
    # a repeat churns nothing (the ledger keeps the FIRST sighting)
    assert mod.tombstone_idxdel(ydb, "1000001", "2026-12-02") == "repeat"
    assert ydb.get("^load", ("idxdel", "1000001")) == b"2026-12-01"
    # tombstoning never mutates catalog globals
    ydb.set("^entity", ("serial", "0022-8621"), "Journal of neurology.")
    assert mod.tombstone_idxdel(ydb, "1000001", "2026-12-02") == "repeat"
    assert ydb.get("^entity", ("serial", "0022-8621")) == b"Journal of neurology."


def test_idxdel_deferred_for_never_loaded_records():
    mod = _loader()
    ydb = FakeYDB()
    # the catplus chunks 2-4 case: IDXDEL names a record that was never
    # loaded; deferred, NO ledger entry (a later load of that record
    # must not find itself pre-tombstoned)
    assert mod.tombstone_idxdel(ydb, "9999999", "2026-12-01") == "deferred"
    assert ydb.get("^load", ("idxdel", "9999999")) is None


def test_revival_clears_ledger_and_counts():
    mod = _loader()
    ydb = FakeYDB()
    recs = _stream(mod, _synth(("245", " ", " ", [("a", "Revived serial.")]),
                               ("022", " ", " ", [("l", "0022-8621")])))
    assert recs[0][0] == "ok"
    payload = recs[0][2]
    # tombstone, then a live record with the same c_id re-asserts
    ydb.set("^record", ("marc", payload["cid"]),
            "marcxml~serline~2026-11-30~" + payload["cid"])
    mod.tombstone_idxdel(ydb, payload["cid"], "2026-12-01")
    assert ydb.get("^load", ("idxdel", payload["cid"])) is not None
    st = mod.apply_record(payload, "serline", ydb, {}, {}, "2026", "2026-12-02")
    assert st["revived"] == 1
    assert ydb.get("^load", ("idxdel", payload["cid"])) is None
    # the re-run is NOT a revival (churn-gated re-apply)
    st2 = mod.apply_record(payload, "serline", ydb, {}, {}, "2026", "2026-12-02")
    assert st2["revived"] == 0


def _main_run(mod, ydb, argv, capsys):
    mod.ensure_ydb_env = lambda: ydb  # test seam: engine-free end-to-end
    rc = mod.main(argv)
    out = capsys.readouterr().out
    return rc, out


def test_main_end_to_end_ledger_and_merge(capsys):
    """Full main() rehearsal over the REAL fixture (no engine): the
    ledger line, the revival line, the merge WARN, and the never-split
    doctrine all observable exactly as the live run prints them."""
    import contextlib  # noqa: F401 - stdlib only
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^load", ("mesh", "release"), "2026")
    # the fixture's IDXDEL record: pre-loaded so the notification
    # tombstones; 100968281: pre-loaded AND pre-tombstoned so applying
    # it revives (the ledger only ever names loaded records)
    ydb.set("^record", ("marc", "9919083871106676"),
            "marcxml~serline~2026-11-30~9919083871106676")
    ydb.set("^record", ("marc", "100968281"),
            "marcxml~serline~2026-11-30~100968281")
    mod.tombstone_idxdel(ydb, "100968281", "2026-11-30")
    rc, out = _main_run(mod, ydb, ["--source", "serline", "--file", FIXTURE],
                        capsys)
    assert rc == 0
    assert "seen=10 applied=5 skipped-owner=4 skipped-idxdel=1" in out
    assert "idxdel ledger: tombstoned=1 repeat=0 deferred=0 (of 1" in out
    assert "revival: 1 records re-asserted" in out
    led = ydb.get("^load", ("idxdel", "9919083871106676"))
    assert led is not None and led.decode("utf-8").startswith("2026-")
    assert ydb.get("^load", ("idxdel", "100968281")) is None
    # fixture serial keys are distinct: no merge WARN
    assert "merged onto existing" not in out
    # the never-split doctrine: two claimants, one ^entity key
    assert ydb.get("^entity", ("serial", "0022-8621")) is not None


def test_main_end_to_end_shared_l_merge_warn(capsys, tmp_path):
    """Two records, one ISSN-L: the second merges onto the first's key
    (never split), counted, sampled in the WARN."""
    mod = _loader()
    xml = ('<?xml version="1.0" encoding="UTF-8"?><collection>'
           + _synth(("245", " ", " ", [("a", "Alpha journal.")]),
                    ("022", " ", " ", [("l", "1111-2222")]), cid="2000001")
           + _synth(("245", " ", " ", [("a", "Alpha journal quarterly.")]),
                    ("022", " ", " ", [("l", "1111-2222")]), cid="2000002")
           + "</collection>")
    f = tmp_path / "shared_l.xml"
    f.write_text(xml)
    ydb = FakeYDB()
    ydb.set("^load", ("mesh", "release"), "2026")
    rc, out = _main_run(mod, ydb, ["--source", "serline", "--file", str(f)],
                        capsys)
    assert rc == 0
    assert "seen=2 applied=2" in out
    assert "WARNING: 1 serial records merged onto existing ISSN-L keys" in out
    assert "('1111-2222', '2000001', '2000002')" in out
    # one entity key, two record nodes: the merge is real
    assert ydb.get("^entity", ("serial", "1111-2222")) is not None
    assert ydb.get("^record", ("marc", "2000001")) is not None
    assert ydb.get("^record", ("marc", "2000002")) is not None


def test_main_end_to_end_missing_root_close_warn(tmp_path, capsys):
    """Full main() rehearsal of the catplusbase4of4 live shape: the file
    ends after a complete </record> with no root close; every record
    applies, the run exits 0, and the summary carries the
    source-side-truncation WARNING."""
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^load", ("mesh", "release"), "2026")
    path = tmp_path / "chunk4.xml"
    path.write_bytes(
        ('<collection xmlns="http://www.loc.gov/MARC21/slim">'
         + _synth(("245", "0", "0", [("a", "Boundary work.")]),
                  leader="00763cam a2200289   4500")).encode("utf-8"))
    rc, out = _main_run(mod, ydb, ["--source", "catline", "--file", str(path)],
                        capsys)
    assert rc == 0
    assert "seen=1 applied=1 skipped-owner=0 skipped-idxdel=0" in out
    assert ("WARNING: 1 MARCXML stream(s) ended without the closing root "
            "tag at a clean record boundary") in out
    # the record really applied (churn-safe: the node exists)
    assert ydb.get("^record", ("marc", "1000001")) is not None


# -------------------------------------- cross-owned 001s (live Dec 2 2026)
# The December catplus monthly re-publishes 001s the serfile monthly
# loads first, with leaders that disagree across products: the
# existing owner keeps the node AND its ledger adjudication, the
# other line skips the record LOUDLY, malformed nodes still abort.


def test_cross_owned_node_skips_loudly_owner_keeps_ledger():
    mod = _loader()
    ydb = FakeYDB()
    work = _stream(mod, _synth(("245", " ", " ", [("a", "Cross-published work.")]),
                               ("010", " ", " ", [("a", "  2005028374")]),
                               leader="00763cam a2200289   4500"),
                   source="catline")
    assert work[0][0] == "ok" and work[0][2]["kind"] == "work"
    payload = work[0][2]
    cid = payload["cid"]
    # the other line owns the node, and it sits in the tombstone ledger
    ydb.set("^record", ("marc", cid), "marcxml~serline~2026-12-01~" + cid)
    mod.tombstone_idxdel(ydb, cid, "2026-12-01")
    st = mod.apply_record(payload, "catline", ydb, {}, {}, "2026", "2026-12-02")
    assert st.get("cross_owner") == 1
    assert st["writes"] == 0
    # the owner's node AND its ledger entry are intact (a non-owning
    # run never clears a ledger entry)
    assert ydb.get("^record", ("marc", cid)) == \
        ("marcxml~serline~2026-12-01~" + cid).encode("utf-8")
    assert ydb.get("^load", ("idxdel", cid)) == b"2026-12-01"
    # the owning line's own re-apply proceeds and clears (revival)
    ser = _stream(mod, _synth(("245", " ", " ", [("a", "Cross-published serial.")]),
                              ("022", " ", " ", [("l", "0022-8621")]), cid=cid),
                  source="serline")
    st2 = mod.apply_record(ser[0][2], "serline", ydb, {}, {}, "2026", "2026-12-02")
    assert "cross_owner" not in st2
    assert st2["revived"] == 1
    assert ydb.get("^load", ("idxdel", cid)) is None


def test_malformed_record_node_still_aborts():
    mod = _loader()
    ydb = FakeYDB()
    work = _stream(mod, _synth(("245", " ", " ", [("a", "Any work.")]),
                               ("010", " ", " ", [("a", "  2005028374")]),
                               leader="00763cam a2200289   4500"),
                   source="catline")
    payload = work[0][2]
    ydb.set("^record", ("marc", payload["cid"]), "value-without-tildes")
    try:
        mod.apply_record(payload, "catline", ydb, {}, {}, "2026", "2026-12-02")
        raise AssertionError("malformed node value must abort")
    except RuntimeError as exc:
        assert "malformed node value" in str(exc)


def test_main_end_to_end_cross_owned_warn(capsys):
    """Full main() rehearsal of the December 2026 live shape: a catline
    monthly whose 001 was already loaded by the other line skips it
    loudly, the rest of the file applies normally."""
    mod = _loader()
    ydb = FakeYDB()
    ydb.set("^load", ("mesh", "release"), "2026")
    # 101258277 is a fixture CATLINE record; pretend serline owns it
    ydb.set("^record", ("marc", "101258277"),
            "marcxml~serline~2026-12-01~101258277")
    rc, out = _main_run(mod, ydb, ["--source", "catline", "--file", FIXTURE],
                        capsys)
    assert rc == 0
    assert "seen=10 applied=3" in out
    assert ("WARNING: 1 records skipped, record node owned by the other "
            "source") in out
    assert "'101258277'" in out
    # never re-owned: the serline node value is untouched
    assert ydb.get("^record", ("marc", "101258277")) == \
        b"marcxml~serline~2026-12-01~101258277"


# ------------------- qual alias/exception map (queue item 4, Dec 3 2026)
# Mark's confirmed policy: MAP AND REPORT, BOTH. The map is versioned repo
# data (load/qual_alias.json); the loader gate resolves RECORDED alias
# forms to authority terms and adjudicates RECORDED (dui,qui) exceptions
# out of the drift counter - every hit COUNTED, never absorbed. $a
# heading typos stay report-only, never mapped (blast radius).


def _mesh_authority(ydb):
    """Minimal live-shaped authority: 2 descriptors, 2 qualifiers, one
    adjacency edge (D009157+Q000502), everything else non-adjacent."""
    ydb.set("^entity", ("mesh", "D009157"), "Myasthenia Gravis")
    ydb.set("^entity", ("mesh", "D003695"), "Delivery of Health Care")
    ydb.set("^entity", ("mesh", "Q000502"), "physiopathology")
    ydb.set("^entity", ("mesh", "Q000379"), "methods")
    ydb.set("^entity", ("mesh", "D009157", "qual", "Q000502"),
            "physiopathology")


def _map_file(tmp_path, aliases, exceptions, rev="2026-12-03"):
    import json
    p = tmp_path / "qual_alias.json"
    p.write_text(json.dumps({
        "map_rev": rev, "contract": "test map",
        "qualifier_form_aliases": aliases,
        "allowability_exceptions": exceptions,
    }))
    return str(p)


def test_qual_alias_map_load_contract(tmp_path):
    mod = _loader()
    ydb = FakeYDB()
    _mesh_authority(ydb)
    qrev, _ = mod.build_qual_reverse_map(ydb)
    assert qrev == {"physiopathology": "Q000502", "methods": "Q000379"}

    # absent file -> empty map, no warnings (backwards compatible)
    a, e, w = mod.load_qual_alias(str(tmp_path / "nope.json"), ydb, qrev)
    assert a == {} and e == {} and w == []

    # valid entries load with their recorded whys
    good = _map_file(
        tmp_path,
        {"pathophysiology": {"to": "physiopathology", "why": "x"}},
        [{"dui": "D003695", "qui": "Q000379", "why": "methods drift"}])
    a, e, w = mod.load_qual_alias(good, ydb, qrev)
    assert a == {"pathophysiology": "physiopathology"}
    assert list(e) == [("D003695", "Q000379")]
    assert e[("D003695", "Q000379")] == "methods drift"
    assert w == []

    # non-comparable key / unknown target / already-resolving key /
    # unknown dui / unknown qui / already-allowable pair: WARN + EXCLUDE
    bad = _map_file(
        tmp_path,
        {"Pathophysiology": {"to": "physiopathology", "why": "x"},
         "pathophysiology": {"to": "not an authority term", "why": "x"},
         "methods": {"to": "methods", "why": "x"}},
        [{"dui": "D999999", "qui": "Q000379", "why": "x"},
         {"dui": "D003695", "qui": "Q999999", "why": "x"},
         {"dui": "D009157", "qui": "Q000502", "why": "x"}])
    a, e, w = mod.load_qual_alias(bad, ydb, qrev)
    assert a == {} and e == {}
    assert len(w) == 6
    assert all("EXCLUDED" in s for s in w)

    # corrupt or structurally wrong map: trusted-repo-data ABORT
    torn = tmp_path / "torn.json"
    torn.write_text("{not json")
    _expect_value_error(
        lambda: mod.load_qual_alias(str(torn), ydb, qrev))
    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"map_rev": "x"}')
    _expect_value_error(
        lambda: mod.load_qual_alias(str(wrong), ydb, qrev))


def test_qual_alias_gate_in_apply_record():
    mod = _loader()
    ydb = FakeYDB()
    _mesh_authority(ydb)
    rev = {"Myasthenia Gravis": "D009157",
           "Delivery of Health Care": "D003695"}
    qrev = {"physiopathology": "Q000502", "methods": "Q000379"}
    recs = _stream(mod, _synth(
        ("245", " ", " ", [("a", "Qualified work.")]),
        ("650", " ", "2", [("a", "Myasthenia Gravis"),
                           ("x", "pathophysiology")]),
        leader="00763cam a2200289   4500"), source="catline")
    payload = recs[0][2]
    key = "catline:%s" % payload["cid"]

    # without the map: the alias form is unresolved evidence (pre-map
    # behavior, byte-comparable counters)
    st = mod.apply_record(payload, "catline", ydb, rev, qrev,
                          "2026", "2026-12-03")
    assert st["unresolved_sub"] == 1 and st["qual_edges"] == 0
    assert st["qual_alias_mapped"] == 0 and st["qual_exception_allowed"] == 0
    assert ydb.get("^entity",
                   ("work", key, "unresolved_subdivision", "1")) == \
        b"D009157~pathophysiology"

    # with the map: the form resolves through the alias, the leaf is
    # written on the CANONICAL QUI, the hit counted (never absorbed)
    st = mod.apply_record(payload, "catline", ydb, rev, qrev, "2026",
                          "2026-12-03",
                          qual_alias={"pathophysiology": "physiopathology"})
    assert st["qual_alias_mapped"] == 1 and st["qual_edges"] == 1
    assert st["unresolved_sub"] == 0 and st["nonallowable"] == 0
    assert ydb.get("^meshEdge",
                   (key, "D009157", "2026", "Q000502")) == b"unrated"

    # alias hit whose pair is NOT adjacent and NOT excepted: mapped but
    # still drift-counted (the map never fabricates allowability)
    recs2 = _stream(mod, _synth(
        ("245", " ", " ", [("a", "Care work.")]),
        ("650", " ", "2", [("a", "Delivery of Health Care"),
                           ("x", "pathophysiology")]),
        leader="00763cam a2200289   4500", cid="1000002"), source="catline")
    st = mod.apply_record(recs2[0][2], "catline", ydb, rev, qrev, "2026",
                          "2026-12-03",
                          qual_alias={"pathophysiology": "physiopathology"})
    assert st["qual_alias_mapped"] == 1 and st["nonallowable"] == 1
    assert st["qual_exception_allowed"] == 0

    # adjudicated exception: drift pair leaves the nonallowable counter
    recs3 = _stream(mod, _synth(
        ("245", " ", " ", [("a", "Methods work.")]),
        ("650", " ", "2", [("a", "Delivery of Health Care"),
                           ("x", "methods")]),
        leader="00763cam a2200289   4500", cid="1000003"), source="catline")
    st = mod.apply_record(recs3[0][2], "catline", ydb, rev, qrev, "2026",
                          "2026-12-03")
    assert st["nonallowable"] == 1 and st["qual_edges"] == 1
    st = mod.apply_record(recs3[0][2], "catline", ydb, rev, qrev, "2026",
                          "2026-12-03",
                          qual_exception={("D003695", "Q000379"):
                                          "methods drift"})
    assert st["nonallowable"] == 0
    assert st["qual_exception_allowed"] == 1 and st["qual_edges"] == 1
    # the leaf still writes: adjudicated practice is an EDGE, not a drop
    assert ydb.get("^meshEdge",
                   ("catline:1000003", "D003695", "2026",
                    "Q000379")) == b"unrated"


def test_main_end_to_end_qual_alias_gate(tmp_path, capsys):
    """Full main() rehearsal: the map line, the gate counters in the
    summary, the ^load bookkeeping, both leaves - and the SAME file
    reverting to pre-map behavior when no map is in force."""
    mod = _loader()
    ydb = FakeYDB()
    _mesh_authority(ydb)
    ydb.set("^load", ("mesh", "release"), "2026")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><collection>'
           + _synth(("245", " ", " ", [("a", "Care work.")]),
                    ("650", " ", "2", [("a", "Delivery of Health Care"),
                                       ("x", "methods"),
                                       ("x", "pathophysiology")]),
                    leader="00763cam a2200289   4500")
           + "</collection>")
    f = tmp_path / "care.xml"
    f.write_text(xml)
    m = _map_file(
        tmp_path,
        {"pathophysiology": {"to": "physiopathology", "why": "x"}},
        [{"dui": "D003695", "qui": "Q000379", "why": "x"}])
    rc, out = _main_run(mod, ydb, ["--source", "catline", "--file", str(f),
                                   "--qual-alias", m], capsys)
    assert rc == 0
    assert "qual alias map: rev=2026-12-03 aliases=1 exceptions=1" in out
    assert "qual alias gate: alias-mapped=1 exception-allowed=1" in out
    # no unresolved WARNs (both $x resolve - one directly, one via the
    # alias); the alias-mapped pair is NOT adjacent and NOT excepted,
    # so it still lands in the drift WARN: the map resolves forms, it
    # never fabricates allowability
    assert "unresolved against the qualifier authority" not in out
    assert "WARNING: 1 resolved (dui,qui) pairs absent" in out
    # ^load bookkeeping carries the counters
    qualalias = [subs for (name, subs) in ydb.nodes
                 if name == "^load" and subs[:2] == ("marc", "qualalias")]
    assert len(qualalias) == 1
    assert ydb.nodes[("^load", qualalias[0])] == b"mapped=1,exception=1"
    # both leaves really wrote (exception pair and alias pair alike)
    assert ydb.get("^meshEdge",
                   ("catline:1000001", "D003695", "2026",
                    "Q000379")) == b"unrated"
    assert ydb.get("^meshEdge",
                   ("catline:1000001", "D003695", "2026",
                    "Q000502")) == b"unrated"

    # no map in force: identical file, pre-map behavior + WARNs
    mod2 = _loader()
    ydb2 = FakeYDB()
    _mesh_authority(ydb2)
    ydb2.set("^load", ("mesh", "release"), "2026")
    rc2, out2 = _main_run(
        mod2, ydb2,
        ["--source", "catline", "--file", str(f),
         "--qual-alias", str(tmp_path / "absent.json")], capsys)
    assert rc2 == 0
    assert "qual alias map:" not in out2 and "qual alias gate:" not in out2
    assert "WARNING: 1 $x subdivisions unresolved" in out2
    assert "WARNING: 1 resolved (dui,qui) pairs absent" in out2
