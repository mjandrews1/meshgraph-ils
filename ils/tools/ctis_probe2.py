#!/usr/bin/env python3
r"""ctis_probe2.py - EU CTIS public-API dialect probe, round 2 (item 16
leg 2; read-only network probe, stdlib-only, measured-not-assumed).

PROBE 1'S VERDICT (live, guest, Dec 7-8 2026): the endpoint is alive and
speaks the CTIS envelope ({data, pagination, showWarning}), but ALL TEN
flat page/size body ladders returned the byte-identical EMPTY payload
(fp of "{}") - the server ignores flat params and demands a structured
query; GET answers 403 (method mismatch, not an auth wall).

THE ROUND-2 HYPOTHESIS (web-grounded Dec 8, off a maintained working
implementation, rfhb/ctrdata at master d3cfc3a; still a HYPOTHESIS until
this probe measures it live): the search body is a NESTED ENVELOPE
{"pagination":{"page":N,"size":S},"searchCriteria":{...},"sort":
{"property":"decisionDate","direction":"DESC"}} - ctrdata's source
marks the sort field "needed for proper server response"; text criteria
shape {"containAll":"..."}; empty criteria {} = ALL trials.

THE SIX MEASUREMENTS (the leg-2 loader session's ground truth):
  1. DIALECT CONFIRMATION - does the nested envelope return records
     where probe 1's flat ladders returned the identical empty page?
     Advance is judged by FIRST-RECORD FINGERPRINT across pages 1 and
     2, never by a field name.
  2. CORPUS + CEILING - totalPages / totalElements at size 100; the
     pages-needed projection; and whether totalPages > 100 (the CTIS
     10,000-summaries ceiling, ctrdata issue #59: pages past 100 must
     flip sort to ASC and renumber - load-bearing if the corpus really
     is ~12.7k).
  3. MG COHORT - containAll "myasthenia gravis" totalElements: the
     EU-side MG trial count, the pilot's controlled-study tier input.
  4. RSS CHANGE WINDOW - GET /ctis-public-api/rss/updates.rss: item
     count, date fields, distinct CT numbers - the weekly-refresh
     change signal (ctrdata's rerun machinery uses it as the
     last-7-days signal). Note the trap: search_criteria (UNDERSCORE)
     in the RSS query param vs searchCriteria (CAMELCASE) in the POST
     body - the CUI/STYPE literal-drift class, printed never assumed.
  5. RETRIEVE SHAPE - GET /retrieve/{ctNumber} for one trial: byte
     size, top-level keys, secondaryIdentifyingNumbers.nctNumber (the
     CT.gov join key), eudraCtInfo (the EudraCT join key),
     ctPublicStatusCode, and the row-vs-retrieve date formats.
  6. SORT SUPPORT - one search with sort.property=lastUpdated (the
     watermark candidate): if the first-record fingerprint differs
     from the decisionDate sort, a recency sort EXISTS for refresh;
     an echoed page means it does not (honest print either way).

TRAPS THIS PROBE IS BUILT AGAINST (all from the grounding sources,
all handled loudly): a sibling path can serve the Angular HTML shell
with status 200 - every GET is gated on body classification, never
on the status code; an unknown ctNumber returns {} with 200 - absence
of ctNumber in the retrieve body is the ONLY not-found signal; and
the 10k ceiling caps any single sorted query at 100 pages of 100.

POLITENESS: ~0.7s sleep between requests, 7 requests total, a named
User-Agent, 30s timeouts, two attempts per request. This is still a
PROBE, not the crawl: it never fetches the corpus; the baseline
crawler is the loader session's slice, sized by these measurements.

Sandbox rehearsal (--base-url against a local stub, or the
FakeTransport rehearsal harness): the discovery/classification code
is shape-agnostic and the gates (shell, not-found, ceiling) are
pinned by the rehearsal before Mark's live run on the guest.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_SEARCH_URL = "https://euclinicaltrials.eu/ctis-public-api/search"
RSS_PATH = "/ctis-public-api/rss/updates.rss"
USER_AGENT = "meshgraph-ils-ctis-probe/2.0 (research; contact via CTIS portal)"
MG_TERM = "myasthenia gravis"
SLEEP_S = 0.7
TIMEOUT_S = 30
NCT_RE = re.compile(r"\bNCT\d{4,12}\b")
# CTIS ct numbers look like 2023-510173-34-00 (year-seq-ms-seq[-site]).
CTNUM_RE = re.compile(r"\b\d{4}-\d{4,8}-\d{1,3}-\d{2}(?:-\d{2})?\b")
DATE_DMY_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


# ------------------------------------------------------------- body builder
def make_body(page=1, size=3, criteria=None,
              sort_property="decisionDate", direction="DESC"):
    """The ctrdata-shaped nested envelope (the round-2 hypothesis)."""
    return {
        "pagination": {"page": page, "size": size},
        "searchCriteria": criteria if criteria is not None else {},
        "sort": {"property": sort_property, "direction": direction},
    }


# ------------------------------------------------------------- transport
def _request(method, url, body=None, attempts=2):
    """One HTTP request; returns (status, ctype, raw). HTTP error
    statuses are RETURNED, never raised - a 400/403/500 is a
    measurement, not a failure of the probe."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    last_exc = None
    for _ in range(attempts):
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Content-Type": "application/json",
                     "Accept": "application/json",
                     "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read()
        except (urllib.error.URLError, OSError) as e:
            last_exc = e
            time.sleep(1.0)
    raise RuntimeError("request failed after %d attempts: %s (%s)"
                       % (attempts, url, last_exc))


