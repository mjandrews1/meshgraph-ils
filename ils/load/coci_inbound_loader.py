#!/usr/bin/env python3
r"""coci_inbound_loader.py - the INBOUND citation leg's DOI arm
(Dec 20 2026, the COCI slice; the second source after icite, the
corpus-growth ledger's doi-space walker).

THE SLICE'S MEASURED INPUTS (all printed-not-assumed, the Dec 20
probe + the raw dump /root/coci_probe_out.json):
  COCI v2 live contract: GET
  https://api.opencitations.net/index/v2/citations/doi:<doi>
  answers a JSON ARRAY of rows, one row per citing work:
  {"oci": ..., "citing": "omid:br/N doi:X [pmid:Y openalex:Z]",
   "cited": "omid:br/N doi:<asked doi> [pmid:our pmid ...]",
   "creation": "2025", "timespan": "P26Y", "journal_sc", "author_sc"}
  - one call per doi, 180/min HARD rate limit -> CALL_SLEEP 0.35s
    (a full ~20k-doi sweep is ~2h one-time, under nohup);
  - THE DUMP'S OWN TELL (measured, Dec 20): the CITING soup often
    carries NO pmid: token at all (the first sampled rows carry only
    doi + openalex) - so the resolution order below is load-bearing,
    not defensive; the census prints the true ratio;
  - the CITED soup names the asked doi (and usually our own pmid) -
    the free sanity gate on every row.
  iCite live contract (the --enrich pass, the proven phase-2 route):
  GET https://icite.od.nih.gov/api/pubs?pmids=... answers
  {"data": [...]} up to 200 pmids/call; pub fields pmid/title/doi/
  year/authors/cited_by as measured Dec 20.

THE RESOLUTION ORDER (the citer's work id, from the citing soup):
  1. a pmid: token wins - src = "PMID_<pmid>" (the namespace
     contract, asserted at every write boundary - the ref_loader
     heal's lesson);
  2. else a doi: token, lowercased, against the census-built
     doi->wid map (the sweep population's own dois, ~20k entries,
     in-memory) - an in-corpus match joins the graph by doi;
  3. else DEFERRED, counted honestly in the census and bookkeeping
     (^load("coci","deferred")) - NO id is invented (no openalex id
     class, no doi-derived key form: the work-id namespace decision
     is not a loader's to make; the deferral is the recorded ruling,
     revisitable with its measured size in hand).

THE WRITE CONTRACTS (mirroring icite_inbound_loader, printed from
the engine before authoring):
  ^citeEdge("PMID_src","PMID_dst") = "coci" (KEEP-FIRST: an existing
  pair keeps its "pubmed" or "icite" tag - the verbatim ReferenceList
  outranks everything, iCite outranks COCI; a COCI sighting of a
  known pair counts as a coci-dupe, never a rewrite);
  the MINIMAL stub for out-of-corpus pmid-identified citers:
  ^entity("work","PMID_x") = "" (until --enrich names it)
  ^entity("work","PMID_x","indexing_status") = "coci_stub" (the
  honest status class, mirroring icite_stub)
  ^record("coci","PMID_x") = "coci-api~coci~<date>~PMID_x" (the
  provenance stamp; the ^record family census gains its sixth
  member: avail, marc, openlibrary, pubmed, icite, coci);
  in-corpus citers are NEVER stubbed; a citer already named by
  icite keeps icite's node and stamp (the family holds exactly the
  works FIRST-named by COCI - which is why --enrich walks it).

MEMBERSHIP (honest and simple): the in-corpus set is EVERY
PMID_-prefixed node of ^entity("work",...) - the full family walk,
which INCLUDES previously-born stubs (they serve, they are works;
a rerun therefore reclassifies run-1 stubs as in-corpus members,
their edges counting as dupes under KEEP - idempotence with honest
reclassification). Non-PMID ids (the MARC stratum) are not members
and cannot be citers by the resolution order anyway. The doi part
is read only for member nodes: the sweep population is every
member whose ^entity("work",wid,"doi") part is non-empty.

--max MEMBERSHIP RULE (the icite smoke's live catch, baked in):
--max bounds only what we ASK COCI about; the membership set and
the doi->wid map are ALWAYS the full family - the census must not
lie.

--enrich (phase 2, DEFAULT OFF - the cost center is Mark's ruling
AFTER the census prints the stub population and its iCite batch
arithmetic): walks the ^record("coci",...) family (exactly the
COCI-born stubs), batches their pmids through the iCite endpoint
(200/call), and the stub learns what iCite can name, KEEP-gated on
a non-empty title (a stub icite already enriched skips; the
honest-absent rule mirrors icite exactly: absent pmcid/serial/
journal/availability stay absent).

PROJECTION (recorded, not solved here): ^entity work writes are the
daemon's core family - stubs project incrementally; ^citeEdge
lands in cite_edge at the NEXT REBUILD (the recorded runpy form,
the same route the icite edges took).

SEMANTICS: KEEP-gated and resumable by construction (a full rerun
skips everything already written, costing only the API calls);
batch/call failures are counted and never fatal - a rerun heals
them; self-citations are counted, never written (the ref_loader
precedent); rows failing the cited-soup sanity gate are counted
odd and skipped.

Usage (in the guest, from the repo root, under nohup for the
sweep):
  .venv/bin/python ils/load/coci_inbound_loader.py [--max N]
      [--dry-run]
  .venv/bin/python ils/load/coci_inbound_loader.py --enrich
      (after the sweep's census prints the stub population; iCite
      batches only, no COCI calls)
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine_access  # noqa: E402  (the queue-21 shared helpers)
import yottadb  # noqa: E402

ENTITY_GLOBAL = "^entity"
RECORD_GLOBAL = "^record"
CITE_EDGE_GLOBAL = "^citeEdge"
LOAD_GLOBAL = "^load"
WORK_FAMILY = "work"
COCI_RECORD_FAMILY = "coci"
WORK_ID_PREFIX = "PMID_"  # the namespace contract, asserted at every
#                          write boundary (the ref_loader lesson)
STUB_STATUS = "coci_stub"
EDGE_SOURCE = "coci"
STAMP_SOURCE = "coci-api"
COCI_API_URL = "https://api.opencitations.net/index/v2/citations/doi:"
CALL_SLEEP = 0.35  # > 180/min hard limit (the measured rate ceiling)
ICITE_API_URL = "https://icite.od.nih.gov/api/pubs?pmids="
ICITE_BATCH = 200  # the measured iCite batch ceiling
ICITE_SLEEP = 0.1  # politeness between iCite calls (the recorded
#                   avails-class etiquette)
UA = ("meshgraph-ils-coci-loader/1.0 "
      "(pilot ILS corpus study; Flaming Yak Limited Company)")

RE_PMID = re.compile(r"\bpmid:(\d+)\b", re.I)
RE_DOI = re.compile(r"\bdoi:(\S+)", re.I)


def _dec(v):
    return v.decode("utf-8") if isinstance(v, bytes) else v


def walk_works(ydb):
    """One pass over the ^entity work family (the 1.26M-node walk
    at the measured binding speed: seconds-class): the in-corpus
    membership set (every PMID_-prefixed node, stubs included),
    the doi sweep population [(wid, doi)] (member nodes with a
    non-empty doi part), and the doi->wid map (lowercased doi
    keys). Byte subscripts decoded at the boundary; the doi part
    is read only for member nodes."""
    members = set()
    doi_pop = []
    doi_map = {}
    cur = ""
    while True:
        try:
            cur = _dec(yottadb.subscript_next(
                ENTITY_GLOBAL, (WORK_FAMILY, cur)))
        except yottadb.YDBNodeEnd:
            break
        if not cur.startswith(WORK_ID_PREFIX):
            continue  # the MARC stratum: not a citer class
        members.add(cur)
        d = ydb.get(ENTITY_GLOBAL, (WORK_FAMILY, cur, "doi"))
        d = (_dec(d) or "").strip() if d is not None else ""
        if d:
            doi_pop.append((cur, d))
            doi_map[d.lower()] = cur
    return members, doi_pop, doi_map


def fetch_coci(doi, timeout=90):
    """One COCI call per doi (the measured v2 colon form); returns
    the rows array. Raises on transport/HTTP trouble - callers
    count, never die."""
    req = urllib.request.Request(COCI_API_URL + doi,
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as fh:
        return json.loads(fh.read())


def fetch_icite_batch(pmids, timeout=90):
    """The proven phase-2 route verbatim (icite's fetch_batch): one
    iCite call for up to ICITE_BATCH plain pmids; returns the data
    list. Raises on trouble - callers count, never die."""
    req = urllib.request.Request(ICITE_API_URL + ",".join(pmids),
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as fh:
        return json.loads(fh.read())["data"]


def has_value(ydb, name, subs):
    """data() flags, None-safe: True when the node carries a
    value."""
    d = ydb.data(name, tuple(subs))
    return d is not None and int(d) & 1


def write_minimal_stub(ydb, src):
    """Phase 1's node: the identifier graph fact (title empty until
    --enrich names it), KEEP-gated by the caller on the work node.
    A work icite already named keeps icite's node and stamp - the
    ^record coci family holds exactly COCI-first names."""
    ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src), "")
    ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src, "indexing_status"),
            STUB_STATUS)
    ydb.set(RECORD_GLOBAL, (COCI_RECORD_FAMILY, src),
            "%s~%s~%s~%s" % (STAMP_SOURCE, COCI_RECORD_FAMILY,
                            time.strftime("%Y-%m-%d"), src))


def enrich_stub(ydb, pub):
    """Phase 2's node: the citing work's OWN iCite row names what
    it can; every absent field is left absent (the honest-absence
    rule, mirroring icite exactly)."""
    src = WORK_ID_PREFIX + str(pub.get("pmid") or "")
    title = (pub.get("title") or "").strip()
    ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src), title)
    if pub.get("year") is not None:
        ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src, "year"),
                str(pub["year"]))
    if pub.get("doi"):
        ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src, "doi"),
                str(pub["doi"]))
    n = 0
    for a in pub.get("authors") or []:
        name = (a.get("fullName") or a.get("lastName") or "").strip()
        if not name:
            continue
        n += 1
        ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src, "author", str(n)),
                "%s~person~init_only" % name)
    if not has_value(ydb, ENTITY_GLOBAL,
                     (WORK_FAMILY, src, "indexing_status")):
        ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src, "indexing_status"),
                STUB_STATUS)
    return src


def walk_coci_stubs(ydb):
    """--enrich's population: exactly the works first-named by COCI
    (the ^record coci family), byte subscripts decoded at the
    boundary - the icite walk_corpus idiom on the coci family."""
    srcs = []
    cur = ""
    while True:
        try:
            cur = _dec(yottadb.subscript_next(
                RECORD_GLOBAL, (COCI_RECORD_FAMILY, cur)))
        except yottadb.YDBNodeEnd:
            break
        srcs.append(cur)
    return srcs


def resolve_citer(soup, doi_map):
    """THE RESOLUTION ORDER (printed from the dump): a pmid: token
    wins (the PMID_-prefix route); else a doi: token against the
    census-built map (in-corpus by doi); else None - deferred,
    counted honestly, no id invented."""
    m = RE_PMID.search(soup)
    if m:
        return WORK_ID_PREFIX + m.group(1)
    m = RE_DOI.search(soup)
    if m:
        return doi_map.get(m.group(1).lower())
    return None


def run_enrich(ydb, args):
    """Phase 2, a separate invocation (the ruling's cost gate):
    iCite batches only, no COCI calls."""
    stubs = walk_coci_stubs(ydb)
    stub_set = set(stubs)
    enriched = 0
    enrich_skips = 0
    enrich_absent = 0
    enrich_errors = 0
    for i in range(0, len(stubs), ICITE_BATCH):
        chunk = stubs[i:i + ICITE_BATCH]
        try:
            pubs = fetch_icite_batch([w[len(WORK_ID_PREFIX):]
                                      for w in chunk])
        except Exception as exc:  # counted, never fatal; rerun heals
            enrich_errors += 1
            print("WARN: enrich batch %d..%d failed: %r"
                  % (i, i + len(chunk) - 1, exc), file=sys.stderr)
            continue
        time.sleep(ICITE_SLEEP)
        for pub in pubs:
            src = WORK_ID_PREFIX + str(pub.get("pmid") or "")
            if src not in stub_set:
                enrich_absent += 1  # an answer we did not ask for
                continue
            if has_value(ydb, ENTITY_GLOBAL, (WORK_FAMILY, src)):
                v = ydb.get(ENTITY_GLOBAL, (WORK_FAMILY, src))
                if _dec(v):  # a non-empty title = already enriched
                    enrich_skips += 1
                    continue
            if not args.dry_run:
                enrich_stub(ydb, pub)
            enriched += 1
    flag = ("dry" if args.dry_run else "enrich")
    summary = ("coci enrich: stubs=%d enriched=%d enrich-skips=%d "
               "absent=%d errors=%d flag=%s"
               % (len(stubs), enriched, enrich_skips, enrich_absent,
                  enrich_errors, flag))
    print(summary)
    if not args.dry_run:
        ts = str(int(time.time()))
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "asof"), ts)
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "enriched"),
                str(enriched + enrich_skips))
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "runs", ts),
                summary)
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="the inbound citation leg's doi arm (COCI "
                    "citing-works -> edges + stubs, KEEP-gated; "
                    "--enrich names the stubs via iCite)")
    ap.add_argument("--max", type=int, default=None,
                    help="ask COCI about at most N corpus dois "
                         "(smoke; the membership set is ALWAYS the "
                         "full family)")
    ap.add_argument("--dry-run", action="store_true",
                    help="count everything, write nothing")
    ap.add_argument("--enrich", action="store_true",
                    help="phase 2 only: enrich the COCI-born stubs "
                         "via the iCite batch endpoint (no COCI "
                         "calls)")
    args = ap.parse_args()

    ydb = engine_access.ensure_ydb_env()

    if args.enrich:
        return run_enrich(ydb, args)

    members, doi_pop, doi_map = walk_works(ydb)
    # the --max membership rule: --max bounds only what we ASK COCI
    # about; membership and the doi map are ALWAYS the full family.
    if args.max:
        doi_pop = doi_pop[:args.max]

    answered = 0          # calls with >= 1 row
    no_rows = 0           # empty answers (an honest doi class)
    rows_seen = 0         # post-sanity rows (the census base)
    odd_rows = 0          # cited-soup sanity failures
    self_cites = 0        # counted, never written (ref_loader)
    in_corp_pmid = 0      # citers joined by pmid token
    in_corp_doimap = 0    # citers joined by the doi map
    stub_pmid = 0         # out-of-corpus pmid citers (stub pairs)
    deferred = 0          # resolvable neither way (counted, honest)
    edges_written = 0
    edge_dupes = 0
    stubs_written = 0
    call_errors = 0
    stub_src_seen = set()
    # the run's OWN writes, mirrored in memory so the KEEP gates see
    # them in --dry-run too (the rehearsal's negative-stub-skips
    # catch: without the mirror a dry census counts would-be writes
    # the real run's own earlier writes would suppress; with it the
    # dry census is EXACTLY the real one)
    run_pairs = set()
    run_stubbed = set()

    for wid, doi in doi_pop:
        # politeness BEFORE the call: the rate contract counts
        # failed calls too (a 429 storm must never become a hammer)
        time.sleep(CALL_SLEEP)
        try:
            rows = fetch_coci(doi)
        except Exception as exc:  # counted, never fatal; rerun heals
            call_errors += 1
            print("WARN: coci call for %s (%s) failed: %r"
                  % (wid, doi, exc), file=sys.stderr)
            continue
        if not rows:
            no_rows += 1
            continue
        answered += 1
        for row in rows:
            if not isinstance(row, dict):
                odd_rows += 1
                continue
            cited = row.get("cited") or ""
            if ("doi:" + doi.lower()) not in cited.lower():
                odd_rows += 1  # the row does not cite what we asked
                continue
            rows_seen += 1
            soup = row.get("citing") or ""
            src = resolve_citer(soup, doi_map)
            if src is None:
                deferred += 1
                continue
            if src == wid:
                self_cites += 1
                continue
            # rows-seen census first (the ref_loader precedent: the
            # dupe branch classifies too; a rerun must re-state the
            # same truths).
            if RE_PMID.search(soup):
                if src in members:
                    in_corp_pmid += 1
                else:
                    stub_pmid += 1
                    stub_src_seen.add(src)
            else:
                in_corp_doimap += 1  # the map only holds members
            # the KEEP gate: an existing pair keeps its tag (the
            # verbatim ReferenceList outranks everything, iCite
            # outranks COCI); the run's own writes count too (the
            # dry-run-exactness mirror).
            if (has_value(ydb, CITE_EDGE_GLOBAL, (src, wid))
                    or (src, wid) in run_pairs):
                edge_dupes += 1
                continue
            edges_written += 1
            run_pairs.add((src, wid))
            if not args.dry_run:
                ydb.set(CITE_EDGE_GLOBAL, (src, wid), EDGE_SOURCE)
            # the minimal stub: out-of-corpus pmid-identified citers
            # only, written once (KEEP-gated on the work node, the
            # mirror included).
            if RE_PMID.search(soup) and src not in members:
                if (has_value(ydb, ENTITY_GLOBAL, (WORK_FAMILY, src))
                        or src in run_stubbed):
                    continue
                run_stubbed.add(src)
                if not args.dry_run:
                    write_minimal_stub(ydb, src)
                stubs_written += 1

    stub_rows = len(stub_src_seen)
    stub_skips = stub_rows - stubs_written
    edges_rows = edges_written + edge_dupes
    flag = ("dry" if args.dry_run
            else ("smoke" if args.max else "full"))
    summary = ("coci sweep: works=%d doi-population=%d answered=%d "
               "no-rows=%d rows=%d in-corp-pmid=%d "
               "in-corp-doimap=%d stub-pairs=%d deferred=%d "
               "self-cites=%d odd-rows=%d call-errors=%d "
               "edges=%d dupes=%d stubs=%d stub-skips=%d flag=%s"
               % (len(members), len(doi_pop), answered, no_rows,
                  rows_seen, in_corp_pmid, in_corp_doimap, stub_pmid,
                  deferred, self_cites, odd_rows, call_errors,
                  edges_rows, edge_dupes, stub_rows, stub_skips,
                  flag))
    print(summary)
    if not args.dry_run:
        ts = str(int(time.time()))
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "asof"), ts)
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "edges"),
                str(edges_rows))
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "stubs"),
                str(stub_rows))
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "deferred"),
                str(deferred))
        ydb.set(LOAD_GLOBAL, (COCI_RECORD_FAMILY, "runs", ts),
                summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
