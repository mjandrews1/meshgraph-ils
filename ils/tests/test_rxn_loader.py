"""test_rxn_loader.py - parse-contract and design tests for the RxNorm
native-release loader (queue item 15).

FIXTURE HONESTY (the supp_sample.xml precedent, queue item 14): the
corpora here are SYNTHETIC, built in-test as RRF text wrapped in a real
zipfile at the REAL member paths (rrf/RXNCONSO.RRF, rrf/RXNREL.RRF) -
the sandbox cannot reach the licensed 262MB full release, and no
real bytes of it exist outside Mark's storage. The shapes are grounded
in the techdoc column layouts and the Dec 5-6 2026 probe measurements
(19/17 pipe-fields with trailing empties, SAB=RXNORM filter classes,
AUI-level rows with empty RXCUIs, the STYPE literals CUI/AUI - the
Dec 6 rxn_stype probe's live census: 1,686,608 CUI/CUI + 588,261
AUI/AUI, zero others; the RELA-empty fallback, the co-CUI crosswalk
artifact scrx_scr_rx_pairs.tsv); the REAL-BYTE GATE IS THE LIVE RUN,
whose census lines verify against the recorded expectations (the
item-14 doctrine verbatim). The first fixture build carried the
field-NAME-derived literals RXCUI/RXAUI - the same wrong assumption
the loader's first gate made, disproven by the Dec 6 probe and by the
Dec 5 live zero-edges run; the odd-typed regression test pins the
class.

The loader is imported lazily by file path (spec_from_file_location)
so collection is safe anywhere without YottaDB bindings: nothing here
touches the engine. Engine behavior is exercised where the engine
exists, plus the engine-free main() end-to-ends here over a FakeYDB
seam (the marc/mesh-loader precedent): main() is driven through its
real print contract with the parse writing into a dict-backed fake,
which pins the write shapes (canonical node + tty leaf, the
depth-5 identity-in-subscript rel leaf, the mesh-side crosswalk
leaf), the censuses and cross-check WARNs, the ^load bookkeeping,
idempotent re-runs and --max smoke gating all three passes.
"""
import importlib.util
import io
import os
import zipfile

import pytest

pytestmark = pytest.mark.phase1

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
LOADER_PATH = os.path.join(ILS_DIR, "load", "rxn_loader.py")


def _loader():
    spec = importlib.util.spec_from_file_location("rxn_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _expect_value_error(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError (trusted source must abort loudly)")


# --- synthetic RRF row builders (19/17 pipe fields, trailing empties,
# mirroring the probe-measured live shapes) ---

def _conso_row(rxcui, lat="ENG", sab="RXNORM", tty="SCD", stre="Name",
               suppress="N", cvf=""):
    fields = [rxcui, lat, "TS", "LUI", "STT", "SUI", "ISPREF", "RXAUI",
              "SAUI", "SCUI", "SDUI", sab, tty, "CODE", stre, "SRL",
              suppress, cvf, ""]
    return "|".join(fields)


def _rel_row(rxcui1, stype1="CUI", rel="has_ingredient", rxcui2="",
             stype2="CUI", rela="has_ingredient", sab="RXNORM"):
    fields = [rxcui1, "RXAUI1", stype1, rel, rxcui2, "RXAUI2", stype2,
              rela, "RUI", "SRUI", sab, "SL", "DIR", "SUPPRESS", "CVF",
              "", ""]
    return "|".join(fields)


