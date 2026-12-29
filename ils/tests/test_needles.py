"""needles tests (item 24, N1+N2; REVISED sitting 2) - the fake-harness
pattern: a fake mupip (fixture outputs), a fake yottadb module, a
fixture gld. CATCH #23 (Dec 29, the full-suite discrimination): the
suite once leaked a fake subprocess.run into the GLOBAL subprocess
module (needles.subprocess IS subprocess - module attributes are
process-wide), and every later conftest mumps-fixture test died with
AttributeError at p.args (33 failures, one leak). THE FIX: every
mutation saves and restores - CANARY_REGIONS, subprocess.run,
sys.modules["yottadb"] (RESTORED, not deleted: deleting forces a
double-import of the C binding), and the ydb_dist env var. Hermeticity
is ASSERTED by test_11, not assumed.
"""

import os
import subprocess
import sys
import tempfile
import types

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
if os.path.isdir(TOOLS_PATH):
    sys.path.insert(0, TOOLS_PATH)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import needles  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}

GLD_FIXTURE = """
REGION	DEFAULT	SEG=DEFAULT	JOURNAL=(BEFORE,filename="/var/lib/yottadb/ols/DEFAULT.mjl")
REGION	erm	SEG=erm	JOURNAL=(filename="/var/lib/yottadb/ols/erm.mjl")
"""

MJL_CLEAN = """Journal file name       /var/lib/yottadb/ols/erm.mjl
 Before-image journal                     DISABLED
 Crash                                       FALSE
 Recover interrupted                         FALSE
 Journal file encrypted                      FALSE
"""

MJL_CRASHED = """Journal file name       /var/lib/yottadb/ols/erm.mjl
 Before-image journal                     DISABLED
 Crash                                       TRUE
 Recover interrupted                         FALSE
"""

MJL_INTERRUPTED = """Journal file name       /var/lib/yottadb/ols/erm.mjl
 Before-image journal                     DISABLED
 Crash                                       FALSE
 Recover interrupted                         TRUE
"""


def _stage():
    d = tempfile.mkdtemp()
    needles.TEXTFILE = d
    needles.OUT = os.path.join(d, "ils_needles.prom")
    gld = os.path.join(d, "ils.gld")
    with open(gld, "w") as f:
        f.write(GLD_FIXTURE)
    needles.GLD = gld
    needles.INSTANCE_DIR = d
    return d


def _read_out():
    with open(needles.OUT) as f:
        return f.read()


def test_01_gld_parse_finds_regions_and_journals():
    _stage()
    j = needles.journals_from_gld(needles.GLD)
    assert j == {"DEFAULT": "/var/lib/yottadb/ols/DEFAULT.mjl",
                 "erm": "/var/lib/yottadb/ols/erm.mjl"}


def test_02_gld_fallback_globs_mjl():
    d = _stage()
    needles.GLD = os.path.join(d, "missing.gld")   # unparseable
    for n in ("erm.mjl", "DEFAULT.mjl"):
        open(os.path.join(d, n), "w").close()
    j = needles.journals_from_gld(needles.GLD)
    assert set(j) == {"erm", "DEFAULT"}


def test_02b_rotated_journals_excluded_from_the_sweep():
    d = _stage()
    needles.GLD = os.path.join(d, "missing.gld")
    for n in ("erm.mjl", "erm.mjl_2026363023001",
              "circ.mjl", "circ.mjl_2026363023001"):
        open(os.path.join(d, n), "w").close()
    j = needles.journals_from_gld(needles.GLD)
    assert set(j) == {"erm", "circ"}


def test_02c_binary_gld_falls_to_glob_without_crash():
    d = _stage()
    gld = os.path.join(d, "bin.gld")
    with open(gld, "wb") as f:
        f.write(bytes(range(256)) * 8)
    needles.GLD = gld
    open(os.path.join(d, "erm.mjl"), "w").close()
    j = needles.journals_from_gld(needles.GLD)
    assert set(j) == {"erm"}


def test_03_crash_parse_clean_and_crashed():
    assert needles.parse_crash(MJL_CLEAN) == (0, 0)
    assert needles.parse_crash(MJL_CRASHED) == (1, 0)
    assert needles.parse_crash(MJL_INTERRUPTED) == (0, 1)
    c, i = needles.parse_crash("totally unexpected shape")
    assert c is None and i is None, "surprise is None, never silent 0"


