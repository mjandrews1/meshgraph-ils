#!/usr/bin/env python3
"""meshgraph ILS performance evidence harness (Nov 25 design, section 8).

run_bench.py - weekly band comparison (cron Sun 04:30 UTC via
/usr/local/sbin/ils-perf.sh, staged by 70-monitoring.sh). Compares probe
results against perf_model.json bands: GREEN / YELLOW / RED.

Design contracts (Nov 25 performance evidence system):
  * bands come FROM the capacity model; PILOT BANDS ARE WIDE ON PURPOSE
    ("pilot green != full-scale confidence").
  * perf_model.json is REVISED BY HUMAN ONLY, never auto-fit (circular
    calibration); 3 consecutive REDs = model-or-system drift, a human
    updates the band with a written why. That process is NOT alertable;
    the PerfBandRed visibility rule is.
  * detailed records land in ^perf(run_ts, band), value
    "p50~p95~max~n~band~model_rev~status" (the spec field order with the
    status appended, the one deliberate deviation), EVERY run ever - so
    the nightly restic backup captures perf history for free.
  * cold runs (guest booted < 30 min ago) are tagged COLD, stored, and
    NOT compared against bands ("not silently compared").
  * benchmarks are READ-ONLY against live globals (actual contention).

Phase 1 honest scope - only the layers that exist are measured:
  ffi_get_warm  yottadb.get() through the YDBPython binding on the live
                ^syncState("mesh") node (the daemon checkpoint: a real
                global, read-only, real contention). The band
                re-baselines when the Lua FFI serving layer lands.
  netbox_rtt    tarantool python client ping() RTT, guest loopback
                127.0.0.1:3301, the same connection posture as the
                sync daemon and the tests.
  opac_browse   end-to-end HTTP GET of /opac/mesh/D004679 over guest
                loopback (OPAC_URL), fresh TCP per request, warm - the
                posture of the Dec 3 curl evidence runs (0.9-3.0ms at
                4.77M edges). Measured against the PILOT python serving
                tier (serve.py); re-baselines when the Lua serving layer
                lands, per the Nov 25 design.
  facet_count   same posture on /opac/facet/D004679 (the facet walk).
  facet_mg      same posture on /opac/facet/D009157 - the corpus-central
                descriptor (the whole corpus is MG-related), so the
                heaviest facet walk in the database. Added 2026-12-14 by
                PI ruling after the D009157 search-flow measurement
                (p50 47.05ms / p95 55.72ms through the LXD proxy): the
                facet_count band (D004679, the light case) cannot see
                this class. Re-baseline when the facet-paging /
                Lua-side serving fix lands (the serve.py honest TODO).
Bands with no layer yet (fts_title, rebuild_mesh_edge, loader_rate)
are absent from the model file on purpose; they join when their layer
exists. A probe shipping ahead of its model band is inert: run()
iterates the MODEL's bands, so the harness can land first.

Series contract (ils_perf.prom, scraped via the container:9101 proxy):
  meshgraph_perf_run_success   1 when every probe ran and records landed
  meshgraph_perf_run_ts        Unix seconds of the last run, ALWAYS
                               stamped (a dead cron is PerfStale, a
                               failed run is PerfRunFailed; neither
                               masks the other - the watch.4th lesson)
  meshgraph_perf_red|yellow|green  band counts this run (COLD excluded)
  meshgraph_perf_cold          1 when the run was tagged COLD
  meshgraph_perf_p50_us{band} / meshgraph_perf_p95_us{band}  the actuals

Failure contract: expected failures are handled IN PROCESS - the file
gets run_success 0 + a fresh ts, the traceback goes to stderr (cron ->
/var/log/ils/perf.log), exit 0 (the FILE is the channel). The wrapper
only writes a fallback block when this process cannot run at all.
"""
import json
import math
import os
import sys
import time
import traceback
import urllib.request

import tarantool
import yottadb

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FILE = os.path.join(HERE, "perf_model.json")
TEXTFILE = "/var/lib/prometheus-node-exporter/textfile/ils_perf.prom"
PERF_GLOBAL = "^perf"
COLD_UPTIME_S = 1800  # runs within 30 min of boot are tagged COLD
FFI_GET_GLOBAL = "^syncState"  # a live global (daemon checkpoint)
FFI_GET_SUBS = ("mesh",)
TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
OPAC_URL = os.environ.get("OPAC_URL", "http://127.0.0.1:8080")
OPAC_PROBE_DUI = "D004679"  # the acceptance descriptor, live in every load
OPAC_MG_DUI = "D009157"    # Myasthenia Gravis: the corpus-central descriptor
OPAC_WARMUP = 5             # the bands are the WARM numbers by name
OPAC_TIMEOUT_S = 10.0       # a hung OPAC is an honest failure, not a hung cron


