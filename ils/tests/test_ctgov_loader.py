"""test_ctgov_loader.py - parse-contract and design tests for the
CT.gov bulk-zip baseline loader (queue item 16 leg 1).

FIXTURE HONESTY (the supp_sample.xml precedent): the corpus here is
SYNTHETIC, built in-test as one-JSON-per-shard-member inside a real
zipfile at the bulk layout. The shapes are grounded in the Dec 7
ctg_results_census measurements over the real staged zip (13 proto
keys incl. ipdSharingStatementModule, all dict-typed; 5 results keys
with adverseEventsModule absent on 203 of 81,337; versionHolder ONE
distinct value; browse D+C tagged edges with D-only ancestors; 26
instances over the 1,048,576 YDB ceiling - 17 adverseEventsModule max
2,400,198 + 9 outcomeMeasuresModule max 2,659,527); the REAL-BYTE
GATE IS THE LIVE RUN, whose census lines verify against the recorded
expectations (the item-14 doctrine verbatim).

The loader is imported lazily by file path (spec_from_file_location)
so collection is safe anywhere without YottaDB bindings. Engine
behavior is exercised through the FakeYDB seam (the marc/mesh/rxn
precedent): main() runs end-to-end over the fake, pinning the write
shapes (node, the five depth-3 attribute leaves, the module-serialize
leaves at depth 4/5, the CHUNKED marker + chunk leaves, the four
browse leaf families), the per-class census counters, the missing-UI
WARN+kept join check (planted mesh nodes mirror the live engine),
the ^load("ctgov") bookkeeping, the release-derivation contract,
idempotent re-runs and the --max smoke gate.
"""
import importlib.util
import json
import os
import zipfile

import pytest

pytestmark = pytest.mark.phase1

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
LOADER_PATH = os.path.join(ILS_DIR, "load", "ctgov_loader.py")


def _loader():
    spec = importlib.util.spec_from_file_location("ctgov_loader",
                                                  LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _expect_value_error(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError (trusted source must "
                         "abort loudly)")


def _compact(val):
    return json.dumps(val, ensure_ascii=False, separators=(",", ":"))


def _rec(nct, brief="BT", official="OT", status="RECRUITING",
         phases=("PHASE2",), stype="INTERVENTIONAL",
         version="2026-12-07", has_results=False, results=None,
         cond_browse=None, cond_anc=None, interv_browse=None,
         interv_anc=None, drop_status=False, drop_design=False):
    ps = {"identificationModule": {"nctId": nct,
                                   "briefTitle": brief,
                                   "officialTitle": official}}
    if not drop_status:
        ps["statusModule"] = {"overallStatus": status}
    if not drop_design:
        ps["designModule"] = {"studyType": stype,
                              "phases": list(phases)}
    rec = {"protocolSection": ps, "hasResults": has_results}
    ds = {}
    if version is not None:
        ds["miscInfoModule"] = {"versionHolder": version}
    if cond_browse is not None:
        ds["conditionBrowseModule"] = {
            "meshes": list(cond_browse),
            "ancestors": list(cond_anc or [])}
    if interv_browse is not None:
        ds["interventionBrowseModule"] = {
            "meshes": list(interv_browse),
            "ancestors": list(interv_anc or [])}
    if ds:
        rec["derivedSection"] = ds
    if results is not None:
        rec["resultsSection"] = results
    return rec


def _plant(tmp_path, records, plant_mesh=None,
           zip_name="ctg-studies.json.zip", extra_members=()):
    """Build the synthetic bulk zip (one JSON per shard member);
    returns the zip path. plant_mesh: {ui: name} mesh nodes planted
    into the fake BEFORE main(), mirroring the live engine."""
    d = tmp_path / "ctgov"
    d.mkdir(exist_ok=True)
    zp = d / zip_name
    with zipfile.ZipFile(zp, "w") as z:
        for i, rec in enumerate(records):
            name = rec.get("protocolSection", {}).get(
                "identificationModule", {}).get("nctId", "X")
            z.writestr("00/%s.json" % name, json.dumps(rec))
        for mname, mdata in extra_members:
            z.writestr(mname, mdata)
    return str(zp)


class _FakeYDB:
    """Dict-backed engine fake: get returns bytes, set enforces the
    loader's str-value contract and stores utf-8 bytes."""

    def __init__(self):
        self.tree = {}
        self.sets = 0

    def get(self, gl, subs):
        return self.tree.get((gl, tuple(subs)))

    def set(self, gl, subs, val):
        assert isinstance(val, str), ("loader must write str, got %r"
                                      % type(val))
        self.tree[(gl, tuple(subs))] = val.encode("utf-8")
        self.sets += 1


def _run(mod, fake, monkeypatch, zip_path, extra=None):
    monkeypatch.setattr(mod, "ensure_ydb_env", lambda: fake)
    return mod.main(["--zip-file", zip_path] + (extra or []))


# --- gates (trusted source, loud) ---

def test_malformed_nct_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("XYZ123")])
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp)


