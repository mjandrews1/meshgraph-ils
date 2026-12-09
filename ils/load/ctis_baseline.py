#!/usr/bin/env python3
r"""ctis_baseline.py - EU CTIS API-crawl baseline, fetch + refresh +
load (queue item 16 leg 2 + the issue-3 refresh leg; the crawl-pattern
source in the program; stdlib-only network leg,
measured-not-assumed throughout).

AUTHORING GROUND TRUTH (all measured live Dec 7-8 2026, probe 2b + the
one-liner pastes; NOTHING here is assumed off the grounding - the
trusted-source-gate doctrine):
  SEARCH   POST {--search-url}  body {"pagination":{"page":N,"size":100},
           "searchCriteria":{},"sort":{"property":"decisionDate",
           "direction":"DESC"}};  response {data:[rows...], pagination:
           {currentPage,nextPage,prevPage,totalPages,totalRecords},
           showWarning}; corpus pin totalRecords=12,980 totalPages=130
           at size 100; search latency 0.5-4.4s (load varies).
  CEILING  CTIS serves at most 10,000 summaries per sorted query
           (ctrdata issue #59) = 100 pages of 100; the ASC-FLIP
           workaround is LOAD-BEARING at 130 pages: pages 1-100 in
           DESC (newest 10,000) then sort flipped to ASC from page 1
           (oldest first) until the distinct census reaches
           totalRecords; boundary ties overlap and the walk dedupes by
           ctNumber, coverage judged by the distinct-vs-totalRecords
           reconcile, never by page counts.
  ROWS     23 measured keys; ctStatus NUMERIC in rows; lastUpdated is
           CLEAN DMY (the per-record watermark - NO recency sort
           exists, the sort property is ignored, only the direction is
           honored); decisionDate in rows is a COMPOSITE PER-MS STRING
           ('BE: 04/12/2026' - country-code prefix + DMY, never parsed
           as a date; censused at load, never a gate).
  RETRIEVE GET {api-root}/retrieve/{ctNumber}: ~77KB-class JSON, ALL-ISO
           dates; ctPublicStatusCode numeric; secondaryIdentifyingNumbers.
           additionalRegistries is a LIST, EMPTY as the measured common
           case (the populated-entry internal shape is DEFERRED TO THIS
           CRAWL'S CENSUS, printed never gated); eudraCtInfo measured
           False on a no-legacy trial (class-censused here); an unknown
           ctNumber returns {} with 200 - absence of ctNumber in the
           body is the ONLY not-found signal (recorded as retrieve:null,
           absence is a shape, never an error). Retrieve latency 0.70s
           measured -> the crawl is ~2.5h latency + politeness.
  API ROOT derived, NEVER doubled (the round-2 probe bug class: the
           search URL already ends in /ctis-public-api; a sibling URL
           derived by appending it again hits a 200 error body or the
           SPA HTML shell).
  TRAPS    a sibling path serves the Angular HTML shell with 200 - every
           body is classified, the status code is never trusted.

THE THREE MODES (the ctgov staged-zip discipline, adapted: CTIS ships no
bulk file, so the FETCH stage plays the acquisition role Mark's manual
zip staging played):
  fetch   the network crawl -> a JSONL staging file, one line per
          trial {"ctNumber":...,"row":{...},"retrieve":{...}|null}.
          RESUMABLE: existing lines are scanned, staged ctNumbers are
          skipped, a torn tail line (crash residue, no trailing
          newline) is truncated and counted - a mid-file parse failure
          is corruption and aborts loud. The walk covers DESC pages
          1-100 then ASC pages until distinct == totalRecords; a
          coverage gap (pages exhausted, distinct < totalRecords)
          ABORTS loud unless --allow-gap (the census prints either
          way). Politeness --sleep after every request (default 0.5s ->
          honest projection ~12,980 x (0.70s + 0.5s) ~ 4.3h; --sleep 0
          is the measured-latency floor ~2.5h). A sidecar .meta.json
          carries the walk/retrieve census (the provenance trail).
  refresh the weekly walk-compare (issue 3, the scheduled-refresh
          leg): re-walk the corpus (the SAME walk, shared code), diff
          each row's lastUpdated watermark against the staged line,
          retrieve only NEW + CHANGED trials, rewrite the staged JSONL
          IN PLACE (changed lines replaced, new appended - the file
          keeps one line per trial), update the sidecar (mode=refresh,
          new/changed/disappeared census). The WALK is the change
          enumerator, not the RSS feed (the RSS 7-day dump measured
          exactly 1024 items - cap coincidence open; the walk has no
          cap, no second dialect, catches new trials natively).
          Disappeared trials are censused + WARNed and KEPT (deletion
          is a ruling, never a silent drop). Load after refresh is a
          plain full re-run (skip-unchanged gates make it near-no-op);
          release derives from the sidecar's refresh date.
  load    the engine load, OFFLINE off the staged JSONL: sha256 is
          computed streaming and recorded in ^load("ctis",
          "jsonl_sha256") as the run's provenance anchor (the ctgov
          zip-sha discipline); release derives from the sidecar's
          refresh date, else fetch date (--release overrides; neither
          aborts - the version-in-force binding requirement).
  all     fetch then load in one process (convenience; the handoff
          recommends fetch, verify, load).

THE LOAD CONTRACT (the ctgov loader contract, per-registry family
"ctis" by Mark's Dec 7 ruling; ZERO new plumbing - every write sits
inside the existing ilszce1-6 ^entity trigger contract and the sync
daemon skips the unknown "ctis" family by design):
  ^entity("ctis", <ct>) = ctTitle (shortTitle fallback; both empty
                           aborts; written LAST as the completion
                           marker - node presence = trial complete,
                           which makes re-runs and interrupted runs
                           safe under the skip-unchanged gate)
  ^entity("ctis", <ct>, "row") = the row's own compact JSON (the
                           23-key overview incl. the lastUpdated
                           watermark, preserved for the refresh design)
  ^entity("ctis", <ct>, "status") = row ctStatus (numeric as published)
  ^entity("ctis", <ct>, "phase")  = row trialPhase
  ^entity("ctis", <ct>, "asof")   = row lastUpdated (the DMY watermark)
                           (empty values SKIPPED+counted, never
                           invented; non-string values compact-JSONed)
  ^entity("ctis", <ct>, "rec", <key>) = one leaf per retrieve top-level
                           key = the authority's own compact JSON; an
                           instance over SPLIT_AT (1,000,000 bytes,
                           margin under the YDB 1,048,576 ceiling and
                           the raised 1,044,480 record size) writes a
                           CHUNKED:<n> marker + ("c",k) chunk leaves
                           (char-boundary binary-shrink chunking, the
                           ctgov contract; depths stay <= 6 inside
                           ilszce1-6) - measured ~77KB class makes
                           splits rare live, the gate stays.
  retrieve:null trials load row+attrs+node with NO rec leaves (the
  not-found class, counted).
  BOOKKEEPING: ^load("ctis", release/source/jsonl_sha256/asof) +
  ts-keyed nodes/attrs/rows/recs census strings (the rxn mirror).
  CROSS-REGISTRY RESIDUE (deliberately NOT decomposed here, the
  linking slice owns its shape): nctNumber inside the serialized
  secondaryIdentifyingNumbers leaf; eudraCtInfo; the CT.gov side
  (secondaryIdModule EU numbers, already loaded) is the PRIMARY join
  evidence, the CTIS side corroboration when present.

CENSUSES THE LOAD PRINTS (printed-not-assumed, the first-crawl census
the design deferred): retrieve top-key presence; additionalRegistries
empty vs populated + the populated entries' key-set sample; eudraCtInfo
class counts; the composite-decisionDate census; lastUpdated DMY
validity (invalid values WARNed and kept, never a gate).

Failure posture: one-shot trusted tool, LOUD failures (nonzero exit,
full traceback; HTML shell, malformed ctNumber, corrupt staging, a
coverage gap, missing release all abort). Re-runs are cheap and safe:
fetch skips staged trials; load's every leaf write is skip-unchanged.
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine_access  # noqa: E402  (the queue-21 shared helpers)

DEFAULT_SEARCH_URL = "https://euclinicaltrials.eu/ctis-public-api/search"
USER_AGENT = ("meshgraph-ils-ctis-baseline/1.0 "
              "(research; contact via CTIS portal)")
FAMILY = "ctis"
ENTITY_GLOBAL = "^entity"
LOAD_GLOBAL = "^load"
SIZE = 100            # measured live (probe 2b)
DESC_PAGES_MAX = 100  # the 10k-summaries ceiling (ctrdata issue #59)
SLEEP_S = 0.5
TIMEOUT_S = 30
RETRY_ATTEMPTS = 6     # transient budget: 1 try + 5 retries (Dec 8 lesson)
RETRY_BACKOFF_S = 2.0  # growing backoff: 2,4,8,16,32s between attempts
SPLIT_AT = 1000000
PROGRESS_EVERY = 100


def _out(s, flush=True):
    """Journal-honest print: journald pipes are block-buffered, so
    unflushed prints sit invisible for hours (the full-fetch lesson,
    measured live Dec 8: PROGRESS_EVERY=100 meant ~3.4h of journal
    silence before the first buffer flush)."""
    print(s, flush=flush)


CTNUM_RE = re.compile(r"^\d{4}-\d{4,8}-\d{1,3}-\d{2}(-\d{2})?$")
DMY_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ------------------------------------------------------------- transport
def _request(method, url, body=None, attempts=RETRY_ATTEMPTS):
    """One HTTP request; returns (status, ctype, raw). HTTP error
    statuses are RETURNED, never raised - a 400/403/500 is a
    measurement, not a failure of the tool. TRANSIENT failures (read
    timeouts, connection resets) get a growing-backoff retry budget:
    the Dec 8 full-fetch lesson, measured live - a read-timeout
    double-failure at budget 2 killed a 3h run at 54.5% coverage
    against a server that had slowed from 1.2s to ~5s per retrieve
    (a throttle ramp), so the budget must outlast the slowdown; and
    the abort STAYS LOUD when the budget is exhausted (a coverage gap
    must never be silent - the staged-scan resume does the
    recovery, never a quiet skip)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    last_exc = None
    for i in range(attempts):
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
            if i + 1 < attempts:
                time.sleep(min(RETRY_BACKOFF_S * (2 ** i), 60.0))
    raise RuntimeError("request failed after %d attempts: %s (%s)"
                        % (attempts, url, last_exc))