class UrllibTransport(object):
    """The live transport (rehearsals inject a fake with the same shape)."""

    def post(self, url, body):
        return _request("POST", url, body=body)

    def get(self, url):
        return _request("GET", url)


# ------------------------------------------------- shape-agnostic discovery
def classify_body(raw, ctype):
    """(kind, obj_or_None, note): json | html-shell | non-json.
    The status code is NEVER trusted for this: the CTIS sibling paths
    serve the Angular HTML shell with a 200."""
    head = raw[:200].lstrip().lower()
    if (b"<!doctype html" in head or b"<html" in head
            or "text/html" in (ctype or "")):
        return ("html-shell", None,
                "HTML shell (status looked successful; never parsed as data)")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ("non-json", None,
                "NON-JSON body (%d bytes): %r" % (len(raw), raw[:120]))
    return ("json", obj, "json")


def _fingerprint(obj):
    return hashlib.md5(json.dumps(obj, sort_keys=True,
                                  ensure_ascii=False)
                       .encode("utf-8")).hexdigest()[:12]


def discover_envelope(obj):
    """Shape-agnostic CTIS search-envelope discovery. Returns (records,
    total, pagination_dict, keys, note). records = the longest list
    value; total = an int keyed *total*/*count* anywhere shallow (the
    top level or inside a pagination-shaped dict), else the largest
    int, else None. Nothing is assumed about field names."""
    if isinstance(obj, list):
        return obj, len(obj), {}, [], "bare JSON list of %d" % len(obj)
    if not isinstance(obj, dict):
        return None, None, {}, [], "unexpected scalar envelope %r" % (obj,)
    keys = sorted(obj.keys())
    records = None
    for v in obj.values():
        if isinstance(v, list) and (records is None or len(v) > len(records)):
            records = v
    pag = obj.get("pagination")
    pag = pag if isinstance(pag, dict) else {}
    # Total candidate: an int keyed total/count, PREFERRING keys without
    # "page" (totalElements is the corpus count; totalPages is a derived
    # page count - the rehearsal caught the first-match rule reporting
    # totalPages, which would have printed the MG cohort as a page count).
    total = None
    fallback = None
    for k, v in list(obj.items()) + list(pag.items()):
        if isinstance(v, bool) or not isinstance(v, int):
            continue
        if "total" in str(k).lower() or "count" in str(k).lower():
            if "page" not in str(k).lower():
                total = v
                break
            if fallback is None:
                fallback = v
    if total is None:
        total = fallback
    if total is None:
        ints = [v for v in list(obj.values()) + list(pag.values())
                if isinstance(v, int) and not isinstance(v, bool)]
        total = max(ints) if ints else None
    note = "keys=%s recs=%s pag-keys=%s total=%s" % (
        keys, len(records) if records is not None else None,
        sorted(pag.keys()), total)
    return records, total, pag, keys, note


