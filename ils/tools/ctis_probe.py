#!/usr/bin/env python3
r"""ctis_probe.py - EU CTIS public-API probe-page (queue item 16 leg 2;
the change-detection + crawl-size measurement Mark's two-leg ruling
named; read-only network probe, stdlib-only, measured-not-assumed).

GROUNDING: the EU CTIS public portal (euclinicaltrials.eu) drives its
search UI through an UNDOCUMENTED public JSON API -
POST https://euclinicaltrials.eu/ctis-public-api/search (found live at
scoping, no auth). Because it is undocumented, NOTHING about the
envelope, pagination, sort or filter shape is assumed here: the probe
measures each candidate against the live endpoint and PRINTS what the
bytes say, the rxn_stype literal lesson applied to an HTTP API.

THE THREE QUESTIONS (the leg-2 design inputs):
  1. CRAWL SIZE - the total-records field (discovered by key-shape
     census, not assumed: totalElements/totalCount/total...), plus
     per-page latency measured over a few real pages, so the baseline
     crawl duration is a projection off measured bytes, minutes-class
     or hours-class.
  2. PAGINATION SHAPE - a candidate ladder (body params vs query
     params, page/size vs pageNumber/pageSize vs page/pageSize) each
     probed once; a candidate WORKS only if the returned record set
     ADVANCES (first-record fingerprint changes) - an ignored param
     returns the identical first page, printed as such, never guessed.
  3. CHANGE-DETECTION SUPPORT - whether ANY sort/filter candidate is
     accepted (sort param attempts, printed honestly: 400/error/echo
     of page one = not supported), plus the RECORD-LEVEL timestamp
     census: every key ending in Date/Updated/Timestamp sampled across
     the probe pages, so the weekly-refresh design knows whether a
     watermark exists at all. The scoping expectation (no watermark
     sort => weekly full re-crawl) is CONFIRMED OR REFUTED by these
     prints, not by this docstring.

ALSO MEASURED: the record shape itself - first-record full dump to a
sample file, top-level key presence census over the probe pages, and
the NCT-reference census (values matching NCT\d+ anywhere in the
records: the cross-registry linking-record input, the two-leg
design's CT.gov secondaryIdModule <-> CTIS NCT join).

POLITENESS: ~0.7s sleep between requests, bounded page count
(default 3), a named User-Agent, 30s timeouts, two attempts per
request. This is a PROBE, not the crawl: it never fetches the whole
corpus; the baseline crawler is a later slice owned by this probe's
measurements.

Sandbox rehearsal (--base-url): the discovery/census/projection code
paths run against a local stub server with a DIFFERENT envelope and
pagination dialect than any candidate guessed first, proving the
discovery is shape-agnostic. The real-byte gate is Mark's live run on
the guest (or storage/container if the guest lacks egress).
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_URL = "https://euclinicaltrials.eu/ctis-public-api/search"
USER_AGENT = "meshgraph-ils-ctis-probe/1.0 (research; contact via CTIS portal)"
NCT_RE = re.compile(r"\bNCT\d{4,12}\b")
SLEEP_S = 0.7
TIMEOUT_S = 30

# Pagination/filter/sort candidate ladder. Each candidate is tried
# exactly once against the live endpoint; "advance" is judged by the
# first-record fingerprint, never by a field name.
BODY_CANDIDATES = [
    ("baseline {}", {}),
    ("body page/size", {"page": 0, "size": 3}),
    ("body page/pageSize", {"page": 0, "pageSize": 3}),
    ("body pageNumber/pageSize", {"pageNumber": 0, "pageSize": 3}),
    ("body page=1 page/size", {"page": 1, "size": 3}),
    ("body page=1 page/pageSize", {"page": 1, "pageSize": 3}),
    ("body filter dates", {"page": 0, "size": 3,
                           "dateFrom": "2026-11-01",
                           "dateTo": "2026-12-07"}),
    ("body sort lastUpdated", {"page": 0, "size": 3,
                               "sort": "lastUpdated,desc"}),
    ("body sort id", {"page": 0, "size": 3, "sort": "id,desc"}),
]
QUERY_CANDIDATES = [
    ("query page/size", {"page": "0", "size": "3"}),
    ("query page/pageSize", {"page": "0", "pageSize": "3"}),
    ("query sort", {"page": "0", "size": "3", "sort": "lastUpdated,desc"}),
]


def _post(base_url, body, query=None, attempts=2):
    """POST the search endpoint; returns (status, ctype, raw_bytes).
    Retries once on network-level errors (URLError/timeout); HTTP
    error statuses are RETURNED, never raised - a 400/500 is a
    measurement, not a failure of the probe."""
    url = base_url
    if query:
        url = base_url + "?" + urllib.parse.urlencode(query)
    data = json.dumps(body).encode("utf-8")
    last_exc = None
    for _ in range(attempts):
        req = urllib.request.Request(
            url, data=data, method="POST",
            headers={"Content-Type": "application/json",
                     "Accept": "application/json",
                     "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                return r.status, r.headers.get("Content-Type", ""), \
                    r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read()
        except (urllib.error.URLError, OSError) as e:
            last_exc = e
            time.sleep(1.0)
    raise RuntimeError("request failed after %d attempts: %s (%s)"
                       % (attempts, base_url, last_exc))


def _fingerprint(obj):
    return hashlib.md5(json.dumps(obj, sort_keys=True,
                                  ensure_ascii=False)
                       .encode("utf-8")).hexdigest()[:12]


def discover_envelope(raw):
    """Shape-agnostic envelope discovery. Returns (records, total,
    keys, note) - records is a list (possibly empty), total an int or
    None, keys the top-level key names, note a human line. Nothing
    about the shape is assumed: dict, bare list, or non-JSON all
    handled and described."""
    try:
        env = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, None, [], "NON-JSON body (%d bytes): %r" % (
            len(raw), raw[:120])
    if isinstance(env, list):
        return env, len(env), [], "bare JSON list of %d" % len(env)
    if not isinstance(env, dict):
        return None, None, [], "unexpected scalar envelope %r" % (env,)
    keys = sorted(env.keys())
    # records: the LONGEST list value (shape-agnostic, name-agnostic)
    records = None
    for k, v in env.items():
        if isinstance(v, list) and (records is None
                                    or len(v) > len(records)):
            records = v
    # total: any int whose key mentions total/count (else the largest
    # int, else None)
    total = None
    for k, v in env.items():
        if isinstance(v, int) and ("total" in k.lower()
                                   or "count" in k.lower()):
            total = v
            break
    if total is None:
        ints = [v for v in env.values() if isinstance(v, int)]
        total = max(ints) if ints else None
    note = "dict keys=%s records-key-len=%s total-cand=%s" % (
        keys, len(records) if records is not None else None, total)
    return records, total, keys, note


def _iter_strings(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_strings(v)
    elif isinstance(obj, str):
        yield obj


def _walk_datekeys(obj, out, prefix=""):
    """Census every key ending in Date/Updated/Timestamp/updated with
    a sample value (the change-detection candidate set)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = prefix + "." + str(k) if prefix else str(k)
            if isinstance(v, (dict, list)):
                _walk_datekeys(v, out, p)
            elif (re.search(r"(date|updated|timestamp)$",
                            str(k), re.IGNORECASE)):
                d = out.setdefault(p, [0, ""])
                d[0] += 1
                if not d[1] and isinstance(v, str):
                    d[1] = v[:40]
    elif isinstance(obj, list):
        for v in obj[:5]:
            _walk_datekeys(v, out, prefix + "[]")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="EU CTIS public search API probe (item 16 leg 2)")
    ap.add_argument("--base-url", default=DEFAULT_URL,
                    help="the search endpoint (rehearsal: a local stub)")
    ap.add_argument("--pages", type=int, default=3,
                    help="pages to fetch after the ladder (default 3)")
    ap.add_argument("--page-size", type=int, default=100,
                    help="page size for the post-ladder fetches")
    ap.add_argument("--samples-dir", default="ctis_samples",
                    help="sample dumps (default ./ctis_samples)")
    args = ap.parse_args(argv)

    print("CTIS probe endpoint=%s" % args.base_url)
    results = {}  # candidate label -> (status, ctype, fingerprint, n, total, note)
    for label, body in BODY_CANDIDATES:
        t0 = time.perf_counter()
        status, ctype, raw = _post(args.base_url, body)
        dt = time.perf_counter() - t0
        recs, total, keys, note = discover_envelope(raw)
        fp = _fingerprint(recs) if recs is not None else "-"
        n = len(recs) if recs is not None else -1
        results[label] = (status, ctype, fp, n, total)
        print("  [body] %-28s status=%d ct=%s recs=%d total=%s "
              "fp=%s %.2fs %s"
              % (label, status, ctype.split(";")[0], n, total, fp, dt,
                 note[:110]))
        time.sleep(SLEEP_S)
    for label, query in QUERY_CANDIDATES:
        t0 = time.perf_counter()
        status, ctype, raw = _post(args.base_url, {}, query=query)
        dt = time.perf_counter() - t0
        recs, total, keys, note = discover_envelope(raw)
        fp = _fingerprint(recs) if recs is not None else "-"
        n = len(recs) if recs is not None else -1
        results[label] = (status, ctype, fp, n, total)
        print("  [query] %-28s status=%d ct=%s recs=%d total=%s "
              "fp=%s %.2fs %s"
              % (label, status, ctype.split(";")[0], n, total, fp, dt,
                 note[:110]))
        time.sleep(SLEEP_S)

    # GET probe (the endpoint might be GET-shaped; a 405 is a fact)
    try:
        req = urllib.request.Request(
            args.base_url, method="GET",
            headers={"User-Agent": USER_AGENT,
                     "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            print("  [GET] status=%d bytes=%d" % (r.status,
                                                  len(r.read())))
    except urllib.error.HTTPError as e:
        print("  [GET] status=%d (a fact, not a failure)" % e.code)
    except (urllib.error.URLError, OSError) as e:
        print("  [GET] network error: %s" % e)

    # --- verdicts off the measured fingerprints ---
    base_fp = results.get("baseline {}", (None,) * 6)[2]
    advancing = [lbl for lbl, r in results.items()
                 if r[2] not in ("-", base_fp) and r[0] == 200]
    failing = [lbl for lbl, r in results.items() if r[0] >= 400]
    totals = sorted({r[4] for r in results.values()
                     if r[4] is not None})
    print("  VERDICT pagination: advancing candidates=%s "
          "(fingerprints differ from page one; ignored candidates "
          "returned the identical first page - measured, not guessed)"
          % (advancing or "NONE"))
    print("  VERDICT change-detection: rejected/erroring candidates=%s "
          "| record-level date-key census below decides the watermark "
          "question" % (failing or "none rejected (all echoed page one)"))
    print("  total candidates seen: %s" % (totals or "none"))

    # --- post-ladder pages: pacing + record census ---
    # Use the first ADVANCING candidate if any, else baseline shape.
    adv_label = None
    adv_body = None
    for label, body in BODY_CANDIDATES:
        if label in advancing and "page" in label:
            adv_label, adv_body = label, body
            break
    fetched = []
    latencies = []
    per_page_records = 0
    for page in range(max(1, args.pages)):
        body = dict(adv_body) if adv_body else {}
        if "page" in body:
            body["page"] = page
        if "size" in body:
            body["size"] = args.page_size
        if "pageSize" in body:
            body["pageSize"] = args.page_size
        t0 = time.perf_counter()
        status, ctype, raw = _post(args.base_url, body)
        dt = time.perf_counter() - t0
        recs, total, keys, note = discover_envelope(raw)
        if status != 200 or recs is None:
            print("  page %d: status=%d %s" % (page, status, note[:80]))
            break
        latencies.append(dt)
        per_page_records = len(recs)
        fetched.extend(recs)
        print("  page %d: status=%d recs=%d total=%s %.2fs"
              % (page, status, len(recs), total, dt))
        time.sleep(SLEEP_S)
        if page == 0 and adv_label is None:
            # no advancing candidate: only one identical page exists
            # to observe; print that honestly and stop
            print("  (no advancing pagination candidate; single-page "
                  "observation only)")
            break

    if not fetched:
        print("  no records fetched; record census skipped")
        return 0

    if args.samples_dir:
        os.makedirs(args.samples_dir, exist_ok=True)
        for i, rec in enumerate(fetched[:3]):
            p = os.path.join(args.samples_dir,
                             "ctis_sample_%d.json" % (i + 1))
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, ensure_ascii=False, indent=1)
        print("  samples: %d dumped to %s"
              % (min(3, len(fetched)), args.samples_dir))

    # record census: top-level key presence
    key_presence = {}
    for rec in fetched:
        if isinstance(rec, dict):
            for k in rec:
                key_presence[k] = key_presence.get(k, 0) + 1
    top = sorted(key_presence.items(), key=lambda kv: (-kv[1], kv[0]))
    print("  record census over %d records: %s"
          % (len(fetched),
             " ".join("%s=%d" % kv for kv in top[:12])))

    # date-key census (the change-detection watermark candidates)
    datekeys = {}
    for rec in fetched:
        if isinstance(rec, dict):
            _walk_datekeys(rec, datekeys)
    print("  date-ish keys (presence over sample, with value samples):")
    for k in sorted(datekeys):
        n, sample = datekeys[k]
        print("    %-42s n=%-5d e.g. %s" % (k, n, sample))

    # NCT-reference census (the cross-registry linking input)
    nct_records = 0
    nct_values = {}
    for rec in fetched:
        vals = list(_iter_strings(rec))
        hits = [v for v in vals if NCT_RE.search(v)]
        if hits:
            nct_records += 1
            nct_values.setdefault(hits[0][:16], 0)
            nct_values[hits[0][:16]] += 1
    print("  NCT-referencing records: %d/%d (top: %s)"
          % (nct_records, len(fetched),
             " ".join("%s=%d" % kv for kv in sorted(
                 nct_values.items(), key=lambda kv: -kv[1])[:5])))

    # crawl projection off measured bytes
    total_c = totals[0] if totals else None
    if total_c and latencies and per_page_records:
        pages = (total_c + args.page_size - 1) // args.page_size
        proj = pages * (sum(latencies) / len(latencies) + SLEEP_S)
        print("  CRAWL PROJECTION: total=%d / page-size=%d = %d pages "
              "x %.2fs/page (measured) = %.0fs = %.1f min single-thread; "
              "politeness sleep %.1fs included"
              % (total_c, args.page_size, pages,
                 sum(latencies) / len(latencies) + SLEEP_S, proj,
                 proj / 60.0, SLEEP_S))
    print("CTIS probe done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
