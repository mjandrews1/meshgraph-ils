"""test_ctis_refresh.py - the ctis_baseline refresh-mode tests (issue
3, the refresh-scheduling slice): the walk-compare lastUpdated diff,
the in-place staged rewrite, the disappeared census, idempotence, the
torn-tail contract, the coverage-gap gate, the refresh-date release
derivation, and the fetch-contract regression guard over the shared
_walk_corpus refactor. Self-contained fakes (the fake-transport /
fake-ydb seams), no fixtures."""
import argparse
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "load"))
import ctis_baseline as cb  # noqa: E402

SEARCH_URL = "http://stub/ctis-public-api/search"
CT_A = "2024-100001-30-00"
CT_B = "2024-100002-30-00"
CT_C = "2024-100003-30-00"
CT_X = "2024-100004-30-00"


def row(ct, lu):
    return {"ctNumber": ct, "lastUpdated": lu, "ctTitle": "T " + ct,
            "ctStatus": 4, "trialPhase": "PHASE2",
            "decisionDateOverall": "01/12/2026",
            "decisionDate": "FR: 07/12/2026"}


def envelope(rows, total=None):
    return {"data": rows,
            "pagination": {"currentPage": 1, "nextPage": False,
                           "prevPage": False, "totalPages": 1,
                           "totalRecords": total if total is not None
                           else len(rows)}}


def line_bytes(ct, r, retrieve):
    return (cb._compact({"ctNumber": ct, "row": r, "retrieve": retrieve})
            + "\n").encode("utf-8")


class FakeTransport(object):
    """post/get seam (the ctis_probe2 contract)."""

    def __init__(self, pages, retrieves):
        self.pages = pages
        self.retrieves = retrieves
        self.get_calls = []

    def post(self, url, body):
        page = body["pagination"]["page"]
        direction = body["sort"]["direction"]
        env = self.pages[(page, direction)]
        return (200, "application/json",
                json.dumps(env).encode("utf-8"))

    def get(self, url):
        ct = url.rsplit("/", 1)[1]
        self.get_calls.append(ct)
        obj = self.retrieves.get(ct, {})
        return (200, "application/json",
                json.dumps(obj).encode("utf-8"))


def ns_refresh(jsonl, max_=0, allow_gap=False):
    return argparse.Namespace(cmd="refresh", jsonl=jsonl,
                              search_url=SEARCH_URL, sleep=0.0,
                              max=max_, allow_gap=allow_gap)


def ns_fetch(jsonl):
    return argparse.Namespace(cmd="fetch", jsonl=jsonl,
                              search_url=SEARCH_URL, sleep=0.0,
                              max=0, allow_gap=False)


def ns_load(jsonl, release=""):
    return argparse.Namespace(cmd="load", jsonl=jsonl,
                              search_url=SEARCH_URL, release=release,
                              max=0)


class FakeYDB(object):
    """get/set seam (engine_access decodes bytes; the fake stores str
    and returns bytes, mirroring the binding)."""

    def __init__(self):
        self.writes = {}

    def get(self, name, subs):
        v = self.writes.get((name, subs))
        return v.encode("utf-8") if isinstance(v, str) else v

    def set(self, name, subs, value):
        self.writes[(name, subs)] = value


def staged_three(jsonl):
    """ctA + ctB staged, ctX staged (the disappeared one)."""
    a = line_bytes(CT_A, row(CT_A, "01/12/2026"), {"ctNumber": CT_A})
    b = line_bytes(CT_B, row(CT_B, "02/12/2026"), {"ctNumber": CT_B})
    x = line_bytes(CT_X, row(CT_X, "03/12/2026"), {"ctNumber": CT_X})
    with open(jsonl, "wb") as f:
        f.write(a + b + x)
    return a, b, x


