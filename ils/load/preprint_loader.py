#!/usr/bin/env python3
r"""preprint_loader.py - bioRxiv/medRxiv preprint baseline: crawl +
refresh + pubs-join + load (queue item 18; the PI rulings of Dec 24
2026; the ctis_baseline crawl-pattern contract adapted to the
api.biorxiv.org dialect).

AUTHORING GROUND TRUTH (all measured off live API bytes Dec 24 2026,
scoping session; NOTHING here is assumed off documentation prose - the
trusted-source-gate doctrine; the real-byte gate is the live run, whose
census lines verify against these recorded expectations):
  DETAILS   GET /details/[server]/[from]/[to]/[cursor]/json (30 rows
            per call, cursor = ROW OFFSET into the window's row set,
            rows include EVERY VERSION - messages carry count (page
            size 30), count_new_papers (distinct), total (rows incl.
            versions; the churn measurement: medRxiv 2026 = 17,480
            new / 21,498 total ~ 23% version churn).
  ROW KEYS  doi, title, authors ("Last, F.; Last, F." semicolon form -
            NOT pubmed convention; matters for the phase-gated
            author-linking era), author_corresponding,
            author_corresponding_institution, date (YYYY-MM-DD),
            version (string digits), type, license, category, jatsxml
            (full-text pointer; the pointer doctrine), abstract
            (NOT loaded - staging-side evidence + jats pointer only,
            the recorded design; presence censused), published ("NA"
            measured as the unpublished sentinel), server.
  PUBS      GET /pubs/[server]/[from]/[to]/[cursor] (100 rows per
            call; the interval filters by PUBLISHED date, measured:
            a 2025-posted preprint published 2026-11-05 appears in
            the 2026-11 window), rows carry the version-of-record
            join keys preprint_doi -> published_doi ->
            published_journal (the two-hop join's first hop; the
            avail marathon's DOI coverage is the substrate).
  DOI       TWO PREFIXES LIVE: classic 10.1101 AND new-style 10.64898
            (measured in the 30d sample) - the sixth gate-class event,
            caught in scoping. The gate is SYNTACTIC (registrant-code
            DOI shape), never a prefix allowlist: per-prefix census
            printed, unknown-but-valid prefixes WARNed and KEPT
            (the rxn_stype lesson: literal drift becomes a census
            fact, never a silent zero).
  CACHED-500 the API sits behind a CDN that CACHES error responses
            per-URL (the decisive experiment, Dec 24 ~02:45 UTC: the
            page .../2019-10-31/90/json answered bare HTTP 500 while
            the SAME page with ?cb=<nonce> answered 200 with the full
            messages+collection in the same minute; a control page
            that had served clean answered bare 500 too). The
            evening's "500 bursts" were CACHED 500s: failures roved
            (whichever page hit a backend blip got its error cached),
            pages recovered for later runs (cache expiry), and no
            patience budget could crack a page (retries kept hitting
            the SAME cached error). THE FIX: every request carries a
            unique cb= nonce - unknown query params are ignored
            (measured: the nonce response envelope is intact). The
            patience schedule stays for GENUINE backend degradation,
            and the abort stays loud.

  EMPTY-200 the SECOND live failure mode (Dec 24 ~15:15 UTC): the
            details endpoint served 200-with-EMPTY-BODY corpus-wide
            (every window, every form, both with and without nonces,
            from two independent vantage points) while the pubs
            endpoint and help pages served clean - a details-specific
            outage wearing a success code. Empty bodies (0 bytes /
            whitespace-only) are TRANSIENT, same patience budget as
            5xx, never an immediate abort; NON-EMPTY non-JSON (the
            HTML shell class) stays an immediate abort (a shape
            change). The deep tail stretches to 30-min waits
            (~1.6h total patience) so an hours-class outage is
            waited out UNATTENDED - a baseline marathon survives the
            source's bad days without dying.

PI RULINGS (Dec 24 2026, recorded in the queue):
  1. PLATFORM NODE, NOT SERIAL: the server is a dimension leaf on
     the preprint entity; published_journal is join evidence, never
     an engine serial.
  2. SCOPE: medRxiv + full bioRxiv, both baselines, per-server
     staging; weekly refresh in the Tuesday neighborhood (the
     cron/coverage-ledger wiring rides the next 74-refresh touch).
  3. VERSIONS: LATEST ONLY in the engine; the staged jsonl retains
     EVERY version row (staging-side evidence, the choice revisitable
     without refetching).

THE MODES (the ctis staged-file discipline; the API ships no bulk
file, so the crawl plays the acquisition role):
  crawl     the baseline: month-window walk per server from
            SERVER_START to now; each window pages by cursor until
            the window's total is covered (rows seen >= total; the
            gate is the reconcile, never the page count). Staging
            appends one line per DETAILS ROW: {"server","doi",
            "version","row"} - resume scans the (doi,version) set,
            skips staged rows, truncates a torn tail line (crash
            residue) and counts it; a mid-file parse failure is
            corruption and aborts loud. Politeness --sleep per page.
  refresh   the weekly leg: re-walk the trailing --days window
            (default 21, generous overlap for late-arriving
            versions and the 7-day cadence) as ONE window, append
            rows not already staged (server,doi,version) - additive,
            never rewrites; prints the new-doi/new-version census.
            The load's version gate upserts canonical rows.
  pubs      the published-join crawl: month-window walk over
            PUBLISHED dates, one staging line per preprint_doi
            {"preprint_doi","pub"}; duplicate preprint_dois within
            the walk are counted and the FIRST kept (the published
            date is one fixed event).
  load      the engine load, OFFLINE off the staged files. THE
            ENGINE IS THE VERSION STATE: for each row, the stored
            ^entity("preprint",doi,"ver") leaf is compared against
            the incoming version; incoming > stored rewrites the
            node's leaves under skip-unchanged gates, else skip -
            flat memory at any corpus scale, resumable,
            refresh-native, and the latest-version-wins rule needs
            no corpus-wide dict. Odd (non-digit) version values are
            censused odd, WARNed, and WRITTEN (never silent).

THE LOAD CONTRACT (per-registry family "preprint" - the platform-node
ruling: server is a LEAF, not a keying dimension; zero new plumbing,
every write inside the ilszce1-6 ^entity trigger contract, the sync
daemon skips the unknown family by design):
  ^entity("preprint", <doi>) = title (written LAST as the completion
                              marker - node presence = record complete)
  ^entity("preprint", <doi>, "server") = server
  ^entity("preprint", <doi>, "cat")   = category
  ^entity("preprint", <doi>, "asof")  = row date (the loaded
                              version's own date)
  ^entity("preprint", <doi>, "ver")   = version (the latest-version
                              gate reads THIS)
  ^entity("preprint", <doi>, "type")  = type
  ^entity("preprint", <doi>, "lic")   = license
  ^entity("preprint", <doi>, "pub")   = published flag ("NA" measured
                              as the unpublished sentinel: skipped +
                              counted, never invented)
  ^entity("preprint", <doi>, "jats") = jatsxml URL (pointer doctrine)
  ^entity("preprint", <doi>, "authors") = the authors string verbatim
                              (evidence for the phase-gated linking
                              era; NOT decomposed here)
  ^entity("preprint", <doi>, "corr")    = author_corresponding
  ^entity("preprint", <doi>, "corr_inst") = institution
  ABSTRACTS are NOT loaded (the recorded design): presence censused,
  staging retains the bytes, the jats pointer is the engine's link.
  PUBS JOIN (when the pubs staging exists): ^entity("preprint", <doi>,
  "published", <published_doi>) = the pub row's compact JSON (the
  two-hop join leaf; published_doi is addressable as a subscript).
  Pubs rows whose preprint_doi has no details node are counted +
  WARNed + KEPT (the rxn xwalk precedent - the crawl will cover them).
  BOOKKEEPING: ^load("preprint", <server>, release/source/
  jsonl_sha256/pubs_sha256/asof) + ts-keyed census nodes (per-server
  sub-namespace; the coverage-ledger label rides the next
  74-refresh touch, reconciled against the ledger's walk there).

Failure posture: one-shot trusted tool, LOUD failures (nonzero exit,
full traceback; malformed DOI, corrupt staging, a 500 budget
exhausted, non-JSON body, missing release all abort). Re-runs are
cheap and safe: crawl/refresh skip staged rows; load's every leaf
write is skip-unchanged and the version gate makes re-runs no-ops.
"""
import argparse
import calendar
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

