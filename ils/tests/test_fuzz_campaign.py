"""fuzz_campaign tests (item 26, cycle 2, slice 4) - the fake-pytest
harness. The transport is injectable, so the campaign LOGIC rehearses
against a deterministic fake send: no network, no live OPAC.
"""

import json
import os
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
if os.path.isdir(TOOLS_PATH):
    sys.path.insert(0, TOOLS_PATH)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fuzz_campaign as camp  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}


# ---- the fake transport: deterministic status/results per query

BAD_400 = {"gout AND", '"unbalanced quote', "x" * 300}
BAD_500 = {"patients"}          # simulates a 5xx surprise
GOOD = {
    "the": ["W1", "W2"],
    "gout": ["PMID_1", "PMID_2", "PMID_3"],
    "gout kidney": ["PMID_1", "PMID_2"],
}


def fake_send(q, limit):
    ms = 0.5 if len(q) < 20 else 1.5
    if q in BAD_400:
        return 400, {"error": "bad query"}, ms
    if q in BAD_500:
        return 500, {"error": "internal error"}, ms
    results = [{"work_id": w, "title": "t", "status": "s",
                "year": "", "first_author": "", "snippet": ""}
               for w in GOOD.get(q, [])]
    return 200, {"total": len(results), "results": results}, ms


def _panel():
    return {
        "seed": 20261228,
        "paired": [
            {"q": "gout", "origin_work_id": "PMID_1",
             "origin_title": "Gout."},
            {"q": "gout", "origin_work_id": "PMID_9",
             "origin_title": "Gout elsewhere."},
            {"q": "gout kidney", "origin_work_id": "PMID_2",
             "origin_title": "Gout kidney."},
        ],
        "pathological": [
            {"class": "syntax", "q": "gout AND"},
            {"class": "overlong", "q": "x" * 300},
            {"class": "high-df-common", "q": "the"},
            {"class": "high-df-biomed", "q": "patients"},
        ],
        "burst": [{"q": "gout", "qps": 20, "secs": 0.3}],
    }


def test_01_paired_latency_and_recall():
    rep = camp.fire_paired(_panel(), fake_send)
    assert rep["n"] == 3
    assert rep["recall_hits"] == 2, "PMID_1 and PMID_2 hit; PMID_9 misses"
    assert rep["recall_fraction"] == round(2 / 3, 4)
    assert rep["latencies_ms"]["max"] >= rep["latencies_ms"]["p50"]
    assert rep["status_counts"] == {"200": 3}


def test_02_paired_surprise_recorded():
    panel = _panel()
    panel["paired"].append({"q": "patients", "origin_work_id": "W9",
                            "origin_title": "Patients."})
    rep = camp.fire_paired(panel, fake_send)
    assert rep["status_counts"].get("500") == 1
    assert rep["surprises"][0]["status"] == 500


def test_03_pathological_verdicts():
    out = camp.fire_pathological(_panel(), fake_send)
    by_q = {e["q"]: e for e in out}
    assert by_q["gout AND"]["verdict"] == "honest"
    assert by_q["gout AND"]["status"] == 400
    assert by_q["x" * 80]["verdict"] == "honest"  # 400 over cap; q[:80]
    assert by_q["the"]["verdict"] == "honest"      # 200 high-df
    assert by_q["the"]["total"] == 2
    assert by_q["patients"]["verdict"] == "UNEXPECTED"  # the 5xx sim


def test_04_burst_executes_and_paces():
    out = camp.fire_burst(_panel(), fake_send)
    assert len(out) == 1
    b = out[0]
    assert b["qps"] == 20 and b["secs"] == 0.3
    assert b["n_sent"] >= 4, "at 20qps over 0.3s, >= ~6 requests"
    assert b["errors"] == 0
    assert b["latencies_ms"]["p50"] is not None


def test_05_report_shape_and_panel_sha():
    rep = camp.run(_panel(), fake_send)
    assert rep["panel_sha256"]
    again = camp.run(_panel(), fake_send)
    assert rep["panel_sha256"] == again["panel_sha256"], (
        "same panel -> same sha")
    for k in ("started_utc", "target", "paired", "pathological",
              "burst"):
        assert k in rep


def test_06_percentile_helper_honest():
    assert camp._pct([], 50) is None
    assert camp._pct([1.0], 50) == 1.0
    vals = [float(i) for i in range(1, 101)]
    assert camp._pct(vals, 50) == 50.5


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