def test_refresh_new_changed_disappeared():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    a, _b, x = staged_three(jsonl)
    walk_rows = [row(CT_A, "01/12/2026"), row(CT_B, "07/12/2026"),
                 row(CT_C, "05/12/2026")]
    tr = FakeTransport(
        {(1, "DESC"): envelope(walk_rows)},
        {CT_B: {"ctNumber": CT_B, "k": 2},
         CT_C: {"ctNumber": CT_C, "k": 3}})
    prints = []
    stats = cb.cmd_refresh(ns_refresh(jsonl), tr, out=prints.append)
    assert stats["new"] == 1, stats
    assert stats["changed"] == 1, stats
    assert stats["disappeared"] == 1, stats
    assert stats["unchanged"] == 1, stats
    assert stats["retrieved"] == 2 and stats["not_found"] == 0
    assert stats["replaced"] == 1 and stats["copied"] == 2
    assert stats["appended"] == 1
    assert stats["todo"] == 2
    assert tr.get_calls == [CT_C, CT_B], tr.get_calls  # new first
    lines = open(jsonl, "rb").read().splitlines(keepends=True)
    assert len(lines) == 4
    assert lines[0] == a                      # unchanged: byte-identical
    obj = json.loads(lines[1].decode("utf-8"))
    assert obj["ctNumber"] == CT_B
    assert obj["row"]["lastUpdated"] == "07/12/2026"   # replaced in place
    assert obj["retrieve"] == {"ctNumber": CT_B, "k": 2}
    assert lines[2] == x                      # disappeared: KEPT byte-exact
    obj = json.loads(lines[3].decode("utf-8"))
    assert obj["ctNumber"] == CT_C            # new: appended
    joined = "\n".join(prints)
    assert "refresh census: staged=3 walk=3 new=1 changed=1 " \
           "unchanged=1 disappeared=1" in joined
    assert "absent from the walk" in joined
    assert "KEPT" in joined
    meta = json.load(open(jsonl + ".meta.json", encoding="utf-8"))
    assert meta["mode"] == "refresh"
    assert meta["refresh_new"] == 1
    assert meta["refresh_changed"] == 1
    assert meta["refresh_disappeared"] == 1
    assert meta["refresh_retrieved"] == 2


def test_refresh_idempotent_rerun():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    staged_three(jsonl)
    walk_rows = [row(CT_A, "01/12/2026"), row(CT_B, "07/12/2026"),
                 row(CT_C, "05/12/2026")]
    tr = FakeTransport(
        {(1, "DESC"): envelope(walk_rows)},
        {CT_B: {"ctNumber": CT_B}, CT_C: {"ctNumber": CT_C}})
    cb.cmd_refresh(ns_refresh(jsonl), tr, out=lambda s: None)
    once = open(jsonl, "rb").read()
    stats2 = cb.cmd_refresh(ns_refresh(jsonl), tr, out=lambda s: None)
    twice = open(jsonl, "rb").read()
    assert stats2["todo"] == 0, stats2
    assert stats2["new"] == 0 and stats2["changed"] == 0
    assert stats2["retrieved"] == 0
    assert stats2["disappeared"] == 1      # ctX still kept + censused
    assert once == twice                  # byte-identical re-run
    assert stats2["replaced"] == 0 and stats2["appended"] == 0


def test_refresh_missing_file_is_all_new():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    walk_rows = [row(CT_A, "01/12/2026"), row(CT_B, "02/12/2026")]
    tr = FakeTransport(
        {(1, "DESC"): envelope(walk_rows)},
        {CT_A: {"ctNumber": CT_A}, CT_B: {"ctNumber": CT_B}})
    stats = cb.cmd_refresh(ns_refresh(jsonl), tr, out=lambda s: None)
    assert stats["new"] == 2 and stats["changed"] == 0
    assert stats["retrieved"] == 2
    lines = open(jsonl, "rb").read().splitlines()
    assert len(lines) == 2
    meta = json.load(open(jsonl + ".meta.json", encoding="utf-8"))
    assert meta["mode"] == "refresh"


def test_refresh_torn_tail_truncated_and_refetched():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    a = line_bytes(CT_A, row(CT_A, "01/12/2026"), {"ctNumber": CT_A})
    torn = line_bytes(CT_B, row(CT_B, "02/12/2026"),
                      {"ctNumber": CT_B})[:-20]  # crash residue, no \n
    with open(jsonl, "wb") as f:
        f.write(a + torn)
    walk_rows = [row(CT_A, "01/12/2026"), row(CT_B, "02/12/2026"),
                 row(CT_C, "05/12/2026")]
    tr = FakeTransport(
        {(1, "DESC"): envelope(walk_rows)},
        {CT_B: {"ctNumber": CT_B}, CT_C: {"ctNumber": CT_C}})
    prints = []
    stats = cb.cmd_refresh(ns_refresh(jsonl), tr, out=prints.append)
    assert stats["torn"] == 1, stats
    assert stats["new"] == 2          # ctB (torn) + ctC both re-fetched
    lines = open(jsonl, "rb").read().splitlines(keepends=True)
    assert len(lines) == 3
    assert lines[0] == a
    assert "torn-tail=1" in "\n".join(prints)


