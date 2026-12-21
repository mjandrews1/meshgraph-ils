#!/usr/bin/env python3
r"""icite_inbound_loader.py - the INBOUND citation leg (Dec 20 2026,
the PI ruling: GROW THE CORPUS - out-of-corpus citing works are stored
as stub nodes; the graph closes, every ^citeEdge endpoint is a node).

THE SLICE'S MEASURED INPUTS (all printed-not-assumed, Dec 20 probes):
  iCite live contract: GET https://icite.od.nih.gov/api/pubs?pmids=...
  answers {"data": [...]} (the WRAPPER measured live - the docs' bare
  array is wrong about it), up to 200 pmids per call, 100% answer rate
  on the sampled strata, 76% carrying non-empty cited_by lists of
  citing PMIDs (PMC-sourced, the NIH Open Citation Collection), ~70%
  also carrying references lists (a possible later outbound complement,
  RECORDED OPEN, not pre-empted here).
  Pub fields measured: pmid (int), title, doi (None or str), year
  (int), authors ([{lastName, fullName, ...}]), cited_by ([pmid...]).
  THE MEASURED CONSTRAINT that shapes the design: cited_by lists
  carry ONLY PMIDs - the batch row describes the CITED work, never
  the citing one. So the ruling's descriptive stubs need TWO phases.

THE WRITE CONTRACTS (printed from the engine before authoring - the
namespace-bug lesson; every shape below was measured):
  PHASE 1 (the cited_by walk): ^citeEdge("PMID_src","PMID_dst") =
  "icite" (KEEP-FIRST: an existing pair keeps its bucket-file
  "pubmed" tag - the verbatim ReferenceList outranks iCite; an iCite
  sighting of the same pair counts as an icite-dupe, never a rewrite);
  plus the MINIMAL stub for out-of-corpus citing works so the graph
  closes after phase 1 alone:
  ^entity("work","PMID_x") = "" (title empty until phase 2 fills it)
  ^entity("work","PMID_x","indexing_status") = "icite_stub" (the
  honest status class: a stub, not a PubMed-indexed record)
  ^record("icite","PMID_x") = "icite-api~icite~<date>~PMID_x" (the
  provenance stamp mirroring "pubmed-xml~pubmed~<date>~PMID_x"; the
  ^record family census gains its fifth member: avail, marc,
  openlibrary, pubmed, icite. ^record is not a trigger family).
  PHASE 2 (the enrichment pass): the distinct out-of-corpus citing
  pmids batched through the SAME endpoint get their OWN rows, and the
  stub learns what iCite can name, KEEP-gated on a non-empty title:
  ^entity("work","PMID_x")            = title (the work node value)
  ^entity("work","PMID_x","year")     = str(year)
  ^entity("work","PMID_x","doi")      = doi (absent = skip)
  ^entity("work","PMID_x","author",N) = "name~person~init_only" (the
  first_author/byline builders split at the tilde; init_only = the
  name as carried, no identity claim - the linking tier's class)
  absent by design: pmcid (iCite carries none), serial/raw_issn (the
  serial space is ISSN-keyed; a journal NAME there would corrupt the
  join - absent is honest), journal name (no work-node part for it),
  availability/crossref/unpaywall (the avail walk's attributes are
  not attended for stubs; "unknown" is the walk's own default).

PROJECTION (recorded, not solved here): ^entity("work",...) writes
are the daemon's core family - stubs project incrementally without
daemon teaching; ^citeEdge lands in cite_edge at the NEXT REBUILD
(the rebuild walks the edge global regardless of source tag - the
same route the bucket citations took).

SEMANTICS: KEEP-gated and resumable by construction (a full rerun
skips everything already written, costing only the API calls); work
ids are PMID_-prefixed everywhere (the namespace contract that cost
the project one heal - asserted structurally, rehearsed against);
in-corpus citing works are never stubbed; batch failures are counted
and never fatal - a rerun heals them. THE --max MEMBERSHIP RULE (the
Dec 20 smoke's live catch): --max bounds only what we ASK iCite
about; the in-corpus membership set is ALWAYS the full family - a
truncated set mislabels real corpus works as stub-pairs (the KEEP/
title gates kept the smoke's writes honest, but the census must not
lie, and phase 2 must not re-ask about corpus works).

Usage (in the guest, from the repo root, under nohup for the full
walk):
  .venv/bin/python ils/load/icite_inbound_loader.py [--max N]
      [--dry-run]
"""
import argparse
import json
import os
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
PUBMED_RECORD_FAMILY = "pubmed"
ICITE_RECORD_FAMILY = "icite"
WORK_ID_PREFIX = "PMID_"  # the namespace contract, asserted at every
#                          write boundary (the ref_loader lesson)
STUB_STATUS = "icite_stub"
EDGE_SOURCE = "icite"
STAMP_SOURCE = "icite-api"
BATCH = 200  # the measured iCite batch ceiling
BATCH_SLEEP = 0.1  # politeness between calls (iCite publishes none;
#                   the recorded avails-class etiquette applies)
API_URL = "https://icite.od.nih.gov/api/pubs?pmids="
UA = ("meshgraph-ils-icite-loader/1.0 "
      "(pilot ILS corpus study; Flaming Yak Limited Company)")


