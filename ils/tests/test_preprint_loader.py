"""test_preprint_loader.py - crawl/refresh/pubs/load-contract tests for
the bioRxiv/medRxiv preprint baseline (queue item 18).

FIXTURE HONESTY (the supp_sample.xml precedent): the corpus here is
SYNTHETIC, served by an exact-path stub transport speaking the MEASURED
dialect (/details/[server]/[from]/[to]/[cursor]/json with messages
{count,count_new_papers,total} and 30-row pages; /pubs/[server]/[from]/
[to]/[cursor] with 100-row pages; BOTH DOI prefixes live; "NA" the
published sentinel; transient HTTP 500s on valid requests). The shapes
are grounded in the Dec 24 2026 scoping probes (live API bytes); the
REAL-BYTE GATE IS THE LIVE RUN, whose census lines verify against the
recorded expectations (the item-14 doctrine verbatim).

The tool is imported lazily by file path (spec_from_file_location) so
collection is safe anywhere without YottaDB bindings. The engine is
exercised through the FakeYDB seam (the avail_loader precedent);
engine_access has its own caret-form pins (re-asserted here through
the loader's writes). Abort tests use the expect-* try/except helpers
(harness-compatible, no pytest.raises).
"""
import importlib.util
import json
import os
import sys
import time
import pytest

pytestmark = pytest.mark.phase1

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
TOOL_PATH = os.path.join(ILS_DIR, "load", "preprint_loader.py")
EA_PATH = os.path.join(ILS_DIR, "load", "engine_access.py")


def _mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tool():
    return _mod("preprint_loader", TOOL_PATH)


def _ea():
    return _mod("engine_access", EA_PATH)