def test_refresh_coverage_gap_aborts():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    staged_three(jsonl)
    walk_rows = [row(CT_A, "01/12/2026")]   # totalRecords=5, only 1 row
    tr = FakeTransport({(1, "DESC"): envelope(walk_rows, total=5),
                        (1, "ASC"): envelope(walk_rows, total=5)},
                       {})
    try:
        cb.cmd_refresh(ns_refresh(jsonl), tr, out=lambda s: None)
    except SystemExit as e:
        assert "coverage gap" in str(e), e
    else:
        raise AssertionError("coverage gap must abort (the fetch gate)")


def test_refresh_max_partial():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    a = line_bytes(CT_A, row(CT_A, "01/12/2026"), {"ctNumber": CT_A})
    with open(jsonl, "wb") as f:
        f.write(a)
    walk_rows = [row(CT_A, "01/12/2026"), row(CT_B, "02/12/2026"),
                 row(CT_C, "05/12/2026")]
    tr = FakeTransport(
        {(1, "DESC"): envelope(walk_rows)},
        {CT_B: {"ctNumber": CT_B}, CT_C: {"ctNumber": CT_C}})
    prints = []
    stats = cb.cmd_refresh(ns_refresh(jsonl, max_=1), tr,
                           out=prints.append)
    assert stats["partial"] is True
    assert stats["retrieved"] == 1
    lines = open(jsonl, "rb").read().splitlines(keepends=True)
    assert len(lines) == 2          # ctA copied + first new appended
    assert lines[0] == a
    assert "partial=True" in "\n".join(prints)
    assert "capped this refresh at 1 of 2" in "\n".join(prints)


def test_release_prefers_refresh_date():
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    a = line_bytes(CT_A, row(CT_A, "01/12/2026"), None)
    with open(jsonl, "wb") as f:
        f.write(a)
    with open(jsonl + ".meta.json", "w", encoding="utf-8") as mf:
        json.dump({"fetch_started_utc": "2026-12-08T18:53:03Z",
                   "refresh_started_utc": "2026-12-09T03:40:00Z"}, mf)
    ydb = FakeYDB()
    cb.cmd_load(ns_load(jsonl), ydb, out=lambda s: None)
    assert ydb.writes[("^load", ("ctis", "release"))] == "2026-12-09"
    # pre-refresh sidecar: the fetch date stays in force
    with open(jsonl + ".meta.json", "w", encoding="utf-8") as mf:
        json.dump({"fetch_started_utc": "2026-12-08T18:53:03Z"}, mf)
    ydb2 = FakeYDB()
    cb.cmd_load(ns_load(jsonl), ydb2, out=lambda s: None)
    assert ydb2.writes[("^load", ("ctis", "release"))] == "2026-12-08"


def test_fetch_contract_after_walk_refactor():
    """The shared _walk_corpus keeps the fetch stats/print contract."""
    d = tempfile.mkdtemp()
    jsonl = os.path.join(d, "ctis.jsonl")
    walk_rows = [row(CT_A, "01/12/2026"), row(CT_B, "02/12/2026"),
                 row(CT_C, "05/12/2026")]
    tr = FakeTransport(
        {(1, "DESC"): envelope(walk_rows)},
        {CT_A: {"ctNumber": CT_A}, CT_B: {"ctNumber": CT_B},
         CT_C: {"ctNumber": CT_C}})
    prints = []
    stats = cb.cmd_fetch(ns_fetch(jsonl), tr, out=prints.append)
    assert stats["walk"]["desc_pages"] == 1
    assert stats["walk"]["asc_pages"] == 0
    assert stats["walk"]["distinct"] == 3
    assert stats["walk"]["covered"] is True
    assert stats["todo"] == 3 and stats["retrieved"] == 3
    assert stats["totalRecords"] == 3 and stats["totalPages"] == 1
    joined = "\n".join(prints)
    assert "corpus pin: totalRecords=3 totalPages=1" in joined
    assert "walk verdict: DESC pages=1 ASC pages=0 distinct=3" in joined
    assert len(open(jsonl, "rb").read().splitlines()) == 3