DEFAULT_API = "https://api.biorxiv.org"
USER_AGENT = ("meshgraph-ils-preprint-loader/1.0 "
              "(research use; bibliographic metadata only)")
FAMILY = "preprint"
ENTITY_GLOBAL = "^entity"
LOAD_GLOBAL = "^load"
DETAILS_PAGE = 30      # measured live (scoping, Dec 24 2026)
PUBS_PAGE = 100        # measured live (the help page + the week probe)
SERVERS = ("medrxiv", "biorxiv")
SERVER_START = {"medrxiv": (2019, 6),   # first posts June 2019
                "biorxiv": (2013, 11)}  # first posts Nov 2013
SLEEP_S = 0.3
TIMEOUT_S = 30
RETRY_ATTEMPTS = 6      # transport: read-timeouts/resets (ctis lesson)
RETRY_BACKOFF_S = 2.0   # growing backoff 2,4,8,16,32s
HTTP_5XX_BUDGET = 8     # page-level: the measured burst class outlasts
                        # a 30s budget (three crawl deaths on three
                        # different pages Dec 24, each passing 5)
HTTP_5XX_WAITS = (5.0, 15.0, 45.0, 135.0, 300.0, 600.0, 1800.0,
                 1800.0)  # patience schedule: wait bursts AND outages
                          # out (the empty-200 class measured ~15:15
                          # UTC Dec 24; the 30-min tail = ~1.6h total
                          # patience, unattended outage survival)