def test_both_titles_empty_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("NCT00000001", brief="",
                                official="")])
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp)


def test_missing_protocol_section_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp = _plant(tmp_path, [{"hasResults": False}])
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp)


def test_nonjson_member_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("NCT00000001")],
                extra_members=[("00/readme.txt", "hello")])
    _expect_value_error(
        lambda: _run(mod, _FakeYDB(), monkeypatch, zp))


def test_unparseable_member_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("NCT00000001")],
                extra_members=[("00/NCT00000002.json", "{bad")])
    _expect_value_error(
        lambda: _run(mod, _FakeYDB(), monkeypatch, zp))


# --- node + attribute passes ---

def test_node_and_attrs(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [_rec("NCT00000001",
                               status="COMPLETED",
                               phases=("NA", "PHASE2"))])
    assert _run(mod, fake, monkeypatch, zp) == 0
    e = "^entity"
    assert fake.tree[(e, ("ctgov", "NCT00000001"))] == b"BT"
    assert fake.tree[(e, ("ctgov", "NCT00000001", "status"))] \
        == b"COMPLETED"
    assert fake.tree[(e, ("ctgov", "NCT00000001", "phase"))] \
        == b"NA,PHASE2"  # sorted join, deterministic
    assert fake.tree[(e, ("ctgov", "NCT00000001", "type"))] \
        == b"INTERVENTIONAL"
    assert fake.tree[(e, ("ctgov", "NCT00000001", "asof"))] \
        == b"2026-12-07"
    out = capsys.readouterr().out
    assert "records=1 (full)" in out
    assert "nodes: written=1 unchanged=0" in out


def test_title_fallback_official(tmp_path, monkeypatch):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [_rec("NCT00000001", brief="")])
    _run(mod, fake, monkeypatch, zp)
    assert fake.tree[("^entity", ("ctgov", "NCT00000001"))] \
        == b"OT"


def test_attr_empty_skipped_counted(tmp_path, monkeypatch, capsys):
    # a record without designModule: phase/type skipped+counted,
    # never invented (991-record class measured live)
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [_rec("NCT00000001", drop_design=True)])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    assert (e, ("ctgov", "NCT00000001", "phase")) not in fake.tree
    assert (e, ("ctgov", "NCT00000001", "type")) not in fake.tree
    assert "skipped-empty=2" in capsys.readouterr().out


def test_has_results_flag(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [
        _rec("NCT00000001", has_results=True,
             results={"moreInfoModule": {"url": "x"}}),
        _rec("NCT00000002"),
    ])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    assert fake.tree[(e, ("ctgov", "NCT00000001",
                          "has_results"))] == b"1"
    assert (e, ("ctgov", "NCT00000002", "has_results")) \
        not in fake.tree


# --- the module-serialize contract ---

