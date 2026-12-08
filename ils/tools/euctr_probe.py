#!/usr/bin/env python3
r"""euctr_probe.py - legacy EU-CTR (clinicaltrialsregister.eu) access-pattern
probe (item 16 leg 3, the Mark-ruled CTIS+legacy coverage fork; read-only
network probe, stdlib-only, measured-not-assumed).

GROUND TRUTH DECODED FROM A WORKING IMPLEMENTATION (rfhb/ctrdata, master
d3cfc3a-class, files ctrLoadQueryIntoDbEuctr.R + ctrRerunQuery.R, read
Dec 8 2026). All of it is HYPOTHESIS until this probe measures the live
portal - the five-event trusted-source-gate lesson applies to a new
portal by default. The decoded dialect:

  SEARCH     GET /ctr-search/search?query=<terms>          HTML page;
             total parsed from "Trials with a EudraCT protocol (N,NNN)";
             paging FIXED at 20 trials per page. MEASURED LIVE Dec 8
             2026: the empty query (?query=) is the all-trials form;
             the bare no-param page and query=* return resultless
             shells with NO total line (star is not a wildcard here).
  SUMMARY    GET /ctr-search/rest/download/summary?query=<terms>&page=N
             &mode=current_page                             text file per
             results page; "EudraCT Number: YYYY-NNNNNN-CC" lines pair
             with "Trial protocol:" lines. MEASURED LIVE Dec 8 2026
             (the crash that found this): the "Trial protocol:" line
             carries the MEMBER-STATE ROSTER with per-state statuses,
             "NL(Completed) CZ(Completed) ..." - ONE LINE PER TRIAL,
             so protocol records = roster tokens (a trial's member
             states), never pair counts; "Outside EU/EEA" maps to 3rd.
  PROTOCOL   GET /ctr-search/rest/download/trial/<YYYY-NNNNNN-CC>/<CC>
             plain-text protocol per trial PER MEMBER STATE (and "3rd"
             lowercase for outside EU/EEA) - one record per country,
             the euctrprotocolsall shape; ctrdata converts text, not
             XML. <CC> is ONE two-letter code: a roster-shaped value in
             this slot is a parse failure, never a URL (the Dec 8
             InvalidURL crash is the pinned case).
  RESULTS    GET /ctr-search/rest/download/result/zip/xml/<YYYY-NNNNNN-CC>
             a zip carrying <...> Results.xml (version suffix /1, /2,
             latest without) - trial-level results, ONE version per trial
             (not per country).
  RSS FEED   GET /ctr-search/rest/feed/bydates?query=<terms>  the 7-day
             change feed; item links end in eudract_number:YYYY-NNNNNN-CC
             (ctrdata builds its differential query from exactly these).
  CEILING    ctrdata REFUSES queries over 10,000 trials client-side (its
             own limit, not necessarily the server's); paging is 20/page
             regardless - the full-baseline chunking question is a
             loader-session decision this probe measures the size of.
  SESSION    ctrdata persists cookies for downloads; whether the REST
             endpoints actually require them is MEASURED here (a session
             transport vs a bare transport on the same URL).
  POLITENESS ctrdata throttles to 100 requests / 20s; this probe sleeps
             --sleep (default 0.7s) between requests, a named UA, 30s
             timeouts, two attempts per request.

THE MEASUREMENTS (the leg-3 loader session's ground truth):
  1. PORTAL STATUS + CORPUS - the all-trials total off the search page
     (an empty-query ladder: ?query=, then no query param, then query=*;
     every step's shape printed, the MAX total wins the corpus count -
     a broken ladder step cannot win by being first).
  2. MG COHORT - query="myasthenia gravis" total + rows on its page.
  3. SUMMARY SHAPE - page 1 of the MG query: body class, byte size,
     (eudract, member-state-roster) pair census: codes parsed off the
     roster tokens, mean member-states-per-trial (the protocol-record
     fan-out), distinct member states seen, unparsable rosters counted
     + dumped (census, never a gate).
  3b. DEEP PAGE - one request at the computed last summary page of
     the corpus: a real text page means paging survives to the end
     (the CTIS ASC-flip-past-page-100 class is absent); a shell or
     empty body is the baseline-chunking alarm, printed as a shape.
  4. PROTOCOL SHAPE - one member-state protocol (first code of the
     first roster) and one "3rd" record if present: body class, size,
     head - text vs XML decided by bytes. Codes are VALIDATED before
     any URL is built; a value that fails validation is dumped and
     skipped, never URL'd.
  5. RESULTS SHAPE - the zip magic + ENTRY NAMES (printed, and the zip
     itself dumped as binary sample evidence - the round-2 print gap:
     entry names lived only in the return dict) for an MG trial, AND
     the no-results response shape for a second trial (absence is a
     shape, never an error).
  6. RSS WINDOW - the bydates feed: item count, eudract-number census
     (ET parse + the ctrdata regex as corroboration, divergence
     printed), pubDate min/max -> the change-window verdict.
  7. SESSION DEPENDENCE - the summary fetched with the cookie session
     and again bare: same status/bytes or not, printed.
  8. PROJECTIONS - full-corpus and MG-only crawl projections off the
     measured latencies ONLY (pages = total/20, protocol records =
     total x mean member-states-per-trial, hours at the measured
     per-request cost).
  9. LEGAL + ROBOTS - /robots.txt fetched and dumped (the portal's own
     pages carry the legal notice; the loader session reads the terms
     off the fetched bytes).
 10. EUDRACT FORMAT CENSUS - every number seen across the fetched
     artifacts is checked against YYYY-NNNNNN-CC; deviants are counted
     + printed, never dropped (the census-not-gate contract).

TRAPS THIS PROBE IS BUILT AGAINST: a 200 can carry the HTML shell -
every body is classified, the status code is never trusted; a parse
failure dumps the RAW bytes for byte-level diagnosis (the round-2b
lesson); absence (no results, empty feed) is a measured shape, not an
error; an SSL verification failure is LOUD by default (the ctrdata
issue-19 class) - --insecure exists but prints a warning when used;
a multi-value roster NEVER reaches a URL slot (the Dec 8 InvalidURL
crash: http.client refused the control characters, loud and correct -
the extraction was the bug, and the fix is parse-then-validate).

Sandbox rehearsal: the stub matches paths EXACTLY (an unmatched path
raises) - the round-2b exact-path lesson is pinned by the tests, and
the fixtures carry the LIVE roster shape measured Dec 8 2026.
"""
import argparse
import http.cookiejar
import io
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

