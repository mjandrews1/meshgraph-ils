"""meshgraph ILS OPAC + staff serving layer (serving slice, item 9).

Stdlib-only HTTP front (ThreadingHTTPServer, stdlib json/logging) over
the Tarantool projections. It reads PROJECTIONS ONLY - never globals,
never YottaDB - so the serving tier stays a pure function of what the
daemon/rebuild wrote (spaces are disposable: serve degrades to 503/404,
never to wrong data).

Routes (GET only; every other method is 405 with Allow: GET - including
HEAD, deliberately, so the contract stays one verb):

  GET /opac/mesh/<dui>[?version=]
      200 {"version": v, "results": [{"dui","version","term"}]}
      Descriptor rows from mesh_desc. Absent dui -> empty results, not
      5xx. version optional: LATEST LOADED version for that dui found
      projection-side (EQ on the (dui,version) tree PK with a partial
      key returns every version row; max() picks the latest). Queue
      item 7: each row now carries its tree numbers from the
      mesh_tree projection at the same (dui, version), sorted; a
      descriptor with no tree evidence answers "tree": [] (honest
      empty, the absent-dui class).

  GET /opac/tree/<tree number>[?version=]
      200 {"root": t, "version": v, "results": [{"dui","tree_no",
          "term"}]}
      Subtree browse over the mesh_tree projection: the exact tree
      number PLUS every descendant (tree_no == root or
      tree_no.startswith(root + ".") - the dot boundary matters:
      C10.1145 is a SIBLING of C10.114, never its child). Rows come
      back in PK order (tree_no, dui), one row per (tree number,
      descriptor), so a descriptor carrying several tree numbers in
      the subtree appears once per number. version optional: latest
      version among the matched rows; ?version= narrows to it (the
      annual-release accumulation doctrine: superseded rows are
      kept, the route answers the requested version). Malformed tree
      number -> 400 {"error": "bad tree number"} (fail loud, never
      silently ignored); a well-formed but unknown number is an
      EMPTY 200 (absent subtree is an empty answer, never 5xx).

  GET /opac/abstract/<work_id>
      200 {"work_id": w, "abstract": "<text or empty>"} - the Tier 3
      sidecar relay (the abstracts slice, Dec 18 2026: abstracts live
      in the globals only, served on demand; NEVER projected). absent
      = honest EMPTY; sidecar DOWN = 503 "abstracts unavailable" (an
      unreachable shelf never masquerades as an empty one).

  GET /opac/citation/<work_id>[?meshsort=dn|az]
      200 {"work_id": w, "results": [{ "work_id", "title", "year",
           "indexing_status", "first_author", "byline", "doi",
           "pmcid", "descriptors": [{"dn","dui","version","status","term"}],
           "meshsort": "dn"|"az" }]}
      ONE projected record per PK get + the work's bare mesh_edge
      rows as chips (citation view Phase A+B, Dec 18 2026 PI ruling,
      Mark). absent work_id = EMPTY 200, never an error (the
      descriptor-lookup convention).

  GET /opac/facet/<dui>[?version=][&status=][&qual=<QUI>]
      200 {"dui": d, "version": v, "status_filter": s,
           "qual_filter": q, "results": [{"work_id","status"}]}
      mesh_edge rows via the dui_version TREE index. Default population
      is DEFAULT_INDEXED (fail-closed allowlist: medline_indexed +
      catalog_indexed). ?status=all widens to everything; ?status=<x>
      narrows to exactly x; an unknown status matches nothing (fail
      closed, never silently widens). version optional: latest version
      present in mesh_edge for that dui.
      ?qual=<QUI> (item-13 queue item 5): narrows the one-row-per-work
      facet to works whose heading carries that qualifier refinement
      (a depth-4 leaf) at the SAME resolved version - the descriptor
      row still surfaces with its own status; qualifier rows never
      surface as results. Composes with ?status= and ?version=. A
      malformed QUI (not Q + 6-9 digits) is a 400, never silently
      ignored and never fail-open.

  GET /opac/serial/<form>
      200 {"key": k, "title": t, "succession": [{"seq","tag","to",
          "title"}], "titles": [own + successor titles]}
      Direct serial-space hit; else the issn_redirect projection maps a
      raw ISSN form to the canonical key; else 404. Succession edges
      are sorted NUMERICALLY by int(seq) - the succession PK is a
      string pair, and string order breaks past 9. Edges whose target
      is "unresolved" are HIDDEN from patrons (staff-visible fact, not
      a patron one). When the key carries explicit conflict evidence
      (the issn_conflict projection, anomaly-class shared-ISSN-L
      keys), a "conflict" array lists EVERY distinct-title claimant
      cid-sorted - the serial IS found, the array is the honest
      disambiguation, so no claimant is silently hidden behind the
      last-writer title. Queue item 6: when the form was fetched via a
      REDIRECT that explicit form-conflict evidence marks contested
      (the issn_form_conflict projection, anomaly-class raw forms
      written by ils/tools/issn_form_conflict_apply.py), a
      "form_conflict" array lists every claimant of the FORM with its
      own serial target, cid-sorted, the served claimant included;
      direct hits never carry it (the collision is the form's).

  GET /opac/graph?q=&fields=&limit=&offset= (item 26b)
      200 {"q_len", "fields", "total", "limit", "offset",
           "window": [work_id], "nodes": [{"work_id","title","year",
           "status","first_author","descriptors","descriptors_total",
           "degree"}], "edges": [{"src","dst","class","weight",
           "source"|"algorithm","shared","shared_total"}],
           "edge_counts": {...}, "clusters": [{"dui","term","works"}]}
      The search result window as a node graph (read-only): same
      query gate, same window as /opac/search, capped at
      GRAPH_WINDOW nodes. Two edge classes, published-vs-inferred
      distinguishable by design: "cites" (cite_edge rows among the
      window, source tag carried verbatim) and "shared_mesh"
      (inferred bare-descriptor co-indexing, algorithm + weight +
      shared DUI list). Clusters group by primary descriptor with
      mesh_desc term joins (dangling DUI -> term null, never
      invented). Edge caps are DISCLOSED in edge_counts (rendered
      vs total), never silent. Bad params -> search's own 400s;
      companion down -> 503 (the graph never widens a gate its
      window shares with search).

  GET /staff/space/<name>/count
      401 missing/unknown Bearer token; 403 known token of a non-staff
      class; 200 {"space": name, "count": n} for a known space name.
      Tailnet-only route: the bouncer never proxies /staff/* (hard
      route boundary). Pilot tokens come from ILS_STAFF_TOKENS
      ("token:class,token:class" in /etc/ils/opac.env); superseded by
      the patron_token space at Phase 4.

  GET /opac/about
      200 {"acknowledgment": a, "notice": n,
           "sources": [{"source","cadence","last_success"}]}
      The NLM-terms compliance surface (source-audit slice, Dec 14
      2026): the public WAN OPAC is the project's first PUBLISHED
      output, and the NLM terms (docs/data-sources.md, binding for
      any published or redistributed meshgraph output) require a
      clear and conspicuous acknowledgment plus, because this copy is
      refreshed on a cadence, a may-not-reflect-current-data
      disclosure. Per-source last-success stamps are read from the
      guest-local node-exporter refresh textfiles - OPERATIONAL
      metadata, not data; the projections-only serving contract is
      untouched, and a source with no stamp reads null (honest
      absence, never a lying zero).

  anything else -> 404 {"error": "not found"}

Every results list is hard-capped at RESULT_CAP (wire honesty: the
window contract is enforced here, not in the client). Since the Dec 16
2026 PI ruling the FACET window is the MOST RECENT works by
publication year (year DESC, unknown last, first-author then
work_id tiebreak; sort before cap) and the response carries
"sort": "year_desc" plus each row's "year", verbatim
"first_author" and its "title" - the cap-bite semantics changed, the
cap did not. The Dec 17 2026 PI ruling tightens the FACET window
itself to 20 (FACET_WINDOW below, the display set the patron sees);
every other endpoint keeps the Dec 14 RESULT_CAP=100 window.

Honest TODOs recorded here: (1) facet paging beyond the RESULT_CAP
window is the recorded full-scale TODO (per-dui paging via a
(dui,version,work_id) index or Lua-side filtering belongs to the
full-scale migration); (2) full-scale serving is Lua inside
Tarantool per the design (this Python tier is the pilot band, ~20ms is
generous for it); (3) patron tokens move to the patron_token space at
Phase 4.

Env: OPAC_BIND (default 127.0.0.1; the guest deploy binds 0.0.0.0
behind the guest ufw, which allows tailscale0 interface-wide and
default-denies everything else), OPAC_PORT (8080), TNT_HOST/TNT_PORT/
TNT_USER/TNT_PASS (guest loopback posture), ILS_STAFF_TOKENS.
"""
import hmac
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

