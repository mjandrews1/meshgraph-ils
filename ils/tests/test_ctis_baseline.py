"""test_ctis_baseline.py - fetch/load-contract and design tests for the
EU CTIS API-crawl baseline (queue item 16 leg 2).

FIXTURE HONESTY (the supp_sample.xml precedent): the corpus here is
SYNTHETIC, served by an exact-path stub transport speaking the MEASURED
dialect (nested pagination/searchCriteria/sort envelope; pagination
{totalRecords,totalPages}; DESC pages 1-100 then the ASC flip; 200-with-
{} not-found retrieves; composite 'CC: DMY' decisionDate rows). The
shapes are grounded in the Dec 7-8 probe-2b live measurements and
one-liner pastes (corpus 12,980/130; 23 row keys; ctStatus numeric;
clean-DMY lastUpdated; retrieve ISO dates ~77KB class;
secondaryIdentifyingNumbers.additionalRegistries an EMPTY LIST as the
common case); the REAL-BYTE GATE IS THE LIVE RUN, whose census lines
verify against the recorded expectations (the item-14 doctrine
verbatim).

The tool is imported lazily by file path (spec_from_file_location) so
collection is safe anywhere without YottaDB bindings. The engine is
exercised through the FakeYDB seam (the ctgov_loader precedent);
engine_access has its own caret-form/byte-decode pins. Abort tests use
the expect-* try/except helpers (harness-compatible, no pytest.raises).
"""
import importlib.util
import io
import json
import os
import sys
import time

import pytest

pytestmark = pytest.mark.phase1

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
TOOL_PATH = os.path.join(ILS_DIR, "load", "ctis_baseline.py")
EA_PATH = os.path.join(ILS_DIR, "load", "engine_access.py")


def _mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tool():
    return _mod("ctis_baseline", TOOL_PATH)


def _ea():
    return _mod("engine_access", EA_PATH)