def _expect(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc:
        return
    raise AssertionError("expected %s (trusted tool must abort "
                         "loudly)" % exc.__name__)


class FakeYDB(object):
    """Caret-form, str-value fake: the exact surface preprint_loader
    touches (get/set through engine_access helpers)."""

    def __init__(self):
        self.store = {}

    def get(self, name, subs):
        return self.store.get((name, tuple(subs)))

    def set(self, name, subs, value):
        self.store[(name, tuple(subs))] = value


def _row(doi, ver="1", **over):
    row = {"doi": doi, "title": "T-%s" % doi, "authors":
           "Doe, J.; Roe, R.", "author_corresponding": "Jane Doe",
           "author_corresponding_institution": "U of Test",
           "date": "2026-01-15", "version": ver,
           "type": "PUBLISHAHEADOFPRINT", "license": "cc_by",
           "category": "neurology",
           "jatsxml": "https://www.medrxiv.org/content/x.source.xml",
           "abstract": "An abstract with substance.", "published":
           "NA", "server": "medrxiv"}
    row.update(over)
    return row


def _pub(preprint_doi, published_doi="10.1000/j.2026.01", **over):
    row = {"preprint_doi": preprint_doi, "published_doi": published_doi,
           "published_journal": "Journal of Test Medicine",
           "preprint_platform": "medRxiv", "preprint_title":
           "T-%s" % preprint_doi, "preprint_authors": "Doe, J.",
           "preprint_category": "neurology", "preprint_date":
           "2026-01-15", "published_date": "2026-11-05",
           "preprint_abstract": "abs"}
    row.update(over)
    return row


class StubAPI(object):
    """Exact-path stub speaking the measured dialect. Windows are
    (from,to) -> rows; cursor pages at PAGE size; unknown windows serve
    total=0. fail_500 is a dict path -> n (serve n HTTP 500s before
    the real body; the measured transient class)."""

    def __init__(self, details=None, pubs=None, page=30,
                 fail_500=None, pubs_empty_msg=None):
        self.details = details or {}
        self.pubs = pubs or {}
        self.page = page
        self.fail_500 = dict(fail_500 or {})
        self.pubs_empty_msg = pubs_empty_msg
        self.hits = []

    def _fail(self, key):
        if key in self.fail_500 and self.fail_500[key] > 0:
            self.fail_500[key] -= 1
            return True
        return False

    def get(self, url):
        self.hits.append(url)
        path = url.split("?", 1)[0]   # the cb= nonce rides the query
        # /details/medrxiv/2026-01-01/2026-01-31/0/json
        if "/details/" in path:
            parts = path.split("/")
            i = parts.index("details")
            server, d_from, d_to, cursor = (parts[i + 1], parts[i + 2],
                                            parts[i + 3],
                                            int(parts[i + 4]))
            key = (d_from, d_to)
            if self._fail(("details",) + key):
                return 500, "application/json", b"{}"
            rows = self.details.get(key, [])
            total = len(rows)
            chunk = rows[cursor:cursor + self.page]
            body = {"messages": [{"status": "ok", "category": "all",
                                 "count": len(chunk),
                                 "count_new_papers": str(total),
                                 "total": str(total), "cursor": cursor}],
                    "collection": chunk}
            return 200, "application/json", json.dumps(body).encode()

        # /pubs/medrxiv/2026-01-01/2026-01-31/0
        if "/pubs/" in url:
            parts = path.split("/")
            i = parts.index("pubs")
            server, d_from, d_to, cursor = (parts[i + 1], parts[i + 2],
                                            parts[i + 3],
                                            int(parts[i + 4]))
            key = (d_from, d_to)
            if self._fail(("pubs",) + key):
                return 500, "application/json", b"{}"
            rows = self.pubs.get(key, [])
            total = len(rows)
            chunk = rows[cursor:cursor + self.page]
            if not rows:
                # the REAL empty-window dialect (measured live Dec 24
                # 2026, the ninth gate-class event): no total field,
                # a status string instead. pubs_empty_msg overrides it
                # for gate-stays-loud tests.
                body = {"messages": [self.pubs_empty_msg or
                                     {"status": "no articles found "
                                      "for %s %s" % (d_from, d_to)}],
                        "collection": []}
            else:
                body = {"messages": [{"status": "ok", "interval":
                                     "%s:%s" % (d_from, d_to),
                                     "cursor": cursor, "count": len(chunk),
                                     "total": str(total)}],
                        "collection": chunk}
            return 200, "application/json", json.dumps(body).encode()

        return 404, "text/plain", b"not found"


def _ns(tmp_path, server="medrxiv"):
    class A(object):
        pass
    a = A()
    a.server = server
    a.data_dir = str(tmp_path)
    a.api = "https://stub.local"
    a.sleep = 0.0
    a.max = 0
    a.allow_gap = False
    a.from_date = ""
    a.to_date = ""
    a.days = 21
    a.release = ""
    a.server_check = True
    return a


def _staged(path):
    out = []
    if os.path.exists(path):
        with open(path, "rb") as f:
            for raw in f:
                out.append(json.loads(raw.decode("utf-8")))
    return out


# ------------------------------------------------------------ crawl tests
def test_crawl_window_walk_and_staging(tmp_path):
    t = _tool()
    rows = [_row("10.1101/2026.01.01.%06d" % i) for i in range(1, 76)]
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows},
                   page=30)
    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    stats = t.cmd_crawl(a, stub, out=lambda *x: None)
    assert stats["windows"] == 1
    assert stats["pages"] == 3            # 75 rows at 30/page
    assert stats["rows_seen"] == 75
    assert stats["rows_appended"] == 75
    staged = _staged(tmp_path / "medrxiv.jsonl")
    assert len(staged) == 75
    assert "/details/medrxiv/2026-01-01/2026-01-31/0/json" \
        in stub.hits[0]


def test_crawl_dirty_doi_trimmed_at_ingest(tmp_path):
    """The old-portal dirty-fields class (measured live Dec 24 2026,
    biorxiv details window 2018-10: doi '10.1101/451500 ' trailing
    space, caught honestly by the charset gate). The boundary trims
    before the gate; the row stages clean, never aborted."""
    t = _tool()
    rows = [_row("10.1101/451500"), _row("10.1101/451501")]
    rows[0]["doi"] = "10.1101/451500 "   # the measured dirt
    stub = StubAPI(details={("2018-10-01", "2018-10-31"): rows})
    a = _ns(tmp_path, server="biorxiv")
    a.from_date = "2018-10-01"
    a.to_date = "2018-10-31"
    stats = t.cmd_crawl(a, stub, out=lambda *x: None)
    assert stats["rows_appended"] == 2
    staged = _staged(tmp_path / "biorxiv.jsonl")
    assert staged[0]["doi"] == "10.1101/451500"          # trimmed
    assert staged[0]["row"]["doi"] == "10.1101/451500"  # normalized
    assert staged[1]["doi"] == "10.1101/451501"


