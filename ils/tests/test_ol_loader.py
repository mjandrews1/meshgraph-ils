"""ol_loader tests (the pulled-forward Open Library slice, Dec 15 2026).

The loader is imported lazily by file path (the pubmed_loader seam);
ydb is the FakeYDB below (str values, caret-form names, implicit-node
subscript_next - MUMPS $ORDER semantics, the avail_loader lesson).
Every design contract has a bite test: staged-file loud failures,
join-key normalization both sides, first-match-wins, churn-free
re-runs, absent-field honesty, budget, bookkeeping.
"""
import gzip
import importlib.util
import os
import pytest

LOADER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "load", "ol_loader.py")


class YDBNodeEnd(Exception):
    pass


class FakeYDB:
    """Caret-form, str-value fake with IMPLICIT MUMPS node levels."""

    YDBNodeEnd = YDBNodeEnd

    def __init__(self):
        self.store = {}

    def _kids(self, name, prefix):
        p = tuple(prefix)
        return sorted({k[1][len(p)] for k in self.store
                       if k[0] == name and k[1][:len(p)] == p
                       and len(k[1]) > len(p)})

    def get(self, name, subs):
        return self.store.get((name, tuple(subs)))

    def set(self, name, subs, value):
        self.store[(name, tuple(subs))] = value

    def subscript_next(self, name, subs):
        prefix, cur = list(subs[:-1]), subs[-1]
        kids = self._kids(name, prefix)
        nxt = [k for k in kids if k > cur]
        if not nxt:
            raise self.YDBNodeEnd()
        return nxt[0]


