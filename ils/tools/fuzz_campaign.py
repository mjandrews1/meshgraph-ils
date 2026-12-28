"""ils/tools/fuzz_campaign.py - the campaign runner (item 26 cycle 2,
slice 4; the item-27 instrument's execution leg).

Runs the FROZEN panel against the LIVE route over HTTP (the campaign
measures the real gate, the real connection, the real JSON - never
the sqlite directly): (1) the paired queries with per-request
latency and top-100 recall; (2) the pathological set with honest/-
UNEXPECTED verdicts (200 and 400 are both honest; 5xx, timeouts and
dead connections are UNEXPECTED, flagged loudly); (3) the burst
series at spec with latency percentiles. The report is written to
disk (summary-first) and its manifest printed - the BASELINE RUN
when first executed; every later run is an after-curve against it.

THE TRANSPORT IS INJECTABLE: run(panel, send) takes any send(q, limit)
-> (status, obj_or_None, elapsed_ms); the HTTP transport is a thin
wrapper so the logic rehearses without a network (the guest run uses
send_http).

Env: ILS_FTS_PANEL (default /var/lib/ils/fts/panel.json),
ILS_FTS_CAMPAIGN (default /var/lib/ils/fts/campaign-baseline.json),
OPAC_URL (default http://127.0.0.1:8080).

Run (guest):  .venv/bin/python ils/tools/fuzz_campaign.py
"""

import hashlib
import http.client
import json
import os
import socket
import statistics
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

PANEL_PATH = os.environ.get("ILS_FTS_PANEL",
                            "/var/lib/ils/fts/panel.json")
REPORT_PATH = os.environ.get("ILS_FTS_CAMPAIGN",
                             "/var/lib/ils/fts/campaign-baseline.json")
OPAC_URL = os.environ.get("OPAC_URL", "http://127.0.0.1:8080")
REQUEST_TIMEOUT = 30.0
RECALL_WINDOW = 100     # paired recall: origin in the top-100 by rank


def _pct(vals, p):
    if not vals:
        return None
    return round(statistics.quantiles(vals, n=100, method="inclusive")[
        p - 1], 2) if len(vals) >= 2 else round(vals[0], 2)


def send_http(q, limit):
    """The thin real transport: one GET per request, honest ms."""
    u = urlsplit(OPAC_URL)
    path = "/opac/search?" + urlencode({"q": q, "limit": limit})
    t0 = time.perf_counter()
    conn = http.client.HTTPConnection(
        u.hostname, u.port or 80, timeout=REQUEST_TIMEOUT)
    try:
        conn.request("GET", path)
        r = conn.getresponse()
        body = r.read()
        status = r.status
    finally:
        conn.close()
    dt = (time.perf_counter() - t0) * 1000.0
    try:
        obj = json.loads(body)
    except ValueError:
        obj = None
    return status, obj, dt


def fire_paired(panel, send):
    lats = []
    recalls = 0
    status_counts = {}
    surprises = []
    for pair in panel.get("paired", []):
        status, obj, ms = send(pair["q"], RECALL_WINDOW)
        lats.append(ms)
        status_counts[status] = status_counts.get(status, 0) + 1
        if status == 200 and isinstance(obj, dict):
            ids = {r["work_id"] for r in obj.get("results", [])}
            if pair["origin_work_id"] in ids:
                recalls += 1
        else:
            if len(surprises) < 10:
                surprises.append({"q": pair["q"][:60], "status": status})
    n = len(panel.get("paired", []))
    return {
        "n": n,
        "latencies_ms": {"p50": _pct(lats, 50), "p95": _pct(lats, 95),
                         "p99": _pct(lats, 99),
                         "max": round(max(lats), 2) if lats else None},
        "recall_hits": recalls,
        "recall_fraction": round(recalls / n, 4) if n else None,
        "status_counts": {str(k): v for k, v in status_counts.items()},
        "surprises": surprises,
    }


def fire_pathological(panel, send):
    out = []
    for entry in panel.get("pathological", []):
        status, obj, ms = send(entry["q"], 20)
        verdict = "honest" if status in (200, 400) else "UNEXPECTED"
        out.append({
            "class": entry["class"],
            "q": entry["q"][:80],
            "q_len": len(entry["q"].encode("utf-8")),
            "status": status,
            "ms": round(ms, 1),
            "verdict": verdict,
            "total": obj.get("total") if isinstance(obj, dict) else None,
        })
    return out


def fire_burst(panel, send):
    out = []
    for spec in panel.get("burst", []):
        qps, secs = spec["qps"], spec["secs"]
        interval = 1.0 / qps
        lats = []
        errors = 0
        t_end = time.perf_counter() + secs
        while time.perf_counter() < t_end:
            t0 = time.perf_counter()
            try:
                status, _, ms = send(spec["q"], 20)
                lats.append(ms)
                if status not in (200, 400):
                    errors += 1
            except (OSError, socket.timeout):
                errors += 1
            while time.perf_counter() - t0 < interval:
                time.sleep(0.001)
        out.append({
            "q": spec["q"], "qps": qps, "secs": secs,
            "n_sent": len(lats), "errors": errors,
            "latencies_ms": {"p50": _pct(lats, 50),
                             "p95": _pct(lats, 95),
                             "p99": _pct(lats, 99),
                             "max": round(max(lats), 2) if lats
                             else None},
        })
    return out


def run(panel, send):
    report = {
        "started_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "target": OPAC_URL,
        "panel_sha256": hashlib.sha256(
            json.dumps(panel, sort_keys=True,
                       ensure_ascii=False).encode("utf-8")).hexdigest(),
        "paired": fire_paired(panel, send),
        "pathological": fire_pathological(panel, send),
        "burst": fire_burst(panel, send),
    }
    return report


def main():
    if not os.path.isfile(PANEL_PATH):
        print("fts-campaign: FAIL panel not found: %s" % PANEL_PATH,
              file=sys.stderr)
        return 1
    with open(PANEL_PATH, encoding="utf-8") as f:
        panel = json.load(f)
    t0 = time.time()
    report = run(panel, send_http)
    body = json.dumps(report, indent=1, sort_keys=True,
                     ensure_ascii=False).encode("utf-8")
    d = os.path.dirname(REPORT_PATH)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(REPORT_PATH, "wb") as f:
        f.write(body)
    sha = hashlib.sha256(body).hexdigest()
    pa = report["paired"]
    bad = [e for e in report["pathological"] if e["verdict"] != "honest"]
    print("fts-campaign: OK paired=%d p50=%s p95=%s p99=%s max=%s"
          " recall=%s pathological_honest=%d/%d UNEXPECTED=%d"
          " burst_series=%d secs=%.1f report_sha256=%s path=%s"
          % (pa["n"], pa["latencies_ms"]["p50"],
             pa["latencies_ms"]["p95"], pa["latencies_ms"]["p99"],
             pa["latencies_ms"]["max"], pa["recall_fraction"],
             len(report["pathological"]) - len(bad),
             len(report["pathological"]), len(bad),
             len(report["burst"]), time.time() - t0, sha, REPORT_PATH))
    for e in bad:
        print("fts-campaign: UNEXPECTED %r -> status %s (%.1f ms)"
              % (e["class"], e["status"], e["ms"]), file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