# ------------------------------------------------------------------- RSS
def parse_rss(raw):
    """Namespace-agnostic RSS item census. Returns (census, note);
    census holds items, dates (field -> sample), distinct ct numbers,
    titles sample. Non-XML is described, never guessed."""
    try:
        root = ET.fromstring(raw.decode("utf-8", "replace"))
    except ET.ParseError as e:
        return None, "non-XML (%s)" % e
    items = [el for el in root.iter()
             if el.tag.rpartition("}")[2] == "item"]
    census = {"items": len(items), "dates": {}, "ct_numbers": set(),
              "titles": []}
    for it in items:
        fields = {}
        for el in it:
            fields[el.tag.rpartition("}")[2]] = (el.text or "").strip()
        for k, v in fields.items():
            if re.search(r"(date|updated|time)$", k, re.IGNORECASE):
                cur = census["dates"].setdefault(k, "")
                if not cur and v:
                    census["dates"][k] = v[:40]
        blob = " ".join(fields.values())
        census["ct_numbers"].update(CTNUM_RE.findall(blob))
        t = fields.get("title", "")
        if t and len(census["titles"]) < 3:
            census["titles"].append(t[:80])
    census["ct_numbers"] = sorted(census["ct_numbers"])
    return census, "parsed %d items" % len(items)


# --------------------------------------------------------------- retrieve
def summarize_retrieve(obj, raw):
    """One retrieve payload -> census dict. The 200-with-{} not-found
    trap: absence of ctNumber is the ONLY not-found signal."""
    if not isinstance(obj, dict) or not obj.get("ctNumber"):
        return {"found": False,
                "note": "no ctNumber in body: NOT FOUND (the 200-with-{} trap)"}
    keys = sorted(obj.keys())

    def find(path, o):
        for part in path.split("."):
            if not isinstance(o, dict):
                return None
            o = o.get(part)
        return o

    sec = find("secondaryIdentifyingNumbers", obj) or {}
    nct = None
    if isinstance(sec, dict):
        nct = sec.get("nctNumber")
    if nct is None:  # shape-agnostic fallback: any NCT anywhere
        m = NCT_RE.search(raw.decode("utf-8", "replace"))
        nct = m.group(0) if m else None
    eudra = find("eudraCtInfo", obj)
    eudra_no = None
    if isinstance(eudra, dict):
        for v in eudra.values():
            if isinstance(v, str) and re.search(r"\d{4}-\d{5,7}", v):
                eudra_no = v
                break
    dmy = iso = 0
    date_samples = {}
    counters = {"dmy": 0, "iso": 0}

    def walk(o, prefix=""):
        if isinstance(o, dict):
            for k, v in o.items():
                p = prefix + "." + str(k) if prefix else str(k)
                if isinstance(v, (dict, list)):
                    walk(v, p)
                elif isinstance(v, str):
                    if DATE_DMY_RE.match(v):
                        counters["dmy"] += 1
                        date_samples.setdefault("dmy", v)
                    elif DATE_ISO_RE.match(v):
                        counters["iso"] += 1
                        date_samples.setdefault("iso", v)
        elif isinstance(o, list):
            for v in o[:20]:
                walk(v, prefix + "[]")

    walk(obj)
    dmy, iso = counters["dmy"], counters["iso"]
    return {"found": True, "ctNumber": obj.get("ctNumber"),
            "keys": keys, "bytes": len(raw), "nctNumber": nct,
            "eudraCtInfo_present": eudra is not None,
            "eudraCtNumber": eudra_no,
            "ctPublicStatusCode": obj.get("ctPublicStatusCode"),
            "dates_dmy": dmy, "dates_iso": iso,
            "date_samples": date_samples}