DEFAULT_BASE = "https://www.clinicaltrialsregister.eu"
SEARCH_PATH = "/ctr-search/search"
SUMMARY_PATH = "/ctr-search/rest/download/summary"
TRIAL_PATH = "/ctr-search/rest/download/trial"
RESULTS_PATH = "/ctr-search/rest/download/result/zip/xml"
RSS_PATH = "/ctr-search/rest/feed/bydates"
USER_AGENT = ("meshgraph-ils-euctr-probe/1.1 "
              "(research; contact via the clinicaltrialsregister.eu portal)")
MG_TERM = "myasthenia gravis"
SLEEP_S = 0.7
TIMEOUT_S = 30
# ctrdata's regEuctr class: the ONLY eudract format this corpus promises.
EUDRACT_RE = re.compile(r"\b\d{4}-\d{6}-\d{2}\b")
# any looser year-number-number shape, for the deviant census.
EUDRACT_LOOSE_RE = re.compile(r"\b\d{4}-\d{1,8}-\d{1,4}\b")
# ctrdata's own total-extraction line off the search page.
COUNT_RE = re.compile(r"Trials with a EudraCT protocol \(([0-9][0-9,.]*)\)")
# shape-agnostic fallback: any integer near the protocol phrase.
COUNT_FALLBACK_RE = re.compile(r"EudraCT protocol\D{0,60}?([0-9][0-9,.]{2,15})")
PAIR_LINE_RE = re.compile(r"(EudraCT Number: .+|Trial protocol: .+)")
RSS_LINK_RE = re.compile(r"eudract_number:([0-9]{4}-[0-9]{6}-[0-9]{2})")
ZIP_MAGIC = b"PK\x03\x04"
# MEASURED LIVE Dec 8 2026: the "Trial protocol:" line carries the
# member-state roster as "XX(Status)" tokens - "NL(Completed) CZ(...)".
MS_TOKEN_RE = re.compile(r"\b([A-Z]{2})\s*\(([^)]*)\)")
# the ONLY shapes a protocol URL slot may carry: one two-letter member
# state, or the outside-EU/EEA pseudo-code "3rd". Anything else is a
# parse failure - dumped and skipped, never URL'd.
CTY_CODE_RE = re.compile(r"^[A-Z]{2}$")
CTY_3RD = "3rd"


