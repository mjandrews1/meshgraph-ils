"""Born-under-test for report_qual_drift.py (queue item 4 slice B).

Engine-free: a FakeYDB (get/subscript_next only; set() RAISES so any
write fails loudly - the read-only contract is a test, not a comment)
over a minimal live-shaped authority, a synthetic MARCXML fixture
covering every reportable class, and a fixture alias/exception map.
The classification MUST stay in lockstep with diag_qual_x --with-map
(parity test below pins the same buckets on the same fixture), and the
REAL repo map must load against this minimal authority as
all-warned-excluded (the slice-A proven shape) with the report still
rendering.

Fake-pytest friendly: no fixtures, no pytest.raises - every test
function is callable with zero args (the sandbox driver pattern).
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
from xml.sax.saxutils import escape as xml_escape

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOL_PATH = os.path.join(os.path.dirname(TESTS_DIR), "tools",
                         "report_qual_drift.py")
DIAG_PATH = os.path.join(os.path.dirname(TESTS_DIR), "tools",
                         "diag_qual_x.py")


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _NodeEnd(Exception):
    pass


class FakeYDB:
    """Engine-free yottadb stand-in: get + subscript_next only."""

    class YDBNodeEnd(Exception):
        pass

    def __init__(self, nodes):
        self.nodes = {(n, tuple(str(s) for s in subs)): v
                      for (n, subs), v in nodes.items()}

    def get(self, name, subs):
        return self.nodes.get((name, tuple(str(s) for s in subs)))

    def set(self, name, subs, value=None):
        raise AssertionError(
            "read-only tool attempted a write: %s %s" % (name, subs))

    def subscript_next(self, name, subs):
        key = tuple(str(s) for s in subs)
        parent, cur = key[:-1], key[-1]
        kids = set()
        for (n, s) in self.nodes:
            if n == name and len(s) > len(parent) and s[:len(parent)] == parent:
                kids.add(s[len(parent)])
        nxt = sorted(k for k in kids if k > cur)
        if not nxt:
            raise self.YDBNodeEnd()
        return nxt[0].encode("utf-8")


def _authority():
    """Minimal live-shaped authority: 2 descriptors, 3 qualifiers, 1
    adjacency pair (Neoplasms+methods allowable), release 2026."""
    return FakeYDB({
        ("^entity", ("mesh", "D003695")): b"Delivery of Health Care",
        ("^entity", ("mesh", "D009362")): b"Neoplasms",
        ("^entity", ("mesh", "Q000379")): b"methods",
        ("^entity", ("mesh", "Q000621")): b"statistics & numerical data",
        ("^entity", ("mesh", "Q000517")): b"prevention & control",
        ("^entity", ("mesh", "D009362", "qual", "Q000379")): b"methods",
        ("^load", ("mesh", "release")): b"2026",
    })


def _sub(code, val):
    return '<marc:subfield code="%s">%s</marc:subfield>' % (
        code, xml_escape(val))


def _df(tag, subs, ind1=" ", ind2="2"):
    return ('<marc:datafield tag="%s" ind1="%s" ind2="%s">%s'
            '</marc:datafield>' % (tag, ind1, ind2, "".join(subs)))


def _650(a=None, xs=()):
    subs = [_sub("a", a)] if a is not None else []
    subs += [_sub("x", x) for x in xs]
    return _df("650", subs)


def _record(cid, dfs, leader="00000nam a2200000 a 4500"):
    return ('<marc:record><marc:leader>%s</marc:leader>'
            '<marc:controlfield tag="001">%s</marc:controlfield>%s'
            '</marc:record>' % (leader, cid, "".join(dfs)))


def _fixture():
    """Eight records covering every reportable class (catline source):
    allowable, exception (map), alias landing nonallowable (the live
    serline doctrine bite), unresolved $a (parent-unres), unresolved
    $x (qual-unres), no-$a evidence field, idxdel skip, ownership
    skip."""
    recs = [
        _record("99001", [_df("245", [_sub("a", "Test title one")]),
                          _650("Neoplasms", ["Methods"])]),
        _record("99002", [_df("245", [_sub("a", "Test title two")]),
                          _650("Delivery of Health Care", ["methods"])]),
        _record("99003", [_df("245", [_sub("a", "Test title three")]),
                          _650("Neoplasms",
                               ["Stastistics & numerical data."])]),
        _record("99004", [_df("245", [_sub("a", "Test title four")]),
                          _650("Syphillis", ["Methods"])]),
        _record("99005", [_df("245", [_sub("a", "Test title five")]),
                          _650("Delivery of Health Care", ["Hstory"])]),
        _record("99006", [_df("245", [_sub("a", "Test title six")]),
                          _650(None, ["methods"])]),
        _record("99007", [_df("999", [_sub("a", "IDXDEL")])]),
        _record("99008", [_df("245", [_sub("a", "Serial owned")])],
                leader="00000nas a2200000 a 4500"),
    ]
    return ('<marc:collection xmlns:marc='
            '"http://www.loc.gov/MARC21/slim">%s</marc:collection>'
            % "".join(recs))


def _map_fixture(tmp):
    path = os.path.join(tmp, "qual_alias_fixture.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "map_rev": "test-rev-1",
            "contract": "fixture map: 1 alias + 1 exception",
            "qualifier_form_aliases": {
                "stastistics & numerical data": {
                    "to": "statistics & numerical data",
                    "why": "typo with unique authority target"},
            },
            "allowability_exceptions": [
                {"dui": "D003695", "qui": "Q000379",
                 "why": "methods on Delivery of Health Care; fixture"},
            ],
        }, f)
    return path


def _args(source, files, qual_alias, out=None, pin="testpin"):
    return type("A", (), {
        "source": source, "files": files, "qual_alias": qual_alias,
        "out": out, "pin": pin, "asof": "2026-12-03 21:00:00"})()


def test_collect_buckets_exact():
    tool = _load_module(TOOL_PATH, "report_qual_drift_t1")
    mod = tool._loader()
    fake = _authority()
    tmp = tempfile.mkdtemp()
    fx = os.path.join(tmp, "fixture.xml")
    with open(fx, "w", encoding="utf-8") as f:
        f.write(_fixture())
    rep = tool.collect(mod, fake, _args("catline", [fx], _map_fixture(tmp)))
    assert rep["ok"] == 6 and rep["kinds"]["work"] == 6, rep["ok"]
    assert rep["skip_owner"] == 1 and rep["skip_idx"] == 1
    assert rep["fields"] == 5 and rep["unres_a_fields"] == 1
    assert rep["no_a_fields"] == 1 and rep["no_a_x"] == 1
    assert rep["total_x"] == 5
    # post-map buckets (map in force): 1/1/1/1/1 exactly
    assert rep["allowable"] == 1
    assert rep["exception_allowed"] == 1
    assert rep["nonallowable"] == 1
    assert rep["qual_unres"] == 1
    assert rep["parent_unres"] == 1
    # map resolutions: alias lands nonallowable (the live doctrine
    # bite: the map resolves forms, never allowability)
    assert rep["would_alias"] == 1 and rep["wa_nonallowable"] == 1
    assert rep["would_exception"] == 1
    # per-instance evidence with catkeys
    assert rep["alias_used"]["stastistics & numerical data"]["cids"] \
        == ["99003"]
    assert rep["exception_used"][("D003695", "Q000379")]["cids"] \
        == ["99002"]
    assert rep["unres_a"]["Syphillis"]["cids"] == ["99004"]
    assert rep["unres_x"]["hstory"]["raw"] == "Hstory"
    assert rep["unres_x"]["hstory"]["cids"] == ["99005"]
    assert rep["unres_pairs"][("D009362", "Q000621")]["cids"] == ["99003"]
    assert rep["parent_inst"][("Syphillis", "Methods")]["cids"] == ["99004"]
    assert rep["no_a_inst"] and rep["no_a_inst"][0][0] == "99006"
    assert rep["map_rev"] == "test-rev-1"
    assert rep["release"] == "2026"


def test_main_end_to_end_artifact_and_stdout():
    tool = _load_module(TOOL_PATH, "report_qual_drift_t2")
    fake = _authority()
    tool._engine_connect = lambda mod: fake
    tmp = tempfile.mkdtemp()
    fx = os.path.join(tmp, "fixture.xml")
    with open(fx, "w", encoding="utf-8") as f:
        f.write(_fixture())
    out = os.path.join(tmp, "sub", "report.md")
    argv = ["--source", "catline", "--out", out, "--pin", "deadbeef",
            "--asof", "2026-12-03 21:00:00", "--qual-alias",
            _map_fixture(tmp), fx]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = tool.main(argv)
    assert rc == 0
    text = open(out, encoding="utf-8").read()
    # provenance
    assert "repo pin: deadbeef" in text
    assert "MeSH release **2026**" in text
    assert "map rev **test-rev-1**" in text
    assert "Generated: 2026-12-03 21:00:00 UTC" in text
    # sections present, report-only doctrine named
    assert "REPORT-ONLY BY POLICY, never mapped" in text
    assert "## Nonallowable (dui,qui) residue post-map" in text
    assert "## Adjudicated resolutions in force" in text
    # the pair row names terms AND the catkey
    assert "D009362" in text and "Neoplasms" in text
    assert "statistics & numerical data" in text
    assert "99003" in text and "99002" in text
    assert "Syphillis" in text and "99004" in text
    assert "hstory" in text and "Hstory" in text and "99005" in text
    assert "99006" in text  # no-$a evidence field
    # alias table shows the landing bucket
    assert "nonallowable=1" in text
    # exception table carries terms + adjudication
    assert "Delivery of Health Care" in text
    assert "methods on Delivery of Health Care; fixture" in text
    # stdout summary mirrors the census lines
    so = buf.getvalue()
    assert "scanned: 6 ok records (serial=0 work=6" in so
    assert "POST-MAP: allowable=1 exception-allowed=1 nonallowable=1 " \
           "qual-unresolved=1 parent-unresolved=1" in so
    assert "alias-mapped=1 (allowable=0 exception=0 nonallowable=1 " \
           "parent=0) exception-allowed=1" in so
    assert "artifact: %s" % out in so


def test_read_only_contract_set_raises():
    fake = _authority()
    try:
        fake.set("^entity", ("mesh", "D003695"), b"x")
    except AssertionError:
        return
    raise AssertionError("FakeYDB.set must raise (read-only proof)")


def test_parity_with_diag_qual_x_with_map():
    """The report's classification must equal the census's on the same
    fixture: same buckets, same would-counters (lockstep contract)."""
    tool = _load_module(TOOL_PATH, "report_qual_drift_t4")
    diag = _load_module(DIAG_PATH, "diag_qual_x_t4")
    mod = tool._loader()
    fake = _authority()
    tool._engine_connect = lambda m: fake
    diag._engine_connect = lambda m: fake
    tmp = tempfile.mkdtemp()
    fx = os.path.join(tmp, "fixture.xml")
    with open(fx, "w", encoding="utf-8") as f:
        f.write(_fixture())
    mp = _map_fixture(tmp)
    argv = ["--source", "catline", "--out", os.path.join(tmp, "r.md"),
            "--qual-alias", mp, fx]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert tool.main(argv) == 0
    dargv = ["--source", "catline", "--with-map", "--qual-alias", mp, fx]
    dbuf = io.StringIO()
    with contextlib.redirect_stdout(dbuf):
        assert diag.main(dargv) == 0
    d = dbuf.getvalue()
    assert "with map: POST-MAP buckets: allowable=1 exception-allowed=1 " \
           "nonallowable=1 qual-unresolved=1 parent-unresolved=1" in d
    assert "with map: would-alias-mapped=1 (allowable=0 exception=0 " \
           "nonallowable=1 parent-unresolved=0) would-exception-allowed=1" \
        in d, d
    assert "scanned: 6 ok records (serial=0 work=6" in d
    # the report tool's own stdout carries the same numbers
    assert "nonallowable=1 qual-unresolved=1 parent-unresolved=1" \
        in buf.getvalue()


def test_real_repo_map_partially_validates_still_renders():
    """The REAL qual_alias.json against this minimal authority: entries
    whose targets live in the authority VALIDATE (stastistics ->
    statistics & numerical data, / methods -> methods, the D003695
    methods exception) and the rest WARN+EXCLUDE per-entry (16 of 19) -
    proving the slice-A per-entry validation, never all-or-nothing -
    and the report renders the partially-valid map in force."""
    tool = _load_module(TOOL_PATH, "report_qual_drift_t5")
    fake = _authority()
    tool._engine_connect = lambda m: fake
    tmp = tempfile.mkdtemp()
    fx = os.path.join(tmp, "fixture.xml")
    with open(fx, "w", encoding="utf-8") as f:
        f.write(_fixture())
    real_map = os.path.join(os.path.dirname(TOOL_PATH), "..", "load",
                           "qual_alias.json")
    assert os.path.exists(real_map), "repo map expected next to loader"
    out = os.path.join(tmp, "report.md")
    argv = ["--source", "catline", "--out", out, "--qual-alias", real_map, fx]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert tool.main(argv) == 0
    assert "aliases=2 exceptions=1 (16 warned+excluded)" in buf.getvalue()
    text = open(out, encoding="utf-8").read()
    assert "WARNING (map entry excluded)" in text
    assert "map rev **2026-12-03**" in text
    # the validated exception is in force: 99002 lands exception-allowed
    # under the REAL map too, with its recorded adjudication text
    assert "methods on Delivery of Health Care; catalog practice" in text
    # the validated alias resolves 99003 and lands nonallowable (the
    # map-resolves-forms-never-allowability doctrine, live-proven)
    assert "99003" in text and "99002" in text


def test_missing_map_file_is_empty_map():
    tool = _load_module(TOOL_PATH, "report_qual_drift_t6")
    fake = _authority()
    tool._engine_connect = lambda m: fake
    tmp = tempfile.mkdtemp()
    fx = os.path.join(tmp, "fixture.xml")
    with open(fx, "w", encoding="utf-8") as f:
        f.write(_fixture())
    out = os.path.join(tmp, "report.md")
    argv = ["--source", "catline", "--out", out, "--qual-alias",
            os.path.join(tmp, "nope.json"), fx]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert tool.main(argv) == 0
    assert "aliases=0 exceptions=0 (0 warned+excluded)" in buf.getvalue()
    text = open(out, encoding="utf-8").read()
    assert "map rev **?**" in text


def test_bad_args_exit_loud():
    tool = _load_module(TOOL_PATH, "report_qual_drift_t7")
    tool._engine_connect = lambda m: _authority()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            with contextlib.redirect_stderr(io.StringIO()):
                tool.main(["--source", "catline", "/nonexistent.xml"])
    except SystemExit as e:
        assert e.code == 2, "argparse usage error must exit 2"
        return
    raise AssertionError("missing --out must exit via argparse, not run")


def test_render_escapes_pipes():
    tool = _load_module(TOOL_PATH, "report_qual_drift_t8")
    mod = tool._loader()
    fake = _authority()
    tmp = tempfile.mkdtemp()
    fx = os.path.join(tmp, "fixture.xml")
    dirty = _record("99009", [_df("245", [_sub("a", "Pipe test")]),
                              _650("Neoplasms|Clinic", ["Methods"])])
    with open(fx, "w", encoding="utf-8") as f:
        f.write('<marc:collection xmlns:marc='
                '"http://www.loc.gov/MARC21/slim">%s</marc:collection>'
                % dirty)
    rep = tool.collect(mod, fake, _args("catline", [fx], _map_fixture(tmp)))
    rep["asof"] = "2026-12-03 21:00:00"
    rep["pin"] = "p"
    text = tool.render(mod, rep)
    assert "Neoplasms\\|Clinic" in text, "pipes must be escaped in tables"