class UrllibTransport(object):
    """The live transport (rehearsals inject a fake with the same
    post/get shape - the ctis_probe2 contract)."""

    def post(self, url, body):
        return _request("POST", url, body=body)

    def get(self, url):
        return _request("GET", url)


# ------------------------------------------------ dialect helpers (probe2b)
def make_body(page, direction="DESC", size=SIZE,
              property_name="decisionDate", criteria=None):
    """The ctrdata-shaped nested envelope (measured live)."""
    return {"pagination": {"page": page, "size": size},
            "searchCriteria": criteria if criteria is not None else {},
            "sort": {"property": property_name, "direction": direction}}


def api_root(search_url):
    """The API root for sibling endpoints. The live search URL ends in
    /ctis-public-api/search; the root is everything up to and including
    /ctis-public-api. NEVER append it again (the round-2 doubled-path
    bug, pinned)."""
    marker = "/ctis-public-api"
    if marker in search_url:
        return search_url.split(marker)[0] + marker
    return search_url.rsplit("/", 1)[0]


def classify_body(raw, ctype):
    """(kind, obj_or_None, note): json | html-shell | non-json.
    The status code is NEVER trusted: sibling paths serve the Angular
    HTML shell with a 200."""
    head = raw[:200].lstrip().lower()
    if (b"<!doctype html" in head or b"<html" in head
            or "text/html" in (ctype or "")):
        return ("html-shell", None,
                "HTML shell (status looked successful; never parsed as "
                "data)")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ("non-json", None,
                "NON-JSON body (%d bytes): %r" % (len(raw), raw[:120]))
    return ("json", obj, "json")