def _plant(tmp_path, conso_lines, rel_lines, xwalk_text,
           zip_name="RxNorm_full_11022026.zip", plant_mesh=None):
    """Build the synthetic release zip + crosswalk artifact in tmp_path
    (real zipfile, real member paths); returns (zip_path, xwalk_path).
    plant_mesh: optional {scr_ui: name} SCR nodes planted into the fake
    BEFORE main(), mirroring the live item-14 mesh C-nodes."""
    d = tmp_path / "rxn"
    d.mkdir(exist_ok=True)
    zp = d / zip_name
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("rrf/RXNCONSO.RRF",
                   ("\r\n".join(conso_lines) + "\r\n") if conso_lines
                   else "")
        z.writestr("rrf/RXNREL.RRF",
                   ("\r\n".join(rel_lines) + "\r\n") if rel_lines
                   else "")
    xp = d / "scrx_scr_rx_pairs.tsv"
    xp.write_text(xwalk_text, encoding="utf-8")
    return str(zp), str(xp)


class _FakeYDB:
    """Dict-backed engine fake: get returns bytes, set enforces the
    loader's str-value contract and stores utf-8 bytes (the
    _needs_write gate compares against label.encode)."""

    def __init__(self):
        self.tree = {}
        self.sets = 0

    def get(self, gl, subs):
        return self.tree.get((gl, subs))

    def set(self, gl, subs, val):
        assert isinstance(val, str), "loader must write str, got %r" % type(val)
        self.tree[(gl, subs)] = val.encode("utf-8")
        self.sets += 1


def _run(mod, fake, monkeypatch, zip_path, xwalk_path, extra=None):
    monkeypatch.setattr(mod, "ensure_ydb_env", lambda: fake)
    return mod.main(["--zip-file", zip_path, "--xwalk-file", xwalk_path]
                    + (extra or []))


# --- parse contract ---

def test_iter_conso_yields_all_sab_rows():
    # EVERY row, ALL SABs: the SAB filter is main()'s; non-RXNORM rows
    # are census-only and never gated here (mechanical shape only).
    mod = _loader()
    rows = "\r\n".join([
        _conso_row("101", stre="Drug A"),
        _conso_row("202", sab="MMSL", tty="DP", stre="MMSL atom"),
    ]) + "\r\n"
    got = list(mod.iter_conso(io.StringIO(rows)))
    assert got == [("101", "ENG", "RXNORM", "SCD", "Drug A", "N", ""),
                   ("202", "ENG", "MMSL", "DP", "MMSL atom", "N", "")], got


def test_iter_conso_short_row_aborts():
    mod = _loader()
    rows = _conso_row("101") + "\r\n" + "a|b|c\r\n"
    _expect_value_error(lambda: list(mod.iter_conso(io.StringIO(rows))))


def test_iter_rel_yields_rows():
    mod = _loader()
    rows = "\r\n".join([
        _rel_row("101", rxcui2="202"),
        _rel_row("101", stype1="AUI", stype2="AUI", rela=""),
    ]) + "\r\n"
    got = list(mod.iter_rel(io.StringIO(rows)))
    assert got == [("101", "CUI", "has_ingredient", "202", "CUI",
                    "has_ingredient", "RXNORM"),
                   ("101", "AUI", "has_ingredient", "", "AUI", "",
                    "RXNORM")], got


def test_iter_rel_short_row_aborts():
    mod = _loader()
    rows = _rel_row("101", rxcui2="202") + "\r\n" + "a|b\r\n"
    _expect_value_error(lambda: list(mod.iter_rel(io.StringIO(rows))))


# --- node pass design: canonical name + tty leaf ---

def test_canonical_tty_priority_and_leaf(tmp_path, monkeypatch, capsys):
    # SCD beats SY (the design's RxNorm-name choice); the tty leaf
    # carries the CANONICAL atom's TTY, not the last one seen.
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", tty="SY", stre="drug a lowercase"),
                     _conso_row("101", tty="SCD", stre="Drug A Product")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    assert _run(mod, fake, monkeypatch, zp, xp) == 0
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"Drug A Product"
    assert fake.tree[("^entity", ("rxnorm", "101", "tty"))] == b"SCD"
    assert "disagreements=0" in capsys.readouterr().out