@pytest.fixture
def loader():
    spec = importlib.util.spec_from_file_location("ol_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def seed_catalog(db):
    db.set("^entity", ("work", "catline:1001", "isbn"), "9780195062919")
    db.set("^entity", ("work", "catline:1001"), "A test monograph")
    db.set("^entity", ("work", "catline:1002", "lccn"), "2005028374")
    db.set("^entity", ("work", "catline:1003", "isbn"),
           "0387301234")   # hyphens stripped both sides
    db.set("^entity", ("work", "PMID_123", "isbn"), "9781111111111")
    db.set("^entity", ("work", "catline:1004"), "No join keys")


def ed_line(key, revision, doc, typ="/type/edition"):
    import json as _json
    return "%s\t%s\t%s\t2026-12-01T00:00:00.000000\t%s\n" % (
        typ, key, revision, _json.dumps(doc))


def write_dump(path, lines, gz=False):
    data = "".join(lines).encode("utf-8")
    if gz:
        with gzip.open(path, "wb") as f:
            f.write(data)
    else:
        with open(path, "wb") as f:
            f.write(data)


def test_join_index_shapes(loader):
    db = FakeYDB()
    seed_catalog(db)
    index, n_catalog, n_keyed = loader.build_join_index(db)
    assert n_catalog == 4, n_catalog          # catline only, no PMID
    assert n_keyed == 3, n_keyed               # 1004 has no keys
    assert index["9780195062919"] == ["catline:1001"]
    assert index["2005028374"] == ["catline:1002"]
    assert index["0387301234"] == ["catline:1003"]


def test_stream_editions_and_loud_failures(loader, tmp_path):
    p = str(tmp_path / "ol.txt")
    write_dump(p, [
        "/type/work\t/works/OL1W\t3\tt\t{}\n",              # filtered
        ed_line("/books/OL1M", "5", {"title": "T"}),
        "\n",                                                 # skipped
    ])
    got = list(loader.iter_editions(p))
    assert got == [("/books/OL1M", "5", {"title": "T"})]
    # gz round-trip
    pz = str(tmp_path / "ol.txt.gz")
    write_dump(pz, [ed_line("/books/OL2M", "1", {})], gz=True)
    assert list(loader.iter_editions(pz))[0][0] == "/books/OL2M"
    # wrong column count = trusted-source LOUD abort
    bad = str(tmp_path / "bad.txt")
    write_dump(bad, ["/type/edition\t/books/OL3M\t1\n"])
    with pytest.raises(RuntimeError, match="5 tab-separated"):
        list(loader.iter_editions(bad))
    # malformed JSON = loud
    bad2 = str(tmp_path / "bad2.txt")
    write_dump(bad2, ["/type/edition\t/books/OL4M\t1\tt\tnot-json\n"])
    with pytest.raises(RuntimeError, match="malformed"):
        list(loader.iter_editions(bad2))


def test_enrich_evidence_slots(loader, tmp_path):
    db = FakeYDB()
    seed_catalog(db)
    p = str(tmp_path / "ol.txt")
    write_dump(p, [ed_line("/books/OL7M", "9", {
        "isbn_13": ["978-0-19-506291-9"],
        "works": [{"key": "/works/OL7W"}],
        "subjects": ["Medicine", "History"],
        "table_of_contents": ["Chapter 1"],
        "notes": "A note about the book",
        "excerpts": [{"text": "first line"}],
        "authors": [{"key": "/authors/OL7A"}],
        "covers": [12345],
    })])
    rc = loader.main(["--file", p], ydb=db)
    assert rc == 0
    e = lambda attr: db.get("^entity", ("work", "catline:1001", attr))
    assert db.get("^entity", ("work", "catline:1001", "ol_edition",
                              "/books/OL7M")) == "9"
    assert e("ol_work") == "/works/OL7W"
    assert e("ol_summary") == "A note about the book"
    assert db.get("^entity", ("work", "catline:1001",
                             "ol_subject", "2")) == "History"
    assert db.get("^entity", ("work", "catline:1001",
                             "ol_toc", "1")) == "Chapter 1"
    assert db.get("^entity", ("work", "catline:1001",
                             "ol_excerpt", "1")) == "first line"
    assert db.get("^entity", ("work", "catline:1001",
                             "ol_author", "1")) == "/authors/OL7A"
    assert e("ol_cover") == "https://covers.openlibrary.org/b/id/12345-M.jpg"
    assert e("ol_matches") == "1"
    assert db.get("^record", ("openlibrary", "catline:1001")).startswith(
        "oljson~openlibrary.org~")
    assert db.get("^load", ("openlibrary", "asof")) is not None


def test_lccn_join_and_first_match_wins(loader, tmp_path):
    db = FakeYDB()
    seed_catalog(db)
    p = str(tmp_path / "ol.txt")
    write_dump(p, [
        ed_line("/books/OL1M", "3", {"lccn": [" 2005028374 "],
                                      "notes": "first"}),
        ed_line("/books/OL2M", "7", {"lccn": ["2005028374"],
                                      "notes": "second"}),
    ])
    rc = loader.main(["--file", p], ydb=db)
    assert rc == 0
    wid = ("work", "catline:1002")
    # FIRST match enriched; second only bumped the count
    assert db.get("^entity", wid + ("ol_summary",)) == "first"
    assert db.get("^entity", wid + ("ol_matches",)) == "2"
    assert db.get("^entity", wid + ("ol_edition", "/books/OL1M")) == "3"
    assert db.get("^entity",
                  wid + ("ol_edition", "/books/OL2M")) is None


def test_churn_free_rerun(loader, tmp_path):
    db = FakeYDB()
    seed_catalog(db)
    p = str(tmp_path / "ol.txt")
    write_dump(p, [ed_line("/books/OL1M", "3",
                           {"isbn_13": ["9780195062919"],
                            "notes": "note"})])
    rc = loader.main(["--file", p], ydb=db)
    assert rc == 0
    first_writes = sum(1 for k in db.store)  # structure size baseline
    # same dump again: evidence unchanged -> no new writes
    rc2 = loader.main(["--file", p], ydb=db)
    assert rc2 == 0
    assert db.get("^entity", ("work", "catline:1001", "ol_edition",
                              "/books/OL1M")) == "3"
    # the only extra keys are the new ^load run-stamp leaves
    run_keys = sum(1 for k in db.store
                   if k[0] == "^load" and len(k[1]) == 3
                   and k[1][1] == "runs")
    total = sum(1 for k in db.store)
    assert total - run_keys == first_writes - 1  # one prior run leaf


def test_absent_fields_are_no_evidence(loader, tmp_path):
    db = FakeYDB()
    seed_catalog(db)
    p = str(tmp_path / "ol.txt")
    write_dump(p, [ed_line("/books/OL1M", "1",
                           {"isbn_10": ["0387301234"]})])
    rc = loader.main(["--file", p], ydb=db)
    assert rc == 0
    assert db.get("^entity", ("work", "catline:1003",
                             "ol_edition", "/books/OL1M")) == "1"
    assert db.get("^entity", ("work", "catline:1003", "ol_summary")
                  ) is None   # absent = no evidence, never an error


def test_budget_and_partial_flag(loader, tmp_path):
    db = FakeYDB()
    seed_catalog(db)
    p = str(tmp_path / "ol.txt")
    write_dump(p, [
        ed_line("/books/OL1M", "1", {"isbn_13": ["9780195062919"]}),
        ed_line("/books/OL2M", "1", {"lccn": ["2005028374"]}),
        ed_line("/books/OL3M", "1", {"isbn_10": ["0387301234"]}),
    ])
    rc = loader.main(["--file", p, "--max", "1"], ydb=db)
    assert rc == 0
    assert db.get("^entity", ("work", "catline:1002",
                             "ol_matches")) is None  # not reached
    run_keys = [k for k in db.store if k[0] == "^load"
                and k[1][:2] == ("openlibrary", "runs")]
    assert db.store[run_keys[-1]].endswith("partial")


def test_staged_file_required_and_loud(loader):
    db = FakeYDB()
    with pytest.raises(RuntimeError, match="staged OL dump not found"):
        loader.main(["--file", "/nonexistent/ol.txt"], ydb=db)
