"""avail_loader tests (source-audit decision A, Dec 15 2026).

The loader is imported lazily by file path (the pubmed_loader seam);
ydb is the FakeYDB below (str values, caret-form names - the
engine_access contract); http_json is monkeypatched per test. Every
design contract has a bite test: evidence-vs-derived, the churn-free
data-part gate, stable-404 negative evidence, transient self-heal,
per-source failure isolation, the derive mapping, and the
fail-before-mutation email pre-scan.
"""
import importlib.util
import os
import pytest

LOADER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "load", "avail_loader.py")


class YDBNodeEnd(Exception):
    pass


class FakeYDB:
    """Caret-form, str-value fake: get/set/subscript_next/YDBNodeEnd,
    the exact surface avail_loader touches. Nested dict keyed by
    (global, tuple-of-subs)."""

    YDBNodeEnd = YDBNodeEnd  # the loader catches ydb.YDBNodeEnd

    def __init__(self):
        self.store = {}

    def _kids(self, name, prefix):
        # MUMPS semantics: nodes at a level are IMPLICIT when only
        # deeper leaves exist ($ORDER sees them); derive, never
        # require an exact-depth entry.
        p = tuple(prefix)
        return sorted({k[1][len(p)] for k in self.store
                       if k[0] == name and k[1][:len(p)] == p
                       and len(k[1]) > len(p)})

    def get(self, name, subs):
        return self.store.get((name, tuple(subs)))

    def set(self, name, subs, value):
        self.store[(name, tuple(subs))] = value

    def subscript_next(self, name, subs):
        # cursor rides the last position; return the next sibling
        prefix, cur = list(subs[:-1]), subs[-1]
        kids = self._kids(name, prefix)
        nxt = [k for k in kids if k > cur]
        if not nxt:
            raise self.YDBNodeEnd()
        return nxt[0]


@pytest.fixture
def loader():
    spec = importlib.util.spec_from_file_location("avail_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.YDBNodeEnd = YDBNodeEnd  # the fake's dedicated exception class
    return mod


def add_work(db, wid, **attrs):
    for k, v in attrs.items():
        db.set("^entity", ("work", wid, k), v)


class HttpStub:
    """per-DOI API results: crossref 200/404/503 shapes, unpaywall same."""

    def __init__(self, crossref=None, unpaywall=None):
        self.crossref = crossref or {}
        self.unpaywall = unpaywall or {}
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url.startswith("https://api.crossref.org/"):
            doi = url.split("/works/")[1].split("?")[0]
            return self.crossref.get(doi, (503, None))
        doi = url.split("/v2/")[1].split("?")[0]
        return self.unpaywall.get(doi, (503, None))


def patch_http(loader_mod, stub):
    loader_mod.http_json = stub


def test_evidence_and_derivation_pmc(loader):
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/a", pmcid="PMC123",
             availability="unknown")
    patch_http(loader, HttpStub(
        crossref={"10.1/a": (200, {"message": {"license": [
            {"URL": "https://creativecommons.org/licenses/by/4.0"}]}})},
        unpaywall={"10.1/a": (200, {"is_oa": True, "oa_status": "gold"})}))
    c = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0)
    assert c["writes"] == 3, c
    got = db.get("^entity", ("work", "PMID_1", "availability"))
    assert got == "PMC free", got  # pmcid outranks unpaywall gold
    cr = db.get("^entity", ("work", "PMID_1", "crossref"))
    assert cr.startswith("https://creativecommons.org/licenses/by/4.0~")
    up = db.get("^entity", ("work", "PMID_1", "unpaywall"))
    assert up == "1~gold~" + up.rsplit("~", 1)[1]
    assert db.get("^record", ("avail", "PMID_1")).startswith(
        "api~crossref.org+unpaywall.org~")


def test_derive_mapping_matrix(loader):
    d = loader.derive_availability
    assert d("PMC1", None) == "PMC free"
    assert d("", "1~gold~2026-12-15") == "open access"
    assert d("", "1~hybrid~2026-12-15") == "open access"
    assert d("", "1~bronze~2026-12-15") == "open access"
    assert d("", "1~green~2026-12-15") == "green-OA"
    assert d("", "0~closed~2026-12-15") == "paywalled"
    assert d("", None) is None            # honest absence
    assert d("", "notfound~2026-12-15") is None  # unpaywall unknown DOI


def test_churn_free_rerun_data_part_gate(loader):
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/a", availability="unknown")
    stub = HttpStub(
        crossref={"10.1/a": (200, {"message": {"license": [
            {"URL": "https://example.org/lic"}]}})},
        unpaywall={"10.1/a": (200, {"is_oa": True,
                                    "oa_status": "bronze"})})
    patch_http(loader, stub)
    loader.attend_work(db, "PMID_1", "e@x", "m@x", 0)
    up = db.get("^entity", ("work", "PMID_1", "unpaywall"))
    n_calls = len(stub.calls)
    # re-attend: existing evidence is skipped entirely (needs_attention
    # governs at the walk level; attend_work with evidence present)
    c2 = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0)
    assert c2["writes"] == 0, c2
    assert c2["skips"] >= 2, c2
    assert len(stub.calls) == n_calls  # no refetch
    # a re-fetch with UNCHANGED data must not rewrite (the data-part
    # gate): simulate by clearing the record and re-attending
    db.store.pop(("^record", ("avail", "PMID_1")))
    payload = db.get("^entity", ("work", "PMID_1", "unpaywall"))
    c3 = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0)
    assert c3["writes"] == 0
    assert db.get("^entity", ("work", "PMID_1", "unpaywall")) == payload
    # the --recheck data-part bite: re-fetch with UNCHANGED data writes
    # nothing (keeps the original stamp); CHANGED data rewrites
    c4 = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0, recheck=True)
    assert c4["writes"] == 0, c4  # unchanged: no churn
    assert db.get("^entity", ("work", "PMID_1", "unpaywall")) == payload
    stub.unpaywall["10.1/a"] = (200, {"is_oa": True, "oa_status": "green"})
    c5 = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0, recheck=True)
    assert c5["writes"] >= 1, c5  # changed: evidence + derived re-written
    assert db.get("^entity", ("work", "PMID_1", "availability")) == "green-OA"