def test_canonical_disagreement_counted_warned(tmp_path, monkeypatch,
                                               capsys):
    # two SAME-CLASS atoms with divergent STRs: kept-first + WARNed,
    # the NLM cross-record fact class (a lower-class synonym never
    # counts as a disagreement - different TTY is by-design divergence)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", tty="SCD", stre="Drug A Product"),
                     _conso_row("101", tty="SCD", stre="Drug A Product ALT"),
                     _conso_row("101", tty="SY", stre="drug a")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "disagreements=1" in out
    assert "WARNING: 1 same-class atoms with a divergent STR" in out
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"Drug A Product"


def test_current_beats_suppressed_higher_tty(tmp_path, monkeypatch):
    # a suppressed SCD loses to a CURRENT SYN: the canonical name must
    # never come from an obsolete atom while a current one exists
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", tty="SCD", stre="Obsolete Product",
                                suppress="O"),
                     _conso_row("101", tty="SYN", stre="old name")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"old name"
    assert fake.tree[("^entity", ("rxnorm", "101", "tty"))] == b"SYN"


def test_eng_beats_non_eng_same_class(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", tty="SYN", lat="FRE", stre="nom"),
                     _conso_row("101", tty="SYN", lat="ENG",
                                stre="english name")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"english name"
    out = capsys.readouterr().out
    assert "non-eng=1" in out


def test_suppressed_only_rxcui_still_loads(tmp_path, monkeypatch, capsys):
    # an RXCUI whose every atom is suppressed still gets its node
    # (kept-never-dropped), counted in the canonical census
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", tty="SCD", stre="Dead Product",
                                suppress="O")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"Dead Product"
    out = capsys.readouterr().out
    assert "canonical-suppressed=1" in out


def test_nonascii_name_census(tmp_path, monkeypatch, capsys):
    # non-ASCII canonical names are census facts, never aborts (the
    # live SCR precedent: 12 non-ascii names in supp2026)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", tty="SCD",
                                stre="Caf\u00e9ine 500", cvf="4096")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "nonascii=1 e.g. 'Caf\u00e9ine 500'" in out
    assert "cvf4096=1" in out
    assert fake.tree[("^entity", ("rxnorm", "101"))] == \
        "Caf\u00e9ine 500".encode("utf-8")


def test_malformed_rxcui_aborts(tmp_path, monkeypatch):
    # a load-scope row's own key gate: non-numeric RXCUI aborts
    mod = _loader()
    zp, xp = _plant(tmp_path,
                    [_conso_row("X1", stre="Bad")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp, xp)


def test_empty_str_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp, xp)


def test_non_rxnorm_rows_counted_never_gated(tmp_path, monkeypatch, capsys):
    # other-SAB rows are staging-side under the license: counted in the
    # census, never loaded, and NEVER able to abort the load (a bad
    # RXCUI or empty STR on an MMSL row is NLM's fact about MMSL)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("X9", sab="MMSL", tty="DP", stre=""),
                     _conso_row("101", stre="Drug A")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    assert _run(mod, fake, monkeypatch, zp, xp) == 0
    out = capsys.readouterr().out
    assert "MMSL=1" in out
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"Drug A"
    assert ("^entity", ("rxnorm", "X9")) not in fake.tree


# --- rel pass design ---

def test_rel_edge_identity_in_subscript(tmp_path, monkeypatch, capsys):
    # the tree-number precedent: (rxnorm, cui1, "rel", label, cui2) =
    # label~cui2 - re-runs exact, pair space directly walkable
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A"),
                     _conso_row("202", tty="IN", stre="Ingredient X")],
                    [_rel_row("101", rela="has_ingredient", rxcui2="202")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity",
                      ("rxnorm", "101", "rel", "has_ingredient",
                       "202"))] == b"has_ingredient~202"
    out = capsys.readouterr().out
    assert ("rel rxnorm: rows=1 cui-level=1 aui-level=0 cui-empty=0 "
           "unlabeled=0 odd-typed=0") in out
    assert "rel edges: leaves written=1 unchanged=0 (full)" in out