# ------------------------------------------------------------- the probe
def run_probe(transport, base_url, samples_dir, sleep_s=SLEEP_S, out=print):
    """The seven measurements. Returns a summary dict (the rehearsal
    asserts on it); out is print live, a collector in rehearsal."""
    summary = {}
    os.makedirs(samples_dir, exist_ok=True)

    def dump(name, data):
        tmp = os.path.join(samples_dir, name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, os.path.join(samples_dir, name))

    def search(label, body):
        t0 = time.perf_counter()
        status, ctype, raw = transport.post(base_url, body)
        dt = time.perf_counter() - t0
        kind, obj, note = classify_body(raw, ctype)
        if kind != "json":
            out("  [search %-18s] status=%d %s %.2fs"
                % (label, status, note, dt))
            time.sleep(sleep_s)
            return None, None, dt
        recs, total, pag, keys, env_note = discover_envelope(obj)
        fp = _fingerprint(recs[0]) if recs else "-"
        out("  [search %-18s] status=%d recs=%d total=%s fp=%s %.2fs %s"
            % (label, status, len(recs) if recs is not None else -1,
               total, fp, dt, env_note[:110]))
        time.sleep(sleep_s)
        return recs, ({"status": status, "total": total, "pag": pag,
                       "fp": fp, "keys": keys, "obj": obj}), dt

    # 1. dialect confirmation + 2. corpus/ceiling (the size-100 page)
    recs1, r1, _ = search("dialect p1", make_body(page=1, size=3))
    recs2, r2, _ = search("dialect p2", make_body(page=2, size=3))
    advance = bool(r1 and r2 and r1["fp"] != "-" and r2["fp"] != "-"
                   and r1["fp"] != r2["fp"])
    summary["dialect_confirmed"] = bool(r1 and r1["total"] is not None
                                        and r1["fp"] != "-")
    summary["pagination_advances"] = advance
    out("  VERDICT dialect: nested envelope returns records=%s; "
        "page advance=%s" % (summary["dialect_confirmed"], advance))

    recs100, r100, _ = search("corpus size=100", make_body(page=1, size=100))
    if r100:
        pag = r100["pag"]
        total_pages = pag.get("totalPages")
        total_elems = pag.get("totalElements") or r100["total"]
        summary["totalElements"] = total_elems
        summary["totalPages"] = total_pages
        summary["ceiling_workaround_needed"] = (
            isinstance(total_pages, int) and total_pages > 100)
        row_keys = sorted(recs100[0].keys()) if recs100 else []
        summary["row_keys"] = row_keys
        out("  corpus: totalElements=%s totalPages=%s row-keys=%s"
            % (total_elems, total_pages, ",".join(row_keys)[:200]))
        out("  ceiling: pages>100 (10k summaries, ctrdata #59): "
            "workaround-needed=%s"
            % summary["ceiling_workaround_needed"])
        if recs100:
            dump("search_row_1.json",
                 json.dumps(recs100[0], indent=2, ensure_ascii=False))
    else:
        summary["totalElements"] = None
        summary["totalPages"] = None
        summary["ceiling_workaround_needed"] = None

    # 3. MG cohort
    recsmg, rmg, _ = search(
        "mg cohort",
        make_body(size=3, criteria={"containAll": MG_TERM}))
    summary["mg_total"] = rmg["total"] if rmg else None
    out("  VERDICT mg cohort: containAll %r total=%s"
        % (MG_TERM, summary["mg_total"]))

    # 6. sort support (lastUpdated vs decisionDate fingerprints)
    recslu, rlu, _ = search(
        "sort lastUpdated",
        make_body(size=3, sort_property="lastUpdated"))
    if rlu is not None and r1 is not None:
        lu_supported = rlu["fp"] not in ("-", r1["fp"])
    else:
        lu_supported = None
    summary["lastUpdated_sort_differs"] = lu_supported
    out("  VERDICT sort lastUpdated: first-record differs=%s (recency "
        "watermark %s)" % (lu_supported,
                           "EXISTS" if lu_supported else "absent/echoed"))

    # 4. RSS change window
    rss_url = base_url.rsplit("/", 1)[0] + RSS_PATH
    t0 = time.perf_counter()
    status, ctype, raw = transport.get(rss_url)
    dt = time.perf_counter() - t0
    kind, obj, note = classify_body(raw, ctype)
    if kind == "html-shell" or kind == "non-json":
        # RSS is XML, so the JSON classifier's non-json bucket is the
        # expected live path only if the body is NOT XML; parse here:
        census, rnote = parse_rss(raw)
        if census is None:
            out("  [rss] status=%d %s %.2fs" % (status, rnote, dt))
            summary["rss_items"] = None
        else:
            summary["rss_items"] = census["items"]
            summary["rss_ct_numbers"] = census["ct_numbers"]
            out("  [rss] status=%d %s %.2fs items=%d dates=%s ct-distinct=%d"
                % (status, rnote, dt, census["items"],
                   census["dates"], len(census["ct_numbers"])))
            dump("rss_updates.xml", raw.decode("utf-8", "replace"))
            out("  VERDICT rss window: items=%d, dates=%s (the weekly "
                "refresh signal, window read off the dates)"
                % (census["items"], census["dates"]))
    else:
        summary["rss_items"] = None
        out("  [rss] status=%d %s %.2fs (unexpected JSON on an RSS path)"
            % (status, note, dt))
    time.sleep(sleep_s)

    # 5. retrieve one trial
    first_ct = None
    if recs100 and isinstance(recs100[0], dict):
        first_ct = recs100[0].get("ctNumber")
    summary["retrieve_ctNumber"] = first_ct
    if not first_ct:
        out("  [retrieve] skipped: no ctNumber from the size-100 page")
        summary["retrieve"] = None
    else:
        rurl = (base_url.rsplit("/", 1)[0]
                + "/ctis-public-api/retrieve/%s" % first_ct)
        t0 = time.perf_counter()
        status, ctype, raw = transport.get(rurl)
        dt = time.perf_counter() - t0
        kind, obj, note = classify_body(raw, ctype)
        if kind != "json":
            out("  [retrieve] status=%d %s %.2fs" % (status, note, dt))
            summary["retrieve"] = None
        else:
            ret = summarize_retrieve(obj, raw)
            summary["retrieve"] = ret
            if ret["found"]:
                dump("retrieve_%s.json" % first_ct,
                     json.dumps(obj, indent=2, ensure_ascii=False))
                out("  [retrieve %s] status=%d bytes=%s nctNumber=%s "
                    "eudraCtInfo=%s eudraCtNumber=%s ctPublicStatusCode=%s"
                    % (first_ct, status, ret["bytes"], ret["nctNumber"],
                       ret["eudraCtInfo_present"], ret["eudraCtNumber"],
                       ret["ctPublicStatusCode"]))
                out("    dates: dmy=%d iso=%d samples=%s"
                    % (ret["dates_dmy"], ret["dates_iso"],
                       ret["date_samples"]))
            else:
                out("  [retrieve %s] status=%d %s" % (first_ct, status,
                                                      ret["note"]))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="EU CTIS public search API probe round 2 (item 16 leg 2)")
    ap.add_argument("--base-url", default=DEFAULT_SEARCH_URL,
                    help="the search endpoint (rehearsal: a local stub)")
    ap.add_argument("--samples-dir", default="ctis_samples",
                    help="sample dumps (default ./ctis_samples)")
    ap.add_argument("--sleep", type=float, default=SLEEP_S,
                    help="politeness sleep between requests (default %.1fs)"
                         % SLEEP_S)
    args = ap.parse_args(argv)
    print("CTIS probe2 endpoint=%s" % args.base_url)
    summary = run_probe(UrllibTransport(), args.base_url,
                        args.samples_dir, sleep_s=args.sleep)
    # crawl projection off measured numbers only
    te, tp = summary.get("totalElements"), summary.get("totalPages")
    if isinstance(te, int) and te > 0:
        print("  projection: search pages=%s; retrieves=%d "
              "(~0.27s/trial ctrdata pace => %.1f h, live retrieve "
              "latency above is the honest rate)"
              % (tp, te, te * 0.27 / 3600.0))
    print("CTIS probe2 done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