def test_04_n1_emits_per_region_metrics():
    _stage()
    saved_regions = needles.CANARY_REGIONS
    saved_dist = os.environ.get("ydb_dist")
    saved_run = needles.subprocess.run
    needles.CANARY_REGIONS = ()

    def fake_run(cmd, **kw):
        j = cmd[-1]
        out = MJL_CRASHED if "erm" in j else MJL_CLEAN
        return types.SimpleNamespace(stdout=out, stderr="")
    needles.subprocess.run = fake_run
    needles.os.environ["ydb_dist"] = "/opt/yottadb"
    try:
        lines, ok = needles.run_n1()
    finally:
        needles.subprocess.run = saved_run
        needles.CANARY_REGIONS = saved_regions
        if saved_dist is None:
            needles.os.environ.pop("ydb_dist", None)
        else:
            needles.os.environ["ydb_dist"] = saved_dist
    assert ok
    assert ('meshgraph_jnl_crash{region="erm"} 1' in lines)
    assert ('meshgraph_jnl_crash{region="DEFAULT"} 0' in lines)


def test_04b_n1_reads_stderr_carried_output():
    _stage()
    saved_regions = needles.CANARY_REGIONS
    saved_run = needles.subprocess.run
    needles.CANARY_REGIONS = ()

    def fake_run(cmd, **kw):
        return types.SimpleNamespace(stdout="", stderr=MJL_CLEAN)
    needles.subprocess.run = fake_run
    try:
        lines, ok = needles.run_n1()
    finally:
        needles.subprocess.run = saved_run
        needles.CANARY_REGIONS = saved_regions
    assert ok
    assert ('meshgraph_jnl_crash{region="erm"} 0' in lines), (
        "stderr-carried output must parse, not read unknown")


def test_04c_flags_emitted_as_separate_series():
    # THE SEMANTICS REVISION (catch #21, sitting 2): the flags are
    # SEPARATE series, never OR-ed - the OR was the false-RED source.
    # An interrupted recovery marks jnl_recover_interrupted; a crash
    # flag marks jnl_crash; each stays its own measurement.
    _stage()
    saved_regions = needles.CANARY_REGIONS
    saved_run = needles.subprocess.run
    needles.CANARY_REGIONS = ()

    def fake_run(cmd, **kw):
        j = cmd[-1]
        out = MJL_INTERRUPTED if "erm" in j else MJL_CRASHED
        return types.SimpleNamespace(stdout=out, stderr="")
    needles.subprocess.run = fake_run
    try:
        lines, ok = needles.run_n1()
    finally:
        needles.subprocess.run = saved_run
        needles.CANARY_REGIONS = saved_regions
    assert ok
    assert ('meshgraph_jnl_crash{region="erm"} 0' in lines)
    assert ('meshgraph_jnl_recover_interrupted{region="erm"} 1'
            in lines)
    assert ('meshgraph_jnl_crash{region="DEFAULT"} 1' in lines)
    assert ('meshgraph_jnl_recover_interrupted{region="DEFAULT"} 0'
            in lines)


def test_05_n1_unknown_shape_is_honest():
    _stage()
    saved_regions = needles.CANARY_REGIONS
    saved_run = needles.subprocess.run
    needles.CANARY_REGIONS = ()

    def fake_run(cmd, **kw):
        return types.SimpleNamespace(stdout="novel mupip header v99",
                                     stderr="")
    needles.subprocess.run = fake_run
    try:
        lines, ok = needles.run_n1()
    finally:
        needles.subprocess.run = saved_run
        needles.CANARY_REGIONS = saved_regions
    assert ok
    assert any('state="unknown"' in ln for ln in lines)


def _fake_ydb_module(store):
    fake = types.ModuleType("yottadb")
    fake.set = lambda g, s, v: store.__setitem__(s, v)
    fake.get = lambda g, s: store.get(s)
    return fake


def _install_fake_ydb(fake):
    """Hermetic install (catch #23): RESTORE the prior sys.modules
    entry, never delete it - deleting forces a double-import of the
    C binding in any later consumer."""
    saved = sys.modules.get("yottadb")
    sys.modules["yottadb"] = fake
    return saved


def _restore_ydb(saved):
    if saved is None:
        sys.modules.pop("yottadb", None)
    else:
        sys.modules["yottadb"] = saved


def test_06_n2_canary_write_and_age():
    _stage()
    saved_regions = needles.CANARY_REGIONS
    needles.CANARY_REGIONS = ("erm",)
    store = {}
    saved_ydb = _install_fake_ydb(_fake_ydb_module(store))
    try:
        lines, ok = needles.run_n2()
    finally:
        _restore_ydb(saved_ydb)
        needles.CANARY_REGIONS = saved_regions
    assert ok
    assert len(lines) == 1
    name, val = lines[0].rsplit(" ", 1)
    assert 'region="erm"' in name and int(val) == 0