PROGRESS_EVERY = 50

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
KNOWN_PREFIXES = ("10.1101", "10.64898")  # census anchors, never gates
VER_RE = re.compile(r"^\d+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _out(s, flush=True):
    """Journal-honest print (the ctis full-fetch buffering lesson)."""
    print(s, flush=flush)


# ------------------------------------------------------------- transport
def _request(method, url, body=None, attempts=RETRY_ATTEMPTS):
    """One HTTP request; returns (status, ctype, raw). HTTP error
    statuses are RETURNED, never raised at this layer - the page
    caller classifies them (5xx = the measured transient class with
    its own budget; 4xx = a shape change, aborts loud). TRANSIENT
    transport failures (read timeouts, resets) get the growing-backoff
    budget, and the abort STAYS LOUD when exhausted (the staged-scan
    resume does the recovery, never a quiet skip)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    last_exc = None
    for i in range(attempts):
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Accept": "application/json",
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
    get shape - the ctis_probe2 contract)."""

    def get(self, url):
        return _request("GET", url)


def _api_json(api, path, transport, out=_out):
    """One API page as (obj, note). Classifies the body (the status
    code is never trusted); 5xx responses get the page-level retry
    budget (the measured transient-500 class: three valid ranges
    failed once each during scoping, succeeded on retry); 4xx and
    non-JSON bodies abort loud - they are shape changes, not
    transients."""
    url = api.rstrip("/") + path
    # CACHE-BUSTER: a unique nonce on EVERY request - a cached error
    # is never re-served (the CDN-cached-500 class, measured live:
    # bare 500 + nonce 200 on the same page, the same minute)
    url += ("&" if "?" in url else "?") + "cb=%d" % time.time_ns()
    last = None
    for i in range(HTTP_5XX_BUDGET):
        status, ctype, raw = transport.get(url)
        head = raw[:200].lstrip().lower()
        if (b"<!doctype html" in head or b"<html" in head
                or "text/html" in (ctype or "")):
            raise RuntimeError(
                "HTML body at %s (the shell class; a shape change, "
                "aborting loud)" % url)
        if 500 <= status < 600:
            last = "HTTP %d" % status
            if i + 1 < HTTP_5XX_BUDGET:
                # the patience schedule: a throttled server is waited
                # out, never hammered (2-4s retries keep the burst
                # hot - the Dec 24 three-death lesson)
                time.sleep(HTTP_5XX_WAITS[i])
                continue
            raise RuntimeError(
                "transient-5xx budget exhausted at %s (%s over %d "
                "attempts; the measured class retries clean - a "
                "persistent 5xx is a source change, aborting loud)"
                % (url, last, HTTP_5XX_BUDGET))
        if status >= 400:
            raise RuntimeError(
                "HTTP %d at %s (a 4xx is a shape change, aborting "
                "loud)" % (status, url))
        if not raw.strip():
            # EMPTY-200: the second live failure mode (measured Dec 24
            # ~15:15 UTC: details endpoint corpus-wide empty while
            # pubs served clean) - TRANSIENT, same budget as 5xx, the
            # patience tail waits the outage out; never a silent pass
            # (an empty page would read as a zero-total window)
            last = "EMPTY BODY (HTTP %d, 0 bytes)" % status
            if i + 1 < HTTP_5XX_BUDGET:
                time.sleep(HTTP_5XX_WAITS[i])
                continue
            raise RuntimeError(
                "empty-body budget exhausted at %s (%s over %d "
                "attempts; the endpoint-outage class - re-run when "
                "the source recovers, the resume skips staged)"
                % (url, last, HTTP_5XX_BUDGET))
        try:
            return json.loads(raw.decode("utf-8")), "json"
        except (ValueError, UnicodeDecodeError):
            raise RuntimeError(
                "non-JSON body at %s (%d bytes): %r"
                % (url, len(raw), raw[:120]))
    raise RuntimeError("unreachable (5xx loop) at %s (%s)" % (url, last))


# ------------------------------------------------- crawl window helpers
def _month_iter(start_ym, end_ym):
    """(from, to) date pairs, first-of-month to last-of-month,
    inclusive; the walk month by month."""
    y, m = start_ym
    ey, em = end_ym
    while (y, m) <= (ey, em):
        last = calendar.monthrange(y, m)[1]
        yield ("%04d-%02d-01" % (y, m), "%04d-%02d-%02d" % (y, m, last))
        m += 1
        if m > 12:
            m = 1
            y += 1


def _today_ym():
    t = time.gmtime()
    return (t.tm_year, t.tm_mon)


def _date_days_ago(days):
    return time.strftime("%Y-%m-%d",
                         time.gmtime(time.time() - days * 86400))


def _doi_prefix(doi):
    return doi.split("/", 1)[0]


def _valid_doi(v):
    return isinstance(v, str) and bool(DOI_RE.match(v))


def _valid_row(r):
    return isinstance(r, dict) and _valid_doi(r.get("doi"))


# -------------------------------------------------------- staging scans
def _scan_staged_rows(jsonl_path):
    """(staged_set, torn): the (doi,version) resume scan. A torn TAIL
    line (crash residue, no trailing newline) is truncated and
    counted; a mid-file parse failure is corruption and aborts loud
    (the ctis contract)."""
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
            if not _valid_row(obj.get("row")):
                raise RuntimeError(
                    "corrupt staged JSONL line at offset %d (no "
                    "valid doi in row, aborting): %s"
                    % (offset, jsonl_path))
            staged.add((obj["row"]["doi"], str(obj.get("version") or "")))
            offset += len(raw)
            good_offset = offset
    if torn:
        with open(jsonl_path, "rb+") as f:
            f.truncate(good_offset)
    return staged, torn


def _scan_staged_pubs(jsonl_path):
    """(doi_set, torn): the pubs resume scan (keyed by preprint_doi;
    same torn-tail and corruption contract)."""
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
                    "corrupt pubs JSONL (mid-file parse failure at "
                    "offset %d, aborting): %s" % (offset, jsonl_path))
            if not _valid_doi(obj.get("preprint_doi")):
                raise RuntimeError(
                    "corrupt pubs line at offset %d (no valid "
                    "preprint_doi, aborting): %s"
                    % (offset, jsonl_path))
            staged.add(obj["preprint_doi"])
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


def _compact(val):
    return json.dumps(val, ensure_ascii=False, separators=(",", ":"))


def _write_meta(path, meta):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as mf:
        json.dump(meta, mf, indent=2, sort_keys=True)
    os.replace(tmp, path)


# ---------------------------------------------------------- crawl mode
def _walk_details_window(api, server, transport, d_from, d_to, out=_out):
    """One window's rows: pages by cursor until the window total is
    covered. Returns (rows, total, pages). The gate is the reconcile
    (rows seen >= total), never the page count; a zero-total window
    costs one request."""
    rows = []
    total = None
    cursor = 0
    pages = 0
    while True:
        obj, _ = _api_json(
            api, "/details/%s/%s/%s/%d/json" % (server, d_from, d_to,
                                                cursor), transport)
        if not isinstance(obj, dict):
            raise RuntimeError(
                "details window %s..%s cursor %d is not an object "
                "(shape change, aborting)" % (d_from, d_to, cursor))
        msgs = obj.get("messages")
        msgs = msgs[0] if (isinstance(msgs, list) and msgs) else msgs
        if not isinstance(msgs, dict):
            raise RuntimeError(
                "details window %s..%s cursor %d carries no messages "
                "(shape change, aborting)" % (d_from, d_to, cursor))
        coll = obj.get("collection")
        if not isinstance(coll, list):
            raise RuntimeError(
                "details window %s..%s cursor %d carries no "
                "collection (shape change, aborting)"
                % (d_from, d_to, cursor))
        try:
            total = int(msgs.get("total"))
        except (TypeError, ValueError):
            raise RuntimeError(
                "details window %s..%s messages.total is not an int "
                "(%r; shape change, aborting)"
                % (d_from, d_to, msgs.get("total")))
        pages += 1
        # ingest hygiene (the old-portal dirty-fields class, measured
        # live Dec 24 2026, biorxiv details window 2018-10: doi
        # '10.1101/451500 ' trailing space fails the charset gate on
        # a VALID doi). Trim at the boundary - crawl and refresh both
        # pass through here.
        for r in coll:
            if isinstance(r, dict) and isinstance(r.get("doi"), str):
                r["doi"] = r["doi"].strip()
        rows.extend(coll)
        cursor += len(coll)
        if not coll or cursor >= total:
            break
    return rows, total, pages