# ------------------------------------------------------------- transport
class UrllibTransport(object):
    """The live transport: one session opener (cookie jar) REUSED across
    get() calls plus one bare opener, so the session-dependence verdict
    is real. Rehearsals inject a fake with the same get() shape. HTTP
    error statuses are RETURNED, never raised - a 400/403/404 is a
    measurement, not a failure of the probe."""

    def __init__(self, insecure=False):
        self._insecure = insecure
        self._session = self._build(True)
        self._bare = self._build(False)

    def _build(self, with_cookies):
        handlers = []
        if with_cookies:
            handlers.append(urllib.request.HTTPCookieProcessor(
                http.cookiejar.CookieJar()))
        if self._insecure:
            import ssl
            handlers.append(urllib.request.HTTPSHandler(
                context=ssl._create_unverified_context()))
        return urllib.request.build_opener(*handlers)

    def get(self, url, session=True, attempts=2):
        opener = self._session if session else self._bare
        last_exc = None
        for _ in range(attempts):
            req = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT})
            try:
                with opener.open(req, timeout=TIMEOUT_S) as r:
                    return (r.status, r.headers.get("Content-Type", ""),
                            r.read())
            except urllib.error.HTTPError as e:
                return (e.code, e.headers.get("Content-Type", ""), e.read())
            except (urllib.error.URLError, OSError) as e:
                last_exc = e
                time.sleep(1.0)
        raise RuntimeError("request failed after %d attempts: %s (%s)"
                           % (attempts, url, last_exc))


# --------------------------------------------------------------- classify
def classify_body(raw, ctype):
    """(kind, note). kind in html-shell | zip | json | text | binary.
    The status code is NEVER an input here: the shell arrives with 200."""
    head = raw[:300]
    if (b"<!doctype html" in head.lower()
            or b"<html" in head.lower()
            or "text/html" in (ctype or "")):
        return "html-shell", "HTML shell/page (never parsed as data)"
    if raw[:4] == ZIP_MAGIC:
        return "zip", "zip archive (PK magic)"
    try:
        txt = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "binary", "non-UTF-8 bytes (%d)" % len(raw)
    if txt.lstrip()[:1] in ("{", "["):
        import json
        try:
            json.loads(txt)
            return "json", "json body"
        except ValueError:
            pass
    if "json" in (ctype or ""):
        return "json", "json content-type, non-json body (drift!)"
    return "text", "plain text (%d bytes)" % len(raw)


def extract_total(page_text):
    """(total_or_None, evidence). Primary: ctrdata's own line. Fallback:
    any integer near the phrase - flagged as fallback, never silent."""
    m = COUNT_RE.search(page_text)
    if m:
        return (int(m.group(1).replace(",", "").replace(".", "")),
                "canonical line: ...EudraCT protocol (%s)" % m.group(1))
    m = COUNT_FALLBACK_RE.search(page_text)
    if m:
        return (int(m.group(1).replace(",", "").replace(".", "")),
                "FALLBACK integer near phrase: %r" % m.group(1))
    return None, "no total line found on the page"