def test_stable_404_is_negative_evidence(loader):
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/gone", availability="unknown")
    patch_http(loader, HttpStub(
        crossref={"10.1/gone": (404, None)},
        unpaywall={"10.1/gone": (404, None)}))
    c = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0)
    assert db.get("^entity", ("work", "PMID_1", "crossref")) == \
        "notfound~" + db.get("^entity", ("work", "PMID_1",
                                         "crossref")).rsplit("~", 1)[1]
    assert "notfound" in db.get("^entity", ("work", "PMID_1", "unpaywall"))
    assert db.get("^entity", ("work", "PMID_1", "availability")) == "unknown"
    # a stable-404 work no longer needs attention
    assert loader.needs_attention(db, "PMID_1", False) is False


def test_transient_failure_self_heals_and_isolation(loader):
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/a", availability="unknown")
    # crossref 503 (transient), unpaywall answers bronze
    patch_http(loader, HttpStub(
        crossref={"10.1/a": (503, None)},
        unpaywall={"10.1/a": (200, {"is_oa": True, "oa_status": "bronze"})}))
    c = loader.attend_work(db, "PMID_1", "e@x", "m@x", 0)
    assert c["errors"] == 1 and c["fetched_cr"] == 1 and c["fetched_up"] == 1
    assert db.get("^entity", ("work", "PMID_1", "crossref")) is None
    assert db.get("^entity", ("work", "PMID_1", "availability")) == \
        "open access"  # derived from what exists
    assert loader.needs_attention(db, "PMID_1", False) is True  # cr retry


def test_no_doi_never_attended(loader):
    db = FakeYDB()
    add_work(db, "PMID_2", availability="paywalled")
    patch_http(loader, HttpStub())
    assert loader.needs_attention(db, "PMID_2", False) is False
    assert loader.needs_attention(db, "PMID_2", True) is False  # even recheck


def test_main_walk_budget_and_bookkeeping(loader):
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/a", availability="unknown")
    add_work(db, "PMID_2", doi="10.1/b", availability="unknown")
    add_work(db, "PMID_3", availability="paywalled")  # no doi
    patch_http(loader, HttpStub(
        unpaywall={"10.1/a": (200, {"is_oa": False, "oa_status": "closed"}),
                   "10.1/b": (200, {"is_oa": False, "oa_status": "closed"})}))
    rc = loader.main(["--sleep", "0", "--email", "e@x", "--max", "1"], ydb=db)
    assert rc == 0
    assert db.get("^entity", ("work", "PMID_1", "unpaywall")).startswith("0~closed")
    assert db.get("^entity", ("work", "PMID_1", "availability")) == "paywalled"
    assert db.get("^entity", ("work", "PMID_2", "unpaywall")) is None  # budget
    assert db.get("^load", ("avail", "asof")) is not None
    runs_key = [k for k in db.store if k[0] == "^load" and
                k[1][:2] == ("avail", "runs")][0]
    assert db.store[runs_key].endswith("partial")  # --max hit
    # second run attends PMID_2 (the budget self-heals)
    rc2 = loader.main(["--sleep", "0", "--email", "e@x"], ydb=db)
    assert rc2 == 0
    assert db.get("^entity", ("work", "PMID_2", "availability")) == "paywalled"


def test_email_prescan_fails_before_mutation(loader):
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/a", availability="unknown")
    patch_http(loader, HttpStub())
    with pytest.raises(RuntimeError, match="UNPAYWALL_EMAIL"):
        loader.main(["--sleep", "0"], ydb=db)
    # nothing written (fail-before-mutation)
    assert db.get("^entity", ("work", "PMID_1", "unpaywall")) is None
    assert all(k[0] != "^record" for k in db.store)
    assert all(k[0] != "^load" for k in db.store)


def test_crossref_only_work_attends_without_email(loader):
    """unpaywall evidence present, crossref pending: the pre-scan
    permits it (no unpaywall work), and crossref-only evidence lands."""
    db = FakeYDB()
    add_work(db, "PMID_1", doi="10.1/a",
             unpaywall="0~closed~2026-12-01", availability="paywalled")
    patch_http(loader, HttpStub(
        crossref={"10.1/a": (200, {"message": {}})}))
    rc = loader.main(["--sleep", "0"], ydb=db)  # NO email: allowed
    assert rc == 0
    assert db.get("^entity", ("work", "PMID_1", "crossref")) == \
        "none~" + db.get("^entity", ("work", "PMID_1",
                                     "crossref")).rsplit("~", 1)[1]
    assert loader.needs_attention(db, "PMID_1", False) is False