def _expect(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc:
        return
    raise AssertionError("expected %s (trusted tool must abort "
                         "loudly)" % exc.__name__)


def _compact(val):
    return json.dumps(val, ensure_ascii=False, separators=(",", ":"))


def _ct(i):
    """A synthetic canonical ct number (2021-NNNNNN-NN-00 shape)."""
    return "2021-%06d-%02d-00" % (i + 1, (i % 89) + 1)


def _row(i, **over):
    row = {"ctNumber": _ct(i), "ctTitle": "T%d" % i,
           "shortTitle": "S%d" % i, "ctStatus": 2,
           "trialPhase": 3, "lastUpdated": "04/12/2026",
           "decisionDate": "BE: 04/12/2026",
           "decisionDateOverall": "04/12/2026",
           "sponsor": "SP%d" % i}
    row.update(over)
    return row


def _retrieve(i, eudra=False, addreg=(), extra=None):
    ret = {"ctNumber": _ct(i), "ctPublicStatusCode": 2,
           "ctStatus": "Ongoing",
           "secondaryIdentifyingNumbers":
               {"additionalRegistries": list(addreg)}}
    if eudra is not False:
        ret["eudraCtInfo"] = eudra
    else:
        ret["eudraCtInfo"] = False
    if extra:
        ret.update(extra)
    return ret


class _StubAPI(object):
    """Exact-path stub speaking the measured dialect. rows are served
    DESC (newest = highest index first) and ASC; totalRecords is the
    whole corpus (the ceiling is simulated by the tool's 100-page cap).
    not_found / shell cts return their measured trap bodies."""

    def __init__(self, n_rows, size=100, not_found=(), shell=(),
                 starve_asc=False):
        self.n = n_rows
        self.size = size
        self.rows = [_row(i) for i in range(n_rows)]
        self.retrieves = {}
        self.posts = []
        self.gets = []
        self.not_found = set(not_found)
        self.shell = set(shell)
        self.starve_asc = starve_asc

    def plant(self, i, ret):
        self.retrieves[_ct(i)] = ret

    def post(self, url, body):
        self.posts.append(body)
        page = body["pagination"]["page"]
        size = body["pagination"]["size"]
        direction = body["sort"]["direction"]
        if direction == "ASC" and self.starve_asc:
            data = []
        elif direction == "DESC":
            data = list(reversed(self.rows))[(
                (page - 1) * size):(page * size)]
        else:
            data = self.rows[((page - 1) * size):(page * size)]
        total_pages = -(-self.n // size)
        return (200, "application/json", json.dumps({
            "data": data,
            "pagination": {"currentPage": page,
                           "nextPage": page < total_pages,
                           "prevPage": page > 1,
                           "totalPages": total_pages,
                           "totalRecords": self.n},
            "showWarning": False}).encode("utf-8"))

    def get(self, url):
        self.gets.append(url)
        ct = url.rsplit("/", 1)[1]
        if ct in self.shell:
            return (200, "text/html",
                    b"<!doctype html><html><body>shell</body></html>")
        if ct in self.not_found or ct not in self.retrieves:
            return (200, "application/json", b"{}")
        return (200, "application/json",
                json.dumps(self.retrieves[ct]).encode("utf-8"))


class _FakeYDB(object):
    """Dict-backed engine fake: get returns utf-8 bytes or None, set
    enforces the str-value contract; order records the write sequence
    (the node-last completion-marker pin)."""

    def __init__(self):
        self.tree = {}
        self.order = []

    def get(self, gl, subs):
        return self.tree.get((gl, tuple(subs)))

    def set(self, gl, subs, val):
        assert isinstance(val, str), ("tool must write str, got %r"
                                     % type(val))
        key = (gl, tuple(subs))
        self.tree[key] = val.encode("utf-8")
        self.order.append(key)


def _fetch(tmp_path, stub, extra=()):
    tool = _tool()
    jsonl = str(tmp_path / "ctis.jsonl")
    stats = tool.main(["fetch", "--jsonl", jsonl, "--sleep", "0",
                       "--search-url",
                       "https://stub/ctis-public-api/search"]
                      + list(extra), transport=stub)
    return tool, stats, jsonl


def _load(tmp_path, monkeypatch, fake, jsonl, extra=()):
    tool = _tool()
    monkeypatch.setattr(tool.engine_access, "ensure_ydb_env",
                        lambda: fake)
    return tool.main(["load", "--jsonl", jsonl,
                      "--search-url",
                      "https://stub/ctis-public-api/search"]
                     + list(extra), ydb=fake)


# --- fetch: the walk ---

def test_fetch_walk_no_flip_small_corpus(tmp_path):
    stub = _StubAPI(150)
    for i in range(150):
        stub.plant(i, _retrieve(i))
    _tool, stats, _jsonl = _fetch(tmp_path, stub, ["--max", "3"])
    assert stats["totalRecords"] == 150 and stats["totalPages"] == 2
    assert stats["walk"]["desc_pages"] == 2
    assert stats["walk"]["asc_pages"] == 0
    assert stats["walk"]["distinct"] == 150
    assert stats["walk"]["covered"] is True
    assert stats["retrieved"] == 3 and stats["partial"] is True


def test_fetch_asc_flip_covers_corpus(tmp_path):
    # 10,150 rows -> 102 pages: DESC caps at 100 (the 10k ceiling),
    # the ASC flip must cover the remainder, boundary ties deduped
    stub = _StubAPI(10150)
    stub.plant(0, _retrieve(0))
    stub.plant(1, _retrieve(1))
    _tool, stats, _jsonl = _fetch(tmp_path, stub, ["--max", "2"])
    assert stats["totalRecords"] == 10150
    assert stats["walk"]["desc_pages"] == 100
    # DESC covers the 10,000 newest; the 150 OLDEST remain; ASC pages
    # 1-2 serve 200 oldest rows -> 150 new + 50 boundary-tie dups
    assert stats["walk"]["asc_pages"] == 2
    assert stats["walk"]["distinct"] == 10150
    assert stats["walk"]["overlap"] == 50
    assert stats["walk"]["covered"] is True
    assert stats["retrieved"] == 2


def test_fetch_resume_skips_staged(tmp_path):
    stub = _StubAPI(5)
    for i in range(5):
        stub.plant(i, _retrieve(i))
    jsonl = str(tmp_path / "ctis.jsonl")
    with open(jsonl, "w", encoding="utf-8") as f:
        f.write(_compact({"ctNumber": _ct(0), "row": _row(0),
                          "retrieve": _retrieve(0)}) + "\n")
        f.write(_compact({"ctNumber": _ct(1), "row": _row(1),
                          "retrieve": _retrieve(1)}) + "\n")
    _tool, stats, _jsonl = _fetch(tmp_path, stub)
    assert stats["staged_before"] == 2
    assert stats["retrieved"] == 3
    got = set(stub.gets)
    assert not any(_ct(0) in u for u in got)
    assert not any(_ct(1) in u for u in got)
    with open(jsonl, encoding="utf-8") as f:
        assert sum(1 for _ in f) == 5


def test_fetch_torn_tail_truncated_and_counted(tmp_path):
    stub = _StubAPI(3)
    for i in range(3):
        stub.plant(i, _retrieve(i))
    jsonl = str(tmp_path / "ctis.jsonl")
    with open(jsonl, "w", encoding="utf-8") as f:
        f.write(_compact({"ctNumber": _ct(0), "row": _row(0),
                          "retrieve": _retrieve(0)}) + "\n")
        f.write('{"ctNumber": "2021-000002-0')  # torn, no newline
    _tool, stats, _jsonl = _fetch(tmp_path, stub)
    assert stats["torn"] == 1
    assert stats["staged_before"] == 1
    with open(jsonl, encoding="utf-8") as f:
        assert sum(1 for _ in f) == 3


def test_fetch_not_found_recorded_never_error(tmp_path):
    stub = _StubAPI(2)
    stub.plant(0, _retrieve(0))
    # ct(1) deliberately un-planted -> the 200-with-{} trap
    _tool, stats, _jsonl = _fetch(tmp_path, stub)
    assert stats["not_found"] == 1
    with open(_jsonl, encoding="utf-8") as f:
        lines = [json.loads(ln) for ln in f]
    by_ct = {ln["ctNumber"]: ln for ln in lines}
    assert by_ct[_ct(1)]["retrieve"] is None
    assert by_ct[_ct(0)]["retrieve"] is not None


def test_fetch_shell_retrieve_aborts_loud(tmp_path):
    stub = _StubAPI(2)
    stub.plant(0, _retrieve(0))
    stub.shell.add(_ct(1))
    _expect(RuntimeError, _fetch, tmp_path, stub)


def test_fetch_malformed_ctnumber_aborts_loud(tmp_path):
    stub = _StubAPI(2)
    stub.rows[0] = _row(0, ctNumber="NOT-A-CT")
    stub.plant(0, _retrieve(0))
    _expect(RuntimeError, _fetch, tmp_path, stub, ["--max", "1"])


def test_fetch_coverage_gap_aborts_by_default(tmp_path):
    stub = _StubAPI(150, starve_asc=True)
    stub.rows = stub.rows[:50]  # walk can never cover 150
    stub.n = 150  # totalRecords stays 150 while pages serve 50 rows
    _expect(SystemExit, _fetch, tmp_path, stub, ["--max", "1"])


def test_fetch_allow_gap_proceeds_with_census(tmp_path, capsys):
    stub = _StubAPI(150, starve_asc=True)
    stub.rows = stub.rows[:50]
    stub.n = 150
    stub.plant(0, _retrieve(0))
    _tool, stats, _jsonl = _fetch(tmp_path, stub,
                                  ["--allow-gap", "--max", "1"])
    assert stats["walk"]["covered"] is False
    out = capsys.readouterr().out
    assert "walk verdict" in out


def test_fetch_sidecar_and_sha(tmp_path):
    stub = _StubAPI(2)
    for i in range(2):
        stub.plant(i, _retrieve(i))
    _tool, stats, jsonl = _fetch(tmp_path, stub)
    with open(jsonl + ".meta.json", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["totalRecords"] == 2
    assert meta["walk"]["distinct"] == 2
    assert meta["search_url"] == "https://stub/ctis-public-api/search"
    assert meta["api_root"] == "https://stub/ctis-public-api"
    h = _tool._sha256_file(jsonl)
    assert h == stats["sha256"]


# --- load: the write contract ---

def _stage(tmp_path, lines):
    jsonl = str(tmp_path / "ctis.jsonl")
    with open(jsonl, "w", encoding="utf-8") as f:
        for obj in lines:
            f.write(_compact(obj) + "\n")
    return jsonl


def test_load_full_contract_and_node_last(tmp_path, monkeypatch):
    big = "x" * 1_100_000  # forces the split contract on one key
    lines = [
        {"ctNumber": _ct(0), "row": _row(0),
         "retrieve": _retrieve(0, addreg=[{"registry": "CTGOV",
                                           "id": "NCT01234567"}])},
        {"ctNumber": _ct(1), "row": _row(1), "retrieve": None},
        {"ctNumber": _ct(2), "row": _row(2),
         "retrieve": _retrieve(2, eudra={"eudraCtNumber": "2018-002133-37"},
                               extra={"bigNotes": big})},
    ]
    jsonl = _stage(tmp_path, lines)
    with open(jsonl + ".meta.json", "w", encoding="utf-8") as f:
        json.dump({"fetch_started_utc": "2026-12-08T23:30:00Z"}, f)
    fake = _FakeYDB()
    c = _load(tmp_path, monkeypatch, fake, jsonl)
    assert c["records"] == 3 and c["not_found_records"] == 1
    ent = [k for k in fake.tree if k[0] == "^entity"]
    # node + row + attrs + rec leaves
    assert ("^entity", ("ctis", _ct(0))) in fake.tree
    assert fake.tree[("^entity", ("ctis", _ct(0)))] == b"T0"
    assert ("^entity", ("ctis", _ct(1), "row")) in fake.tree
    assert ("^entity", ("ctis", _ct(0), "status")) in fake.tree
    assert fake.tree[("^entity", ("ctis", _ct(0), "status"))] == b"2"
    assert ("^entity", ("ctis", _ct(0), "phase")) in fake.tree
    assert ("^entity", ("ctis", _ct(0), "asof")) in fake.tree
    assert ("^entity", ("ctis", _ct(0), "rec",
                         "secondaryIdentifyingNumbers")) in fake.tree
    # the not-found class writes NO rec leaves
    assert not any(k[1][2] == "rec" and k[1][1] == _ct(1)
                   for k in ent if len(k[1]) > 2)
    # the split contract: CHUNKED marker + chunks, byte-exact reassembly
    marker = fake.tree[("^entity", ("ctis", _ct(2), "rec", "bigNotes"))]
    assert marker == b"CHUNKED:2"
    c1 = fake.tree[("^entity", ("ctis", _ct(2), "rec", "bigNotes",
                                "c", "1"))].decode()
    c2 = fake.tree[("^entity", ("ctis", _ct(2), "rec", "bigNotes",
                                "c", "2"))].decode()
    # the rec leaf is the VALUE's compact JSON (one leaf per top-level
    # key, the ctgov module contract) - reassembly is byte-exact it
    assert c1 + c2 == _compact(big)
    assert c["split"] == 1 and c["chunks"] == 2
    # node LAST: the completion-marker order per trial (the node's
    # write index is AFTER every other leaf of the same trial)
    for ct in (_ct(0), _ct(1), _ct(2)):
        node = ("^entity", ("ctis", ct))
        idx_node = fake.order.index(node)
        others = [fake.order.index(k) for k in fake.order
                  if k[0] == "^entity" and len(k[1]) >= 2
                  and k[1][1] == ct and k != node]
        assert others and idx_node > max(others)
    # bookkeeping: 8 ^load nodes, sha + release recorded
    loads = [k for k in fake.tree if k[0] == "^load"]
    assert len(loads) == 8
    sha_line = fake.tree[("^load", ("ctis", "jsonl_sha256"))].decode()
    assert len(sha_line) == 64  # a hex sha256
    assert fake.tree[("^load", ("ctis", "release"))] == b"2026-12-08"
    # idempotence: a second run writes zero ^entity leaves
    fake.order = []
    _load(tmp_path, monkeypatch, fake, jsonl)
    assert not [k for k in fake.order if k[0] == "^entity"]


def test_load_title_fallback_then_abort(tmp_path, monkeypatch):
    jsonl = _stage(tmp_path, [
        {"ctNumber": _ct(0), "row": _row(0, ctTitle=""),
         "retrieve": None},
        {"ctNumber": _ct(1),
         "row": _row(1, ctTitle="", shortTitle=""), "retrieve": None},
    ])
    with open(jsonl + ".meta.json", "w", encoding="utf-8") as f:
        json.dump({"fetch_started_utc": "2026-12-08T23:30:00Z"}, f)
    fake = _FakeYDB()
    _expect(RuntimeError, _load, tmp_path, monkeypatch, fake, jsonl)
    assert fake.tree[("^entity", ("ctis", _ct(0)))] == b"S0"
    assert ("^entity", ("ctis", _ct(1))) not in fake.tree


def test_load_unparseable_line_aborts(tmp_path, monkeypatch):
    jsonl = str(tmp_path / "ctis.jsonl")
    with open(jsonl, "w", encoding="utf-8") as f:
        f.write(_compact({"ctNumber": _ct(0), "row": _row(0),
                          "retrieve": None}) + "\n")
        f.write("NOT-JSON\n")
    _expect(RuntimeError, _load, tmp_path, monkeypatch, _FakeYDB(),
            jsonl, ["--release", "2026-12-08"])


def test_load_torn_tail_aborts(tmp_path, monkeypatch):
    jsonl = str(tmp_path / "ctis.jsonl")
    with open(jsonl, "w", encoding="utf-8") as f:
        f.write(_compact({"ctNumber": _ct(0), "row": _row(0),
                          "retrieve": None}) + "\n")
        f.write('{"ctNumber": "2021-00')
    _expect(RuntimeError, _load, tmp_path, monkeypatch, _FakeYDB(),
            jsonl, ["--release", "2026-12-08"])


def test_load_release_required_aborts_without_sidecar(
        tmp_path, monkeypatch):
    jsonl = _stage(tmp_path, [
        {"ctNumber": _ct(0), "row": _row(0), "retrieve": None}])
    _expect(SystemExit, _load, tmp_path, monkeypatch, _FakeYDB(),
            jsonl)


def test_load_release_override_and_max_smoke(tmp_path, monkeypatch):
    jsonl = _stage(tmp_path, [
        {"ctNumber": _ct(i), "row": _row(i), "retrieve": None}
        for i in range(3)])
    fake = _FakeYDB()
    c = _load(tmp_path, monkeypatch, fake, jsonl,
              ["--release", "2026-12-08", "--max", "1"])
    assert c["records"] == 1
    assert fake.tree[("^load", ("ctis", "release"))] == b"2026-12-08"
    nodes_keys = [k for k in fake.tree
                  if k[0] == "^load" and k[1][:2] == ("ctis", "nodes")]
    assert len(nodes_keys) == 1
    assert fake.tree[nodes_keys[0]].endswith(b",partial")


def test_load_attrs_empty_skipped_counted(tmp_path, monkeypatch):
    jsonl = _stage(tmp_path, [
        {"ctNumber": _ct(0), "row": _row(0, ctStatus=None,
                                         trialPhase="",
                                         lastUpdated=None),
         "retrieve": None}])
    with open(jsonl + ".meta.json", "w", encoding="utf-8") as f:
        json.dump({"fetch_started_utc": "2026-12-08T23:30:00Z"}, f)
    fake = _FakeYDB()
    c = _load(tmp_path, monkeypatch, fake, jsonl)
    assert c["attr_empty"] == 3 and c["attr_written"] == 0
    assert ("^entity", ("ctis", _ct(0), "status")) not in fake.tree


def test_load_censuses_printed(tmp_path, capsys, monkeypatch):
    lines = [
        {"ctNumber": _ct(0), "row": _row(0),
         "retrieve": _retrieve(0, addreg=[{"registry": "X",
                                           "number": "1"}])},
        {"ctNumber": _ct(1), "row": _row(1, decisionDate="04/12/2026",
                                         lastUpdated="2026-12-08"),
         "retrieve": _retrieve(1, eudra={"eudraCtNumber":
                                         "2018-002133-37"})},
    ]
    jsonl = _stage(tmp_path, lines)
    with open(jsonl + ".meta.json", "w", encoding="utf-8") as f:
        json.dump({"fetch_started_utc": "2026-12-08T23:30:00Z"}, f)
    fake = _FakeYDB()
    _load(tmp_path, monkeypatch, fake, jsonl)
    out = capsys.readouterr().out
    assert "additionalRegistries: empty=1 populated=1" in out
    assert "number,registry=1" in out  # key-sets sorted alphabetically
    assert "eudraCtInfo class census: dict=1 false=1" in out
    assert "composite=1" in out
    assert "WARNING: 1 rows carry a non-DMY lastUpdated" in out


# --- engine_access pins ---

def test_engine_access_caret_form_and_byte_decode():
    ea = _ea()

    class Mini:
        def __init__(self):
            self.tree = {}

        def get(self, gl, subs):
            return self.tree.get((gl, tuple(subs)))

        def set(self, gl, subs, val):
            # the binding stores utf-8 bytes (the FakeYDB precedent)
            self.tree[(gl, tuple(subs))] = (val.encode("utf-8")
                                            if isinstance(val, str)
                                            else val)

    m = Mini()
    m.tree[("^entity", ("x",))] = b"v"
    assert ea.yget(m, "^entity", ("x",)) == "v"
    assert ea.yget(m, "^entity", ("y",)) is None
    ea.yset(m, "^entity", ("y",), "w")
    assert m.tree[("^entity", ("y",))] == b"w"
    _expect(ValueError, ea.yget, m, "entity", ("x",))  # bare varname
    _expect(ValueError, ea.yset, m, "entity", ("x",), "v")
    _expect(ValueError, ea.yset, m, "^entity", ("x",), b"bytes")


# --- the all seam ---

def test_all_mode_end_to_end(tmp_path, monkeypatch):
    stub = _StubAPI(2)
    for i in range(2):
        stub.plant(i, _retrieve(i))
    tool = _tool()
    fake = _FakeYDB()
    monkeypatch.setattr(tool.engine_access, "ensure_ydb_env",
                        lambda: fake)
    jsonl = str(tmp_path / "ctis.jsonl")
    tool.main(["all", "--jsonl", jsonl, "--sleep", "0",
               "--search-url",
               "https://stub/ctis-public-api/search"],
              transport=stub, ydb=fake)
    assert ("^entity", ("ctis", _ct(0))) in fake.tree
    assert ("^entity", ("ctis", _ct(1))) in fake.tree
    assert len([k for k in fake.tree if k[0] == "^load"]) == 8


# --- the __main__ launcher exit-code contract ---

def test_main_launcher_exit_code_contract():
    """Regression for the Dec 8 live smoke: the unit exited
    status=1/FAILURE on a GREEN fetch because the launcher read
    sys.exit(main()) and main() returns the stats DICT - the classic
    non-int sys.exit trap (the dict is dumped to stderr and the exit
    code is 1 even on success). The launcher must call main() bare;
    the loud aborts (raise SystemExit) keep their exit-1 semantics
    unchanged, and SystemExit propagates through a bare main() call
    exactly the same way."""
    with open(TOOL_PATH, encoding="utf-8") as f:
        src = f.read()
    assert "sys.exit(main())" not in src
    tail = src[src.rindex('if __name__ == "__main__":'):]
    assert "sys.exit" not in tail, tail
    assert "main()" in tail


# --- transport retry budget (the Dec 8 full-fetch death, live-measured) ---

class _Resp(object):
    """Minimal urlopen target for _request tests (with-context shape)."""

    def __init__(self, status=200, ctype="application/json", raw=b"ok"):
        self.status = status
        self.headers = {"Content-Type": ctype}
        self._raw = raw

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_request_transient_backoff_recovers_then_succeeds(monkeypatch):
    """Two read-timeouts then success: the growing-backoff budget
    absorbs a throttle blip instead of dying at attempt 2."""
    tool = _tool()
    calls = []
    state = {"i": 0}

    def fake_urlopen(req, timeout=None):
        calls.append(timeout)
        state["i"] += 1
        if state["i"] <= 2:
            raise OSError("The read operation timed out")
        return _Resp()

    sleeps = []
    monkeypatch.setattr(tool.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(tool.time, "sleep", lambda s: sleeps.append(s))
    status, ctype, raw = tool._request("GET", "https://stub/retrieve/x")
    assert (status, ctype, raw) == (200, "application/json", b"ok")
    assert len(calls) == 3
    assert calls[0] == tool.TIMEOUT_S  # the 30s read timeout preserved
    assert sleeps == [2.0, 4.0]        # growing backoff, none after success


def test_request_budget_exhausted_aborts_loud(monkeypatch):
    """The loud-abort doctrine survives the bigger budget: when every
    attempt times out, RuntimeError raises (never a silent skip), and
    no backoff sleep is wasted after the FINAL attempt."""
    tool = _tool()

    def fake_urlopen(req, timeout=None):
        raise OSError("The read operation timed out")

    sleeps = []
    monkeypatch.setattr(tool.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(tool.time, "sleep", lambda s: sleeps.append(s))
    try:
        tool._request("GET", "https://stub/retrieve/x", attempts=3)
        raise AssertionError("expected RuntimeError (loud abort)")
    except RuntimeError as e:
        assert "request failed after 3 attempts" in str(e)
    assert sleeps == [2.0, 4.0]


def test_request_live_crash_class_pinned(monkeypatch):
    """The exact Dec 8 live signature: retrieve 2024-513250-30-00,
    two socket read-timeouts at budget 2, RuntimeError with the URL
    and the timeout text - pinned so neither the message class nor
    the default budget can silently regress to the brittle form."""
    tool = _tool()

    def fake_urlopen(req, timeout=None):
        raise OSError("The read operation timed out")

    monkeypatch.setattr(tool.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(tool.time, "sleep", lambda s: None)
    try:
        tool._request(
            "GET",
            "https://euclinicaltrials.eu/ctis-public-api/"
            "retrieve/2024-513250-30-00", attempts=2)
        raise AssertionError("expected RuntimeError (loud abort)")
    except RuntimeError as e:
        assert "request failed after 2 attempts" in str(e)
        assert "2024-513250-30-00" in str(e)
        assert "timed out" in str(e)
    assert tool.RETRY_ATTEMPTS == 6 and tool.RETRY_BACKOFF_S == 2.0