def test_proto_module_leaf_is_compact_json(tmp_path, monkeypatch):
    mod = _loader()
    fake = _FakeYDB()
    sm = {"overallStatus": "RECRUITING", "notes": "Caf\u00e9"}
    rec = _rec("NCT00000001")
    rec["protocolSection"]["oversightModule"] = sm
    zp = _plant(tmp_path, [rec])
    _run(mod, fake, monkeypatch, zp)
    leaf = fake.tree[("^entity", ("ctgov", "NCT00000001",
                                  "proto", "oversightModule"))]
    assert leaf == _compact(sm).encode("utf-8")  # non-ascii unescaped


def test_proto_list_typed_module_generic(tmp_path, monkeypatch,
                                         capsys):
    # census measured zero list-typed proto modules; the generic
    # instance loop handles them and the census counts the drift
    mod = _loader()
    fake = _FakeYDB()
    rec = _rec("NCT00000001")
    rec["protocolSection"]["ipdSharingStatementModule"] = [
        {"x": 1}, {"x": 2}]
    zp = _plant(tmp_path, [rec])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    assert fake.tree[(e, ("ctgov", "NCT00000001", "proto",
                          "ipdSharingStatementModule", "0"))] \
        == b'{"x":1}'
    out = capsys.readouterr().out
    assert "list-typed-modules=1" in out
    assert "WARNING: list-typed module instances" in out


def test_results_dict_instance(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    om = {"outcomeMeasures": [{"title": "OM1"}]}
    zp = _plant(tmp_path, [
        _rec("NCT00000001", has_results=True,
             results={"outcomeMeasuresModule": om})])
    _run(mod, fake, monkeypatch, zp)
    assert fake.tree[("^entity", ("ctgov", "NCT00000001",
                                  "results",
                                  "outcomeMeasuresModule"))] \
        == _compact(om).encode("utf-8")
    out = capsys.readouterr().out
    assert "results: instances=1 (outcomeMeasuresModule=1)" in out


def test_results_split_marker_and_chunks(tmp_path, monkeypatch,
                                         capsys):
    # the census-measured over-ceiling class: compact JSON over
    # SPLIT_AT -> CHUNKED:<n> marker + chunk leaves; reassembly is
    # byte-exact (26 instances live, max 2,659,527 bytes)
    mod = _loader()
    fake = _FakeYDB()
    payload = "x" * 1200000  # > SPLIT_AT, ascii
    big = {"moreInfoModule": {"blob": payload}}
    zp = _plant(tmp_path, [
        _rec("NCT00000001", has_results=True, results=big)])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    subs = ("ctgov", "NCT00000001", "results", "moreInfoModule")
    assert fake.tree[(e, subs)] == b"CHUNKED:2"
    c1 = fake.tree[(e, subs + ("c", "1"))]
    c2 = fake.tree[(e, subs + ("c", "2"))]
    assert (c1 + c2).decode("utf-8") == \
        _compact(big["moreInfoModule"])
    assert len(c1) <= mod.SPLIT_AT and len(c2) <= mod.SPLIT_AT
    out = capsys.readouterr().out
    assert "splits=1 chunks=2" in out


def test_split_chunks_unit_budget_and_codepoints():
    # character-boundary chunking with binary shrink: no codepoint
    # is ever split, every chunk encodes within budget, concat is
    # the identity
    mod = _loader()
    s = "a" * 30 + "\u00e9" * 40 + "\U0001f600" * 5
    chunks = mod._split_chunks(s, budget=50)
    assert "".join(chunks) == s
    for ch in chunks:
        assert len(ch.encode("utf-8")) <= 50
        ch.encode("utf-8").decode("utf-8")  # no partial codepoint


def test_split_depth_guard_aborts(tmp_path, monkeypatch):
    # a LIST-typed results instance needing a split would exceed the
    # depth-6 trigger contract: abort loud, never write past it
    mod = _loader()
    payload = "y" * 1200000
    zp = _plant(tmp_path, [
        _rec("NCT00000001", has_results=True,
             results={"oddModule": [{"blob": payload}]})])
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp)