def discover_envelope(obj):
    """Shape-agnostic CTIS search-envelope discovery (the probe2b
    contract): records = the longest list value; total = an int keyed
    total/count PREFERRING keys without 'page' (totalRecords is the
    corpus count; totalPages is derived)."""
    if isinstance(obj, list):
        return obj, len(obj), {}, []
    if not isinstance(obj, dict):
        return None, None, {}, []
    keys = sorted(obj.keys())
    records = None
    for v in obj.values():
        if isinstance(v, list) and (records is None or len(v) > len(records)):
            records = v
    pag = obj.get("pagination")
    pag = pag if isinstance(pag, dict) else {}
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
    return records, total, pag, keys


# -------------------------------------------------------- serialize contract
def _compact(val):
    """The authority's own serialization, compact and non-escaped."""
    return json.dumps(val, ensure_ascii=False, separators=(",", ":"))


def _split_chunks(s, budget=SPLIT_AT):
    """Chunk a string at CHARACTER boundaries so each chunk's utf-8
    encoding stays <= budget bytes (binary shrink: no codepoint is ever
    split); concatenating in order is byte-exact the original."""
    chunks = []
    i = 0
    n = len(s)
    while i < n:
        j = min(n, i + budget)
        while len(s[i:j].encode("utf-8")) > budget:
            j2 = i + (j - i) // 2
            if j2 <= i:
                raise ValueError(
                    "split budget %d cannot fit one codepoint" % budget)
            j = j2
        chunks.append(s[i:j])
        i = j
    return chunks


def _needs_write(cur, val):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != val


def _write_leaf(ydb, subs, value, counters):
    """One value-exact leaf write through the shared engine helpers;
    returns True when written."""
    if _needs_write(engine_access.yget(ydb, ENTITY_GLOBAL, subs), value):
        engine_access.yset(ydb, ENTITY_GLOBAL, subs, value)
        counters["written"] = counters.get("written", 0) + 1
        return True
    counters["unchanged"] = counters.get("unchanged", 0) + 1
    return False


def _write_instance(ydb, base_subs, val, counters):
    """Write ONE instance under base_subs with the split contract."""
    s = _compact(val)
    if len(s.encode("utf-8")) <= SPLIT_AT:
        _write_leaf(ydb, base_subs, s, counters)
        return
    counters["split"] = counters.get("split", 0) + 1
    chunks = _split_chunks(s)
    if len(base_subs) + 2 > 6:
        raise ValueError(
            "split of a %d-deep instance would exceed the depth-6 "
            "trigger contract: %r" % (len(base_subs), base_subs[-2:]))
    _write_leaf(ydb, base_subs, "CHUNKED:%d" % len(chunks), counters)
    for k, chunk in enumerate(chunks, 1):
        _write_leaf(ydb, base_subs + ("c", str(k)), chunk, counters)
    counters["chunks"] = counters.get("chunks", 0) + len(chunks)