def test_crawl_resume_skips_staged_and_torn_tail(tmp_path):
    t = _tool()
    rows = [_row("10.1101/2026.01.01.%06d" % i) for i in range(1, 4)]
    path = tmp_path / "medrxiv.jsonl"
    good = t._compact({"server": "medrxiv", "doi": rows[0]["doi"],
                       "version": "1", "row": rows[0]})
    with open(path, "wb") as f:
        f.write((good + "\n").encode())
        f.write(t._compact({"server": "medrxiv",
                           "doi": rows[1]["doi"],
                           "version": "1",
                           "row": rows[1]}).encode())  # torn: no \n
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows})
    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    stats = t.cmd_crawl(a, stub, out=lambda *x: None)
    assert stats["torn"] == 1
    assert stats["staged_before"] == 1
    assert stats["rows_appended"] == 2   # rows[1] truncated, rows[1:3]
    staged = _staged(path)
    assert len(staged) == 3
    assert staged[0]["doi"] == rows[0]["doi"]


def test_crawl_corrupt_midfile_aborts(tmp_path):
    t = _tool()
    path = tmp_path / "medrxiv.jsonl"
    with open(path, "wb") as f:
        f.write(b'{"server":"medrxiv","doi":"10.1101/x","version":"1",'
                 b'"row":{"doi":"10.1101/x"}}\n')
        f.write(b"{corrupt not json\n")
    stub = StubAPI()
    a = _ns(tmp_path)
    _expect(RuntimeError, t._scan_staged_rows, str(path))


def test_transient_500_retried_then_budget_aborts(tmp_path):
    t = _tool()
    t.HTTP_5XX_WAITS = (0.0,) * 8   # rehearsal speed: no 5xx
    # patience waits (the Dec 24 three-death lesson)
    rows = [_row("10.1101/2026.01.01.000001")]
    # the measured class: 2 transient 500s, then clean
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows},
                   fail_500={("details", "2026-01-01",
                              "2026-01-31"): 2})
    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    stats = t.cmd_crawl(a, stub, out=lambda *x: None)
    assert stats["rows_appended"] == 1

    # budget exhausted: abort loud
    stub2 = StubAPI(details={("2026-01-01", "2026-01-31"): rows},
                    fail_500={("details", "2026-01-01",
                               "2026-01-31"): 99})
    a2 = _ns(tmp_path / "sub")
    a2.from_date = "2026-01-01"
    a2.to_date = "2026-01-31"
    _expect(RuntimeError, t.cmd_crawl, a2, stub2, lambda *x: None)


def test_html_body_aborts(tmp_path):
    t = _tool()

    class HtmlStub(object):
        def get(self, url):
            return 200, "text/html", b"<!doctype html><html>"

    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    _expect(RuntimeError, t.cmd_crawl, a, HtmlStub(),
            lambda *x: None)


def test_both_prefixes_and_unknown_prefix_kept(tmp_path):
    t = _tool()
    rows = [_row("10.1101/2026.01.01.000001"),
            _row("10.64898/2026.01.21.26371086"),
            _row("10.99999/2026.01.01.000009")]   # unknown-but-valid
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows})
    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    stats = t.cmd_crawl(a, stub, out=lambda *x: None)
    assert stats["rows_appended"] == 3            # NONE dropped
    assert stats["prefix_census"]["10.1101"] == 1
    assert stats["prefix_census"]["10.64898"] == 1
    assert stats["prefix_census"]["10.99999"] == 1