def _dec(v):
    return v.decode("utf-8") if isinstance(v, bytes) else v


def walk_corpus(ydb):
    """All PMID-class work ids in the pubmed record family (the
    in-corpus population), byte subscripts decoded at the boundary -
    the cursor stays a decoded str (the coverage tool's proven
    idiom; bytes cursors work in the real binding but the decoded
    form is the recorded one)."""
    wids = []
    cur = ""
    while True:
        try:
            cur = _dec(yottadb.subscript_next(
                RECORD_GLOBAL, (PUBMED_RECORD_FAMILY, cur)))
        except yottadb.YDBNodeEnd:
            break
        if cur.startswith(WORK_ID_PREFIX):
            wids.append(cur)
    return wids


def fetch_batch(pmids, timeout=90):
    """One iCite call for up to BATCH plain pmids; returns the data
    list. Raises on transport/HTTP trouble - callers count, never
    die."""
    url = API_URL + ",".join(pmids)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as fh:
        return json.loads(fh.read())["data"]


def has_value(ydb, name, subs):
    """data() flags, None-safe: True when the node carries a value."""
    d = ydb.data(name, tuple(subs))
    return d is not None and int(d) & 1


def write_minimal_stub(ydb, src):
    """Phase 1's node: the identifier graph fact (title empty until
    phase 2 names it), KEEP-gated by the caller on the work node."""
    ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src), "")
    ydb.set(ENTITY_GLOBAL, (WORK_FAMILY, src, "indexing_status"),
            STUB_STATUS)
    ydb.set(RECORD_GLOBAL, (ICITE_RECORD_FAMILY, src),
            "%s~%s~%s~%s" % (STAMP_SOURCE, ICITE_RECORD_FAMILY,
                            time.strftime("%Y-%m-%d"), src))


def enrich_stub(ydb, pub):
    """Phase 2's node: the citing work's OWN row names what it can;
    every absent field is left absent (the honest-absence rule)."""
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