def test_flag_true_no_section_counted(tmp_path, monkeypatch, capsys):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("NCT00000001", has_results=True,
                                results=None)])
    assert _run(mod, _FakeYDB(), monkeypatch, zp) == 0
    out = capsys.readouterr().out
    assert "true-without-section=1 false-with-section=0" in out
    assert "WARNING: results flag/payload disagreement" in out


def test_flag_false_with_section_still_loads(tmp_path, monkeypatch,
                                             capsys):
    # kept-never-dropped: the payload is authority bytes even when
    # the flag disagrees (census measured 0 live)
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [
        _rec("NCT00000001", has_results=False,
             results={"moreInfoModule": {"url": "x"}})])
    _run(mod, fake, monkeypatch, zp)
    assert ("^entity", ("ctgov", "NCT00000001", "results",
                        "moreInfoModule")) in fake.tree
    out = capsys.readouterr().out
    assert "false-with-section=1" in out
    assert "WARNING: results flag/payload disagreement" in out


# --- browse pass ---

def test_browse_leaf_shapes(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [
        _rec("NCT00000001",
             cond_browse=({"id": "D009157", "term": "Myasthenia"},
                          {"id": "C537992", "term": "SCR"}),
             cond_anc=({"id": "D009158", "term": "NMJ"},),
             interv_browse=({"id": "C000591245", "term": "Drug"},
                            {"id": "D000595", "term": "T"}),
             interv_anc=({"id": "D000596", "term": "T2"},))])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    nct = "NCT00000001"
    assert fake.tree[(e, ("ctgov", nct, "cond_browse",
                          "D009157"))] == b"D009157~Myasthenia"
    assert fake.tree[(e, ("ctgov", nct, "cond_browse",
                          "C537992"))] == b"C537992~SCR"
    assert fake.tree[(e, ("ctgov", nct, "cond_browse_anc",
                          "D009158"))] == b"D009158~NMJ"
    assert fake.tree[(e, ("ctgov", nct, "interv_browse",
                          "C000591245"))] == b"C000591245~Drug"
    assert fake.tree[(e, ("ctgov", nct, "interv_browse_anc",
                          "D000596"))] == b"D000596~T2"
    out = capsys.readouterr().out
    assert "c_D=1 c_C=1 c_anc_D=1 c_anc_C=0 | i_D=1 i_C=1" in out


def test_browse_missing_ui_warn_kept(tmp_path, monkeypatch, capsys):
    # probe-3 pattern: missing uis counted per class + WARNed + KEPT
    mod = _loader()
    fake = _FakeYDB()
    fake.tree[("^entity", ("mesh", "D009157"))] = b"Myasthenia"
    zp = _plant(tmp_path, [
        _rec("NCT00000001",
             cond_browse=({"id": "D009157", "term": "MG"},
                         {"id": "C999999", "term": "Gone"}))])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    # kept even though the engine lacks the C node (WARN+kept)
    assert fake.tree[(e, ("ctgov", "NCT00000001", "cond_browse",
                          "C999999"))] == b"C999999~Gone"
    out = capsys.readouterr().out
    assert "distinct uis=2 missing=1" in out
    assert "WARNING: missing cond_C uis kept as evidence " \
           "e.g. C999999" in out


def test_browse_missing_counted_per_distinct(tmp_path, monkeypatch,
                                             capsys):
    # the same unknown ui across records counts ONCE (the probe-3
    # distinct-set semantics, never per-edge inflation)
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [
        _rec("NCT00000001",
             cond_browse=({"id": "C999999", "term": "Gone"},)),
        _rec("NCT00000002",
             cond_browse=({"id": "C999999", "term": "Gone"},))])
    _run(mod, fake, monkeypatch, zp)
    assert "distinct uis=1 missing=1" in capsys.readouterr().out