def test_rel_aui_level_and_non_rxnorm_skipped(tmp_path, monkeypatch,
                                              capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [_rel_row("101", stype1="AUI", stype2="AUI",
                              rxcui2=""),
                     _rel_row("101", sab="MMSL", rela="has_inactive_ingredient",
                              rxcui2="202")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "aui-level=1" in out
    assert "MMSL=1" in out  # the rel sab-top census
    assert not any(len(k[1]) == 5 and k[1][2] == "rel" for k in fake.tree)


def test_rel_rela_empty_falls_back_to_rel(tmp_path, monkeypatch):
    # the Metathesaurus slice's 736,380 empty-RELA isa rows are the
    # recorded live case: the label falls back to REL
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A"),
                     _conso_row("202", tty="IN", stre="Ingredient X")],
                    [_rel_row("101", rel="isa", rela="", rxcui2="202")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity",
                      ("rxnorm", "101", "rel", "isa", "202"))] == b"isa~202"


def test_rel_unlabeled_kept_empty_label(tmp_path, monkeypatch, capsys):
    # both RELA and REL empty: kept-never-dropped with an empty label,
    # counted unlabeled (the census prints the live count)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A"),
                     _conso_row("202", tty="IN", stre="Ingredient X")],
                    [_rel_row("101", rel="", rela="", rxcui2="202")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity",
                      ("rxnorm", "101", "rel", "", "202"))] == b"~202"
    out = capsys.readouterr().out
    assert "unlabeled=1" in out
    assert "(empty)=1" in out


def test_rel_duplicate_row_is_noop(tmp_path, monkeypatch, capsys):
    # duplicate (cui1, label, cui2) rows are harmless by construction:
    # first write, then unchanged-skip; rows-minus-leaves is the dup
    # census on a fresh run (deliberately no dedupe memory at
    # millions-scale - the supp mapped_to set does not scale here)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A"),
                     _conso_row("202", tty="IN", stre="Ingredient X")],
                    [_rel_row("101", rela="has_ingredient", rxcui2="202"),
                     _rel_row("101", rela="has_ingredient", rxcui2="202")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "cui-level=2" in out
    assert "rel edges: leaves written=1 unchanged=1 (full)" in out


def test_rel_missing_target_and_source_warned_kept(tmp_path, monkeypatch,
                                                   capsys):
    # dangling references are cross-check facts: counted + WARNed +
    # KEPT as rel evidence (spurious under --max, the flag prints)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [_rel_row("101", rela="has_ingredient", rxcui2="999"),
                     _rel_row("777", rela="has_ingredient", rxcui2="101")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "WARNING: 1 relation target RXCUIs not loaded" in out
    assert "e.g. 999" in out
    assert "WARNING: 1 relation source RXCUIs not loaded" in out
    assert "e.g. 777" in out
    assert fake.tree[("^entity",
                      ("rxnorm", "101", "rel", "has_ingredient",
                       "999"))] == b"has_ingredient~999"


def test_rel_malformed_rxcui_aborts(tmp_path, monkeypatch):
    mod = _loader()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [_rel_row("101", rela="has_ingredient", rxcui2="X2")],
                    "scr_ui\trxcui\tumls_cui\n")
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp, xp)