log = logging.getLogger("ils-opac")

# Dual-import identity guard (item 26, found live Dec 28 2026): when
# this file runs AS A SCRIPT (the service form) Python loads it as
# __main__, and a later `import serve` (ui.py's fallback) would create
# a SECOND, shadow module object - same code, fresh module globals -
# whose DB is None while the running copy holds the real connection.
# The live bug: JSON pages answered by the original (healthy, 200),
# UI pages answered via the shadow (DB=None -> 500). Registering the
# running module under its own name makes every later `import serve`
# bind THIS object. No-op when imported normally (sys.modules has it).
sys.modules.setdefault("serve", sys.modules[__name__])

# NOTE: no top-level `import tarantool` - the module must import on
# machines without the client (the engine-free service tests stub the
# space layer); TarantoolDB._connect imports it lazily.

# PI RULING (Dec 14 2026, Mark): the runaway-search answer window was
# tightened from 1000 to 100 deliberately. The window is PATRON-FACING
# TRUNCATION, not a walk-speed lever - the facet walk still pulls the
# whole per-dui edge set before capping, so the 47ms MG facet timing is
# unchanged; facet PAGING (the recorded full-scale TODO) is what
# shortens the walk. The internal walk page size (1000, select_page)
# is unchanged: pages are the collection mechanism, the cap governs
# the ANSWER.
RESULT_CAP = 100
# PI RULING (Dec 17 2026, Mark): the FACET window tightens to 20 -
# the display set the patron sees. FACET-ONLY: the walk/retrieval
# machinery is UNCHANGED (pages of 1000 collect the whole per-dui
# edge set; sort FIRST over the full population, cap SECOND - the
# displayed 20 ARE the 20 newest of ALL, never the head of a
# truncated fetch), and every other endpoint keeps the Dec 14
# RESULT_CAP=100 window.
FACET_WINDOW = 20
# Outbound-citation render bound (citation-layer slice, Dec 19 2026):
# the record card renders at most CITES_WINDOW cited works; the true
# count always rides in citations_total - reviews can cite widely and
# the card is not the place for a 150-row wall.
CITES_WINDOW = 200
# Default facet population (recorded decision, item 9): the INDEXED
# allowlist, fail-closed. Never_indexed works carry no mesh_edge rows
# by construction (loader gate), so the live mixing risk is medline vs
# catalog - both stay visible, neither is silently dropped.
DEFAULT_INDEXED = frozenset({"medline_indexed", "catalog_indexed"})
KNOWN_SPACES = frozenset({
    "mesh_desc", "citation", "mesh_edge",
    "serial", "succession", "issn_redirect", "issn_conflict",
    "mesh_tree", "issn_form_conflict", "cite_edge",
})
MESH_DESC_SPACE = "mesh_desc"
CITATION_SPACE = "citation"
MESH_EDGE_SPACE = "mesh_edge"
CITE_EDGE_SPACE = "cite_edge"
MESH_EDGE_DUI_INDEX = "dui_version"
# the Author Index Program (R0.5-approved spec, the feature branch):
# tuple (work_id, seq, display_name, normkey, auth_id) - the normkey
# column is the spec's normalization function APPLIED AT POUR TIME by
# the loader; serve stays normalization-free, the display form never
# mutated. The secondary "normkey" index carries the reverse walk
# and the postings count. auth_id is "" until the authority slice.
WORK_AUTHOR_SPACE = "work_author"
WORK_AUTHOR_NORM_INDEX = "normkey"
# The authority layer (Phase B, B3): the author face reads the
# author_authority and author_name_ref projections - READERS
# NEVER NEW TRUTH: every judgment write goes through
# author_merge (the CLI), never through serve.
AUTHORITY_SPACE = "author_authority"
NAMEREF_SPACE = "author_name_ref"
# the display set, the facet-window doctrine (window honesty:
# works_total carries the true count, the rendered list is a
# truncated head when the name carries more than the window)
AUTHOR_WINDOW = 20
MESH_TREE_SPACE = "mesh_tree"
MESH_TREE_DUI_INDEX = "dui_version"
# Tree-number shape gate: the mesh_loader canon (character safety,
# case-tolerant - the loader prints the live census; the route gate
# mirrors the loader's TREE_RE exactly, never invents a stricter one).
MESH_TREE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(\.[A-Za-z0-9]+)*$")
# Qualifier-UI shape (the loader's own MESH_QUI_RE canon): the ?qual=
# gate accepts exactly this and nothing else.
MESH_QUI_RE = re.compile(r"^Q\d{6,9}$")
SERIAL_SPACE = "serial"
SUCCESSION_SPACE = "succession"
ISSN_REDIRECT_SPACE = "issn_redirect"
ISSN_CONFLICT_SPACE = "issn_conflict"
ISSN_FORM_CONFLICT_SPACE = "issn_form_conflict"
STAFF_CLASS = "staff"

BIND = os.environ.get("OPAC_BIND", "127.0.0.1")
PORT = int(os.environ.get("OPAC_PORT", "8080"))
TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
TNT_USER = os.environ.get("TNT_USER") or None
TNT_PASS = os.environ.get("TNT_PASS") or None


def _parse_staff_tokens(raw):
    """ILS_STAFF_TOKENS = "token:class,token:class" -> {token: class}."""
    out = {}
    for pair in (raw or "").split(","):
        pair = pair.strip()
        if not pair:
            continue
        token, sep, cls = pair.partition(":")
        if sep:
            out[token.strip()] = cls.strip()
    return out


STAFF_TOKENS = _parse_staff_tokens(os.environ.get("ILS_STAFF_TOKENS", ""))


class ProjectionUnavailable(RuntimeError):
    """The Tarantool wire did not answer (already retried once)."""