# ---------------------------------------------------------- refresh tests
def test_refresh_additive_and_new_doi_census(tmp_path):
    t = _tool()
    old = _row("10.1101/2026.01.01.000001")
    path = tmp_path / "medrxiv.jsonl"
    with open(path, "wb") as f:
        f.write((t._compact({"server": "medrxiv", "doi": old["doi"],
                            "version": "1", "row": old}) + "\n")
                .encode())
    # the trailing window carries: a NEW preprint, a NEW VERSION of the
    # old one, and the old row itself (already staged)
    d_from = t._date_days_ago(21)
    d_to = time.strftime("%Y-%m-%d", time.gmtime())
    rows = [_row("10.1101/2026.12.01.000009", date="2026-12-02"),
            _row(old["doi"], ver="2", date="2026-12-03"),
            dict(old, date="2026-12-01")]
    stub = StubAPI(details={(d_from, d_to): rows})
    a = _ns(tmp_path)
    a.days = 21
    stats = t.cmd_refresh(a, stub, out=lambda *x: None)
    assert stats["rows_appended"] == 2      # the old row itself skipped
    assert stats["new_dois"] == 1           # 000009 is the new preprint
    assert stats["new_versions"] == 1       # old doi's v2
    staged = _staged(path)
    assert len(staged) == 3


# ------------------------------------------------------------- pubs tests
def test_pubs_staging_dedup_first_kept(tmp_path):
    t = _tool()
    p1 = _pub("10.1101/2026.01.01.000001")
    p2 = _pub("10.1101/2026.01.01.000002")
    rows = [p1, p2, dict(p1)]   # duplicate preprint_doi within window
    stub = StubAPI(pubs={("2026-11-01", "2026-11-30"): rows},
                   page=100)
    a = _ns(tmp_path)
    a.from_date = "2026-11-01"
    a.to_date = "2026-11-30"
    # pubs mode walks from SERVER_START: serve empty for other months
    stub.pubs = {("2026-11-01", "2026-11-30"): rows}
    stats = t.cmd_pubs(a, stub, out=lambda *x: None)
    assert stats["appended"] == 2
    assert stats["dup_first_kept"] == 1
    staged = _staged(tmp_path / "medrxiv.pubs.jsonl")
    assert len(staged) == 2


def test_pubs_dirty_preprint_doi_trimmed_at_ingest(tmp_path):
    """The same dirt on the pubs boundary: preprint_doi
    '10.1101/451500 ' fails the same charset gate. The boundary
    trims; the pair stages clean."""
    t = _tool()
    rows = [_pub("10.1101/451500 "), _pub("10.1101/451501")]
    stub = StubAPI(pubs={("2018-01-01", "2018-01-31"): rows},
                   page=100)
    a = _ns(tmp_path, server="biorxiv")
    stats = t.cmd_pubs(a, stub, out=lambda *x: None)
    assert stats["appended"] == 2
    staged = _staged(tmp_path / "biorxiv.pubs.jsonl")
    assert staged[0]["preprint_doi"] == "10.1101/451500"
    assert staged[0]["pub"]["preprint_doi"] == "10.1101/451500"
    assert staged[1]["preprint_doi"] == "10.1101/451501"


def test_pubs_empty_window_dialect_walks(tmp_path):
    """The measured no-articles dialect (status string, NO total,
    empty collection) flows as an honest zero-total window: the walk
    completes through the empty months with clean accounting. The
    ninth gate-class event, measured live Dec 24 2026."""
    t = _tool()
    p1 = _pub("10.1101/2026.01.01.000001")
    stub = StubAPI(pubs={("2026-11-01", "2026-11-30"): [p1]},
                   page=100)
    a = _ns(tmp_path)
    stats = t.cmd_pubs(a, stub, out=lambda *x: None)
    assert stats["appended"] == 1
    assert stats["rows_seen"] == 1
    # the walk spans SERVER_START..today: every empty month flowed
    # through the dialect branch without an abort
    assert stats["windows"] >= 2
    assert stats["pages"] >= stats["windows"]
    staged = _staged(tmp_path / "medrxiv.pubs.jsonl")
    assert len(staged) == 1