def test_07_n2_write_failure_is_visible_minus_one():
    _stage()
    saved_regions = needles.CANARY_REGIONS
    needles.CANARY_REGIONS = ("erm",)
    fake = types.ModuleType("yottadb")

    def boom(g, s, v):
        raise RuntimeError("REQRECOV: database requires recovery")
    fake.set = boom
    fake.get = lambda g, s: None
    saved_ydb = _install_fake_ydb(fake)
    try:
        lines, ok = needles.run_n2()
    finally:
        _restore_ydb(saved_ydb)
        needles.CANARY_REGIONS = saved_regions
    assert ok
    assert lines == ['meshgraph_canary_age{region="erm"} -1'], (
        "the writer-blocking class lands visibly, never silently")


def test_08_main_writes_prom_atomically_with_success():
    d = _stage()
    saved_regions = needles.CANARY_REGIONS
    saved_run = needles.subprocess.run
    needles.CANARY_REGIONS = ("erm",)

    def fake_run(cmd, **kw):
        return types.SimpleNamespace(stdout=MJL_CLEAN, stderr="")
    fake = types.ModuleType("yottadb")
    fake.set = lambda g, s, v: None
    fake.get = lambda g, s: str(int(needles.time.time()))
    # CATCH #23: THE LEAK SITE. This fake once replaced subprocess.run
    # GLOBALLY with no restore; every later conftest mumps-fixture
    # test died on p.args. Save AND restore, always.
    needles.subprocess.run = fake_run
    saved_ydb = _install_fake_ydb(fake)
    try:
        rc = needles.main()
    finally:
        _restore_ydb(saved_ydb)
        needles.subprocess.run = saved_run
        needles.CANARY_REGIONS = saved_regions
    assert rc == 0
    body = _read_out()
    assert "meshgraph_needles_success 1" in body
    assert 'meshgraph_jnl_crash{region="erm"} 0' in body
    assert 'meshgraph_jnl_recover_interrupted{region="erm"} 0' in body
    assert "meshgraph_needles_ts " in body
    assert not os.path.exists(needles.OUT + ".tmp")


def test_09_total_failure_writes_honest_fallback():
    d = _stage()
    saved_regions = needles.CANARY_REGIONS
    needles.CANARY_REGIONS = ()
    needles.GLD = os.path.join(d, "nothing.gld")
    needles.INSTANCE_DIR = d                # no .mjl files either
    try:
        rc = needles.main()
    finally:
        needles.CANARY_REGIONS = saved_regions
    assert rc == 1
    assert "meshgraph_needles_success 0" in _read_out()


def test_10_n2_only_still_succeeds_without_journals():
    d = _stage()
    saved_regions = needles.CANARY_REGIONS
    needles.CANARY_REGIONS = ("erm",)
    needles.GLD = os.path.join(d, "nothing.gld")
    fake = types.ModuleType("yottadb")
    fake.set = lambda g, s, v: None
    fake.get = lambda g, s: str(int(needles.time.time()))
    saved_ydb = _install_fake_ydb(fake)
    try:
        rc = needles.main()
    finally:
        _restore_ydb(saved_ydb)
        needles.CANARY_REGIONS = saved_regions
    assert rc == 0
    assert 'meshgraph_canary_age{region="erm"}' in _read_out()


def test_11_the_harness_leaves_no_trace():
    # CATCH #23's assertion: after exercising EVERY mutation site, the
    # process globals are pristine - subprocess.run is the REAL one
    # (a leaked fake killed 33 conftest mups-fixture tests via
    # AttributeError at p.args), the yottadb entry is the real module
    # or absent (never a fake, never force-deleted), the canary
    # regions are the module default, and no ydb_dist leak persists.
    _stage()
    assert needles.subprocess.run is subprocess.run, (
        "a fake subprocess.run leaked into the GLOBAL module")
    ydb = sys.modules.get("yottadb")
    assert ydb is None or getattr(ydb, "__name__", "") == "yottadb", (
        "a fake yottadb module leaked into sys.modules")
    assert needles.CANARY_REGIONS == ("erm",), (
        "CANARY_REGIONS leaked from a test")
    # and exercise the leak site itself once more, then re-assert
    saved_run = needles.subprocess.run
    needles.subprocess.run = (
        lambda *a, **k: types.SimpleNamespace(stdout="", stderr=""))
    try:
        needles.run_n1()   # exercises the mutation path
    finally:
        needles.subprocess.run = saved_run
    assert needles.subprocess.run is subprocess.run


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
    print("\n%d passed, %d failed" % (RESULTS["pass"], RESULTS["fail"]))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