def _uptime_seconds() -> float:
    with open("/proc/uptime") as f:
        return float(f.read().split()[0])


def pct(sorted_us, p):
    """Nearest-rank percentile of an already-sorted sample list."""
    idx = max(0, math.ceil(p * len(sorted_us)) - 1)
    return sorted_us[min(idx, len(sorted_us) - 1)]


def classify(p50, p95, band_cfg):
    """Band comparison: RED when p95 breaches the deadline-style max,
    YELLOW when only the typical p50 is over, else GREEN."""
    if p95 > band_cfg["max_p95_us"]:
        return "RED"
    if p50 > band_cfg["typ_p50_us"]:
        return "YELLOW"
    return "GREEN"


def probe_ffi_get_warm(n):
    """n timed yottadb.get() calls on a live global (read-only).
    Warmup first: the band is the WARM number by name."""
    for _ in range(100):
        yottadb.get(FFI_GET_GLOBAL, FFI_GET_SUBS)
    samples = []
    for _ in range(n):
        t0 = time.perf_counter_ns()
        yottadb.get(FFI_GET_GLOBAL, FFI_GET_SUBS)
        samples.append((time.perf_counter_ns() - t0) / 1000.0)
    return samples


def probe_netbox_rtt(n):
    """n timed ping() round trips on one guest-loopback connection."""
    conn = tarantool.Connection(TNT_HOST, TNT_PORT)
    try:
        for _ in range(10):
            conn.ping()
        samples = []
        for _ in range(n):
            t0 = time.perf_counter_ns()
            conn.ping()
            samples.append((time.perf_counter_ns() - t0) / 1000.0)
    finally:
        conn.close()
    return samples


def _opac_get(path):
    """One GET, fresh TCP per request (urllib opens a new connection
    each call) - the recorded curl-evidence posture. Non-200 and empty
    bodies raise: an unhealthy route is an honest run failure, never a
    fast sample."""
    url = OPAC_URL.rstrip("/") + path
    with urllib.request.urlopen(url, timeout=OPAC_TIMEOUT_S) as resp:
        body = resp.read()
    if not body:
        raise ValueError("empty response from %s" % url)


def _probe_opac_route(path, n):
    """n timed end-to-end GETs of one OPAC route (read-only), warmup
    first: the bands are the WARM numbers by name."""
    for _ in range(OPAC_WARMUP):
        _opac_get(path)
    samples = []
    for _ in range(n):
        t0 = time.perf_counter_ns()
        _opac_get(path)
        samples.append((time.perf_counter_ns() - t0) / 1000.0)
    return samples


def probe_opac_browse(n):
    """n timed end-to-end GETs of the browse route (read-only)."""
    return _probe_opac_route("/opac/mesh/" + OPAC_PROBE_DUI, n)


def probe_facet_count(n):
    """n timed end-to-end GETs of the facet route (read-only)."""
    return _probe_opac_route("/opac/facet/" + OPAC_PROBE_DUI, n)


def probe_facet_mg(n):
    """n timed end-to-end GETs of the MG facet route (read-only).

    The corpus-central descriptor: the heaviest facet walk in the
    database (every MG work carries D009157, most with qualifier
    leaves, and the facet transfers the whole per-dui edge set before
    the pilot tier filters it in Python - the serve.py honest TODO).
    The facet_count band (D004679) is the light case; this band watches
    the heavy one, so the weekly PerfBandRed alarm sees the class the
    Dec 14 2026 measurement found (p50 47.05ms through the LXD proxy)."""
    return _probe_opac_route("/opac/facet/" + OPAC_MG_DUI, n)


PROBES = {
    "ffi_get_warm": probe_ffi_get_warm,
    "netbox_rtt": probe_netbox_rtt,
    "opac_browse": probe_opac_browse,
    "facet_count": probe_facet_count,
    "facet_mg": probe_facet_mg,
}