def main():
    ap = argparse.ArgumentParser(
        description="the inbound citation leg (iCite cited_by -> "
                    "edges + stubs, KEEP-gated, two-phase)")
    ap.add_argument("--max", type=int, default=None,
                    help="process at most N corpus works (smoke)")
    ap.add_argument("--dry-run", action="store_true",
                    help="count everything, write nothing")
    args = ap.parse_args()

    ydb = engine_access.ensure_ydb_env()
    corpus = walk_corpus(ydb)
    # membership is ALWAYS the full family (--max bounds only what
    # we ASK iCite about - the smoke's live catch: a truncated
    # membership set mislabels real corpus works as stub-pairs; the
    # KEEP/title gates kept the writes honest, but the census must
    # not lie, and phase 2 must not re-ask about corpus works)
    corpus_set = set(corpus)
    if args.max:
        corpus = corpus[:args.max]

    # ---- phase 1: the cited_by walk (edges + minimal stubs) ----
    answered = 0
    with_lists = 0
    edges_written = 0
    edge_dupes = 0
    in_corp_edges = 0
    stub_edges = 0
    stubs_written = 0
    odd_dst = 0
    batch_errors = 0
    stub_src_seen = set()

    for i in range(0, len(corpus), BATCH):
        batch = corpus[i:i + BATCH]
        try:
            pubs = fetch_batch([w[5:] for w in batch])
        except Exception as exc:  # counted, never fatal; rerun heals
            batch_errors += 1
            print("WARN: phase-1 batch %d..%d failed: %r"
                  % (i, i + len(batch) - 1, exc), file=sys.stderr)
            continue
        time.sleep(BATCH_SLEEP)
        for pub in pubs:
            pmid = str(pub.get("pmid") or "")
            dst = WORK_ID_PREFIX + pmid
            if dst not in corpus_set:
                odd_dst += 1  # an answer for a work we did not ask
                continue
            answered += 1
            cited_by = pub.get("cited_by") or []
            if cited_by:
                with_lists += 1
            for citing in cited_by:
                src = WORK_ID_PREFIX + str(citing)
                # rows-seen census first (the ref_loader precedent:
                # a rerun must count what it SEES, not what it
                # writes - the dupe branch classifies too).
                in_corp = src in corpus_set
                if in_corp:
                    in_corp_edges += 1
                else:
                    stub_edges += 1
                    stub_src_seen.add(src)
                # the KEEP gate: an existing pair keeps its tag
                # (bucket-file verbatim outranks iCite).
                if has_value(ydb, CITE_EDGE_GLOBAL, (src, dst)):
                    edge_dupes += 1
                    continue
                edges_written += 1
                if not args.dry_run:
                    ydb.set(CITE_EDGE_GLOBAL, (src, dst), EDGE_SOURCE)
                # the minimal stub: out-of-corpus citing works only,
                # written once (KEEP-gated on the work node's value).
                if not in_corp:
                    if has_value(ydb, ENTITY_GLOBAL, (WORK_FAMILY, src)):
                        continue
                    if not args.dry_run:
                        write_minimal_stub(ydb, src)
                    stubs_written += 1

    # rows-seen stub accounting: skips = seen-but-already-present
    stub_skips = len(stub_src_seen) - stubs_written

    # ---- phase 2: enrich the stubs from their OWN iCite rows ----
    enriched = 0
    enrich_skips = 0
    enrich_absent = 0
    enrich_errors = 0
    stub_pmids = sorted(stub_src_seen)
    for i in range(0, len(stub_pmids), BATCH):
        chunk = stub_pmids[i:i + BATCH]
        try:
            pubs2 = fetch_batch([w[5:] for w in chunk])
        except Exception as exc:
            enrich_errors += 1
            print("WARN: phase-2 batch %d..%d failed: %r"
                  % (i, i + len(chunk) - 1, exc), file=sys.stderr)
            continue
        time.sleep(BATCH_SLEEP)
        for pub2 in pubs2:
            src = WORK_ID_PREFIX + str(pub2.get("pmid") or "")
            if src not in stub_src_seen:
                enrich_absent += 1  # an answer we did not ask for
                continue
            if has_value(ydb, ENTITY_GLOBAL, (WORK_FAMILY, src)):
                v = ydb.get(ENTITY_GLOBAL, (WORK_FAMILY, src))
                if _dec(v):  # a non-empty title = already enriched
                    enrich_skips += 1
                    continue
            if not args.dry_run:
                enrich_stub(ydb, pub2)
            enriched += 1

    # ---- bookkeeping (mirrors the cites family; rows-seen
    # semantics so a rerun re-states the same truths) + census ----
    edges_rows = edges_written + edge_dupes
    stub_rows = len(stub_src_seen)
    ts = str(int(time.time()))
    flag = ("dry" if args.dry_run
            else ("smoke" if args.max else "full"))
    summary = ("icite load: corpus=%d answered=%d with-lists=%d "
               "edges=%d incorp=%d stub-pairs=%d dupes=%d stubs=%d "
               "stub-skips=%d enriched=%d enrich-skips=%d "
               "odd-dst=%d batch-errors=%d enrich-errors=%d flag=%s"
               % (len(corpus), answered, with_lists, edges_rows,
                  in_corp_edges, stub_edges, edge_dupes,
                  stub_rows, stub_skips, enriched, enrich_skips,
                  odd_dst, batch_errors, enrich_errors, flag))
    print(summary)
    if not args.dry_run:
        ydb.set(LOAD_GLOBAL, (ICITE_RECORD_FAMILY, "asof"), ts)
        ydb.set(LOAD_GLOBAL, (ICITE_RECORD_FAMILY, "edges"),
                str(edges_rows))
        ydb.set(LOAD_GLOBAL, (ICITE_RECORD_FAMILY, "stubs"),
                str(stub_rows))
        ydb.set(LOAD_GLOBAL, (ICITE_RECORD_FAMILY, "enriched"),
                str(enriched + enrich_skips))
        ydb.set(LOAD_GLOBAL, (ICITE_RECORD_FAMILY, "runs", ts),
                summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