def _walk_pubs_window(api, server, transport, d_from, d_to, out=_out):
    """One pubs window's rows (published-date interval; 100/call).
    Returns (rows, total, pages) - same cursor/reconcile contract."""
    rows = []
    total = None
    cursor = 0
    pages = 0
    while True:
        obj, _ = _api_json(
            api, "/pubs/%s/%s/%s/%d" % (server, d_from, d_to, cursor),
            transport)
        if not isinstance(obj, dict):
            raise RuntimeError(
                "pubs window %s..%s cursor %d is not an object "
                "(shape change, aborting)" % (d_from, d_to, cursor))
        msgs = obj.get("messages")
        msgs = msgs[0] if (isinstance(msgs, list) and msgs) else msgs
        if not isinstance(msgs, dict):
            raise RuntimeError(
                "pubs window %s..%s cursor %d carries no messages "
                "(shape change, aborting)" % (d_from, d_to, cursor))
        coll = obj.get("collection")
        if not isinstance(coll, list):
            raise RuntimeError(
                "pubs window %s..%s cursor %d carries no collection "
                "(shape change, aborting)" % (d_from, d_to, cursor))
        # The pubs no-articles dialect (measured live off real bytes
        # Dec 24 2026, the ninth gate-class event): a zero-pubs window
        # answers {"messages": [{"status": "no articles found for
        # <from> <to>"}], "collection": []} - NO total field. That is
        # an honest zero-total window, not a shape change: log it and
        # return. The gate stays loud for every other missing-total
        # form (the discriminator is the measured status string).
        if msgs.get("total") is None and not coll:
            status = msgs.get("status")
            if isinstance(status, str) and "no articles" in status:
                out("  pubs window %s..%s: no published articles "
                    "(api empty-window dialect, measured Dec 24) - "
                    "zero-total window" % (d_from, d_to))
                return rows, 0, pages + 1
        try:
            total = int(msgs.get("total"))
        except (TypeError, ValueError):
            raise RuntimeError(
                "pubs window %s..%s messages.total is not an int (%r; "
                "shape change, aborting)"
                % (d_from, d_to, msgs.get("total")))
        pages += 1
        # same hygiene, same class (the preprint_doi field carries
        # the same old-portal dirt through the same charset gate;
        # the abort would be identical).
        for r in coll:
            if isinstance(r, dict) and isinstance(
                    r.get("preprint_doi"), str):
                r["preprint_doi"] = r["preprint_doi"].strip()
        rows.extend(coll)
        cursor += len(coll)
        if not coll or cursor >= total:
            break
    return rows, total, pages