def _attr_val(v):
    """Attribute values: str as-is, anything else compact-JSONed
    (ctStatus is numeric in rows - faithful, never string-mangled)."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return _compact(v)


# ------------------------------------------------------------- fetch mode
def _scan_staged(jsonl_path):
    """(staged_set, torn_count): resume scan. A torn TAIL line (crash
    residue, no trailing newline) is truncated and counted; a
    mid-file parse failure is corruption and aborts loud."""
    staged, torn = set(), 0
    if not os.path.exists(jsonl_path):
        return staged, torn
    offset = 0
    good_offset = 0
    with open(jsonl_path, "rb") as f:
        for raw in f:
            if not raw.endswith(b"\n"):
                torn += 1
                break
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise RuntimeError(
                    "corrupt staged JSONL (mid-file parse failure at "
                    "offset %d, trusted staged file, aborting): %s"
                    % (offset, jsonl_path))
            if (not isinstance(obj, dict)
                    or not isinstance(obj.get("ctNumber"), str)):
                raise RuntimeError(
                    "corrupt staged JSONL line at offset %d (no "
                    "ctNumber, aborting): %s" % (offset, jsonl_path))
            staged.add(obj["ctNumber"])
            offset += len(raw)
            good_offset = offset
    if torn:
        with open(jsonl_path, "rb+") as f:
            f.truncate(good_offset)
    return staged, torn


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _walk_corpus(args, transport, out, stats):
    """The DESC 1..100 + ASC-flip page walk until the distinct census
    covers totalRecords (fetch and refresh share this; the prints and
    the stats keys are the fetch contract, unchanged). Returns the
    ctNumber -> row dict in walk order."""
    rows = {}          # ctNumber -> row, insertion order = walk order

    def search_page(page, direction):
        body = make_body(page, direction)
        status, ctype, raw = transport.post(args.search_url, body)
        kind, obj, note = classify_body(raw, ctype)
        if kind != "json":
            raise RuntimeError(
                "search page %d %s is not JSON (%s; a sibling shell or "
                "an error body is a shape change, aborting loud)"
                % (page, direction, note))
        recs, _total, pag, _keys = discover_envelope(obj)
        return recs or [], pag

    def add_rows(recs, direction_tag, stats):
        for r in recs:
            if not isinstance(r, dict):
                raise RuntimeError("non-dict search row (%r, trusted "
                                   "source, aborting)" % (r,))
            ct = r.get("ctNumber")
            ct = str(ct) if ct is not None else ""
            if not CTNUM_RE.match(ct):
                raise RuntimeError(
                    "malformed ctNumber %r (trusted source, aborting)"
                    % (ct,))
            if ct in rows:
                stats["walk"]["overlap"] = \
                    stats["walk"].get("overlap", 0) + 1
                continue
            rows[ct] = r
        stats["walk"]["rows_%s" % direction_tag] = \
            stats["walk"].get("rows_%s" % direction_tag, 0) + len(recs)

    # -- page 1: the corpus pin
    recs, pag = search_page(1, "DESC")
    total_records = pag.get("totalRecords")
    total_pages = pag.get("totalPages")
    if not isinstance(total_records, int) or not isinstance(total_pages,
                                                            int):
        raise RuntimeError(
            "pagination census missing on page 1 (totalRecords/"
            "totalPages not int: %r - a shape change, aborting)" % (pag,))
    stats["totalRecords"] = total_records
    stats["totalPages"] = total_pages
    out("  corpus pin: totalRecords=%d totalPages=%d (live expectation "
        "12980/130)" % (total_records, total_pages))
    add_rows(recs, "desc", stats)

    # -- DESC pages 2..min(100, totalPages)
    desc_pages = 1
    for page in range(2, min(total_pages, DESC_PAGES_MAX) + 1):
        try:
            recs, _pag = search_page(page, "DESC")
        except RuntimeError as e:
            out("  WARNING: DESC walk stopped at page %d: %s" % (page, e))
            break
        desc_pages = page
        add_rows(recs, "desc", stats)
        time.sleep(args.sleep)
        if len(rows) >= total_records:
            break

    # -- the ASC flip (pages past the 10k ceiling), until covered
    asc_pages = 0
    if len(rows) < total_records:
        out("  ceiling flip: distinct=%d < totalRecords=%d -> ASC walk "
            "from page 1 (the 10k-summaries workaround)"
            % (len(rows), total_records))
        for page in range(1, total_pages + 1):
            try:
                recs, _pag = search_page(page, "ASC")
            except RuntimeError as e:
                out("  WARNING: ASC walk stopped at page %d: %s"
                    % (page, e))
                break
            asc_pages = page
            add_rows(recs, "asc", stats)
            time.sleep(args.sleep)
            if len(rows) >= total_records:
                break
    stats["walk"]["desc_pages"] = desc_pages
    stats["walk"]["asc_pages"] = asc_pages
    stats["walk"]["distinct"] = len(rows)
    covered = len(rows) >= total_records
    stats["walk"]["covered"] = covered
    out("  walk verdict: DESC pages=%d ASC pages=%d distinct=%d "
        "overlap-dups=%d covered=%s (distinct==totalRecords is the "
        "gate, never the page count)"
        % (desc_pages, asc_pages, len(rows),
           stats["walk"].get("overlap", 0), covered))
    if not covered and not args.allow_gap:
        raise SystemExit(
            "coverage gap: distinct=%d < totalRecords=%d with pages "
            "exhausted (ASC walk drained) - the crawl is incomplete; "
            "re-run (resume skips staged) or pass --allow-gap to "
            "proceed with the gap census printed"
            % (len(rows), total_records))
    return rows


def cmd_fetch(args, transport, out=_out):
    """The network crawl -> staged JSONL. Returns the stats dict."""
    t0 = time.perf_counter()
    jsonl = args.jsonl
    parent = os.path.dirname(os.path.abspath(jsonl))
    if parent:
        os.makedirs(parent, exist_ok=True)
    staged, torn = _scan_staged(jsonl)
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out("CTIS fetch jsonl=%s resume: %d staged, torn-tail=%d"
        % (jsonl, len(staged), torn))

    stats = {"walk": {}, "jsonl": jsonl, "staged_before": len(staged),
             "torn": torn}
    rows = _walk_corpus(args, transport, out, stats)

    # -- retrieves
    todo = [ct for ct in rows if ct not in staged]
    stats["todo"] = len(todo)
    fetched = 0
    not_found = 0
    partial = False
    root = api_root(args.search_url)
    with open(jsonl, "ab") as f:
        for ct in todo:
            if args.max and fetched >= args.max:
                partial = True
                break
            status, ctype, raw = transport.get(
                "%s/retrieve/%s" % (root, ct))
            kind, obj, note = classify_body(raw, ctype)
            if kind != "json":
                raise RuntimeError(
                    "retrieve %s is not JSON (%s; the sibling-path "
                    "shell class - aborting loud, resume skips staged)"
                    % (ct, note))
            if not isinstance(obj, dict) or not obj.get("ctNumber"):
                # the 200-with-{} trap: absence of ctNumber is the ONLY
                # not-found signal - recorded, never an error
                not_found += 1
                obj = None
            line = _compact({"ctNumber": ct, "row": rows[ct],
                             "retrieve": obj}) + "\n"
            f.write(line.encode("utf-8"))
            fetched += 1
            time.sleep(args.sleep)
            if fetched % PROGRESS_EVERY == 0:
                el = time.perf_counter() - t0
                done = len(staged) + fetched
                rem = len(rows) - done
                out("  ... %d/%d retrieves, %.1f/s, %.0fs elapsed, "
                    "~%.0fs remaining"
                    % (done, len(rows), fetched / el if el else 0.0,
                       el, rem * ((el / fetched) if fetched else 0.7)))
    stats["retrieved"] = fetched
    stats["not_found"] = not_found
    stats["partial"] = partial
    finished_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    stats["started_utc"] = started_utc
    stats["finished_utc"] = finished_utc

    meta = {"fetch_started_utc": started_utc,
            "fetch_finished_utc": finished_utc,
            "search_url": args.search_url,
            "api_root": root,
            "totalRecords": stats["totalRecords"],
            "totalPages": stats["totalPages"],
            "walk": stats["walk"],
            "staged_before": len(staged),
            "retrieved": fetched, "not_found": not_found,
            "partial": partial, "torn_tail": torn,
            "politeness_sleep_s": args.sleep}
    meta_path = jsonl + ".meta.json"
    tmp = meta_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as mf:
        json.dump(meta, mf, indent=2, sort_keys=True)
    os.replace(tmp, meta_path)

    sha = _sha256_file(jsonl)
    stats["sha256"] = sha
    elapsed = time.perf_counter() - t0
    stats["elapsed"] = elapsed
    size_bytes = os.path.getsize(jsonl)
    out("  fetch stats: staged-before=%d retrieved-this-run=%d "
        "not-found=%d partial=%s" % (len(staged), fetched, not_found,
                                     partial))
    out("  staged jsonl: %s (%d bytes) sha256=%s"
        % (jsonl, size_bytes, sha))
    out("  fetch elapsed %.1fs (walk %d+%d pages, %d retrieves)"
        % (elapsed, stats["walk"]["desc_pages"],
           stats["walk"]["asc_pages"], fetched))
    out("CTIS fetch done")
    return stats


# ----------------------------------------------------------- refresh mode
def _scan_staged_wm(jsonl_path):
    """(index, torn_count): the refresh scan - ctNumber -> the staged
    row's lastUpdated watermark. Same torn-tail and corruption
    contract as _scan_staged (the tail is truncated in place; a
    mid-file parse failure aborts loud)."""
    index, torn = {}, 0
    if not os.path.exists(jsonl_path):
        return index, torn
    offset = 0
    good_offset = 0
    with open(jsonl_path, "rb") as f:
        for raw in f:
            if not raw.endswith(b"\n"):
                torn += 1
                break
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise RuntimeError(
                    "corrupt staged JSONL (mid-file parse failure at "
                    "offset %d, trusted staged file, aborting): %s"
                    % (offset, jsonl_path))
            if (not isinstance(obj, dict)
                    or not isinstance(obj.get("ctNumber"), str)):
                raise RuntimeError(
                    "corrupt staged JSONL line at offset %d (no "
                    "ctNumber, aborting): %s" % (offset, jsonl_path))
            row = obj.get("row")
            wm = ""
            if isinstance(row, dict):
                wm = str(row.get("lastUpdated") or "")
            index[obj["ctNumber"]] = wm
            offset += len(raw)
            good_offset = offset
    if torn:
        with open(jsonl_path, "rb+") as f:
            f.truncate(good_offset)
    return index, torn


def cmd_refresh(args, transport, out=_out):
    """The weekly walk-compare refresh (issue 3): re-walk the corpus,
    diff each row's lastUpdated watermark against the staged line,
    retrieve only NEW + CHANGED trials, then rewrite the staged JSONL
    in place (changed lines replaced, new lines appended) so the file
    keeps its one-line-per-trial shape and the load stays a plain
    full re-run under the skip-unchanged gates. Returns the stats
    dict.

    DESIGN (the enumerator decision, recorded): the walk is the
    change enumerator, NOT the RSS feed - the RSS 7-day feed measured
    exactly 1024 items (the cap coincidence stays open until a week
    reads != 1024), the walk has no cap, needs no second endpoint
    dialect, and catches new trials natively; the lastUpdated DMY
    watermark (proven clean corpus-wide at the Dec 9 full load) is
    the per-row compare. Disappeared trials (staged but absent from
    the walk) are censused + WARNed and KEPT - deletion is a ruling,
    never a silent drop (the pubmed loader's only-SETs doctrine).
    Weekly cost at the measured rates: ~130 walk pages + the changed
    cohort retrieves (~1024/week measured off the RSS window).
    """
    t0 = time.perf_counter()
    jsonl = args.jsonl
    parent = os.path.dirname(os.path.abspath(jsonl))
    if parent:
        os.makedirs(parent, exist_ok=True)
    index, torn = _scan_staged_wm(jsonl)
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out("CTIS refresh jsonl=%s staged: %d torn-tail=%d"
        % (jsonl, len(index), torn))

    stats = {"walk": {}, "jsonl": jsonl, "staged_before": len(index),
             "torn": torn}
    rows = _walk_corpus(args, transport, out, stats)

    new = [ct for ct in rows if ct not in index]
    changed = [ct for ct in rows
               if ct in index
               and str(rows[ct].get("lastUpdated") or "") != index[ct]]
    disappeared = sorted(ct for ct in index if ct not in rows)
    unchanged = len(rows) - len(new) - len(changed)
    stats["new"] = len(new)
    stats["changed"] = len(changed)
    stats["disappeared"] = len(disappeared)
    stats["unchanged"] = unchanged
    out("  refresh census: staged=%d walk=%d new=%d changed=%d "
        "unchanged=%d disappeared=%d"
        % (len(index), len(rows), len(new), len(changed),
           unchanged, len(disappeared)))
    if disappeared:
        out("  WARNING: %d staged trials absent from the walk (KEPT "
            "in the staged corpus; deletion is a ruling, never a "
            "silent drop): %s%s"
            % (len(disappeared), ", ".join(disappeared[:5]),
               " ..." if len(disappeared) > 5 else ""))

    todo = new + changed
    stats["todo"] = len(todo)
    retrieved = 0
    not_found = 0
    partial = False
    root = api_root(args.search_url)
    lines = {}
    for ct in todo:
        if args.max and retrieved >= args.max:
            partial = True
            break
        status, ctype, raw = transport.get(
            "%s/retrieve/%s" % (root, ct))
        kind, obj, note = classify_body(raw, ctype)
        if kind != "json":
            raise RuntimeError(
                "retrieve %s is not JSON (%s; the sibling-path "
                "shell class - aborting loud)"
                % (ct, note))
        if not isinstance(obj, dict) or not obj.get("ctNumber"):
            # the 200-with-{} trap: absence of ctNumber is the ONLY
            # not-found signal - recorded, never an error
            not_found += 1
            obj = None
        lines[ct] = _compact({"ctNumber": ct, "row": rows[ct],
                              "retrieve": obj}) + "\n"
        retrieved += 1
        time.sleep(args.sleep)
        if retrieved % PROGRESS_EVERY == 0:
            el = time.perf_counter() - t0
            out("  ... %d/%d retrieves, %.1f/s, %.0fs elapsed, "
                "~%.0fs remaining"
                % (retrieved, len(todo),
                   retrieved / el if el else 0.0,
                   el, (len(todo) - retrieved)
                   * ((el / retrieved) if retrieved else 0.7)))
    stats["retrieved"] = retrieved
    stats["not_found"] = not_found
    stats["partial"] = partial

    # -- rewrite: changed lines replaced in place, new appended, atomic
    if not os.path.exists(jsonl):
        open(jsonl, "ab").close()
    tmp = jsonl + ".refresh.tmp"
    replaced = copied = appended = 0
    with open(jsonl, "rb") as fin, open(tmp, "wb") as fout:
        for raw in fin:
            # every line ends with \n (the scan truncated a torn tail)
            obj = json.loads(raw.decode("utf-8"))
            ct = obj.get("ctNumber")
            if ct in lines:
                fout.write(lines[ct].encode("utf-8"))
                replaced += 1
            else:
                fout.write(raw)
                copied += 1
        for ct in new:
            if ct in lines:
                fout.write(lines[ct].encode("utf-8"))
                appended += 1
    os.replace(tmp, jsonl)
    stats["replaced"] = replaced
    stats["copied"] = copied
    stats["appended"] = appended
    if partial:
        out("  NOTE: --max capped this refresh at %d of %d retrieves "
            "(partial: the un-retrieved remainder stays staged-old; "
            "the next refresh catches it)"
            % (retrieved, len(todo)))

    finished_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    stats["started_utc"] = started_utc
    stats["finished_utc"] = finished_utc

    meta_old = {}
    if os.path.exists(jsonl + ".meta.json"):
        with open(jsonl + ".meta.json", encoding="utf-8") as mf:
            meta_old = json.load(mf)
    meta = dict(meta_old)
    meta.update({"mode": "refresh",
                 "refresh_started_utc": started_utc,
                 "refresh_finished_utc": finished_utc,
                 "search_url": args.search_url,
                 "api_root": root,
                 "totalRecords": stats["totalRecords"],
                 "totalPages": stats["totalPages"],
                 "walk": stats["walk"],
                 "staged_before": len(index),
                 "refresh_new": len(new),
                 "refresh_changed": len(changed),
                 "refresh_disappeared": len(disappeared),
                 "refresh_retrieved": retrieved,
                 "refresh_not_found": not_found,
                 "partial": partial, "torn_tail": torn,
                 "politeness_sleep_s": args.sleep})
    meta_path = jsonl + ".meta.json"
    tmp = meta_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as mf:
        json.dump(meta, mf, indent=2, sort_keys=True)
    os.replace(tmp, meta_path)

    sha = _sha256_file(jsonl)
    stats["sha256"] = sha
    elapsed = time.perf_counter() - t0
    stats["elapsed"] = elapsed
    size_bytes = os.path.getsize(jsonl)
    out("  refresh stats: staged-before=%d new=%d changed=%d "
        "retrieved=%d not-found=%d partial=%s"
        % (len(index), len(new), len(changed), retrieved, not_found,
           partial))
    out("  staged jsonl: %s (%d bytes) sha256=%s"
        % (jsonl, size_bytes, sha))
    out("  refresh elapsed %.1fs (walk %d+%d pages, %d retrieves)"
        % (elapsed, stats["walk"]["desc_pages"],
           stats["walk"]["asc_pages"], retrieved))
    out("  LIVE EXPECTATIONS to verify: changed+new ~ the RSS window "
        "class (1024/week measured); disappeared ~0; next load is a "
        "plain full re-run under the skip-unchanged gates")
    out("CTIS refresh done")
    return stats


# -------------------------------------------------------------- load mode
def _attr(ydb, ct, name, value, c):
    """Depth-3 attribute leaf; empty skipped+counted, never invented."""
    if not value:
        c["attr_empty"] = c.get("attr_empty", 0) + 1
        return
    w = {"written": 0, "unchanged": 0}
    _write_leaf(ydb, (FAMILY, ct, name), value, w)
    c["attr_written"] = c.get("attr_written", 0) + w["written"]
    c["attr_unchanged"] = c.get("attr_unchanged", 0) + w["unchanged"]


def cmd_load(args, ydb, out=_out):
    """The engine load off the staged JSONL. Returns the census dict."""
    if ydb is None:
        ydb = engine_access.ensure_ydb_env()
    jsonl = args.jsonl
    if not os.path.exists(jsonl):
        raise SystemExit("staged JSONL not found: %s (run fetch first)"
                         % jsonl)
    t0 = time.perf_counter()

    # -- release: --release override, else the sidecar's refresh date
    # (a refresh rewrites the staged corpus, so its date is the
    # version in force; pre-refresh sidecars keep the fetch date)
    release = args.release
    meta = None
    if os.path.exists(jsonl + ".meta.json"):
        with open(jsonl + ".meta.json", encoding="utf-8") as mf:
            meta = json.load(mf)
    if not release and meta:
        release = ((meta.get("refresh_started_utc")
                    or meta.get("fetch_started_utc") or ""))[:10]
    if not DATE_RE.match(release or ""):
        raise SystemExit(
            "no usable release: no --release and %s (the version-in-"
            "force binding requirement aborts; pass --release "
            "YYYY-MM-DD)" % (("sidecar fetch_started_utc %r"
                              % (meta or {}).get("fetch_started_utc"))
                             if meta else "no sidecar"))

    c = {"records": 0, "nodes_written": 0, "nodes_unchanged": 0,
         "attr_written": 0, "attr_unchanged": 0, "attr_empty": 0,
         "row_written": 0, "row_unchanged": 0, "rec_written": 0,
         "rec_unchanged": 0, "split": 0, "chunks": 0,
         "not_found_records": 0}
    rec_keys, addreg, addreg_keysets = {}, {}, {}
    eudra_cls = {}
    dd_composite, dd_samples = 0, []
    dd_overall = {"dmy": 0, "other": 0, "empty": 0}
    lastupd = {"dmy": 0, "other": 0, "empty": 0}
    h = hashlib.sha256()
    line_no = 0
    with open(jsonl, "rb") as f:
        for raw in f:
            if not raw.endswith(b"\n"):
                raise RuntimeError(
                    "torn tail line in staged JSONL (fetch resumes "
                    "truncate this; load is strict and aborts): %s"
                    % jsonl)
            h.update(raw)
            line_no += 1
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as e:
                raise RuntimeError(
                    "unparseable staged line %d (trusted staged file, "
                    "aborting): %s" % (line_no, e))
            if not isinstance(obj, dict):
                raise RuntimeError("staged line %d is not an object "
                                   "(aborting)" % line_no)
            ct = obj.get("ctNumber")
            ct = str(ct) if ct is not None else ""
            if not CTNUM_RE.match(ct):
                raise RuntimeError(
                    "malformed ctNumber %r at line %d (aborting)"
                    % (ct, line_no))
            row = obj.get("row")
            if not isinstance(row, dict):
                raise RuntimeError(
                    "line %d carries no row object (aborting)" % line_no)
            retrieve = obj.get("retrieve")
            if retrieve is not None and not isinstance(retrieve, dict):
                raise RuntimeError(
                    "line %d retrieve is neither object nor null "
                    "(aborting)" % line_no)
            c["records"] += 1

            title = row.get("ctTitle") or row.get("shortTitle") or ""
            if not title:
                raise RuntimeError(
                    "both ctTitle and shortTitle empty for %s (trusted "
                    "source, aborting)" % ct)

            # --- row-level censuses (the first-crawl census) ---
            dd = row.get("decisionDate")
            if dd and not DMY_RE.match(str(dd)):
                dd_composite += 1
                if len(dd_samples) < 2:
                    dd_samples.append(str(dd)[:60])
            ddo = row.get("decisionDateOverall")
            k = ("dmy" if DMY_RE.match(str(ddo)) else
                 "empty" if not ddo else "other")
            dd_overall[k] += 1
            lu = row.get("lastUpdated")
            k = ("dmy" if DMY_RE.match(str(lu)) else
                 "empty" if not lu else "other")
            lastupd[k] += 1

            # --- row leaf ---
            w = {"written": 0, "unchanged": 0}
            _write_instance(ydb, (FAMILY, ct, "row"), row, w)
            c["row_written"] += w["written"]
            c["row_unchanged"] += w["unchanged"]

            # --- attribute leaves ---
            _attr(ydb, ct, "status", _attr_val(row.get("ctStatus")), c)
            _attr(ydb, ct, "phase", _attr_val(row.get("trialPhase")), c)
            _attr(ydb, ct, "asof", _attr_val(row.get("lastUpdated")), c)

            # --- retrieve leaves + the deferred-shape censuses ---
            if retrieve is None:
                c["not_found_records"] += 1
            else:
                for key in sorted(retrieve.keys()):
                    rec_keys[key] = rec_keys.get(key, 0) + 1
                    w2 = {"written": 0, "unchanged": 0}
                    _write_instance(ydb, (FAMILY, ct, "rec", key),
                                    retrieve[key], w2)
                    c["rec_written"] += w2["written"]
                    c["rec_unchanged"] += w2["unchanged"]
                    c["split"] += w2.get("split", 0)
                    c["chunks"] += w2.get("chunks", 0)
                sec = retrieve.get("secondaryIdentifyingNumbers")
                ar = None
                if isinstance(sec, dict):
                    ar = sec.get("additionalRegistries")
                if isinstance(ar, list) and ar:
                    addreg["populated"] = addreg.get("populated", 0) + 1
                    for entry in ar:
                        if isinstance(entry, dict):
                            ks = ",".join(sorted(entry.keys()))
                            addreg_keysets[ks] = \
                                addreg_keysets.get(ks, 0) + 1
                        else:
                            addreg["nondict_entries"] = \
                                addreg.get("nondict_entries", 0) + 1
                else:
                    addreg["empty"] = addreg.get("empty", 0) + 1
                eud = retrieve.get("eudraCtInfo")
                k = ("absent" if eud is None else
                     "false" if eud is False else
                     "dict" if isinstance(eud, dict) else
                     "str" if isinstance(eud, str) else "other")
                eudra_cls[k] = eudra_cls.get(k, 0) + 1

            # --- node LAST (the completion marker) ---
            nw = {"written": 0, "unchanged": 0}
            _write_leaf(ydb, (FAMILY, ct), title, nw)
            c["nodes_written"] += nw["written"]
            c["nodes_unchanged"] += nw["unchanged"]

            if args.max and c["records"] >= args.max:
                break
            if c["records"] % 2500 == 0:
                el = time.perf_counter() - t0
                out("  ... %d records, %.0f/s" % (c["records"],
                                                  c["records"] / el
                                                  if el else 0.0),
                    flush=True)

    sha = h.hexdigest()
    full = not (args.max and c["records"] >= args.max)
    flag = "full" if full else "partial"
    elapsed = time.perf_counter() - t0

    ts = str(int(time.time()))
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, "release"), release)
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, "source"),
                       args.search_url)
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, "jsonl_sha256"), sha)
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, "asof"), ts)
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, "nodes", ts),
        "%s,%d,%d,%d,%s" % (release, c["records"], c["nodes_written"],
                            c["nodes_unchanged"], flag))
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, "attrs", ts),
        "%s,%d,%d,%d,%s" % (release, c["attr_written"],
                            c["attr_unchanged"], c["attr_empty"], flag))
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, "rows", ts),
        "%s,%d,%d,%s" % (release, c["row_written"], c["row_unchanged"],
                         flag))
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, "recs", ts),
        "%s,%d,%d,%d,%d,%s" % (release, c["rec_written"],
                               c["rec_unchanged"], c["split"],
                               c["chunks"], flag))

    out("CTIS load release=%s source=%s" % (release, args.search_url))
    out("  jsonl sha256: %s (%d lines)" % (sha, line_no))
    out("  records=%d (%s) not-found-class=%d"
        % (c["records"], flag, c["not_found_records"]))
    out("  nodes: written=%d unchanged=%d (node presence = trial "
        "complete, the completion-marker contract)"
        % (c["nodes_written"], c["nodes_unchanged"]))
    out("  attrs: written=%d unchanged=%d skipped-empty=%d"
        % (c["attr_written"], c["attr_unchanged"], c["attr_empty"]))
    out("  rows: written=%d unchanged=%d"
        % (c["row_written"], c["row_unchanged"]))
    out("  recs: written=%d unchanged=%d splits=%d chunks=%d"
        % (c["rec_written"], c["rec_unchanged"], c["split"],
           c["chunks"]))
    out("  rec top-key census (%d): %s"
        % (len(rec_keys),
           " ".join("%s=%d" % kv for kv in sorted(rec_keys.items()))))
    out("  additionalRegistries: empty=%d populated=%d (the populated "
        "key-set census, the deferred shape): %s"
        % (addreg.get("empty", 0), addreg.get("populated", 0),
           " ".join("%s=%d" % kv for kv in
                    sorted(addreg_keysets.items()))
           or "none-populated"))
    if addreg.get("nondict_entries"):
        out("  WARNING: nondict additionalRegistries entries=%d "
            "(censused, kept)" % addreg["nondict_entries"])
    out("  eudraCtInfo class census: %s" % " ".join(
        "%s=%d" % kv for kv in sorted(eudra_cls.items())))
    out("  decisionDate census: composite=%d samples=%s; "
        "decisionDateOverall dmy=%d other=%d empty=%d"
        % (dd_composite, dd_samples, dd_overall["dmy"],
           dd_overall["other"], dd_overall["empty"]))
    out("  lastUpdated census: dmy=%d other=%d empty=%d (the per-record "
        "watermark; the refresh design diffs against this)"
        % (lastupd["dmy"], lastupd["other"], lastupd["empty"]))
    if lastupd["other"]:
        out("  WARNING: %d rows carry a non-DMY lastUpdated (kept "
            "as-is, censused, never a gate)" % lastupd["other"])
    out("  ^load(ctis) bookkeeping: 8 nodes at ts=%s" % ts)
    out("  rate: %.0f records/s over %.1fs"
        % (c["records"] / elapsed if elapsed > 0 else 0.0, elapsed))
    out("  LIVE EXPECTATIONS to verify: records=12980 (full); "
        "not-found-class small; rec top-keys incl. "
        "secondaryIdentifyingNumbers; additionalRegistries "
        "empty-common; splits ~0 (the 77KB class)")
    out("CTIS load done")
    return c


# ------------------------------------------------------------------ main
def main(argv=None, transport=None, ydb=None):
    """transport/ydb None means live (the rehearsal seam: both
    injectable, the ctis_probe2/ctgov_loader contracts combined)."""
    ap = argparse.ArgumentParser(
        description="EU CTIS API-crawl baseline (queue item 16 leg 2)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--jsonl", required=True,
                       help="the staging file (fetch appends, load "
                            "reads; resumable)")
        p.add_argument("--search-url", default=DEFAULT_SEARCH_URL,
                       help="the search endpoint (default live; "
                            "rehearsal: a stub)")

    pf = sub.add_parser("fetch", help="the network crawl -> JSONL")
    common(pf)
    pf.add_argument("--sleep", type=float, default=SLEEP_S,
                    help="politeness sleep per request (default %.1fs; "
                         "0 = the measured-latency floor ~2.5h)"
                         % SLEEP_S)
    pf.add_argument("--max", type=int, default=0,
                    help="cap NEW retrieves this run (smoke); 0 = all")
    pf.add_argument("--allow-gap", action="store_true",
                    help="proceed when the walk cannot cover the corpus "
                         "(the gap census prints either way; default "
                         "aborts loud)")

    pr = sub.add_parser("refresh", help="the weekly walk-compare "
                        "refresh (issue 3)")
    common(pr)
    pr.add_argument("--sleep", type=float, default=SLEEP_S,
                    help="politeness sleep per request (default %.1fs)"
                    % SLEEP_S)
    pr.add_argument("--max", type=int, default=0,
                    help="cap retrieves this run (smoke); 0 = all")
    pr.add_argument("--allow-gap", action="store_true",
                    help="proceed when the walk cannot cover the "
                         "corpus (same gate as fetch)")

    pl = sub.add_parser("load", help="the engine load off the JSONL")
    common(pl)
    pl.add_argument("--release", default="",
                    help="release recorded in ^load (default: the "
                         "sidecar's fetch date; required without a "
                         "sidecar)")
    pl.add_argument("--max", type=int, default=0,
                    help="smoke: only the first N records; 0 = all")

    pa = sub.add_parser("all", help="fetch then load in one process")
    common(pa)
    pa.add_argument("--sleep", type=float, default=SLEEP_S)
    pa.add_argument("--max", type=int, default=0)
    pa.add_argument("--allow-gap", action="store_true")
    pa.add_argument("--release", default="")

    args = ap.parse_args(argv)
    if args.cmd == "fetch":
        return cmd_fetch(args, transport if transport is not None
                         else UrllibTransport())
    if args.cmd == "refresh":
        return cmd_refresh(args, transport if transport is not None
                           else UrllibTransport())
    if args.cmd == "load":
        return cmd_load(args, ydb)
    cmd_fetch(args, transport if transport is not None
              else UrllibTransport())
    return cmd_load(args, ydb)


if __name__ == "__main__":
    main()