def test_pubs_missing_total_gate_stays_loud(tmp_path):
    """A missing total WITHOUT the measured no-articles status is
    still a shape change: the dialect fix did not blunt the gate."""
    t = _tool()
    stub = StubAPI(page=100)
    stub.pubs_empty_msg = {"status": "serving degraded"}
    a = _ns(tmp_path)
    _expect(RuntimeError, t.cmd_pubs, a, stub, lambda *x: None)


# ------------------------------------------------------------- load tests
def _stage_rows(t, path, rows):
    with open(path, "wb") as f:
        for r in rows:
            f.write((t._compact({"server": "medrxiv", "doi": r["doi"],
                                "version": str(r.get("version",
                                                     "1")),
                                "row": r}) + "\n").encode())


def test_load_latest_version_wins_and_marker_last(tmp_path):
    t = _tool()
    ea = _ea()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    v1 = _row("10.1101/2026.01.01.000001", ver="1",
              title="T-v1")
    v2 = _row("10.1101/2026.01.01.000001", ver="2",
              title="T-v2", category="neurology")
    _stage_rows(t, path, [v1, v2])
    a = _ns(tmp_path)
    a.release = "2026-12-24"
    c = t.cmd_load(a, db, out=lambda *x: None)
    # latest wins: the node title is v2's, the ver leaf is 2
    assert db.store[(t.ENTITY_GLOBAL, ("preprint",
                                       "10.1101/2026.01.01.000001"))] \
        == "T-v2"
    assert db.store[(t.ENTITY_GLOBAL, ("preprint",
                                       "10.1101/2026.01.01.000001",
                                       "ver"))] == "2"
    assert c["records"] == 2              # v1 written then v2 upserted
    assert c["ver_upserts"] == 1