def parse_member_states(value):
    """(codes, raw). The live "Trial protocol:" line carries the
    member-state roster with per-state statuses - "NL(Completed)
    CZ(Completed) ..." - one line per trial (measured Dec 8 2026; the
    InvalidURL crash is what found it). codes = ordered distinct
    member-state codes off the roster tokens; "Outside EU/EEA" maps to
    ["3rd"]. An unparsable value returns ([], value) - the caller
    counts and dumps it, and NEVER builds a URL from it."""
    v = value.replace("(GB - no longer in EU/EEA)", "").strip()
    if v == "Outside EU/EEA":
        return [CTY_3RD], value
    codes, seen = [], set()
    for code, _status in MS_TOKEN_RE.findall(v):
        if code not in seen:
            seen.add(code)
            codes.append(code)
    if not codes and "Outside EU/EEA" in value:
        return [CTY_3RD], value
    return codes, value


def valid_code(code):
    """A protocol URL slot takes exactly one two-letter member-state
    code, or "3rd" - anything else is a parse failure (the Dec 8 crash
    pinned: a roster value reached the URL builder and http.client
    refused it; loud was correct, the gate makes it clean too)."""
    return bool(CTY_CODE_RE.match(code)) or code == CTY_3RD


def extract_pairs(summary_text):
    """([(eudract, codes, raw_roster), ...], anomalies) off a summary
    download - the ctrdata pairing: "EudraCT Number:" lines alternate
    with "Trial protocol:" lines. The roster is parsed to member-state
    codes by parse_member_states; a break in alternation is counted and
    resynced, an unparsable roster is kept with codes=[] and counted in
    the anomalies of the CALLER's census - never silently dropped."""
    lines = [ln.strip() for ln in
             PAIR_LINE_RE.findall(summary_text) if ln.strip()]
    pairs, anomalies, i = [], 0, 0
    while i < len(lines):
        if (i + 1 < len(lines)
                and lines[i].startswith("EudraCT Number:")
                and lines[i + 1].startswith("Trial protocol:")):
            eud_m = EUDRACT_RE.search(lines[i])
            eud = eud_m.group(0) if eud_m else \
                lines[i].split(":", 1)[1].strip()
            raw_cty = lines[i + 1].split("Trial protocol:", 1)[1].strip()
            codes, raw = parse_member_states(raw_cty)
            pairs.append((eud, codes, raw))
            i += 2
        else:
            anomalies += 1
            i += 1
    return pairs, anomalies


def parse_rss(raw):
    """(census_or_None, note). census = items, numbers (sorted
    distinct), dates (min,max), regex_numbers (the ctrdata corroboration
    count). On ANY parse failure the caller dumps the raw bytes - read
    off bytes, never guessed."""
    try:
        root = ET.fromstring(raw.decode("utf-8", "replace"))
    except ET.ParseError as e:
        return None, "xml parse error: %s" % e
    items = root.findall(".//item")
    if not items:
        items = [el for el in root.iter()
                 if el.tag.rsplit("}", 1)[-1] == "item"]
    numbers, dates = [], []
    for it in items:
        m = RSS_LINK_RE.search(it.findtext("link") or "")
        if m:
            numbers.append(m.group(1))
        pd = it.findtext("pubDate") or ""
        if pd:
            dates.append(pd)
    regex_numbers = RSS_LINK_RE.findall(raw.decode("utf-8", "replace"))
    # the window verdict needs CHRONOLOGICAL min/max, and RFC-822 day
    # names sort wrongly as strings ("Mon" < "Sun") - parse, fall back
    # to the string sort only if the parse fails (census, never silent)
    dates_sorted = _chrono_dates(dates)
    return {
        "items": len(items),
        "numbers": sorted(set(numbers)),
        "dates": (dates_sorted[0], dates_sorted[-1]) if dates_sorted
        else None,
        "regex_numbers": len(regex_numbers),
        "link_sample": ((items[0].findtext("link") or "")[:200]
                        if items else ""),
    }, "parsed"