def test_rel_cui_empty_counted_skipped(tmp_path, monkeypatch, capsys):
    # typed RXCUI with an EMPTY RXCUI field: an odd reference, counted
    # + WARNed + skipped (a reference's emptiness is NLM's fact, not a
    # load gate; a malformed key still aborts)
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [_rel_row("101", rela="has_ingredient", rxcui2="")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "cui-empty=1" in out
    assert ("WARNING: 1 CUI-typed relation rows with an empty RXCUI "
            "field") in out
    assert not any(len(k[1]) > 2 and k[1][2] == "rel" for k in fake.tree)


def test_rel_odd_stype_literal_skipped_counted(tmp_path, monkeypatch,
                                               capsys):
    # THE DEC 6 LIVE BUG, PINNED: the corpus's STYPE literals are
    # CUI/AUI (rxn_stype probe, live), NOT RXCUI/RXAUI as the column
    # names suggest. The first gate build compared against "RXCUI",
    # matched NOTHING, and the Dec 5 live run wrote ZERO edges with
    # cui-level=0 (all 2,274,869 rows fell into the aui-level
    # catch-all). A row with an unexpected STYPE literal (renamed or
    # mixed, e.g. "SCUI"/"CUI") is now counted + WARNed + skipped as
    # odd-typed, separated from the AUI class - a literal drift is a
    # census fact, never a silent zero-edges load
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A"),
                     _conso_row("202", tty="IN", stre="Ingredient X")],
                    [_rel_row("101", stype1="RXCUI", stype2="RXCUI",
                              rela="has_ingredient", rxcui2="202"),
                     _rel_row("101", stype1="SCUI", stype2="CUI",
                              rela="has_ingredient", rxcui2="202")],
                    "scr_ui\trxcui\tumls_cui\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert ("cui-level=0 aui-level=0 cui-empty=0 unlabeled=0 "
            "odd-typed=2") in out
    assert ("WARNING: 2 RXNREL rows with unexpected STYPE literals"
            " (skipped, counted; a release shape drift is a census "
            "fact, not a load gate) e.g. RXCUI/RXCUI") in out
    assert not any(len(k[1]) == 5 and k[1][2] == "rel" for k in fake.tree)


# --- xwalk pass design ---

def test_xwalk_leaf_shape_mesh_side(tmp_path, monkeypatch, capsys):
    # the crosswalk lands on the MESH side under the live SCR C-nodes
    # (13a reads SCR-side), identity-in-subscript; a benign identical
    # mesh_desc upsert per write (the proven adjacency class)
    mod = _loader()
    fake = _FakeYDB()
    fake.tree[("^entity", ("mesh", "C000001"))] = b"Warfarin"
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Warfarin")],
                    [],
                    "C000001\t101\tC0000001\n")
    _run(mod, fake, monkeypatch, zp, xp)
    assert fake.tree[("^entity",
                      ("mesh", "C000001", "rxnorm", "101"))] == b"101"
    out = capsys.readouterr().out
    assert "xwalk: pairs=1 leaves written=1 unchanged=0 (full) header=0" \
        in out


def test_xwalk_header_tolerated(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [],
                    "scr_ui\trxcui\tumls_cui\nC000001\t101\tC0000001\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "header=1" in out
    assert "pairs=1" in out


def test_xwalk_missing_scr_and_rxcui_warned_kept(tmp_path, monkeypatch,
                                                 capsys):
    # the artifact's own cross-checks: an SCR not in the engine (no
    # mesh load / spurious under --max) and an RXCUI not loaded this
    # run (the level-0 vintage vs the native release) - counted +
    # WARNed, kept-never-dropped
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [],
                    "C000099\t707\tC0000099\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "WARNING: 1 crosswalk SCRs not present in the engine" in out
    assert "e.g. C000099" in out
    assert "WARNING: 1 crosswalk RXCUIs not loaded this run" in out
    assert "e.g. 707" in out
    assert fake.tree[("^entity",
                      ("mesh", "C000099", "rxnorm", "707"))] == b"707"


def test_xwalk_malformed_pair_aborts(tmp_path, monkeypatch):
    # our own artifact: the gates must hold trivially; abort loud
    mod = _loader()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [],
                    "D000001\t101\tC0000001\n")
    with pytest.raises(ValueError):
        _run(mod, _FakeYDB(), monkeypatch, zp, xp)


def test_xwalk_duplicate_pair_is_noop(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [],
                    "C000001\t101\tC0000001\n"
                    "C000001\t101\tC0000001\n")
    _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "pairs=2 leaves written=1 unchanged=1 (full)" in out


# --- CLI contract ---