class TarantoolDB:
    """Serialized persistent connection (pilot band).

    One lock, one socket: a ThreadingHTTPServer thread pool would
    interleave requests on a shared socket, so every query takes the
    lock. On a wire failure the query reconnects and retries ONCE;
    a second failure raises ProjectionUnavailable -> HTTP 503. Reconnect
    pools / Lua-side serving are the recorded full-scale TODO.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._conn = None

    def _connect(self):
        import tarantool  # lazy: see module NOTE above
        self._conn = tarantool.Connection(
            TNT_HOST, TNT_PORT, user=TNT_USER, password=TNT_PASS)
        self._conn.ping()

    def bootstrap(self):
        with self._lock:
            self._connect()

    def _run(self, fn):
        with self._lock:
            if self._conn is None:
                try:
                    self._connect()
                except Exception as exc:
                    raise ProjectionUnavailable(str(exc)) from exc
            try:
                return fn(self._conn)
            except Exception as first:
                try:
                    self._connect()
                except Exception as exc:
                    self._conn = None
                    raise ProjectionUnavailable(str(exc)) from exc
                try:
                    return fn(self._conn)
                except Exception as exc:
                    self._conn = None
                    raise ProjectionUnavailable(str(exc)) from first
        raise ProjectionUnavailable("unreachable")  # pragma: no cover

    def select(self, space, key, index=0):
        return self._run(lambda c: c.select(space, key, index=index))

    def select_page(self, space, key, index=0, iterator="GE", limit=1000):
        """Bounded-range select: one page of a GE/GT walk (the
        subtree browse's pagination; the daemon's _select_prefix
        pattern). iterator is the string 'GE' or 'GT'; the tarantool
        const is resolved lazily so the module still imports without
        the client (the engine-free service tests stub this seam)."""
        def fn(c):
            from tarantool.const import ITERATOR_GE, ITERATOR_GT
            it = ITERATOR_GE if iterator == "GE" else ITERATOR_GT
            return c.select(space, key, index=index, iterator=it,
                             limit=limit)
        return self._run(fn)

    def eval(self, text):
        return self._run(lambda c: c.eval(text))


# The request handlers read this at call time; main() installs the real
# TarantoolDB, the service tests install a stub space layer (no
# Tarantool on the machine that runs the suite's engine-free tests).
DB = None


def _rows(res):
    """Binding lessons: client responses are Sequence-but-no-__eq__
    objects holding LIST rows; normalize to a list of real tuples so
    identity comparisons and sorting behave."""
    if res is None:
        return []
    return [tuple(r) for r in res]


def _seq_key(row):
    """Numeric succession order (string PK order breaks past 9);
    non-numeric seqs sort after, never 500."""
    try:
        return (0, int(row[1]), "")
    except ValueError:
        return (1, 0, row[1])


def browse(db, dui, version):
    """GET /opac/mesh/<dui>: descriptor rows, latest loaded by default.

    Queue item 7: each row carries its tree numbers from the
    mesh_tree projection at the same (dui, version) - one extra EQ
    select per surfaced row (browse surfaces at most one row per
    version of one dui, so the cost is a handful of point selects)."""
    if version:
        rows = _rows(db.select(MESH_DESC_SPACE, (dui, version)))[:RESULT_CAP]
    else:
        rows = _rows(db.select(MESH_DESC_SPACE, (dui,)))
        rows = (rows and [max(rows, key=lambda t: t[1])]) or []
    rows = rows[:RESULT_CAP]
    results = []
    for t in rows:
        tree_rows = _rows(db.select(
            MESH_TREE_SPACE, (t[0], t[1]), index=MESH_TREE_DUI_INDEX))
        results.append({
            "dui": t[0], "version": t[1], "term": t[2],
            "tree": sorted(r[0] for r in tree_rows),
        })
    ver = version or (results[0]["version"] if results else "")
    return 200, {"version": ver, "results": results}


def tree(db, tnum, version):
    """GET /opac/tree/<tnum>: subtree browse over mesh_tree.

    Exact root plus every dot-boundary descendant (C10.1145 is a
    SIBLING of C10.114, never its child). The walk pages through the
    PK in (tree_no, dui, version) order: all subtree rows form one
    contiguous lexicographic block (every string sharing the prefix
    sorts together), so the page loop stops at the first row outside
    the block. The version defaults to the latest present among the
    matched rows; ?version= narrows to it. RESULT_CAP applies to the
    ANSWER, never the version resolution (the cap can never make a
    default-version pick lie)."""
    if not MESH_TREE_RE.match(tnum):
        return 400, {"error": "bad tree number"}
    matched = []
    key = (tnum,)
    it = "GE"
    while True:
        rows = _rows(db.select_page(MESH_TREE_SPACE, key, iterator=it,
                                   limit=1000))
        if not rows:
            break
        stop = False
        for t in rows:
            no = t[0]
            if no != tnum and not no.startswith(tnum + "."):
                stop = True
                break
            matched.append(t)
            if len(matched) > RESULT_CAP:
                # collect one past the cap so the cap test can bite
                stop = True
                break
        if stop or len(rows) < 1000:
            break
        key = rows[-1][:3]
        it = "GT"
    if not version:
        version = max((t[2] for t in matched), default="")
    rows = [t for t in matched if t[2] == version]
    results = [{"dui": t[1], "tree_no": t[0], "term": t[3]}
               for t in rows[:RESULT_CAP]]
    return 200, {"root": tnum, "version": version, "results": results}


def facet(db, dui, version, status, qual=""):
    """GET /opac/facet/<dui>: mesh_edge rows for one descriptor.

    Item-13 shape: qualifier rows (qual != "") are per-heading
    refinements; the facet stays one row per work, so only descriptor
    rows (qual == "") are counted, whose status is the bare edge's.

    ?qual=<QUI> (queue item 5): narrows the work set to works carrying
    that depth-4 leaf at the SAME resolved version (the loader's
    parent-by-construction guarantee means a version that carries any
    qual leaf also carries the descriptor rows). The descriptor row
    still surfaces - one row per work - and the qualifier rows never
    surface as results. Malformed QUI -> 400 (fail loud, never a
    silent ignore)."""
    if qual and not MESH_QUI_RE.match(qual):
        return 400, {"error": "bad qualifier"}
    all_rows = _rows(db.select(MESH_EDGE_SPACE, (dui,),
                                index=MESH_EDGE_DUI_INDEX))
    rows = [t for t in all_rows if t[3] == ""]
    if not version:
        version = max((t[2] for t in rows), default="")
    rows = [t for t in rows if t[2] == version]
    if status == "all":
        status_filter = "all"
    elif status:
        status_filter = status
        rows = [t for t in rows if t[4] == status]
    else:
        status_filter = "default-indexed"
        rows = [t for t in rows if t[4] in DEFAULT_INDEXED]
    if qual:
        # works carrying the refinement leaf at the resolved version;
        # the qualifier row's own status never surfaces (the descriptor
        # row's status does)
        qworks = {t[0] for t in all_rows
                  if t[3] == qual and t[2] == version}
        rows = [t for t in rows if t[0] in qworks]
    # PI ruling (Dec 16 2026, Mark; tiebreak amended same night): the
    # facet window is the MOST RECENT works - publication year DESC
    # (tightened to 20, FACET_WINDOW, by the Dec 17 2026 PI ruling:
    # the display set)
    # (the citation space's year; unknown years sort LAST), ties by
    # FIRST AUTHOR ASC, then work_id ASC (deterministic). The
    # catalog-added backup-date fallback Mark ruled is the RECORDED
    # TODO: the projections carry no ingest stamp, and none is invented
    # here; unknown-year rows keep their after-every-dated-row position
    # until the stamp slice lands. Sort FIRST, cap SECOND: the window
    # is the top of the sorted set, never a truncated head of select
    # order. The year/author/title join is per-work PK gets on the filtered
    # set (pilot band, like the whole-set walk; the full-scale recorded
    # TODO is a (dui,version,work_id,year) index or a Lua-side sort).
    years = {}
    firsts = {}
    titles = {}
    for t in rows:
        if t[0] not in years:
            crow = _rows(db.select(CITATION_SPACE, (t[0],)))
            years[t[0]] = crow[0][2] if crow else ""
            firsts[t[0]] = crow[0][5] if crow else ""
            titles[t[0]] = crow[0][1] if crow else ""

    def _recency(t):
        y = years.get(t[0], "")
        if y.isdigit():
            return (0, -int(y), firsts.get(t[0], ""), t[0])
        return (1, 0, firsts.get(t[0], ""), t[0])

    rows.sort(key=_recency)
    results = [{"work_id": t[0], "first_author": firsts.get(t[0], ""),
                "title": titles.get(t[0], ""),
                "status": t[4], "year": years.get(t[0], "")}
               for t in rows[:FACET_WINDOW]]
    return 200, {
        "dui": dui,
        "version": version,
        "status_filter": status_filter,
        "qual_filter": qual,
        "sort": "year_desc",
        "results": results,
    }


def abstract(work_id):
    """GET /opac/abstract/<work_id>: the sidecar relay (Tier 3).

    The abstracts slice (Dec 18 2026): one on-demand read relayed from
    the loopback sidecar (ILS_ABS_SIDECAR, default
    http://127.0.0.1:8081) - abstracts live in the globals only and
    are never projected. ABSENT vs UNAVAILABLE, the honest line: the
    sidecar answers 200 with "" when the work carries no abstract (an
    honest EMPTY, the descriptor-lookup convention), but if the sidecar
    itself is DOWN the answer is 503 {"error": "abstracts unavailable"}
    (the projection-unavailable posture). The env is read at CALL time
    so tests and deploys can retarget without reimport.
    """
    import urllib.request
    base = os.environ.get("ILS_ABS_SIDECAR", "http://127.0.0.1:8081")
    url = "%s/abs/%s" % (base.rstrip("/"),
                         urllib.parse.quote(work_id, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            body = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return 503, {"error": "abstracts unavailable"}
    return 200, {"work_id": body.get("work_id", work_id),
                 "abstract": body.get("abstract", "")}


_POSTINGS_TTL = 600.0   # seconds; the bounded-staleness cache ruling
_postings_cache = {}    # (dui, version) -> (monotonic_time, count)
_postings_lock = threading.Lock()


def descriptor_postings(db, dui, version):
    """The POSTINGS count for one descriptor: the number of DISTINCT
    works carrying it at this version (bare mesh_edge rows, one per
    work, ALL statuses - the store's population, not a display
    window's). Mark's spec, Jan 1 2027: the record page shows each
    MeSH heading with its postings to the right.

    THE TTL CACHE (Mark's Jan 1 2027 ruling): the walk is cached
    in-process for POSTINGS_TTL seconds - the count is stable
    between refreshes, so repeat renders pay one walk per TTL, not
    one per page. HONESTY CONTRACT: a refresh re-pours the store
    WITHOUT restarting this process, so a cached count may be up to
    POSTINGS_TTL seconds stale; that bound is the disclosure. The
    cache is capped (cleared whole at 4096 entries - rare, cheap,
    honest). RETIREMENT PATH: the loader-maintained counter space
    (queued full-scale TODO) makes this O(1) at the store and the
    cache retires with the facet's own full-scale TODO.
    """
    now = time.monotonic()
    key = (dui, version)
    with _postings_lock:
        hit = _postings_cache.get(key)
        if hit and now - hit[0] < _POSTINGS_TTL:
            return hit[1]
    rows = _rows(db.select(MESH_EDGE_SPACE, (dui,),
                            index=MESH_EDGE_DUI_INDEX))
    n = len({t[0] for t in rows if t[3] == "" and t[2] == version})
    with _postings_lock:
        if len(_postings_cache) >= 4096:
            _postings_cache.clear()
        _postings_cache[key] = (now, n)
    return n


def author_postings(db, normkey):
    """The POSTINGS count for one author name string (Phase A of
    the Author Index Program, Mark's Jan 1 2027 rulings): distinct
    works carrying this normalized name key. The same TTL-cache
    pattern as the MeSH postings - one namespaced cache, the same
    honesty contract (bounded staleness, disclosed in the docstring
    there), the same counter-space retirement path. The count is
    per NAME STRING, not per person: the homonym/synonym disclosure
    lives on the author page when Phase B ships it."""
    now = time.monotonic()
    key = ("author", normkey)
    with _postings_lock:
        hit = _postings_cache.get(key)
        if hit and now - hit[0] < _POSTINGS_TTL:
            return hit[1]
    rows = _rows(db.select(WORK_AUTHOR_SPACE, (normkey,),
                            index=WORK_AUTHOR_NORM_INDEX))
    n = len({t[0] for t in rows})
    with _postings_lock:
        if len(_postings_cache) >= 4096:
            _postings_cache.clear()
        _postings_cache[key] = (now, n)
    return n


def author(db, normkey):
    """The AUTHOR face (Phase B, B3; the executable spec's test_04
    contract): the reverse walk - the works carrying one name
    string - plus the authority status and the NAME-VS-PERSON
    disclosure as a FIRST-CLASS field.

    Window honesty: the works list renders the first AUTHOR_WINDOW
    rows; works_total carries the true count (a name carried by
    hundreds of works is a postings fact, not a rendering fact).

    Status honesty: auth_id is the exact-key ^authRef projection
    hit ("" when uncontrolled, disclosed, never faked); the
    authority record's display form is the AUTHORIZED heading,
    never the poured string re-dressed.

    The disclosure (R0.5 s7, the Torvik-Smalheiser grounding):
    this page is about a NAME STRING. One string may be one
    person, several homonyms, or one synonym among many; authority
    control links what is safe to link (the exact-key rule), and
    the judgments layer records what only a human can decide.
    Person disambiguation is the meshgraph program's probabilistic
    layer, downstream, consuming these records as evidence."""
    if not normkey:
        return 404, {"error": "not found"}
    rows = _rows(db.select(WORK_AUTHOR_SPACE, (normkey,),
                           index=WORK_AUTHOR_NORM_INDEX))
    if not rows:
        return 404, {"error": "no works carry this name string"}
    auth_id = ""
    heading = None
    ref_rows = _rows(db.select(NAMEREF_SPACE, (normkey,)))
    if ref_rows:
        auth_id = ref_rows[0][1]
    if auth_id:
        arec = _rows(db.select(AUTHORITY_SPACE, (auth_id,)))
        if arec:
            heading = {"display": arec[0][1], "type": arec[0][2],
                       "source": arec[0][3]}
    works = []
    for t in rows[:AUTHOR_WINDOW]:
        wid = t[0]
        crow = _rows(db.select(CITATION_SPACE, (wid,)))
        c = crow[0] if crow else None
        works.append({
            "work_id": wid,
            "seq": t[1],
            "display_name": t[2],
            "title": c[1] if c else "",
            "year": c[2] if c else "",
            "first_author": c[5] if c else "",
        })
    return 200, {
        "normkey": normkey,
        "auth_id": auth_id,
        "heading": heading,
        "works": works,
        "works_total": len(rows),
        "works_window": AUTHOR_WINDOW,
        "disclosure": {
            "name": ("This page answers a NAME STRING, exactly as "
                     "the sources present it. String equality is "
                     "the only automatic link (the exact-key rule)."),
            "person": ("A string may be one person, several people "
                       "who share it (homonyms), or one form among "
                       "many for the same person (synonyms) - an "
                       "estimated two-thirds of biomedical author "
                       "names are vulnerable to one or the other "
                       "(Torvik & Smalheiser 2009). Human "
                       "judgments, recorded with rationale, move a "
                       "name to a controlled heading; the "
                       "probabilistic person layer is downstream."),
        },
    }


def citation(db, work_id, meshsort=""):
    """GET /opac/citation/<work_id>: one work's projected record.

    Citation view Phase A+B (Dec 18 2026 PI ruling, Mark): one PK get
    on the citation space + one mesh_edge prefix scan for the work's
    BARE descriptor rows (the Tier 1 chips; qualifier rows never
    surface - the facet's one-row-per-descriptor shape). The byline
    is the FULL verbatim byline (evidence, not identity; the
    linking-records slice owns canonical identities); doi and pmcid
    are the record-carried Tier 1 link fields, "" when absent -
    outbound links are built by the CLIENT from these fields, never
    invented here. Absent work_id is an EMPTY 200, never an error
    (the descriptor-lookup convention: absent = an empty answer).

    Outbound citations (citation-layer slice, Dec 19 2026): the
    work's cite_edge rows - in-subset PMID->PMID edges written by
    ils/load/ref_loader.py from the staged PubMed reference lists,
    REBUILD-BACKED (the succession/issn_redirect no-trigger pattern;
    ^citeEdge carries no ZCHG trigger defs, so new edges appear on
    the rebuild cadence - recorded honestly, never hidden). Each
    cited work is enriched with title/year/first_author from the
    citation space (PK gets, memtx-trivial at the per-record scale);
    an in-subset cited work with no citation tuple (the titleless-
    skipped class) renders empty fields, never an error. CITES_WINDOW
    bounds the rendered list; citations_total carries the true count.
    Row order is the engine's $ORDER (PMID order), not reading-list
    recency - the record is a bibliographic record, not the facet's
    reading list.

    Cited-by (the inbound leg's rendering, Dec 20 2026): the reverse
    of the outbound block - the dst_src tree index (born with the
    space in the Dec 19 slice, so no schema change ever came due)
    answers the works that cite this one; each citing work is
    enriched from the citation space exactly as the outbound rows
    are (empty fields when no tuple), the same CITES_WINDOW bound
    with the true count in cited_by_total, the same absent =
    empty-200 convention. The space carries both bucket references
    ("pubmed") and iCite inbound sightings ("icite") since the
    frontier walk - source-agnostic here, the tag lives in the
    engine's ^citeEdge value.

    MeSH headings display (Dec 20 2026, Mark): the descriptor
    chips carry dn + term. dn is the 1-based position in the
    mesh_edge PK scan order (DUI then version - MeSH's canonical
    UI order; the store has no per-citation source order, so
    this IS the Dn, recorded honestly). Each chip joins
    mesh_desc at (dui, version) for its term; an absent desc
    row (dangling DUI) renders term: null, never invented.
    ?meshsort=az (DEFAULT, the Dec 31 2026 PI ruling: patrons read
    headings alphabetically) sorts by the casefolded term (nulls
    last, DUI tiebreak) with every row keeping its dn;
    ?meshsort=dn answers UI order. Any other value is a 400 (the
    facet's bad-qualifier idiom). The record echoes meshsort. The
    descriptor-level major-topic flag is NOT stored by the
    loader (major/minor lives at the qualifier depth only), so
    no descriptor asterisk is rendered - a loader-side
    extension candidate, recorded not run. Front-end render
    convention: "Dn - term" with the em dash as structure (the
    separator is a style choice, not a data field).
    """
    if meshsort and meshsort not in ("dn", "az"):
        return 400, {"error": "bad meshsort"}
    # THE NORMALIZATION (Jan 1 2027, found by the nightly verifier's
    # third run): the Dec 31 az ruling changed the ECHO ('meshsort or
    # "az"') but never normalized the param - with the param absent,
    # meshsort stays "" and the az sort below NEVER RAN while the
    # record echoed "az": the face claimed a sort it was not
    # performing. Every rehearsal passed because the stub corpus's
    # records carried ONE descriptor (trivially sorted); the live
    # four-heading record caught it. Normalize: absent param = "az",
    # the sort applies, the echo is honest.
    meshsort = meshsort or "az"
    rows = _rows(db.select(CITATION_SPACE, (work_id,)))
    if not rows:
        return 200, {"work_id": work_id, "results": []}
    t = rows[0]
    edges = _rows(db.select(MESH_EDGE_SPACE, (work_id,)))
    # MeSH headings display (Dec 20 2026, Mark): the bare
    # descriptor rows enumerated in scan order (the mesh_edge
    # PK: dui, then version - MeSH's canonical UI ordering; the
    # store has no per-citation source order, so this IS the
    # Dn, recorded honestly). Each chip joins mesh_desc at
    # (dui, version) for its term; an absent desc row (dangling
    # DUI) renders term: null, never invented.
    descriptors = []
    for i, e in enumerate((e for e in edges if e[3] == ""), 1):
        trow = _rows(db.select(MESH_DESC_SPACE, (e[1], e[2])))
        descriptors.append({
            "dn": i, "dui": e[1], "version": e[2], "status": e[4],
            "term": trow[0][2] if trow else None,
        })
    if meshsort == "az":
        # Alphabetical by heading text (casefolded); null terms
        # sort last (no text to alphabetize), DUI breaks ties.
        # Every row KEEPS its dn: the original UI-order position
        # stays visible in the sorted view (Mark's spec: the Dn
        # travels with its heading).
        descriptors = sorted(
            descriptors,
            key=lambda d: (d["term"] is None,
                           (d["term"] or "").casefold(), d["dui"]))
    author_rows = _rows(db.select(WORK_AUTHOR_SPACE, (work_id,)))
    author_rows.sort(key=lambda a: a[1])   # recorded sequence
    authors = [{"seq": a[1], "name": a[2], "normkey": a[3],
                "auth_id": a[4]} for a in author_rows]
    cite_edges = _rows(db.select(CITE_EDGE_SPACE, (work_id,)))
    citations = []
    for c in cite_edges[:CITES_WINDOW]:
        dst = c[1]
        cr = _rows(db.select(CITATION_SPACE, (dst,)))
        if cr:
            c2 = cr[0]
            citations.append({"work_id": dst, "title": c2[1],
                              "year": c2[2], "first_author": c2[5]})
        else:
            citations.append({"work_id": dst, "title": "",
                              "year": "", "first_author": ""})
    rev_edges = _rows(db.select(CITE_EDGE_SPACE, (work_id,),
                                index="dst_src"))
    cited_by = []
    for c in rev_edges[:CITES_WINDOW]:
        src = c[0]
        cr = _rows(db.select(CITATION_SPACE, (src,)))
        if cr:
            c2 = cr[0]
            cited_by.append({"work_id": src, "title": c2[1],
                             "year": c2[2], "first_author": c2[5]})
        else:
            cited_by.append({"work_id": src, "title": "",
                             "year": "", "first_author": ""})
    return 200, {"work_id": work_id, "results": [{
        "work_id": t[0], "title": t[1], "year": t[2],
        "indexing_status": t[3], "abs_ptr": t[4],
        "first_author": t[5], "byline": t[6], "doi": t[7],
        "pmcid": t[8], "descriptors": descriptors,
        # ADDITIVE (the Author Index Program, Phase A contract): the
        # full author list in recorded sequence, display forms never
        # normalized (the spec: the patron sees the name as the
        # source presents it). auth_id "" = uncontrolled (Phase B).
        "authors": authors,
        "meshsort": meshsort or "az",
        "citations": citations, "citations_total": len(cite_edges),
        "cited_by": cited_by, "cited_by_total": len(rev_edges),
    }]}


def serial(db, form):
    """GET /opac/serial/<form>: direct hit, else ISSN redirect, else 404."""
    rows = _rows(db.select(SERIAL_SPACE, (form,)))
    key = form
    fconf = None
    if not rows:
        red = _rows(db.select(ISSN_REDIRECT_SPACE, (form,)))
        if not red:
            return 404, {"error": "serial not found"}
        key = red[0][1]
        rows = _rows(db.select(SERIAL_SPACE, (key,)))
        if not rows:
            # Projection inconsistency (redirect target has no serial
            # tuple): 404 honest, never a half-serial.
            return 404, {"error": "serial not found"}
        # Queue item 6: form-conflict evidence rides the FETCHED FORM,
        # not the canonical key (the collision IS the form's), so it
        # surfaces only on this redirect path.
        fconf = _rows(db.select(ISSN_FORM_CONFLICT_SPACE, (form,)))
    title = rows[0][1]
    sucs = _rows(db.select(SUCCESSION_SPACE, (key,)))
    sucs = [s for s in sucs if s[3] != "unresolved"]  # hidden from patrons
    sucs.sort(key=_seq_key)
    succession = [{"seq": s[1], "tag": s[2], "to": s[3], "title": s[4]}
                 for s in sucs[:RESULT_CAP]]
    titles = [title] + [s["title"] for s in succession]
    body = {
        "key": key,
        "title": title,
        "succession": succession,
        "titles": titles,
    }
    con = _rows(db.select(ISSN_CONFLICT_SPACE, (key,)))
    if con:
        # Explicit conflict evidence (rebuild-backed from
        # ^entity("serial", key, "conflict", cid), written by
        # ils/tools/issn_conflict_apply.py): every distinct-title
        # claimant of the key is listed, cid-sorted, never silently
        # hidden. Present on BOTH resolution paths: the conflict rides
        # the canonical key, not the fetched form.
        body["conflict"] = [
            {"cid": r[1], "title": r[2]} for r in sorted(con)
        ]
    if fconf:
        # Queue item 6: explicit form-conflict evidence (rebuild-backed
        # from ^entity("issn", form, "conflict", cid), written by
        # ils/tools/issn_form_conflict_apply.py): the fetched form was
        # claimed by records with different serial keys, so every
        # anomaly-class claimant is listed with its own serial target -
        # the redirect path serves one serial and this array is the
        # honest list of the others (including the served one, so the
        # patron can see who else answers the form). Redirect path
        # ONLY: a direct hit fetches the serial by its own key and no
        # form collision is in play.
        body["form_conflict"] = [
            {"cid": r[1], "title": r[2], "target": r[3]}
            for r in sorted(fconf)
        ]
    return 200, body


# --- NLM-terms compliance surface (source-audit slice, Dec 14 2026).
# The public WAN OPAC is this project's first published output, and the
# NLM terms recorded in docs/data-sources.md are binding for any
# published or redistributed meshgraph output: acknowledge NLM in a
# clear and conspicuous manner, and - because the copy is refreshed on
# a cadence rather than continuously - disclose that it may not
# reflect NLM's current data. Per-source last-success stamps come from
# the guest-local node-exporter refresh textfiles (the same files
# 74-refresh.sh writes): OPERATIONAL metadata, not data - the
# projections-only serving contract is untouched. MeSH has no refresh
# stamp by design (the annual release swap is a maintenance-window
# operation; the release in force is the version every browse answers
# with), so its last_success reads null, honestly.
ABOUT_TEXTFILE_DIR = os.environ.get(
    "TEXTFILE_DIR", "/var/lib/prometheus-node-exporter/textfile")
ABOUT_SOURCES = (
    ("pubmed", "weekly (Tue 03:10 UTC)"),
    ("pubmed-supplement", "weekly (Tue 03:20 UTC)"),
    ("ctis", "weekly (Tue 03:40 UTC)"),
    ("marc", "monthly (2nd, 03:40 UTC)"),
    ("mesh", "annual (release swap in a maintenance window)"),
)
ABOUT_ACK = ("Data derived from U.S. National Library of Medicine "
             "products, including PubMed, MeSH, and NLM Catalog "
             "record data. NLM does not endorse this service.")
ABOUT_NOTICE = ("This copy is refreshed on a schedule and may not "
                "reflect NLM's current data.")


def about():
    """GET /opac/about: acknowledgment + data-currency disclosure."""
    sources = []
    for name, cadence in ABOUT_SOURCES:
        entry = {"source": name, "cadence": cadence, "last_success": None}
        try:
            with open(os.path.join(ABOUT_TEXTFILE_DIR,
                                   "ils_refresh_%s.prom" % name),
                      encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith(
                            'meshgraph_refresh_last_success{source="%s"}'
                            % name):
                        entry["last_success"] = int(line.rsplit(" ", 1)[1])
        except (OSError, ValueError, IndexError):
            pass  # no stamp yet (or an odd line): stays null, honest
        sources.append(entry)
    return 200, {"acknowledgment": ABOUT_ACK,
                 "notice": ABOUT_NOTICE,
                 "sources": sources}


# --- The search companion (item 26, cycle 2): the read-only SQLite
# FTS5 companion, the Dec 28 seam amendment ("projections + the
# read-only search companion"). ILS_FTS_DB is read at CALL time (the
# ILS_ABS_SIDECAR precedent) so tests and deploys retarget without
# reimport. Absent companion = 503, the projection-unavailable
# posture (an unreachable index never masquerades as an empty one).
FTS_FIELDS = {
    "title": ("title",),
    "title,abstract": ("title", "abstract"),
    "all": ("title", "title_alt", "title_uniform", "title_series",
            "abstract"),
}
# bm25 per-column weights (the relevance TIEBREAK since the Dec 31
# 2026 PI ruling: the hit list orders YEAR DESC, newest first, with
# bm25 ranking within the same year; unknown-year rows ('') sort
# last by the string DESC). The primary title still leads the
# tiebreak; the unfilled columns are zeroed until their pours exist.
# Column order = the companion schema's.
FTS_WEIGHTS = (10.0, 0.0, 0.0, 0.0, 0.0)
SEARCH_Q_CAP = 256
SEARCH_LIMIT_DEFAULT = 20
SEARCH_LIMIT_MAX = 100
SEARCH_OFFSET_MAX = 10000
# --- The result-graph window contract (item 26b, the graph-view
# slice, Dec 31 2026). The graph draws THE SEARCH RESULT WINDOW - the
# same window, the same params, the same companion - never the whole
# neighborhood: GRAPH_WINDOW nodes at most (the search limit already
# caps at SEARCH_LIMIT_MAX=100; the graph window is the tighter bound).
# Two edge classes, published-vs-inferred distinguishable BY DESIGN
# (the binding requirement): "cites" rows carry their cite_edge
# source tag verbatim; "shared_mesh" rows carry algorithm + weight +
# the shared DUI list. The inferred class is the only heuristic edge
# class in v0 (the survey's honesty line: similarity edges are
# LABELED as inferred, never dressed as relationships).
GRAPH_WINDOW = 50
# The inferred class can be dense (co-indexed works share descriptors
# by construction); the rendered edge set is capped by weight (desc)
# with a deterministic (src, dst) tiebreak, and the response carries
# BOTH totals and rendered counts so the cap is disclosed, never
# silent (the RESULT_CAP wire-honesty idiom).
GRAPH_EDGE_CAP = 200
# Per-edge disclosure caps: the shared-DUI list is capped with the
# true count alongside (a 40-heading pair shows 20 + shared_total).
GRAPH_SHARED_LIST_CAP = 20
GRAPH_DESC_CAP = 8


def graph(db, q, fields="title,abstract", limit="", offset=""):
    """GET /opac/graph?q=&fields=&limit=&offset= (item 26b).

    THE SEARCH RESULT WINDOW AS A NODE GRAPH (the result-graph slice,
    Dec 31 2026; the 26b survey's meshgraph-native reading: the
    published systems drew topical similarity as a proxy - this route
    draws the engine's OWN typed, provenance-carrying edges, published
    vs inferred distinguishable by design).

    Contract: the query gate is SEARCH'S OWN GATE (this calls search()
    and propagates its 400/503 untouched - one gate, never a second);
    the window is the search result set capped at GRAPH_WINDOW nodes;
    every edge is INTER-RESULT (edges to works outside the window are
    out of the drawing by construction, and the node count plus the
    window list make the drawing's population auditable).

    Two edge classes:
      "cites" - published outbound citation edges among the window's
      works, read from the cite_edge projection (the ref_loader /
      iCite-frontier rows; the row's source tag rides verbatim as
      "source", the citation view's own data, never re-derived here).
      "shared_mesh" - INFERRED co-indexing: two window works sharing
      one or more bare MeSH descriptors (qual == "" rows only, the
      facet's one-row-per-descriptor shape; DUIs deduped across
      versions - superseded descriptor versions coexist by doctrine,
      and co-indexing is a DUI-level fact). Carries "algorithm",
      "weight" (shared-heading count) and the capped "shared" DUI
      list with "shared_total".

    Nodes carry their bare descriptor DUI list (capped, with
    descriptors_total) and their graph degree. Clusters group nodes
    by PRIMARY descriptor (their first bare DUI in mesh_edge scan
    order - MeSH's canonical UI order, the citation view's Dn canon);
    the cluster's term joins mesh_desc at (dui, latest version) and
    renders null for a dangling DUI (never invented). Works with no
    MeSH headings cluster under dui null (the unfiled column).

    All selects are point selects (PK gets and per-work prefix scans
    on spaces the citation view already reads this way) - pilot band
    by construction; a window-graph at scale is the recorded TODO
    (the same shape as the facet's walk-vs-window TODO).
    """
    st, obj = search(q, fields, limit, offset)
    if st != 200:
        return st, obj
    window = [w["work_id"] for w in obj.get("results", [])]
    winset = set(window)
    # per-work bare descriptor DUIs, deduped across versions, first-seen
    # (mesh_edge PK scan) order preserved - the primary descriptor IS
    # the first element
    descs = {}
    for wid in window[:GRAPH_WINDOW]:
        rows = _rows(db.select(MESH_EDGE_SPACE, (wid,)))
        seen = set()
        out = []
        for r in rows:
            if r[3] == "" and r[1] not in seen:
                seen.add(r[1])
                out.append(r[1])
        descs[wid] = out
    window = window[:GRAPH_WINDOW]
    winset = set(window)
    # published edges: outbound cites among the window's works
    cites = []
    for wid in window:
        for c in _rows(db.select(CITE_EDGE_SPACE, (wid,))):
            if c[1] in winset:
                cites.append({
                    "src": wid, "dst": c[1], "class": "cites",
                    "source": (c[2] if len(c) > 2 else ""),
                    "weight": 1,
                })
    cites.sort(key=lambda e: (e["src"], e["dst"]))
    # inferred edges: bare-descriptor co-indexing among window pairs
    inferred = []
    wsets = {wid: set(descs[wid]) for wid in window}
    for i, a in enumerate(window):
        for b in window[i + 1:]:
            common = [d for d in descs[a] if d in wsets[b]]
            if common:
                inferred.append({
                    "src": a, "dst": b, "class": "shared_mesh",
                    "algorithm": "bare_descriptor_overlap",
                    "weight": len(common),
                    "shared": common[:GRAPH_SHARED_LIST_CAP],
                    "shared_total": len(common),
                })
    inferred.sort(key=lambda e: (-e["weight"], e["src"], e["dst"]))
    inferred_rendered = inferred[:GRAPH_EDGE_CAP]
    # degree over the RENDERED edge set (what the drawing shows)
    deg = {wid: 0 for wid in window}
    for e in cites + inferred_rendered:
        deg[e["src"]] += 1
        deg[e["dst"]] += 1
    # clusters by primary descriptor; term joins mesh_desc at the
    # latest version (the browse canon); dangling DUI renders term null
    prim = {wid: (descs[wid][0] if descs[wid] else "") for wid in window}
    groups = {}
    for wid in window:
        groups.setdefault(prim[wid], []).append(wid)
    clusters = []
    for dui in sorted(groups, key=lambda d: (d == "", d)):
        term = None
        if dui:
            trows = _rows(db.select(MESH_DESC_SPACE, (dui,)))
            if trows:
                term = max(trows, key=lambda t: t[1])[2]
        clusters.append({"dui": dui or None, "term": term,
                         "works": groups[dui]})
    nodes = []
    for w in obj["results"][:GRAPH_WINDOW]:
        wid = w["work_id"]
        nodes.append({
            "work_id": wid, "title": w["title"], "year": w["year"],
            "status": w["status"], "first_author": w["first_author"],
            "descriptors": descs[wid][:GRAPH_DESC_CAP],
            "descriptors_total": len(descs[wid]),
            "degree": deg.get(wid, 0),
        })
    return 200, {
        "q_len": obj.get("q_len", 0), "fields": obj.get("fields", ""),
        "total": obj.get("total", 0), "limit": obj.get("limit"),
        "offset": obj.get("offset"),
        "window": window,
        "nodes": nodes,
        "edges": cites + inferred_rendered,
        "edge_counts": {
            "cites": len(cites), "cites_rendered": len(cites),
            "shared_mesh": len(inferred),
            "shared_mesh_rendered": len(inferred_rendered),
        },
        "clusters": clusters,
    }


def window_has_relations(db, work_ids):
    """Would the result graph draw ANY edge for this window? (Mark's
    spec, Dec 31 2026: suppress the graph option when the result set
    is relationally empty - no inter-window citations, no shared bare
    descriptors; the two edge classes the graph route draws, and
    nothing else, by construction.) Early-exits on the first edge;
    reads the same spaces the graph route reads, in the same shapes
    (a boolean, cheaper than the drawing itself). Pilot band: ~2
    point selects per window work, the same cost class as the graph
    page's own node reads."""
    win = list(dict.fromkeys(w for w in work_ids if w))
    if len(win) < 2:
        return False
    winset = set(win)
    descs = {}
    for wid in win:
        rows = _rows(db.select(MESH_EDGE_SPACE, (wid,)))
        seen = set()
        out = []
        for r in rows:
            if r[3] == "" and r[1] not in seen:
                seen.add(r[1])
                out.append(r[1])
        descs[wid] = out
    for i, a in enumerate(win):
        for b in win[i + 1:]:
            if set(descs[a]) & set(descs[b]):
                return True
    for wid in win:
        for c in _rows(db.select(CITE_EDGE_SPACE, (wid,))):
            if c[1] in winset:
                return True
    return False


def _int_param(raw, default, cap):
    """Sanitized int query param: default when absent, capped, None
    (-> the caller 400s) when malformed or negative."""
    if raw in ("", None):
        return default
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None
    if v < 0:
        return None
    return min(v, cap)


def _fts_match(q, colspec):
    """The tokenize-and-quote gate (the Dec 31 2026 PI ruling, after
    Mark's live 'The X-Files' probe 400'd with the engine's own 'no
    such column: Files'): FTS5 is a query LANGUAGE, and bare patron
    punctuation collided with its grammar - the hyphen was read as a
    column-filter operator and the following word as a column name.
    Every whitespace-separated patron token is now a QUOTED FTS5
    string literal, so punctuation can NEVER become grammar; pure
    punctuation tokens are dropped; the remainder ANDs. Returns ""
    for a query with no usable tokens (the honest-empty class).
    Belt and suspenders: the sqlite OperationalError 400 path stays
    - if a future column set or tokenizer change reopens a syntax
    class, the gate still fails loud, never 500."""
    toks = []
    for t in q.split():
        if not any(c.isalnum() or ord(c) >= 128 for c in t):
            continue
        toks.append('"%s"' % t.replace('"', '""'))
    if not toks:
        return ""
    body = " ".join(toks)
    if colspec is None:
        return body
    return "{%s} : (%s)" % (colspec, body)


def search(q, fields="title,abstract", limit="", offset=""):
    """GET /opac/search?q=&fields=&limit=&offset= (item 26, cycle 2).

    THE QUERY GATE (fail loud, never fail-open - the fuzz panel's
    pathological set exists to bite this): length-capped UTF-8,
    fields whitelisted, ints sanitized, and an FTS5 MATCH syntax
    error is answered 400 with the engine's own reason, never a 500
    and never a permissive fallback. An empty query is an honest
    empty (the descriptor-lookup convention). Per-request read-only
    connection (sqlite connections are not thread-safe to share;
    the open is cheap, the page cache is the OS's).
    """
    if fields not in FTS_FIELDS:
        return 400, {"error": "bad fields"}
    try:
        q = "" if q is None else str(q)
    except Exception:
        return 400, {"error": "bad query"}
    if len(q.encode("utf-8")) > SEARCH_Q_CAP:
        return 400, {"error": "bad query",
                     "detail": "query over %d bytes" % SEARCH_Q_CAP}
    lim = _int_param(limit, SEARCH_LIMIT_DEFAULT, SEARCH_LIMIT_MAX)
    off = _int_param(offset, 0, SEARCH_OFFSET_MAX)
    if lim is None or off is None:
        return 400, {"error": "bad limit/offset"}
    if not q.strip():
        return 200, {"q_len": 0, "fields": fields, "total": 0,
                     "results": [], "limit": lim, "offset": off}
    path = os.environ.get("ILS_FTS_DB",
                          "/var/lib/ils/fts/companion.sqlite")
    if not os.path.isfile(path):
        return 503, {"error": "search unavailable"}
    if fields == "all":
        match = _fts_match(q, None)
    else:
        match = _fts_match(q, " ".join(FTS_FIELDS[fields]))
    if not match:
        # every token was pure punctuation: nothing to match - the
        # honest-empty class, never an error (the empty-q convention)
        return 200, {"q_len": len(q), "fields": fields, "total": 0,
                     "results": [], "limit": lim, "offset": off}
    uri = "file:%s?mode=ro" % quote(path)
    db = sqlite3.connect(uri, uri=True)
    try:
        try:
            total = db.execute(
                "SELECT count(*) FROM works WHERE works MATCH ?",
                (match,)).fetchone()[0]
            rows = db.execute(
                "SELECT work_id, title, status, year, first_author,"
                " snippet(works, 0, '', '', ' ... ', 14) FROM works"
                " WHERE works MATCH ?"
                " ORDER BY year DESC, bm25(works, %s)"
                " LIMIT ? OFFSET ?"
                % ", ".join(str(w) for w in FTS_WEIGHTS),
                (match, lim, off)).fetchall()
        except sqlite3.OperationalError as exc:
            return 400, {"error": "bad query", "detail": str(exc)}
    finally:
        db.close()
    results = [{"work_id": r[0], "title": r[1], "status": r[2],
                "year": r[3], "first_author": r[4], "snippet": r[5]}
               for r in rows]
    return 200, {"q_len": len(q), "fields": fields, "total": total,
                 "results": results, "limit": lim, "offset": off}


def _auth_class(auth_header):
    """Bearer token -> its class; None when missing/unknown (401)."""
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header[len("Bearer "):].strip()
    for known, cls in STAFF_TOKENS.items():
        if hmac.compare_digest(known, token):
            return cls
    return None


def staff_space_count(db, name, auth_header):
    """GET /staff/space/<name>/count: 401 / 403 / 404 / 200."""
    cls = _auth_class(auth_header)
    if cls is None:
        return 401, {"error": "unauthorized"}
    if cls != STAFF_CLASS:
        return 403, {"error": "forbidden"}
    if name not in KNOWN_SPACES:  # allowlist: name never hits eval raw
        return 404, {"error": "unknown space"}
    res = db.eval("return box.space.%s:count()" % name)
    count = list(res)[0]
    return 200, {"space": name, "count": int(count)}


def _one(qs, name):
    vals = qs.get(name)
    return vals[0] if vals else ""


def route(path_and_query, auth_header):
    """Pure dispatch: (status, JSON-able object). Never raises for a
    well-formed request; ProjectionUnavailable propagates to the 503
    path."""
    u = urlsplit(path_and_query)
    segs = [unquote(s) for s in u.path.split("/") if s]
    qs = parse_qs(u.query)
    db = DB
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "mesh":
        return browse(db, segs[2], _one(qs, "version"))
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "tree":
        return tree(db, segs[2], _one(qs, "version"))
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "facet":
        return facet(db, segs[2], _one(qs, "version"),
                    _one(qs, "status"), _one(qs, "qual"))
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "citation":
        return citation(db, segs[2], _one(qs, "meshsort"))
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "author":
        return author(db, segs[2])
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "abstract":
        return abstract(segs[2])
    if len(segs) == 3 and segs[0] == "opac" and segs[1] == "serial":
        return serial(db, segs[2])
    if len(segs) == 2 and segs[0] == "opac" and segs[1] == "search":
        return search(_one(qs, "q"), _one(qs, "fields") or "title,abstract",
                      _one(qs, "limit"), _one(qs, "offset"))
    if len(segs) == 2 and segs[0] == "opac" and segs[1] == "graph":
        return graph(db, _one(qs, "q"), _one(qs, "fields") or "title,abstract",
                     _one(qs, "limit"), _one(qs, "offset"))
    if (len(segs) == 4 and segs[0] == "staff" and segs[1] == "space"
            and segs[3] == "count"):
        return staff_space_count(db, segs[2], auth_header)
    if len(segs) == 2 and segs[0] == "opac" and segs[1] == "about":
        return about()
    return 404, {"error": "not found"}


def _send_json(handler, status, obj, extra=()):
    body = json.dumps(obj).encode("utf-8")
    handler.send_response(status)
    for k, v in extra:
        handler.send_header(k, v)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _send_raw(handler, status, body, ctype):
    """The UI face's sender (item 26, cycle 1): str (HTML) or bytes
    (static) bodies with an explicit content type. The JSON face is
    untouched - separate sender, separate namespace, no negotiation."""
    if isinstance(body, str):
        body = body.encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "ils-opac/1"
    protocol_version = "HTTP/1.1"
    # Nagle off: _send_json writes headers and body as two segments;
    # with Nagle on, the body waits for a delayed ACK of the headers
    # (found live + reproduced Dec 2 2026: p50 44.0ms per browse on the
    # guest AND in a stubbed sandbox bench, all latency clustered at
    # the ~40ms delayed-ACK timer; TCP_NODELAY drops it to ~1ms).
    disable_nagle_algorithm = True

    def do_GET(self):
        # The human face (item 26, cycle 1): dispatch / and /ui/* to
        # ui.route_ui BEFORE the JSON route. Lazy import (belt and
        # suspenders: package form, direct form, then the module's own
        # dir on sys.path) - no circular import at module load, and no
        # dependency on the unit's launch shape. THE ENVELOPE (found
        # live Dec 28: a raising UI page dropped the connection with an
        # empty reply instead of answering; the JSON face always had
        # this - the UI face gets the same honest posture): any UI
        # failure renders a real page, and the journal carries the
        # traceback. The error pages are INLINE: they must render even
        # if ui itself is the thing that broke.
        u0 = urlsplit(self.path)
        segs0 = [unquote(s) for s in u0.path.split("/") if s]
        if not segs0 or segs0[0] == "ui":
            try:
                try:
                    from ils.opac import ui
                except ImportError:
                    try:
                        import ui
                    except ImportError:
                        sys.path.insert(
                            0, os.path.dirname(os.path.abspath(__file__)))
                        import ui
                res = ui.route_ui(segs0, parse_qs(u0.query),
                                  self.headers.get("Authorization", ""))
                if len(res) == 3:
                    _send_raw(self, res[0], res[1], res[2])
                else:
                    _send_raw(self, res[0], res[1],
                              "text/html; charset=utf-8")
            except ProjectionUnavailable:
                _send_raw(self, 503, (
                    "<!DOCTYPE html><html lang=\"en\"><head>"
                    "<meta charset=\"utf-8\"><title>503</title></head>"
                    "<body><h1>503</h1><p>The catalog's data layer is "
                    "unreachable right now. Nothing is wrong with the "
                    "page you asked for.</p>"
                    "<p><a href=\"/\">Home</a></p></body></html>"),
                    "text/html; charset=utf-8")
            except Exception:
                log.exception("ui internal error: %s", self.path)
                _send_raw(self, 500, (
                    "<!DOCTYPE html><html lang=\"en\"><head>"
                    "<meta charset=\"utf-8\"><title>500</title></head>"
                    "<body><h1>500</h1><p>Something failed while "
                    "rendering this page. The failure is recorded in "
                    "the server log.</p>"
                    "<p><a href=\"/\">Home</a></p></body></html>"),
                    "text/html; charset=utf-8")
            return
        try:
            status, obj = route(self.path,
                                self.headers.get("Authorization", ""))
        except ProjectionUnavailable as exc:
            log.error("projection unavailable: %s", exc)
            status, obj = 503, {"error": "projection unavailable"}
        except Exception:
            log.exception("internal error")
            status, obj = 500, {"error": "internal error"}
        _send_json(self, status, obj)

    def _method_not_allowed(self):
        _send_json(self, 405, {"error": "method not allowed"},
                   extra=(("Allow", "GET"),))

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = \
        _method_not_allowed

    def log_message(self, fmt, *args):  # route access logs to stdout
        log.info("%s %s", self.address_string(), fmt % args)


def main() -> int:
    global DB
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    DB = TarantoolDB()
    try:
        DB.bootstrap()
    except Exception as exc:
        log.error("Tarantool unreachable at %s:%d (%s); exiting "
                  "(systemd restarts)", TNT_HOST, TNT_PORT, exc)
        return 1
    httpd = ThreadingHTTPServer((BIND, PORT), Handler)
    log.info("ils-opac listening on %s:%d", BIND, PORT)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