def _write_prom(body, ts, success):
    """Atomic write (.tmp + rename): the textfile collector must never
    read a half-written .prom. The freshness stamp is written on BOTH
    paths so a failed run is PerfRunFailed, not PerfStale."""
    lines = [
        "# HELP meshgraph_perf_run_success 1 when the weekly perf bench ran to completion.",
        "# TYPE meshgraph_perf_run_success gauge",
        "meshgraph_perf_run_success %d" % (1 if success else 0),
        "# HELP meshgraph_perf_run_ts Unix seconds of the last perf bench run.",
        "# TYPE meshgraph_perf_run_ts gauge",
        "meshgraph_perf_run_ts %d" % ts,
    ]
    lines.extend(body)
    content = "\n".join(lines) + "\n"
    os.makedirs(os.path.dirname(TEXTFILE), exist_ok=True)
    tmp = TEXTFILE + ".tmp"
    with open(tmp, "w") as f:
        f.write(content)
    os.replace(tmp, TEXTFILE)


def run() -> int:
    ts = int(time.time())
    try:
        with open(MODEL_FILE) as f:
            model = json.load(f)
        model_rev = model["model_rev"]
        bands = model["bands"]
        cold = _uptime_seconds() < COLD_UPTIME_S
        results = {}
        for band in sorted(bands):
            cfg = bands[band]
            probe = PROBES.get(band)
            if probe is None:
                # The human contract requires harness and model to agree;
                # an unknown band is an honest failure, not a skip.
                raise ValueError("no probe implemented for band %r" % band)
            n = int(cfg.get("n", 100))
            s = sorted(probe(n))
            p50, p95, mx = pct(s, 0.50), pct(s, 0.95), s[-1]
            status = "COLD" if cold else classify(p50, p95, cfg)
            results[band] = (p50, p95, mx, n, status)
            # Detailed record, spec field order with status appended.
            yottadb.set(PERF_GLOBAL, (str(ts), band),
                        "%.1f~%.1f~%.1f~%d~%s~%s~%s"
                        % (p50, p95, mx, n, band, model_rev, status))
        counts = {"RED": 0, "YELLOW": 0, "GREEN": 0}
        for p50, p95, mx, n, status in results.values():
            if status in counts:
                counts[status] += 1
        body = []
        for name, key, help_txt in (
            ("meshgraph_perf_red", "RED", "RED band count in the last run (COLD runs excluded)."),
            ("meshgraph_perf_yellow", "YELLOW", "YELLOW band count in the last run (COLD runs excluded)."),
            ("meshgraph_perf_green", "GREEN", "GREEN band count in the last run (COLD runs excluded)."),
        ):
            body += ["# HELP %s %s" % (name, help_txt), "# TYPE %s gauge" % name,
                     "%s %d" % (name, counts[key])]
        body += ["# HELP meshgraph_perf_cold 1 when the last run was tagged COLD (not compared against bands).",
                 "# TYPE meshgraph_perf_cold gauge",
                 "meshgraph_perf_cold %d" % (1 if cold else 0)]
        for metric, field, idx in (("meshgraph_perf_p50_us", "p50", 0), ("meshgraph_perf_p95_us", "p95", 1)):
            body += ["# HELP %s %s latency per band, microseconds." % (metric, field),
                     "# TYPE %s gauge" % metric]
            for band in sorted(results):
                body.append('%s{band="%s"} %.3f' % (metric, band, results[band][idx]))
        _write_prom(body, ts, success=True)
        # Human summary -> stdout (cron -> perf.log; manual runs see it).
        print("perf run %d model_rev=%s cold=%s" % (ts, model_rev, cold))
        for band in sorted(results):
            p50, p95, mx, n, status = results[band]
            cfg = bands[band]
            print("  %-14s p50=%8.1fus p95=%8.1fus max=%8.1fus n=%d "
                  "[typ_p50<=%d max_p95<=%d] -> %s"
                  % (band, p50, p95, mx, n, cfg["typ_p50_us"], cfg["max_p95_us"], status))
        return 0
    except Exception:
        # Expected-failure contract (docstring): run_success 0 + fresh ts
        # to the file; traceback to stderr; exit 0. A partial run may
        # have written some ^perf records - run_success 0 says the run
        # is incomplete, the records that did land are still honest.
        traceback.print_exc()
        _write_prom([], ts, success=False)
        return 0


if __name__ == "__main__":
    sys.exit(run())