def test_load_lower_and_equal_versions_skipped(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    v2 = _row("10.1101/2026.01.01.000001", ver="2", title="T-v2")
    v1 = _row("10.1101/2026.01.01.000001", ver="1", title="T-v1")
    _stage_rows(t, path, [v2, v1])        # v1 AFTER v2 in file order
    a = _ns(tmp_path)
    a.release = "2026-12-24"
    c = t.cmd_load(a, db, out=lambda *x: None)
    assert c["ver_skipped_lower"] == 1
    assert c["records"] == 1
    assert db.store[(t.ENTITY_GLOBAL, ("preprint",
                                       "10.1101/2026.01.01.000001"))] \
        == "T-v2"
    # re-run: equal version, everything unchanged
    c2 = t.cmd_load(a, db, out=lambda *x: None)
    assert c2["ver_skipped_equal"] == 1
    assert c2["records"] == 0
    assert c2["nodes_written"] == 0


def test_load_contract_leaves_and_censuses(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    r = _row("10.1101/2026.01.01.000001")
    _stage_rows(t, path, [r])
    a = _ns(tmp_path)
    a.release = "2026-12-24"
    c = t.cmd_load(a, db, out=lambda *x: None)
    key = ("preprint", "10.1101/2026.01.01.000001")
    assert db.store[(t.ENTITY_GLOBAL, key)] == r["title"]
    assert db.store[(t.ENTITY_GLOBAL, key + ("server",))] == "medrxiv"
    assert db.store[(t.ENTITY_GLOBAL, key + ("cat",))] == "neurology"
    assert db.store[(t.ENTITY_GLOBAL, key + ("asof",))] == "2026-01-15"
    assert db.store[(t.ENTITY_GLOBAL, key + ("ver",))] == "1"
    assert db.store[(t.ENTITY_GLOBAL, key + ("lic",))] == "cc_by"
    assert db.store[(t.ENTITY_GLOBAL, key + ("jats",))] == r["jatsxml"]
    assert db.store[(t.ENTITY_GLOBAL, key + ("authors",))] == r["authors"]
    # published "NA" is the measured sentinel: skipped + counted
    assert (t.ENTITY_GLOBAL, key + ("pub",)) not in db.store
    assert c["pub_na"] == 1
    # abstract NOT loaded (recorded design); presence censused
    assert (t.ENTITY_GLOBAL, key + ("abstract",)) not in db.store
    assert c["abstract_present"] == 1
    # bookkeeping: ^load(preprint, server, ...)
    assert db.store[(t.LOAD_GLOBAL, ("preprint", "medrxiv",
                                    "release"))] == "2026-12-24"


def test_load_pubs_join_and_orphan_kept(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    r = _row("10.1101/2026.01.01.000001")
    _stage_rows(t, path, [r])
    ppath = tmp_path / "medrxiv.pubs.jsonl"
    p1 = _pub("10.1101/2026.01.01.000001",
              published_doi="10.1000/j.2026.01")
    p2 = _pub("10.1101/2026.01.01.000009",          # NOT in details
              published_doi="10.1000/j.2026.02")
    with open(ppath, "wb") as f:
        for p in (p1, p2):
            f.write((t._compact({"preprint_doi": p["preprint_doi"],
                                "pub": p}) + "\n").encode())
    a = _ns(tmp_path)
    a.release = "2026-12-24"
    c = t.cmd_load(a, db, out=lambda *x: None)
    k1 = ("preprint", "10.1101/2026.01.01.000001", "published",
          "10.1000/j.2026.01")
    assert db.store[(t.ENTITY_GLOBAL, k1)] == t._compact(p1)
    k2 = ("preprint", "10.1101/2026.01.01.000009", "published",
          "10.1000/j.2026.02")
    assert db.store[(t.ENTITY_GLOBAL, k2)] == t._compact(p2)
    assert c["pubs_orphan_kept"] == 1


def test_load_odd_version_written_and_censused(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    r = _row("10.1101/2026.01.01.000001", ver="b")
    _stage_rows(t, path, [r])
    a = _ns(tmp_path)
    a.release = "2026-12-24"
    c = t.cmd_load(a, db, out=lambda *x: None)
    assert c["ver_odd"] >= 1
    assert db.store[(t.ENTITY_GLOBAL, ("preprint",
                                       "10.1101/2026.01.01.000001",
                                       "ver"))] == "b"


def test_load_malformed_doi_aborts(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    with open(path, "wb") as f:
        f.write(b'{"server":"medrxiv","doi":"not-a-doi","version":"1",'
                 b'"row":{"doi":"not-a-doi"}}\n')
    a = _ns(tmp_path)
    a.release = "2026-12-24"
    _expect(RuntimeError, t.cmd_load, a, db, lambda *x: None)


def test_load_missing_release_aborts(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    _stage_rows(t, path, [_row("10.1101/2026.01.01.000001")])
    a = _ns(tmp_path)
    a.release = ""      # and no sidecar -> abort
    _expect(SystemExit, t.cmd_load, a, db, lambda *x: None)


def test_release_from_sidecar_crawl_date(tmp_path):
    t = _tool()
    db = FakeYDB()
    path = tmp_path / "medrxiv.jsonl"
    _stage_rows(t, path, [_row("10.1101/2026.01.01.000001")])
    t._write_meta(str(path) + ".meta.json",
                  {"crawl_started_utc": "2026-12-24T01:02:03Z"})
    a = _ns(tmp_path)
    a.release = ""
    c = t.cmd_load(a, db, out=lambda *x: None)
    assert db.store[(t.LOAD_GLOBAL, ("preprint", "medrxiv",
                                    "release"))] == "2026-12-24"


def test_engine_caret_form_enforced():
    """engine_access's own pin, re-asserted through the loader's
    writes (the bare-varname process-local trap)."""
    ea = _ea()
    db = FakeYDB()
    _expect(ValueError, ea.yset, db, "entity", ("x",), "v")
    _expect(ValueError, ea.yget, db, "entity", ("x",))
    ea.yset(db, "^entity", ("x",), "v")
    assert ea.yget(db, "^entity", ("x",)) == "v"


# ------------------------------------------------------------- e2e tests
def test_main_end_to_end_crawl_then_load(tmp_path):
    t = _tool()
    rows = [_row("10.1101/2026.01.01.000001"),
            _row("10.1101/2026.01.01.000001", ver="2", title="T-v2"),
            _row("10.64898/2026.01.21.26371086")]
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows})
    db = FakeYDB()
    data_dir = str(tmp_path)
    stats = t.main(["crawl", "--server", "medrxiv",
                   "--data-dir", data_dir,
                   "--api", "https://stub.local",
                   "--from-date", "2026-01-01",
                   "--to-date", "2026-01-31",
                   "--sleep", "0"], transport=stub)
    assert stats["rows_appended"] == 3
    c = t.main(["load", "--server", "medrxiv",
                "--data-dir", data_dir,
                "--api", "https://stub.local",
                "--release", "2026-12-24"],
               transport=stub, ydb=db)
    assert c["records"] == 3           # v1, v2 upsert, and the 64898
    assert db.store[(t.ENTITY_GLOBAL,
                     ("preprint", "10.1101/2026.01.01.000001"))] \
        == "T-v2"
    assert db.store[(t.ENTITY_GLOBAL,
                     ("preprint", "10.64898/2026.01.21.26371086"))] \
        == "T-10.64898/2026.01.21.26371086"


def test_main_smoke_max(tmp_path):
    t = _tool()
    rows = [_row("10.1101/2026.01.01.%06d" % i) for i in range(1, 6)]
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows})
    stats = t.main(["crawl", "--server", "medrxiv",
                    "--data-dir", str(tmp_path),
                    "--api", "https://stub.local",
                    "--from-date", "2026-01-01",
                    "--to-date", "2026-01-31",
                    "--sleep", "0", "--max", "2"],
                   transport=stub)
    assert stats["rows_appended"] == 2
    assert stats["partial"] is True

def test_cache_buster_nonce_every_request_unique(tmp_path):
    """The CDN-cached-500 class: every request carries cb=, and the
    nonces are distinct across a multi-page walk (a cached error is
    never re-served; measured live Dec 24 - bare 500, nonce 200)."""
    t = _tool()
    t.HTTP_5XX_WAITS = (0.0,) * 8
    rows = [_row("10.1101/2026.01.01.%06d" % i) for i in range(1, 76)]
    stub = StubAPI(details={("2026-01-01", "2026-01-31"): rows},
                   page=30)
    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    t.cmd_crawl(a, stub, out=lambda *x: None)
    assert len(stub.hits) == 3                 # 75 rows at 30/page
    for h in stub.hits:
        assert "?cb=" in h                     # EVERY request nonce'd
    nonces = [h.split("cb=")[1] for h in stub.hits]
    assert len(set(nonces)) == 3               # ALL distinct

def test_empty_body_transient_then_budget_aborts(tmp_path):
    """The empty-200 outage class (measured Dec 24 ~15:15 UTC): empty
    bodies route through the patience budget like 5xx - retried,
    never an immediate abort, loud when the budget exhausts."""
    t = _tool()
    t.HTTP_5XX_WAITS = (0.0,) * 8

    class EmptyThenGood(object):
        """2 empty bodies, then the clean page."""
        def __init__(self):
            self.calls = 0

        def get(self, url):
            self.calls += 1
            if self.calls <= 2:
                return 200, "application/json", b""
            return 200, "application/json", json.dumps(
                {"messages": [{"status": "ok", "total": "1",
                               "count": 1,
                               "count_new_papers": "1"}],
                 "collection": [_row("10.1101/2026.01.01.000001")]
                 }).encode()

    stub = EmptyThenGood()
    a = _ns(tmp_path)
    a.from_date = "2026-01-01"
    a.to_date = "2026-01-31"
    stats = t.cmd_crawl(a, stub, out=lambda *x: None)
    assert stats["rows_appended"] == 1      # waited out, walked clean
    assert stub.calls == 3                  # 2 empty + 1 good

    class AlwaysEmpty(object):
        def get(self, url):
            return 200, "application/json", b""

    a2 = _ns(tmp_path / "sub")
    a2.from_date = "2026-01-01"
    a2.to_date = "2026-01-31"
    _expect(RuntimeError, t.cmd_crawl, a2, AlwaysEmpty(),
            lambda *x: None)