def cmd_crawl(args, transport, out=_out):
    """The baseline month-window crawl -> staged JSONL (one line per
    DETAILS ROW, every version retained staging-side). Returns the
    stats dict."""
    t0 = time.perf_counter()
    if args.server not in SERVERS:
        raise SystemExit("server must be one of %s" % (SERVERS,))
    data_dir = args.data_dir
    os.makedirs(data_dir, exist_ok=True)
    jsonl = os.path.join(data_dir, "%s.jsonl" % args.server)
    staged, torn = _scan_staged_rows(jsonl)
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out("preprint crawl server=%s jsonl=%s resume: %d (doi,version) "
        "staged, torn-tail=%d" % (args.server, jsonl, len(staged), torn))

    if bool(args.from_date) != bool(args.to_date):
        raise SystemExit("--from-date and --to-date come together "
                          "(both YYYY-MM-DD) or neither")
    if args.from_date or args.to_date:
        start_ym = (int(args.from_date[:4]), int(args.from_date[5:7]))
        end_ym = (int(args.to_date[:4]), int(args.to_date[5:7]))
    else:
        start_ym = SERVER_START[args.server]
        end_ym = _today_ym()

    stats = {"server": args.server, "jsonl": jsonl,
             "staged_before": len(staged), "torn": torn,
             "windows": 0, "pages": 0, "rows_seen": 0,
             "rows_appended": 0, "windows_with_gap": 0}
    odd_ver = 0
    prefix_census = {}
    appended = 0
    partial = False
    with open(jsonl, "ab") as f:
        for d_from, d_to in _month_iter(start_ym, end_ym):
            if args.max and appended >= args.max:
                partial = True
                break
            rows, total, pages = _walk_details_window(
                args.api, args.server, transport, d_from, d_to, out)
            stats["windows"] += 1
            stats["pages"] += pages
            stats["rows_seen"] += len(rows)
            for r in rows:
                if not _valid_row(r):
                    raise RuntimeError(
                        "malformed details row in window %s..%s (no "
                        "valid doi, trusted source, aborting): %r"
                        % (d_from, d_to, r))
                doi = r["doi"]
                prefix_census[_doi_prefix(doi)] = \
                    prefix_census.get(_doi_prefix(doi), 0) + 1
                ver = str(r.get("version") or "")
                if not VER_RE.match(ver):
                    odd_ver += 1
                if (doi, ver) in staged:
                    continue
                if args.max and appended >= args.max:
                    partial = True
                    break
                f.write(_compact({"server": args.server, "doi": doi,
                                  "version": ver,
                                  "row": r}).encode("utf-8") + b"\n")
                staged.add((doi, ver))
                appended += 1
            if len(rows) < total:
                # printed, never silent (the reconcile gate is the
                # caller's judgment; --allow-gap proceeds with the
                # census honest)
                stats["windows_with_gap"] += 1
                out("  NOTE: window %s..%s saw %d rows < total=%d "
                    "(gap censused%s)"
                    % (d_from, d_to, len(rows), total,
                       "" if args.allow_gap else "; aborting"))
                if not args.allow_gap:
                    raise SystemExit(
                        "window coverage gap %s..%s (%d < %d) - re-run "
                        "(resume skips staged) or --allow-gap"
                        % (d_from, d_to, len(rows), total))
            time.sleep(args.sleep)
            if stats["windows"] % 6 == 0:
                el = time.perf_counter() - t0
                out("  ... %d months, %d pages, %d rows this run, "
                    "%.0fs elapsed" % (stats["windows"], stats["pages"],
                                       appended, el))

    stats["rows_appended"] = appended
    stats["partial"] = partial
    stats["odd_version_rows"] = odd_ver
    stats["prefix_census"] = dict(sorted(prefix_census.items()))
    stats["started_utc"] = started_utc
    stats["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                          time.gmtime())
    _write_meta(jsonl + ".meta.json", {
        "mode": "crawl", "server": args.server,
        "crawl_started_utc": started_utc,
        "crawl_finished_utc": stats["finished_utc"],
        "api": args.api, "stats": stats,
        "politeness_sleep_s": args.sleep})
    sha = _sha256_file(jsonl)
    stats["sha256"] = sha
    stats["elapsed"] = time.perf_counter() - t0
    out("  crawl stats: windows=%d pages=%d rows-seen=%d "
        "appended-this-run=%d odd-version-rows=%d partial=%s"
        % (stats["windows"], stats["pages"], stats["rows_seen"],
           appended, odd_ver, partial))
    out("  doi prefix census (the 10.64898 lesson; unknown prefixes "
        "are WARNed kept, never dropped): %s"
        % " ".join("%s=%d" % kv for kv in stats["prefix_census"].items()))
    for p in stats["prefix_census"]:
        if p not in KNOWN_PREFIXES:
            out("  WARNING: prefix %s outside the known set %s "
                "(censused, KEPT - the gate is syntactic, never an "
                "allowlist)" % (p, KNOWN_PREFIXES))
    out("  staged jsonl: %s (%d bytes) sha256=%s"
        % (jsonl, os.path.getsize(jsonl), sha))
    out("preprint crawl done")
    return stats


# -------------------------------------------------------- refresh mode
def cmd_refresh(args, transport, out=_out):
    """The weekly leg: re-walk the trailing --days window as ONE
    window, append rows not already staged (additive; never
    rewrites). The load's version gate upserts canonical rows. The
    overlap is deliberate: versions can carry dates inside the window
    and late-arriving rows land regardless - the (doi,version) set is
    the idempotence key, so overlap costs nothing but requests."""
    t0 = time.perf_counter()
    if args.server not in SERVERS:
        raise SystemExit("server must be one of %s" % (SERVERS,))
    data_dir = args.data_dir
    os.makedirs(data_dir, exist_ok=True)
    jsonl = os.path.join(data_dir, "%s.jsonl" % args.server)
    staged, torn = _scan_staged_rows(jsonl)
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    d_from = _date_days_ago(args.days)
    d_to = time.strftime("%Y-%m-%d", time.gmtime())
    out("preprint refresh server=%s window=%s..%s staged=%d torn=%d"
        % (args.server, d_from, d_to, len(staged), torn))

    rows, total, pages = _walk_details_window(
        args.api, args.server, transport, d_from, d_to, out)
    staged_dois_before = {d for (d, _v) in staged}
    stats = {"server": args.server, "jsonl": jsonl,
             "staged_before": len(staged), "torn": torn,
             "window": [d_from, d_to], "pages": pages,
             "rows_seen": len(rows), "window_total": total}
    appended = 0
    new_dois = set()
    with open(jsonl, "ab") as f:
        for r in rows:
            if not _valid_row(r):
                raise RuntimeError(
                    "malformed details row in refresh window (no "
                    "valid doi, trusted source, aborting): %r" % (r,))
            doi = r["doi"]
            ver = str(r.get("version") or "")
            if (doi, ver) in staged:
                continue
            if args.max and appended >= args.max:
                stats["partial"] = True
                break
            f.write(_compact({"server": args.server, "doi": doi,
                              "version": ver,
                              "row": r}).encode("utf-8") + b"\n")
            staged.add((doi, ver))
            appended += 1
            if doi not in staged_dois_before:
                new_dois.add(doi)
    # new-doi census: distinct DOIs appended this run whose ANY
    # version was not staged before (new preprints vs new versions)
    stats["rows_appended"] = appended
    stats["new_dois"] = len(new_dois)
    stats["new_versions"] = appended - len(new_dois)
    stats["partial"] = stats.get("partial", False)
    stats["started_utc"] = started_utc
    stats["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                          time.gmtime())
    _write_meta(jsonl + ".meta.json", {
        "mode": "refresh", "server": args.server,
        "refresh_started_utc": started_utc,
        "refresh_finished_utc": stats["finished_utc"],
        "api": args.api, "stats": stats,
        "politeness_sleep_s": args.sleep})
    sha = _sha256_file(jsonl)
    stats["sha256"] = sha
    stats["elapsed"] = time.perf_counter() - t0
    out("  refresh stats: window=%s..%s pages=%d rows-seen=%d "
        "appended=%d partial=%s"
        % (d_from, d_to, pages, len(rows), appended,
           stats["partial"]))
    out("  staged jsonl: %s (%d bytes) sha256=%s"
        % (jsonl, os.path.getsize(jsonl), sha))
    out("  LIVE EXPECTATIONS: appended ~ the weekly volume class "
        "(medRxiv ~400/week measured shape); next load is a plain "
        "re-run (the version gate upserts)")
    out("preprint refresh done")
    return stats


# ----------------------------------------------------------- pubs mode
def cmd_pubs(args, transport, out=_out):
    """The published-join crawl: month windows over PUBLISHED dates
    (the interval semantics measured live), one staging line per
    preprint_doi. Duplicate preprint_dois within the walk are counted
    and the FIRST kept (the published date is one fixed event)."""
    t0 = time.perf_counter()
    if args.server not in SERVERS:
        raise SystemExit("server must be one of %s" % (SERVERS,))
    data_dir = args.data_dir
    os.makedirs(data_dir, exist_ok=True)
    jsonl = os.path.join(data_dir, "%s.pubs.jsonl" % args.server)
    staged, torn = _scan_staged_pubs(jsonl)
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out("preprint pubs server=%s jsonl=%s resume: %d preprint_dois "
        "staged, torn-tail=%d" % (args.server, jsonl, len(staged), torn))

    start_ym = SERVER_START[args.server]
    end_ym = _today_ym()
    stats = {"server": args.server, "jsonl": jsonl,
             "staged_before": len(staged), "torn": torn,
             "windows": 0, "pages": 0, "rows_seen": 0,
             "appended": 0, "dup_first_kept": 0}
    appended = 0
    with open(jsonl, "ab") as f:
        for d_from, d_to in _month_iter(start_ym, end_ym):
            rows, total, pages = _walk_pubs_window(
                args.api, args.server, transport, d_from, d_to, out)
            stats["windows"] += 1
            stats["pages"] += pages
            stats["rows_seen"] += len(rows)
            for r in rows:
                if not isinstance(r, dict) \
                        or not _valid_doi(r.get("preprint_doi")):
                    raise RuntimeError(
                        "malformed pubs row in window %s..%s (no "
                        "valid preprint_doi, aborting): %r"
                        % (d_from, d_to, r))
                pd = r["preprint_doi"]
                if pd in staged:
                    stats["dup_first_kept"] += 1
                    continue
                if args.max and appended >= args.max:
                    stats["partial"] = True
                    break
                f.write(_compact({"preprint_doi": pd,
                                  "pub": r}).encode("utf-8") + b"\n")
                staged.add(pd)
                appended += 1
            time.sleep(args.sleep)
    stats["appended"] = appended
    stats["partial"] = stats.get("partial", False)
    stats["started_utc"] = started_utc
    stats["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                          time.gmtime())
    _write_meta(jsonl + ".meta.json", {
        "mode": "pubs", "server": args.server,
        "pubs_started_utc": started_utc,
        "pubs_finished_utc": stats["finished_utc"],
        "api": args.api, "stats": stats,
        "politeness_sleep_s": args.sleep})
    sha = _sha256_file(jsonl)
    stats["sha256"] = sha
    stats["elapsed"] = time.perf_counter() - t0
    out("  pubs stats: windows=%d pages=%d rows-seen=%d appended=%d "
        "dup-first-kept=%d partial=%s"
        % (stats["windows"], stats["pages"], stats["rows_seen"],
           appended, stats["dup_first_kept"], stats["partial"]))
    out("  staged pubs jsonl: %s (%d bytes) sha256=%s"
        % (jsonl, os.path.getsize(jsonl), sha))
    out("preprint pubs done")
    return stats


# ----------------------------------------------------------- load mode
def _write_leaf(ydb, subs, value, counters):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs (the
    ctgov/rxn contract)."""
    cur = engine_access.yget(ydb, ENTITY_GLOBAL, subs)
    if cur != value:
        engine_access.yset(ydb, ENTITY_GLOBAL, subs, value)
        counters["written"] = counters.get("written", 0) + 1
        return True
    counters["unchanged"] = counters.get("unchanged", 0) + 1
    return False


def _ver_int(v):
    """(ok, n): digits-only versions compare numerically; anything
    else is the odd class (WARNed + written, never silent)."""
    if isinstance(v, str) and VER_RE.match(v):
        return True, int(v)
    return False, None


def cmd_load(args, ydb, out=_out):
    """The engine load off the staged files. THE ENGINE IS THE
    VERSION STATE: ^entity("preprint",doi,"ver") holds the loaded
    version; incoming version > stored rewrites the leaf set (under
    skip-unchanged gates), else skip. Flat memory at any scale. The
    pubs staging (if present) contributes the join leaves. Returns
    the census dict."""
    if ydb is None:
        ydb = engine_access.ensure_ydb_env()
    if args.server not in SERVERS:
        raise SystemExit("server must be one of %s" % (SERVERS,))
    data_dir = args.data_dir
    jsonl = os.path.join(data_dir, "%s.jsonl" % args.server)
    if not os.path.exists(jsonl):
        raise SystemExit("staged JSONL not found: %s (run crawl "
                          "first)" % jsonl)
    pubs_jsonl = os.path.join(data_dir, "%s.pubs.jsonl" % args.server)

    # -- release: --release override, else the sidecar's refresh date,
    # else the crawl date (the version-in-force contract)
    release = args.release
    meta = None
    if os.path.exists(jsonl + ".meta.json"):
        with open(jsonl + ".meta.json", encoding="utf-8") as mf:
            meta = json.load(mf)
    if not release and meta:
        release = ((meta.get("refresh_started_utc")
                    or meta.get("crawl_started_utc") or ""))[:10]
    if not DATE_RE.match(release or ""):
        raise SystemExit(
            "no usable release: no --release and no sidecar crawl/"
            "refresh date (the version-in-force binding requirement "
            "aborts; pass --release YYYY-MM-DD)")

    t0 = time.perf_counter()
    c = {"records": 0, "rows_considered": 0, "nodes_written": 0,
         "nodes_unchanged": 0, "leaf_written": 0, "leaf_unchanged": 0,
         "leaf_empty": 0, "ver_upserts": 0, "ver_skipped_lower": 0,
         "ver_skipped_equal": 0, "ver_odd": 0,
         "abstract_present": 0, "pub_na": 0,
         "pubs_join_written": 0, "pubs_join_unchanged": 0,
         "pubs_orphan_kept": 0}
    prefix_census = {}
    h = hashlib.sha256()
    line_no = 0

    with open(jsonl, "rb") as f:
        for raw in f:
            if not raw.endswith(b"\n"):
                raise RuntimeError(
                    "torn tail line in staged JSONL (crawl resumes "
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
            row = obj.get("row")
            if not _valid_row(row):
                raise RuntimeError(
                    "staged line %d carries no valid doi (aborting)"
                    % line_no)
            if args.server_check and obj.get("server") != args.server:
                raise RuntimeError(
                    "staged line %d carries server %r in a %s staging "
                    "file (aborting)" % (line_no, obj.get("server"),
                                         args.server))
            c["rows_considered"] += 1
            doi = row["doi"]
            prefix_census[_doi_prefix(doi)] = \
                prefix_census.get(_doi_prefix(doi), 0) + 1

            ver = str(row.get("version") or "")
            ok, vin = _ver_int(ver)
            if not ok:
                c["ver_odd"] += 1
            stored = engine_access.yget(ydb, ENTITY_GLOBAL,
                                        (FAMILY, doi, "ver"))
            if stored is None:
                newer = True          # first sight: write
            else:
                sok, sin = _ver_int(stored)
                if ok and sok:
                    if vin > sin:
                        newer = True
                        c["ver_upserts"] += 1
                    elif vin == sin:
                        newer = False
                        c["ver_skipped_equal"] += 1
                    else:
                        newer = False
                        c["ver_skipped_lower"] += 1
                else:
                    # incomparable (odd stored): write + odd census
                    newer = True
                    c["ver_odd"] += 1
            if not newer:
                continue
            c["records"] += 1
            title = row.get("title") or ""
            if not title:
                raise RuntimeError(
                    "empty title for %s (trusted source, aborting)"
                    % doi)

            def leaf(name, value):
                if not value:
                    c["leaf_empty"] += 1
                    return
                w = {"written": 0, "unchanged": 0}
                _write_leaf(ydb, (FAMILY, doi, name), value, w)
                c["leaf_written"] += w["written"]
                c["leaf_unchanged"] += w["unchanged"]

            leaf("server", args.server)
            leaf("cat", row.get("category") or "")
            leaf("asof", row.get("date") or "")
            leaf("ver", ver)
            leaf("type", row.get("type") or "")
            leaf("lic", row.get("license") or "")
            pub = row.get("published")
            if pub is None or str(pub) == "NA":
                # the measured unpublished sentinel: skipped+counted,
                # never invented
                c["pub_na"] += 1
            else:
                leaf("pub", str(pub))
            leaf("jats", row.get("jatsxml") or "")
            leaf("authors", row.get("authors") or "")
            leaf("corr", row.get("author_corresponding") or "")
            leaf("corr_inst", row.get("author_corresponding_institution")
                 or "")
            if row.get("abstract"):
                c["abstract_present"] += 1
            # node LAST (the completion marker)
            nw = {"written": 0, "unchanged": 0}
            _write_leaf(ydb, (FAMILY, doi), title, nw)
            c["nodes_written"] += nw["written"]
            c["nodes_unchanged"] += nw["unchanged"]

            if args.max and c["records"] >= args.max:
                break
            if c["records"] % 5000 == 0:
                el = time.perf_counter() - t0
                out("  ... %d records, %.0f/s"
                    % (c["records"], c["records"] / el if el else 0.0))

    sha = h.hexdigest()
    pubs_sha = ""
    if os.path.exists(pubs_jsonl):
        pubs_sha = _sha256_file(pubs_jsonl)
        with open(pubs_jsonl, "rb") as pf:
            for praw in pf:
                try:
                    pobj = json.loads(praw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as e:
                    raise RuntimeError(
                        "unparseable pubs line (trusted staged file, "
                        "aborting): %s" % e)
                pd = pobj.get("preprint_doi")
                pub = pobj.get("pub") or {}
                if not _valid_doi(pd):
                    raise RuntimeError(
                        "pubs line carries no valid preprint_doi "
                        "(aborting): %r" % (pd,))
                pdoi = pub.get("published_doi")
                if not _valid_doi(pdoi):
                    # censused, kept as-is with the pub leaf skipped:
                    # an unpublished-sentinel pubs row is not an error
                    c["pubs_join_unchanged"] += 1
                    continue
                has_node = engine_access.yget(ydb, ENTITY_GLOBAL,
                                              (FAMILY, pd)) is not None
                if not has_node:
                    c["pubs_orphan_kept"] += 1
                w = {"written": 0, "unchanged": 0}
                _write_leaf(ydb, (FAMILY, pd, "published", pdoi),
                            _compact(pub), w)
                c["pubs_join_written"] += w["written"]
                c["pubs_join_unchanged"] += w["unchanged"]

    full = not (args.max and c["records"] >= args.max)
    flag = "full" if full else "partial"
    elapsed = time.perf_counter() - t0

    ts = str(int(time.time()))
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, args.server,
                                          "release"), release)
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, args.server,
                                          "source"), args.api)
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, args.server,
                                         "jsonl_sha256"), sha)
    if pubs_sha:
        engine_access.yset(ydb, LOAD_GLOBAL,
                           (FAMILY, args.server, "pubs_sha256"),
                           pubs_sha)
    engine_access.yset(ydb, LOAD_GLOBAL, (FAMILY, args.server, "asof"),
                       ts)
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, args.server, "nodes", ts),
        "%s,%d,%d,%d,%s" % (release, c["rows_considered"],
                            c["nodes_written"], c["nodes_unchanged"],
                            flag))
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, args.server, "vers", ts),
        "%s,%d,%d,%d,%d,%s" % (release, c["ver_upserts"],
                               c["ver_skipped_lower"],
                               c["ver_skipped_equal"], c["ver_odd"],
                               flag))
    engine_access.yset(
        ydb, LOAD_GLOBAL, (FAMILY, args.server, "joins", ts),
        "%s,%d,%d,%d,%s" % (release, c["pubs_join_written"],
                            c["pubs_join_unchanged"],
                            c["pubs_orphan_kept"], flag))

    out("preprint load server=%s release=%s" % (args.server, release))
    out("  jsonl sha256: %s (%d lines)" % (sha, line_no))
    out("  rows-considered=%d records-loaded=%d (%s) ver: upserts=%d "
        "skipped-lower=%d skipped-equal=%d odd=%d"
        % (c["rows_considered"], c["records"], flag,
           c["ver_upserts"], c["ver_skipped_lower"],
           c["ver_skipped_equal"], c["ver_odd"]))
    out("  nodes: written=%d unchanged=%d (node presence = record "
        "complete)" % (c["nodes_written"], c["nodes_unchanged"]))
    out("  leaves: written=%d unchanged=%d skipped-empty=%d "
        "pub-NA=%d abstract-present=%d (abstract NOT loaded - the "
        "recorded design; jats pointer + staging retain it)"
        % (c["leaf_written"], c["leaf_unchanged"], c["leaf_empty"],
           c["pub_na"], c["abstract_present"]))
    out("  pubs join: written=%d unchanged=%d orphan-kept=%d (the "
        "rxn xwalk precedent: leaves kept as evidence)"
        % (c["pubs_join_written"], c["pubs_join_unchanged"],
           c["pubs_orphan_kept"]))
    out("  doi prefix census: %s"
        % " ".join("%s=%d" % kv
                   for kv in sorted(prefix_census.items())))
    for p in prefix_census:
        if p not in KNOWN_PREFIXES:
            out("  WARNING: prefix %s outside the known set %s "
                "(censused, KEPT)" % (p, KNOWN_PREFIXES))
    if c["ver_odd"]:
        out("  WARNING: %d odd version comparisons (WARNed + written, "
            "never silent)" % c["ver_odd"])
    out("  ^load(preprint,%s) bookkeeping: release/source/sha/asof + "
        "3 census nodes at ts=%s" % (args.server, ts))
    out("  rate: %.0f rows/s over %.1fs"
        % (c["rows_considered"] / elapsed if elapsed > 0 else 0.0,
           elapsed))
    out("preprint load done")
    return c


# ------------------------------------------------------------------ main
def main(argv=None, transport=None, ydb=None):
    """transport/ydb None means live (the rehearsal seam: both
    injectable, the ctis_probe2/ctgov contract combined)."""
    ap = argparse.ArgumentParser(
        description="bioRxiv/medRxiv preprint baseline (queue item 18)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--server", required=True,
                       choices=list(SERVERS),
                       help="which preprint server (per-server staging "
                            "and bookkeeping)")
        p.add_argument("--data-dir",
                       default="/var/lib/ils/data/preprints",
                       help="staging dir (default guest canonical)")
        p.add_argument("--api", default=DEFAULT_API,
                       help="API root (default live; rehearsal: a "
                            "stub root)")

    pc = sub.add_parser("crawl", help="baseline month-window crawl")
    common(pc)
    pc.add_argument("--sleep", type=float, default=SLEEP_S,
                    help="politeness sleep per window (default %.1fs)"
                    % SLEEP_S)
    pc.add_argument("--max", type=int, default=0,
                    help="cap appended rows this run (smoke); 0 = all")
    pc.add_argument("--from-date", default="",
                    help="bound the crawl (YYYY-MM-01; default: the "
                         "server's full history)")
    pc.add_argument("--to-date", default="",
                    help="bound the crawl (default: this month)")
    pc.add_argument("--allow-gap", action="store_true",
                    help="proceed on a window coverage gap (the gap "
                         "census prints either way)")

    pr = sub.add_parser("refresh", help="the weekly trailing-window "
                        "re-walk (additive)")
    common(pr)
    pr.add_argument("--sleep", type=float, default=SLEEP_S)
    pr.add_argument("--max", type=int, default=0)
    pr.add_argument("--days", type=int, default=21,
                    help="trailing window days (default 21; overlap "
                         "is deliberate and idempotence is keyed by "
                         "(doi,version))")

    pp = sub.add_parser("pubs", help="the published-join crawl")
    common(pp)
    pp.add_argument("--sleep", type=float, default=SLEEP_S)
    pp.add_argument("--max", type=int, default=0)

    pl = sub.add_parser("load", help="the engine load off the staged "
                        "files (latest-version-wins; the engine is "
                        "the version state)")
    common(pl)
    pl.add_argument("--release", default="",
                    help="release recorded in ^load (default: the "
                         "sidecar's refresh/crawl date)")
    pl.add_argument("--max", type=int, default=0,
                    help="smoke: only the first N loaded records; "
                         "0 = all")
    pl.add_argument("--no-server-check", dest="server_check",
                    action="store_false", default=True,
                    help="skip the staged-line server-consistency "
                         "gate (rehearsal fixtures)")

    args = ap.parse_args(argv)
    live = transport if transport is not None else UrllibTransport()
    if args.cmd == "crawl":
        return cmd_crawl(args, live)
    if args.cmd == "refresh":
        return cmd_refresh(args, live)
    if args.cmd == "pubs":
        return cmd_pubs(args, live)
    return cmd_load(args, ydb)


if __name__ == "__main__":
    main()