def test_release_derived_from_zip_name(tmp_path, monkeypatch, capsys):
    # the zip IS the release evidence: its filename's date overrides
    # the --release default (the version-in-force binding requirement)
    mod = _loader()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [], "scr_ui\trxcui\tumls_cui\n",
                    zip_name="RxNorm_full_09152026.zip")
    _run(mod, _FakeYDB(), monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert "RxNorm load release=09152026" in out


def test_explicit_release_wins(tmp_path, monkeypatch, capsys):
    mod = _loader()
    zp, xp = _plant(tmp_path,
                    [_conso_row("101", stre="Drug A")],
                    [], "scr_ui\trxcui\tumls_cui\n")
    _run(mod, _FakeYDB(), monkeypatch, zp, xp, ["--release", "9999"])
    assert "RxNorm load release=9999" in capsys.readouterr().out


def test_missing_zip_systemexit(tmp_path, monkeypatch):
    mod = _loader()
    with pytest.raises(SystemExit):
        _run(mod, _FakeYDB(), monkeypatch,
             str(tmp_path / "nope.zip"), str(tmp_path / "nope.tsv"))


def test_missing_xwalk_systemexit(tmp_path, monkeypatch):
    mod = _loader()
    zp, _xp = _plant(tmp_path,
                     [_conso_row("101", stre="Drug A")],
                     [], "scr_ui\trxcui\tumls_cui\n")
    with pytest.raises(SystemExit):
        _run(mod, _FakeYDB(), monkeypatch, zp,
             str(tmp_path / "nope.tsv"))


def test_zip_member_missing_systemexit(tmp_path, monkeypatch):
    mod = _loader()
    d = tmp_path / "rxn"
    d.mkdir(exist_ok=True)
    zp = d / "RxNorm_full_11022026.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("readme.txt", "not the release")
    with pytest.raises(SystemExit):
        _run(mod, _FakeYDB(), monkeypatch, str(zp),
             str(d / "scrx_scr_rx_pairs.tsv"))


def test_html_served_as_zip_aborts_loudly(tmp_path, monkeypatch):
    # the probe-bite-1 lesson, pinned: NIH URLs served a styled 4,596-
    # byte HTML page with HTTP 200; the loader never downloads, but a
    # mis-staged zip of that class fails LOUD at the zipfile magic gate
    mod = _loader()
    d = tmp_path / "rxn"
    d.mkdir(exist_ok=True)
    zp = d / "RxNorm_full_11022026.zip"
    zp.write_bytes(b"<html><body>styled error page</body></html>")
    xp = d / "scrx_scr_rx_pairs.tsv"
    xp.write_text("scr_ui\trxcui\tumls_cui\n", encoding="utf-8")
    with pytest.raises(zipfile.BadZipFile):
        _run(mod, _FakeYDB(), monkeypatch, str(zp), str(xp))


# --- main() end-to-end: the bite garden ---

_GARDEN_CONSO = [
    _conso_row("101", tty="SCD", stre="Drug A Product"),
    _conso_row("101", tty="SY", stre="drug a"),
    _conso_row("101", tty="SCD", stre="Drug A Product ALT"),
    _conso_row("202", tty="IN", stre="Ingredient X"),
    _conso_row("303", tty="SCD", stre="Obsolete Product", suppress="O"),
    _conso_row("303", tty="SYN", stre="old name"),
    _conso_row("404", tty="SCD", stre="Caf\u00e9ine 500", cvf="4096"),
    _conso_row("505", sab="MMSL", tty="DP", stre="MMSL Atom"),
]

_GARDEN_REL = [
    _rel_row("101", rela="has_ingredient", rxcui2="202"),
    _rel_row("101", rela="has_ingredient", rxcui2="202"),
    _rel_row("202", rel="isa", rela="", rxcui2="303"),
    _rel_row("101", stype1="AUI", stype2="AUI", rxcui2=""),
    _rel_row("101", stype1="RXCUI", stype2="RXCUI",
             rela="has_ingredient", rxcui2="606"),
    _rel_row("101", sab="MMSL", rela="has_inactive_ingredient",
             rxcui2="202"),
    _rel_row("101", rela="has_ingredient", rxcui2=""),
    _rel_row("101", rel="", rela="", rxcui2="404"),
    _rel_row("101", rela="has_ingredient", rxcui2="999"),
]

_GARDEN_XWALK = (
    "scr_ui\trxcui\tumls_cui\n"
    "C000001\t101\tC0000001\n"
    "C000002\t202\tC0000002\n"
    "C000002\t101\tC0000003\n"
    "C000099\t707\tC0000099\n"
)


def test_main_end_to_end(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    # the live item-14 SCR C-nodes, planted: the crosswalk joins them
    fake.tree[("^entity", ("mesh", "C000001"))] = b"SCR One"
    fake.tree[("^entity", ("mesh", "C000002"))] = b"SCR Two"
    zp, xp = _plant(tmp_path, _GARDEN_CONSO, _GARDEN_REL, _GARDEN_XWALK)
    rc = _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert rc == 0
    # node pass: 8 rows (1 MMSL staging-side), 7 RXNORM atoms, 4 RXCUIs
    assert ("conso: rows=8 rxnorm-rows=7 rxcuis=4 nodes: written=4 "
            "unchanged=0 (full)") in out
    assert "tty leaves: written=4 unchanged=0" in out
    # canonical shapes: SCD-first for 101, current-SYN for 303
    assert fake.tree[("^entity", ("rxnorm", "101"))] == b"Drug A Product"
    assert fake.tree[("^entity", ("rxnorm", "101", "tty"))] == b"SCD"
    assert fake.tree[("^entity", ("rxnorm", "303"))] == b"old name"
    assert fake.tree[("^entity", ("rxnorm", "303", "tty"))] == b"SYN"
    assert fake.tree[("^entity", ("rxnorm", "404"))] == \
        "Caf\u00e9ine 500".encode("utf-8")
    # the MMSL-staging row loaded nothing
    assert ("^entity", ("rxnorm", "505")) not in fake.tree
    # rel pass: 9 rows, 8 RXNORM, 1 aui-level, 1 odd-typed (the Dec 6
    # live-literal bug class: "RXCUI" is not a corpus literal), 1
    # cui-empty, 5 CUI-level, 1 unlabeled; 4 distinct leaves (the
    # duplicate row is an unchanged no-op)
    assert ("rel rxnorm: rows=8 cui-level=5 aui-level=1 cui-empty=1 "
            "unlabeled=1 odd-typed=1") in out
    assert "rel edges: leaves written=4 unchanged=1 (full)" in out
    assert fake.tree[("^entity", ("rxnorm", "101", "rel",
                                 "has_ingredient",
                                 "202"))] == b"has_ingredient~202"
    assert fake.tree[("^entity", ("rxnorm", "202", "rel", "isa",
                                 "303"))] == b"isa~303"
    assert fake.tree[("^entity", ("rxnorm", "101", "rel", "",
                                 "404"))] == b"~404"
    assert fake.tree[("^entity", ("rxnorm", "101", "rel",
                                 "has_ingredient",
                                 "999"))] == b"has_ingredient~999"
    # the odd-typed row's would-be leaf is NOT written (the wrong-
    # literal class loads nothing)
    assert ("^entity", ("rxnorm", "101", "rel", "has_ingredient",
                        "606")) not in fake.tree
    # xwalk pass: header + 4 pairs; C000099/707 both missing, kept
    assert "xwalk: pairs=4 leaves written=4 unchanged=0 (full) header=1" \
        in out
    assert fake.tree[("^entity",
                      ("mesh", "C000001", "rxnorm", "101"))] == b"101"
    assert fake.tree[("^entity",
                      ("mesh", "C000002", "rxnorm", "202"))] == b"202"
    assert fake.tree[("^entity",
                      ("mesh", "C000002", "rxnorm", "101"))] == b"101"
    assert fake.tree[("^entity",
                      ("mesh", "C000099", "rxnorm", "707"))] == b"707"
    # the WARN garden
    assert "WARNING: 1 same-class atoms with a divergent STR" in out
    assert ("WARNING: 1 RXNREL rows with unexpected STYPE literals"
            " (skipped, counted; a release shape drift is a census "
            "fact, not a load gate) e.g. RXCUI/RXCUI") in out
    assert ("WARNING: 1 CUI-typed relation rows with an empty RXCUI "
            "field") in out
    assert "WARNING: 1 relation target RXCUIs not loaded" in out
    assert "e.g. 999" in out
    assert "WARNING: 1 crosswalk SCRs not present in the engine" in out
    assert "e.g. C000099" in out
    assert "WARNING: 1 crosswalk RXCUIs not loaded this run" in out
    assert "e.g. 707" in out
    # ^load bookkeeping: the eight unconditional nodes
    assert ("^load", ("rxnorm", "release")) in fake.tree
    assert ("^load", ("rxnorm", "source")) in fake.tree
    assert ("^load", ("rxnorm", "zip_sha256")) in fake.tree
    assert ("^load", ("rxnorm", "xwalk_source")) in fake.tree
    assert ("^load", ("rxnorm", "asof")) in fake.tree
    assert any(k[0] == "^load" and k[1][:2] == ("rxnorm", "nodes")
               for k in fake.tree)
    assert any(k[0] == "^load" and k[1][:2] == ("rxnorm", "rels")
               for k in fake.tree)
    assert any(k[0] == "^load" and k[1][:2] == ("rxnorm", "xwalk")
               for k in fake.tree)


def test_main_idempotent_re_run(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    fake.tree[("^entity", ("mesh", "C000001"))] = b"SCR One"
    fake.tree[("^entity", ("mesh", "C000002"))] = b"SCR Two"
    zp, xp = _plant(tmp_path, _GARDEN_CONSO, _GARDEN_REL, _GARDEN_XWALK)
    _run(mod, fake, monkeypatch, zp, xp)
    capsys.readouterr()
    sets_before = fake.sets
    rc = _run(mod, fake, monkeypatch, zp, xp)
    out = capsys.readouterr().out
    assert rc == 0
    # every node and leaf is value-identical: zero data writes; the
    # only sets left are the eight unconditional ^load bookkeeping
    # nodes (release/source/zip_sha256/xwalk_source/asof same-key,
    # nodes/rels/xwalk ts-keyed)
    assert fake.sets - sets_before == 8
    assert ("conso: rows=8 rxnorm-rows=7 rxcuis=4 nodes: written=0 "
            "unchanged=4 (full)") in out
    assert "tty leaves: written=0 unchanged=4" in out
    assert "rel edges: leaves written=0 unchanged=5 (full)" in out
    assert "xwalk: pairs=4 leaves written=0 unchanged=4 (full) header=1" \
        in out


def test_main_max_smoke_partial_all_three_passes(tmp_path, monkeypatch,
                                                 capsys):
    mod = _loader()
    fake = _FakeYDB()
    zp, xp = _plant(tmp_path, _GARDEN_CONSO, _GARDEN_REL, _GARDEN_XWALK)
    rc = _run(mod, fake, monkeypatch, zp, xp, ["--max", "1"])
    out = capsys.readouterr().out
    assert rc == 0
    # --max gates ALL THREE passes (a smoke must never mint the full
    # relation set), and the partial flag prints on every pass line
    assert "rxcuis=1" in out
    assert "nodes: written=1 unchanged=0 (partial)" in out
    assert "rel edges: leaves written=1 unchanged=0 (partial)" in out
    assert "xwalk: pairs=1 leaves written=1 unchanged=0 (partial)" in out
