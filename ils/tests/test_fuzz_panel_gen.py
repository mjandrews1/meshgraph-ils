"""fuzz_panel_gen tests (item 26, cycle 2, slice 2) - the fake-pytest
harness against a real temp companion. Determinism is THE contract:
same seed + same companion -> byte-identical panels.
"""

import json
import os
import sqlite3
import sys
import tempfile

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
if os.path.isdir(TOOLS_PATH):
    sys.path.insert(0, TOOLS_PATH)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fuzz_panel_gen as gen  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}

# Build a small companion with the ruled schema (the pour tool's
# SCHEMA, duplicated here so the generator rehearses standalone).
SCHEMA = """
CREATE VIRTUAL TABLE works USING fts5(
    title, title_alt, title_uniform, title_series, abstract,
    work_id UNINDEXED, status UNINDEXED, year UNINDEXED,
    first_author UNINDEXED
)
"""

TITLES = [
    ("PMID_%d" % i,
     "Gout kidney study number %d of the pathological panel" % i)
    for i in range(40)
] + [
    ("PPR_1", "preprint urate transport"),
    ("PPR_2", "metabolic alkalosis case"),
    ("CAT_1", "cataloged work"),
]


def _companion():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "companion.sqlite")
    db = sqlite3.connect(path)
    db.execute(SCHEMA)
    db.executemany(
        "INSERT INTO works (title, work_id) VALUES (?,?)",
        [(t, w) for w, t in TITLES])
    db.commit()
    db.close()
    return path, d


def _panel_file():
    d = tempfile.mkdtemp()
    return os.path.join(d, "panel.json")


def test_01_deterministic_same_bytes():
    cpath, _ = _companion()
    p1, p2 = _panel_file(), _panel_file()
    gen.generate(cpath, p1, paired_n=10)
    gen.generate(cpath, p2, paired_n=10)
    with open(p1, "rb") as f1, open(p2, "rb") as f2:
        assert f1.read() == f2.read(), "same seed must be byte-identical"


def test_02_paired_queries_carry_recall_contract():
    cpath, _ = _companion()
    p = _panel_file()
    gen.generate(cpath, p, paired_n=10)
    with open(p, encoding="utf-8") as f:
        panel = json.load(f)
    assert len(panel["paired"]) == 10
    for pair in panel["paired"]:
        for term in pair["q"].split():
            assert len(term) >= gen.MIN_WORD
            assert term.lower() in pair["origin_title"].lower(), (
                "every paired term must live in its origin title")


def test_03_max_terms_respected():
    cpath, _ = _companion()
    p = _panel_file()
    gen.generate(cpath, p, paired_n=10)
    with open(p, encoding="utf-8") as f:
        panel = json.load(f)
    for pair in panel["paired"]:
        assert len(pair["q"].split()) <= gen.MAX_TERMS


def test_04_pathological_and_burst_frozen_in():
    cpath, _ = _companion()
    p = _panel_file()
    gen.generate(cpath, p, paired_n=10)
    with open(p, encoding="utf-8") as f:
        panel = json.load(f)
    assert len(panel["pathological"]) >= 20
    assert any(e["class"] == "syntax" for e in panel["pathological"])
    assert any(e["class"] == "overlong" for e in panel["pathological"])
    assert len(panel["burst"]) == 3
    assert panel["seed"] == 20261228


def test_05_panel_records_companion_sha():
    cpath, _ = _companion()
    p = _panel_file()
    gen.generate(cpath, p, paired_n=10)
    with open(p, encoding="utf-8") as f:
        panel = json.load(f)
    assert panel["companion_sha256"] == gen._sha256_file(cpath)


def test_06_insufficient_candidates_still_honest():
    cpath, _ = _companion()
    p = _panel_file()
    gen.generate(cpath, p, paired_n=1000)
    with open(p, encoding="utf-8") as f:
        panel = json.load(f)
    assert len(panel["paired"]) == len(TITLES)
    assert panel["paired_n_requested"] == 1000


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