def _chrono_dates(dates):
    """(min, max) in real chronological order, parsing RFC-822 dates."""
    if not dates:
        return []
    import email.utils
    parsed = []
    for d in dates:
        try:
            parsed.append((email.utils.parsedate_to_datetime(d), d))
        except (TypeError, ValueError):
            return sorted(dates)  # fallback: lexicographic, flagged by shape
    parsed.sort(key=lambda x: x[0])
    return [orig for _, orig in parsed]


# ------------------------------------------------------------------ probe
def run_probe(transport, base_url, samples_dir, sleep_s=SLEEP_S,
              out=print, dump_file=None):
    """The measurement sequence. dump_file(name, text) persists samples;
    out() prints. Returns the summary dict."""
    base = base_url.rstrip("/")
    summary = {"latencies": {}}
    texts = []  # every body as text, for the eudract format census

    def dump(name, data):
        if dump_file is not None:
            dump_file(name, data)

    def fetch(label, url, session=True):
        t0 = time.perf_counter()
        status, ctype, raw = transport.get(url, session=session)
        dt = time.perf_counter() - t0
        kind, note = classify_body(raw, ctype)
        out("  [%s] %s status=%d %s %.2fs %d bytes"
            % (label, urllib.parse.urlsplit(url).path, status, kind,
               dt, len(raw)))
        summary["latencies"][label] = dt
        time.sleep(sleep_s)
        return status, ctype, raw, kind, note, dt

    def url(path, **params):
        if not params:
            return base + path
        return base + path + "?" + urllib.parse.urlencode(params)

    # -- 9. robots (politeness/legal evidence, dumped for the loader session)
    status, ctype, raw, kind, note, _ = fetch("robots", url("/robots.txt"))
    summary["robots_status"] = status
    summary["robots_kind"] = kind
    dump("robots.txt", raw.decode("utf-8", "replace"))
    texts.append(raw.decode("utf-8", "replace"))

    # -- 1. corpus total: the empty-query ladder (max wins, not first)
    ladder = [("query=", url(SEARCH_PATH, query="")),
              ("no-param", url(SEARCH_PATH)),
              ("query=star", url(SEARCH_PATH, query="*"))]
    corpus_total, corpus_winner, corpus_evidence = None, None, None
    for name, curl in ladder:
        status, ctype, raw, kind, note, _ = fetch(
            "search-all %s" % name, curl)
        text = raw.decode("utf-8", "replace")
        texts.append(text)
        dump("search_all_%s.html" % name, text)
        total, evidence = extract_total(text)
        # distinct, not occurrences: a row carries its number twice
        # (href + label) - occurrence counts would double the rows
        rows = len(set(EUDRACT_RE.findall(text)))
        out("    total=%s rows-on-page=%d (%s)" % (total, rows, evidence))
        if total and (corpus_total is None or total > corpus_total):
            corpus_total, corpus_winner, corpus_evidence = \
                total, name, evidence
    summary["corpus_total"] = corpus_total
    summary["corpus_ladder_winner"] = corpus_winner
    summary["corpus_evidence"] = corpus_evidence
    out("  VERDICT corpus: total=%s via ladder step %r (%s)"
        % (corpus_total, corpus_winner, corpus_evidence))

    # -- 2. MG cohort
    status, ctype, raw, kind, note, _ = fetch(
        "search-mg", url(SEARCH_PATH, query=MG_TERM))
    text = raw.decode("utf-8", "replace")
    texts.append(text)
    dump("search_mg.html", text)
    mg_total, evidence = extract_total(text)
    mg_rows = len(set(EUDRACT_RE.findall(text)))
    summary["mg_total"] = mg_total
    summary["mg_rows_on_page"] = mg_rows
    out("  VERDICT mg cohort: query=%r total=%s rows=%d (%s)"
        % (MG_TERM, mg_total, mg_rows, evidence))

    # -- 3. summary download, MG page 1
    surl = url(SUMMARY_PATH, query=MG_TERM, page=1, mode="current_page")
    status, ctype, raw, kind, note, _ = fetch("summary-mg-p1", surl)
    stext = raw.decode("utf-8", "replace")
    texts.append(stext)
    dump("summary_mg_p1.txt", stext)
    summary["summary_session_status"] = status
    summary["summary_session_bytes"] = len(raw)
    summary["summary_kind"] = kind
    pairs, anomalies = extract_pairs(stext)
    trials_on_page = len(set(p[0] for p in pairs)) if pairs else 0
    ms_total = sum(len(p[1]) for p in pairs)
    recs_per_trial = (round(ms_total / float(trials_on_page), 2)
                      if trials_on_page else None)
    unparsed = [p for p in pairs if not p[1]]
    ms_seen = sorted(set(c for p in pairs for c in p[1]))
    summary["summary_pairs"] = len(pairs)
    summary["summary_anomalies"] = anomalies
    summary["summary_trials_on_page"] = trials_on_page
    summary["records_per_trial"] = recs_per_trial
    summary["member_states_seen"] = ms_seen
    summary["roster_unparsed"] = len(unparsed)
    out("  VERDICT summary: %s pairs=%d trials=%d anomalies=%s "
        "mean-MS/trial=%s distinct-MS=%d unparsed-rosters=%d"
        % (kind, len(pairs), trials_on_page, anomalies, recs_per_trial,
           len(ms_seen), len(unparsed)))
    if unparsed:
        out("    NOTE: %d 'Trial protocol:' lines parsed to NO codes - "
            "raw values dumped (census, never a gate; no URL is ever "
            "built from an unparsed value)" % len(unparsed))
        for eud, _codes, raw_cty in unparsed[:3]:
            out("      eud=%s roster_raw=%r" % (eud, raw_cty))
            dump("roster_%s.raw.txt" % eud, raw_cty)

    # -- 3b. DEEP PAGE: does paging survive to the corpus end? One
    # request at the computed last summary page - the CTIS
    # ASC-flip-past-page-100 class. An HTML shell or empty body here
    # is the chunking alarm for the baseline design (a shape, printed).
    deep_page = (-(-corpus_total // 20)) if corpus_total else None
    if deep_page:
        durl = url(SUMMARY_PATH, query="", page=deep_page,
                   mode="current_page")
        status, ctype, raw, kind, note, _ = fetch(
            "summary-deep p%d" % deep_page, durl)
        dtext = raw.decode("utf-8", "replace")
        texts.append(dtext)
        dump("summary_deep_p%d.txt" % deep_page, dtext)
        dpairs, danom = extract_pairs(dtext)
        summary["summary_deep"] = {
            "page": deep_page, "status": status, "kind": kind,
            "pairs": len(dpairs),
            "trials": len(set(p[0] for p in dpairs)) if dpairs else 0,
            "anomalies": danom}
        out("  VERDICT deep page: corpus summary page %d => %s %d pairs "
            "%d trials anomalies=%d (a real last page means paging "
            "survives to the end - the ASC-flip class is absent; a shell "
            "or empty body is the baseline-chunking alarm)"
            % (deep_page, kind, len(dpairs),
               summary["summary_deep"]["trials"], danom))

    # -- 4. protocol downloads: one member state (first code of the
    # first roster that has one) + one "3rd" if any roster carries it.
    # Every code is VALIDATED before a URL is built - the Dec 8 crash
    # class (a roster value in a URL slot) is structurally impossible.
    protocol_targets, have_ms, have_3rd = [], False, False
    for eud, codes, _raw in pairs:
        for code in codes:
            if code == CTY_3RD:
                if not have_3rd:
                    protocol_targets.append((eud, code))
                    have_3rd = True
            elif not have_ms:
                protocol_targets.append((eud, code))
                have_ms = True
        if have_ms and have_3rd:
            break
    if not protocol_targets:
        out("  SHAPE-FAIL: no member-state codes parsed from any "
            "'Trial protocol:' line - no protocol URL built (a URL is "
            "never built from an unparsed value); raw rosters above")
    protocol_shapes = []
    for eud, code in protocol_targets:
        if not valid_code(code):
            out("  SHAPE-FAIL: protocol code %r failed validation - "
                "dumped and skipped, never URL'd" % code)
            dump("bad_code_%s.txt" % eud, str(code))
            continue
        purl = url("%s/%s/%s" % (TRIAL_PATH, eud, code))
        status, ctype, raw, kind, note, dt = fetch(
            "protocol %s/%s" % (eud, code), purl)
        ptext = raw.decode("utf-8", "replace")
        texts.append(ptext)
        dump("protocol_%s_%s.txt" % (eud, code), ptext)
        protocol_shapes.append({"eudract": eud, "country": code,
                                "status": status, "kind": kind,
                                "bytes": len(raw)})
    summary["protocol_shapes"] = protocol_shapes

    # -- 5. results zip: present + absent shapes (two distinct trials)
    first_euds = []
    for eud, _codes, _raw in pairs:
        if eud not in first_euds:
            first_euds.append(eud)
        if len(first_euds) == 2:
            break
    results_shapes = []
    for eud in first_euds:
        rurl = url("%s/%s" % (RESULTS_PATH, eud))
        status, ctype, raw, kind, note, _ = fetch("results %s" % eud, rurl)
        shape = {"eudract": eud, "status": status, "kind": kind,
                 "bytes": len(raw), "entries": None}
        if kind == "zip":
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    shape["entries"] = z.namelist()[:12]
            except zipfile.BadZipFile:
                shape["kind"] = "bad-zip"
            dump("results_%s.zip" % eud, raw)
        else:
            shape["head"] = raw[:120].decode("utf-8", "replace")
            dump("results_%s.absent.txt" % eud,
                 raw.decode("utf-8", "replace"))
        texts.append(raw.decode("utf-8", "replace"))
        results_shapes.append(shape)
    for shape in results_shapes:
        out("  VERDICT results %s: status=%d %s %d bytes entries=%s%s"
            % (shape["eudract"], shape["status"], shape["kind"],
               shape["bytes"], shape["entries"],
               "" if shape["entries"] is not None else
               " head=%r" % shape.get("head", "")))
    summary["results_shapes"] = results_shapes

    # -- 6. RSS change window (all-trials + MG)
    for label, qterm in (("rss-all", ""), ("rss-mg", MG_TERM)):
        furl = url(RSS_PATH, query=qterm)
        status, ctype, raw, kind, note, _ = fetch(label, furl)
        rtext = raw.decode("utf-8", "replace")
        texts.append(rtext)
        census, rnote = parse_rss(raw)
        if census is None:
            out("  [%s] PARSE FAILED: %s; head=%r"
                % (label, rnote, rtext[:300]))
            dump("%s_raw.xml" % label, rtext)
            summary[label] = None
        else:
            dump("%s.xml" % label, rtext)
            summary[label] = census
            out("  [%s] status=%d items=%d eudract-distinct=%d "
                "regex-numbers=%d dates=%s link=%r"
                % (label, status, census["items"], len(census["numbers"]),
                   census["regex_numbers"], census["dates"],
                   census["link_sample"]))
            if census["items"] != census["regex_numbers"]:
                out("    NOTE: ET-parsed items != regex number count - "
                    "divergence printed, never averaged away")

    # -- 7. session dependence: the same summary, bare (cookieless)
    status_b, ctype_b, raw_b, kind_b, note_b, _ = fetch(
        "summary-bare", surl, session=False)
    same = (status_b == summary["summary_session_status"]
            and len(raw_b) == summary["summary_session_bytes"])
    summary["summary_bare"] = {"status": status_b, "kind": kind_b,
                               "bytes": len(raw_b), "identical": same}
    out("  VERDICT session dependence: bare summary status=%d %s %d "
        "bytes identical-to-session=%s (if the bare fetch works, cookies "
        "are not load-bearing for the REST endpoints)"
        % (status_b, kind_b, len(raw_b), same))

    # -- 10. eudract format census across everything fetched
    all_text = "\n".join(texts)
    canonical = EUDRACT_RE.findall(all_text)
    deviants = [t for t in EUDRACT_LOOSE_RE.findall(all_text)
                if not EUDRACT_RE.fullmatch(t)]
    summary["eudract_canonical"] = len(canonical)
    summary["eudract_deviants"] = sorted(set(deviants))[:10]
    out("  VERDICT eudract format: %d canonical matches, %d deviant "
        "shapes %s (census, never a gate)"
        % (len(canonical), len(deviants), summary["eudract_deviants"]))

    out("EUCTR probe sequence complete")
    return summary


def main(argv=None, transport=None):
    """transport=None means the live UrllibTransport; the rehearsal
    harness injects a fake with the same get() shape (the round-2b
    exact-path stub)."""
    ap = argparse.ArgumentParser(
        description="Legacy EU-CTR portal probe (item 16 leg 3, "
                     "the CTIS+legacy ruling)")
    ap.add_argument("--base-url", default=DEFAULT_BASE,
                    help="portal root (rehearsal: a local stub)")
    ap.add_argument("--samples-dir", default="euctr_samples",
                    help="sample dumps (default ./euctr_samples)")
    ap.add_argument("--sleep", type=float, default=SLEEP_S,
                    help="politeness sleep (default %.1fs)" % SLEEP_S)
    ap.add_argument("--insecure", action="store_true",
                    help="disable TLS verification (loud; default off - "
                         "the ctrdata issue-19 SSL class fails loud)")
    args = ap.parse_args(argv)

    import os
    if args.insecure:
        print("WARNING: --insecure set: TLS verification DISABLED "
              "(recorded in the run's evidence; never for a load)")
    os.makedirs(args.samples_dir, exist_ok=True)

    def dump_file(name, data):
        # binary-safe: results zips are dumped as bytes (round 3)
        if isinstance(data, (bytes, bytearray)):
            with open(os.path.join(args.samples_dir, name), "wb") as f:
                f.write(data)
        else:
            with open(os.path.join(args.samples_dir, name), "w",
                      encoding="utf-8") as f:
                f.write(data)

    print("EUCTR probe base=%s" % args.base_url)
    summary = run_probe(transport if transport is not None
                        else UrllibTransport(insecure=args.insecure),
                        args.base_url, args.samples_dir,
                        sleep_s=args.sleep, dump_file=dump_file)

    # -- 8. projections off measured numbers only
    ct, mg = summary.get("corpus_total"), summary.get("mg_total")
    rpt = summary.get("records_per_trial")
    lat = summary.get("latencies", {})
    page_s = lat.get("summary-mg-p1")
    proto_s = None
    for k, v in lat.items():
        if k.startswith("protocol "):
            proto_s = v if proto_s is None else min(proto_s, v)
    if ct:
        pages = -(-ct // 20)
        records = int(ct * rpt) if rpt else None
        print("  projection FULL corpus: summary pages=%d; protocol "
              "records=%s (total x mean-MS/trial); summary leg %.1f h at "
              "measured %.2fs+%.1fs/page; protocol leg %s h at measured "
              "%.2fs/record"
              % (pages, records,
                 pages * ((page_s or 0) + args.sleep) / 3600.0,
                 page_s or 0, args.sleep,
                 ("%.1f" % (records * ((proto_s or 0) + args.sleep)
                            / 3600.0)) if records and proto_s is not None
                 else "unknown",
                 proto_s if proto_s is not None else 0))
    if mg:
        print("  projection MG cohort: %d trials => %d summary pages, "
              "~%s protocol records (trials x mean-MS/trial)"
              % (mg, -(-mg // 20),
                 int(mg * rpt) if rpt else "unknown"))
    print("EUCTR probe done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