def test_browse_bad_prefix_skipped(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [
        _rec("NCT00000001",
             cond_browse=({"id": "X123456", "term": "Odd"},))])
    _run(mod, fake, monkeypatch, zp)
    e = "^entity"
    assert (e, ("ctgov", "NCT00000001", "cond_browse",
                "X123456")) not in fake.tree
    out = capsys.readouterr().out
    assert "bad=1" in out


# --- bookkeeping, release, CLI ---

def test_release_derived_from_version_holder(tmp_path, monkeypatch):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [_rec("NCT00000001", version="2026-12-07")])
    _run(mod, fake, monkeypatch, zp)
    assert fake.tree[("^load", ("ctgov", "release"))] \
        == b"2026-12-07"
    ts = fake.tree[("^load", ("ctgov", "asof"))].decode()
    assert fake.tree[("^load", ("ctgov", "nodes", ts))] \
        .startswith(b"2026-12-07,")


def test_release_override(tmp_path, monkeypatch):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [_rec("NCT00000001")])
    _run(mod, fake, monkeypatch, zp, extra=["--release", "2026-12-08"])
    assert fake.tree[("^load", ("ctgov", "release"))] == b"2026-12-08"


def test_release_missing_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("NCT00000001", version=None)])
    with pytest.raises(SystemExit):
        _run(mod, _FakeYDB(), monkeypatch, zp)


def test_bookkeeping_nine_nodes(tmp_path, monkeypatch):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [_rec("NCT00000001")])
    _run(mod, fake, monkeypatch, zp)
    load_keys = [k for (g, k) in fake.tree if g == "^load"]
    assert len(load_keys) == 9
    for key in ("release", "source", "zip_sha256", "asof"):
        assert ("^load", ("ctgov", key)) in fake.tree
    ts = fake.tree[("^load", ("ctgov", "asof"))].decode()
    for key in ("nodes", "attrs", "proto", "results", "browse"):
        assert ("^load", ("ctgov", key, ts)) in fake.tree
    # the provenance anchor records the zip's sha256
    import hashlib
    h = hashlib.sha256()
    with open(zp, "rb") as f:
        h.update(f.read())
    assert fake.tree[("^load", ("ctgov", "zip_sha256"))] \
        == h.hexdigest().encode()


def test_idempotent_rerun(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp = _plant(tmp_path, [
        _rec("NCT00000001", has_results=True,
             results={"moreInfoModule": {"url": "x"}},
             cond_browse=({"id": "D009157", "term": "MG"},))])
    _run(mod, fake, monkeypatch, zp)
    sets1 = fake.sets
    _run(mod, fake, monkeypatch, zp)
    out = capsys.readouterr().out
    # zero DATA writes on the re-run (only the 9 bookkeeping sets)
    assert fake.sets == sets1 + 9
    assert "nodes: written=0 unchanged=1" in out
    assert "splits=0 chunks=0" in out


def test_max_smoke_partial(tmp_path, monkeypatch, capsys):
    mod = _loader()
    zp = _plant(tmp_path, [_rec("NCT00000001"),
                          _rec("NCT00000002")])
    assert _run(mod, _FakeYDB(), monkeypatch, zp,
                extra=["--max", "1"]) == 0
    out = capsys.readouterr().out
    assert "records=1 (partial)" in out


def test_missing_zip_systemexit(tmp_path, monkeypatch):
    mod = _loader()
    with pytest.raises(SystemExit):
        _run(mod, _FakeYDB(), monkeypatch,
             str(tmp_path / "nope.zip"))


def test_html_as_zip_fails_loud(tmp_path, monkeypatch):
    # the probe-bite-1 NIH lesson pinned as a test
    mod = _loader()
    zp = tmp_path / "fake.zip"
    zp.write_text("<html>not a zip</html>")
    with pytest.raises(Exception):
        _run(mod, _FakeYDB(), monkeypatch, str(zp))
