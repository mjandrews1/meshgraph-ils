"""fts_pour tests (item 26, cycle 2, slice 1) - fake-pytest harness
(the rxn_loader/13a pattern). The Tarantool seam is stubbed (no client,
no engine); the pour runs against a real temp sqlite. Test functions
are pytest-collectable on the guest (test_ prefix) and plain-runnable
in rehearsal (python3 test_fts_pour.py).

STAGED alongside fts_pour.py; moves to meshgraph-ils ils/tests/.
"""

import os
import sqlite3
import sys
import tempfile

# The house dialect (test_opac_service.py): REPO_ROOT-derived paths.
# fts_pour lives in ils/tools/ (NOT this file's dir) - the flat-staging
# rehearsal had both files side by side, the repo does not; the guest
# run found this (collection ImportError), the honest catch.
REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
if os.path.isdir(TOOLS_PATH):
    sys.path.insert(0, TOOLS_PATH)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fts_pour  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}


# ---- the stub Tarantool: measured citation-space tuple shape
#      (work_id, title, year, indexing_status, abs_ptr,
#       first_author, byline, doi, pmcid)

ROWS = [
    ("PMID_1", "Gout and the kidney.", "2026", "medline_indexed",
     "yes", "A. Author", "Author A", "10.1/x", "PMC1"),
    ("PPR_1", "A preprint about urate.", "2025", "preprint_indexed",
     "", "B. Writer", "Writer B", "", ""),
    ("CATLINE_1", "Cataloged work title", "", "catalog_indexed",
     "", "", "", "", ""),
]


class StubConn:
    def __init__(self, rows):
        self.rows = rows

    def select(self, space, key, index=0, iterator=None, limit=None):
        # single-page stub: the pagination loop sees one GE page
        if iterator is not None and str(iterator) not in ("0", "GE",
                                                          "ITERATOR_EQ"):
            return []
        return list(self.rows)


def _pour_to_tmp():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "companion.sqlite")
    n = fts_pour.pour(StubConn(ROWS), path)
    return path, n


def test_01_pours_every_row():
    path, res = _pour_to_tmp()
    assert res["rows"] == 3
    db = sqlite3.connect(path)
    rows = db.execute(
        "SELECT work_id, title, status, year, first_author FROM works"
        " ORDER BY work_id").fetchall()
    assert rows == [
        ("CATLINE_1", "Cataloged work title", "catalog_indexed", "", ""),
        ("PMID_1", "Gout and the kidney.", "medline_indexed", "2026",
         "A. Author"),
        ("PPR_1", "A preprint about urate.", "preprint_indexed", "2025",
         "B. Writer"),
    ]
    db.close()


def test_02_schema_carries_all_scopes():
    path, _ = _pour_to_tmp()
    db = sqlite3.connect(path)
    cols = [r[1] for r in db.execute(
        "PRAGMA table_info(works)").fetchall()]
    for c in ("title", "title_alt", "title_uniform", "title_series",
              "abstract", "work_id", "status", "year", "first_author"):
        assert c in cols, c
    db.close()


def test_03_fts5_match_works_on_title():
    path, _ = _pour_to_tmp()
    db = sqlite3.connect(path)
    hits = db.execute(
        "SELECT work_id FROM works WHERE works MATCH 'gout' "
        "ORDER BY rank").fetchall()
    assert hits == [("PMID_1",)]
    db.close()


def test_04_reserved_columns_present_but_empty():
    path, _ = _pour_to_tmp()
    db = sqlite3.connect(path)
    row = db.execute(
        "SELECT title_alt, title_uniform, title_series, abstract"
        " FROM works LIMIT 1").fetchone()
    assert row == ("", "", "", "")
    db.close()


def test_05_titleless_rows_skip_count_report():
    # The LIVE CORRECTION contract (PMID_12489561 met live): titleless
    # and whitespace-only titles are counted-and-sampled in the census,
    # never poured, never silent, never a pour abort (the loader's own
    # titleless precedent).
    bad = [
        ("PMID_X", "", "2026", "medline_indexed", "", "A", "A", "", ""),
        ("PMID_Y", "   ", "2026", "medline_indexed", "", "B", "B", "", ""),
    ]
    d = tempfile.mkdtemp()
    path = os.path.join(d, "c.sqlite")
    res = fts_pour.pour(StubConn(ROWS + bad), path)
    assert res["rows"] == 3
    assert res["skipped_titleless"] == 2
    assert res["skipped_sample"] == ["PMID_X", "PMID_Y"]
    db = sqlite3.connect(path)
    ids = [r[0] for r in db.execute(
        "SELECT work_id FROM works ORDER BY work_id").fetchall()]
    assert "PMID_X" not in ids and "PMID_Y" not in ids
    db.close()


def test_06_empty_projection_refuses():
    try:
        fts_pour.pour(StubConn([]),
                      os.path.join(tempfile.mkdtemp(), "c.sqlite"))
        raise AssertionError("empty projection must not build a companion")
    except RuntimeError as exc:
        assert "empty" in str(exc)


def test_07_rebuild_replaces_not_merges():
    path, _ = _pour_to_tmp()
    res2 = fts_pour.pour(StubConn(ROWS[:2]), path)
    assert res2["rows"] == 2
    db = sqlite3.connect(path)
    n = db.execute("SELECT count(*) FROM works").fetchone()[0]
    assert n == 2
    db.close()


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
