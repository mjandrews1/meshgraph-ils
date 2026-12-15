#!/usr/bin/env python3
r"""ol_loader.py - Open Library monograph enrichment (the scoped slice of
Dec 14 2026, pulled forward Dec 15 by Mark's ruling: free/FOSS monograph
enrichment, the staged-batch posture, never the request path).

WHAT THIS WRITES (the binding strata contracts, marc_loader's shapes):

  ^entity("work", "catline:<c_id>", "ol_edition", "<OL edition key>")
                                              = <revision>
  ^entity("work", "catline:<c_id>", "ol_work")   = <OL work key>
  ^entity("work", "catline:<c_id>", "ol_summary") = <notes text>
  ^entity("work", "catline:<c_id>", "ol_subject", "<n>") = subject
  ^entity("work", "catline:<c_id>", "ol_toc", "<n>")     = toc line
  ^entity("work", "catline:<c_id>", "ol_excerpt", "<n>") = excerpt text
  ^entity("work", "catline:<c_id>", "ol_author", "<n>")  = OL author key
  ^entity("work", "catline:<c_id>", "ol_cover")  = covers.openlibrary.org
                                                    URL POINTER (id-form)
  ^entity("work", "catline:<c_id>", "ol_matches")= <n matching editions
                                                    this run (a count
                                                    attribute, per-run
                                                    deterministic)>
  ^record("openlibrary", "catline:<c_id>") = oljson~openlibrary.org~<asof>~
  ^load("openlibrary", "asof"/"runs"/"counts") = run bookkeeping

DESIGN CONTRACTS (recorded decisions, not re-derived here):

  * STAGED-BATCH POSTURE (the Dec 14 ruling): the loader NEVER
    downloads. The operator stages the Open Library dump (the monthly
    CC0 bulk export) on the storage shelf, copies it to the guest,
    and runs this loader against it. Local staging is the design, a
    per-request lookup ILS the rejected anti-pattern. The API's place
    is authoring-time deltas only.
  * DUMP SHAPE (live-grounded from openlibrary.org/developers/dumps,
    Dec 15 2026): tab-separated, columns type / key / revision /
    last_modified / JSON; the EDITIONS dump (~9.2G) carries the ISBNs
    and LCCNs, so /type/edition lines are the join surface. The
    stream is line-by-line (elem.clear() class: never materialize
    the file). Plain or .gz accepted (--file repeatable).
  * JOIN: identifier EQUALITY ONLY, onto our own records:
    ^entity("work", "catline:<c_id>", "isbn"|"lccn") (the marc_loader
    attributes; ISBN = first 020 stripped of qualifiers, LCCN =
    normalized 010a). OL side: isbn_10/isbn_13/lccn, normalized the
    same way (hyphens/spaces stripped, uppercased; ISBN-10 X case).
    OCLN/035 is NOT a join key: marc_loader stores no OCLC attribute
    (the audit's assumption honestly narrowed; an OCLN join would be
    a marc_loader change, deliberately deferred).
  * NO IDENTITY MERGING (the anti-fix clause): OL edition/work/author
    keys stay THEIR namespace, recorded as EVIDENCE (subscripts and
    pointer values) - never a node identity in ours. Enrichment
    attaches to OUR record; nothing in ours attaches to theirs.
  * EVIDENCE, CHURN-FREE (the pubmed/marc gate): every write goes
    through the skip-if-unchanged gate - a re-run over the same dump
    writes NOTHING. A new monthly dump rewrites only records whose
    evidence changed. Superseded evidence is kept in place (loaders
    never kill): overwrite-in-slot is the update, no deletion.
  * FIRST-MATCH WINS within a run (the v1 reconciliation decision,
    recorded): several OL editions can match one of our records
    (editions of one work); the FIRST in stream order enriches; later
    matches only bump the ol_matches count. Across dumps, the new
    dump's first match overwrites changed slots (gated). Multi-
    edition reconciliation is deliberate future work.
  * FIELD MAP is data-driven and honest about the dump's shape:
    subjects/notes/excerpts/table_of_contents/authors/works/covers
    are read IF PRESENT, skipped if absent (a field Open Library does
    not carry for a record is simply no evidence, never an error).
    The map was verified against the documented schema; the first
    live staged load re-verifies it (the D000747 rule: sources are
    re-grounded live, never assumed forever).
  * COVER POINTERS, not cover data: the value is a covers.openlibrary
    URL by cover-id. CC0 covers the bibliographic core, NOT the cover
    art; the courtesy link-back rides the Phase 3 display, recorded
    here so it is not forgotten.

SOURCES: https://openlibrary.org/developers/dumps (monthly, CC0
bibliographic core per their FAQ); staged by the operator, never
fetched by this tool.
"""

import argparse
import gzip
import io
import json
import os
import re
import sys
import time

try:  # engine_access sits one directory up in the repo layout
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from ils.load.engine_access import ensure_ydb_env, yget, yset
except ImportError:  # pragma: no cover - package-form imports
    from load.engine_access import ensure_ydb_env, yget, yset

ENTITY_GLOBAL = "^entity"
WORK_FAMILY = "work"
REC_GLOBAL = "^record"
REC_FAMILY = "openlibrary"
LOAD_GLOBAL = "^load"
LOAD_FAMILY = "openlibrary"
CATLINE_PREFIX = "catline:"
OL_TYPE_EDITION = "/type/edition"
ISBN_CLEAN = re.compile(r"[^0-9Xx]")


def norm_isbn(raw):
    """Strip hyphens/spaces/qualifiers; ISBN-10 check char keeps case."""
    if not raw:
        return None
    return ISBN_CLEAN.sub("", raw).upper() or None


def norm_lccn_ol(raw):
    """OL lccn values may carry spaces; the marc side already stores
    the normalized 010a form - match it."""
    if not raw:
        return None
    return re.sub(r"\s+", "", raw.strip()) or None


def _open_stream(path):
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8")
    return open(path, "r", encoding="utf-8")


def iter_editions(path):
    """Stream (key, revision, json_doc) for /type/edition lines of a
    staged OL dump. Malformed lines are LOUD (trusted-source abort):
    a staged dump is a file we chose to trust, not a hostile feed."""
    with _open_stream(path) as f:
        for line in f:
            if not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 5:
                raise RuntimeError(
                    "staged OL dump line does not have 5 tab-separated "
                    "columns (type/key/revision/last_modified/JSON): %r"
                    % line[:120])
            typ, key, revision, _modified, blob = parts
            if typ != OL_TYPE_EDITION:
                continue
            try:
                doc = json.loads(blob)
            except ValueError as exc:
                raise RuntimeError(
                    "staged OL dump JSON malformed at %s: %s" % (key, exc))
            yield key, revision, doc


def build_join_index(ydb):
    """Walk ^entity("work") for catline records carrying isbn/lccn;
    returns ({join-key -> [wid]}, n_catalog, n_keyed). Identifier
    equality only - the join keys are OUR records' attributes."""
    index = {}
    n_catalog = n_keyed = 0
    cur = ""
    while True:
        try:
            wid = ydb.subscript_next(ENTITY_GLOBAL, [WORK_FAMILY, cur])
        except ydb.YDBNodeEnd:
            break
        wid = wid.decode("utf-8") if isinstance(wid, bytes) else wid
        cur = wid
        if not wid.startswith(CATLINE_PREFIX):
            continue
        n_catalog += 1
        keys = set()
        for attr, norm in (("isbn", norm_isbn), ("lccn", norm_lccn_ol)):
            raw = yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, attr))
            k = norm(raw) if raw else None
            if k:
                keys.add(k)
        if not keys:
            continue
        n_keyed += 1
        for k in keys:
            index.setdefault(k, []).append(wid)
    return index, n_catalog, n_keyed


def edition_join_keys(doc):
    """The OL-side join keys of one edition line."""
    keys = set()
    for raw in doc.get("isbn_13") or []:
        k = norm_isbn(raw)
        if k:
            keys.add(k)
    for raw in doc.get("isbn_10") or []:
        k = norm_isbn(raw)
        if k:
            keys.add(k)
    for raw in doc.get("lccn") or []:
        k = norm_lccn_ol(raw)
        if k:
            keys.add(k)
    return keys


def _list_of(doc, field):
    v = doc.get(field)
    return v if isinstance(v, list) else []


def gated_set(ydb, subs, value, c, quiet=False):
    """Skip-if-unchanged gate (the pubmed/marc contract): no ^zchg
    churn on re-runs. Counts writes/skips on the counters dict."""
    cur = yget(ydb, ENTITY_GLOBAL, tuple(subs))
    if cur == value:
        if not quiet:
            c["skips"] += 1
        return False
    yset(ydb, ENTITY_GLOBAL, tuple(subs), value)
    if not quiet:
        c["writes"] += 1
    return True


def enrich(ydb, wid, ol_key, revision, doc, c):
    """Write the evidence slots from one matching edition line."""
    gated_set(ydb, [WORK_FAMILY, wid, "ol_edition", ol_key], revision, c)
    works = _list_of(doc, "works")
    if works and isinstance(works[0], dict) and works[0].get("key"):
        gated_set(ydb, [WORK_FAMILY, wid, "ol_work"],
                  works[0]["key"], c)
    if doc.get("notes"):
        gated_set(ydb, [WORK_FAMILY, wid, "ol_summary"],
                  str(doc["notes"]), c)
    for i, s in enumerate(_list_of(doc, "subjects"), start=1):
        gated_set(ydb, [WORK_FAMILY, wid, "ol_subject", str(i)], str(s), c)
    for i, t in enumerate(_list_of(doc, "table_of_contents"), start=1):
        gated_set(ydb, [WORK_FAMILY, wid, "ol_toc", str(i)], str(t), c)
    for i, e in enumerate(_list_of(doc, "excerpts"), start=1):
        text = e.get("text") if isinstance(e, dict) else None
        if text:
            gated_set(ydb, [WORK_FAMILY, wid, "ol_excerpt", str(i)],
                      str(text), c)
    for i, a in enumerate(_list_of(doc, "authors"), start=1):
        key = a.get("key") if isinstance(a, dict) else None
        if key:
            gated_set(ydb, [WORK_FAMILY, wid, "ol_author", str(i)],
                      key, c)
    covers = _list_of(doc, "covers")
    if covers and isinstance(covers[0], int):
        gated_set(ydb, [WORK_FAMILY, wid, "ol_cover"],
                  "https://covers.openlibrary.org/b/id/%d-M.jpg"
                  % covers[0], c)


def main(argv=None, ydb=None):
    ap = argparse.ArgumentParser(
        description="Open Library monograph enrichment from a STAGED "
                    "bulk dump (the loader never downloads)")
    ap.add_argument("--file", action="append", default=[],
                    required=True,
                    help="staged OL dump file, plain or .gz (repeatable)")
    ap.add_argument("--max", type=int, default=0,
                    help="stop after N enriched records (smoke run); "
                         "0 = all")
    args = ap.parse_args(argv)
    if ydb is None:
        ydb = ensure_ydb_env()

    for path in args.file:
        if not os.path.isfile(path):
            raise RuntimeError(
                "staged OL dump not found: %s (the loader never "
                "downloads; stage the file first - the ctgov/rxn "
                "contract)" % path)

    index, n_catalog, n_keyed = build_join_index(ydb)
    c = dict.fromkeys(
        ("writes", "skips", "matched", "records", "editions"), 0)
    enriched_this_run = set()
    t0 = time.perf_counter()
    ts = int(time.time())
    asof = time.strftime("%Y-%m-%d", time.gmtime())

    for path in args.file:
        for ol_key, revision, doc in iter_editions(path):
            c["editions"] += 1
            keys = edition_join_keys(doc)
            if not keys:
                continue
            wids = set()
            for k in keys:
                for wid in index.get(k, ()):
                    wids.add(wid)
            if not wids:
                continue
            c["matched"] += 1
            for wid in sorted(wids):
                if wid in enriched_this_run:
                    # FIRST-MATCH WINS within a run: later editions
                    # only bump the count on already-enriched records.
                    old = yget(ydb, ENTITY_GLOBAL,
                               (WORK_FAMILY, wid, "ol_matches"))
                    try:
                        n = int(old) + 1 if old else 1
                    except ValueError:
                        n = 1
                    gated_set(ydb, [WORK_FAMILY, wid, "ol_matches"],
                               str(n), c, quiet=True)
                    c["skips"] += 1
                    continue
                enrich(ydb, wid, ol_key, revision, doc, c)
                gated_set(ydb, [WORK_FAMILY, wid, "ol_matches"], "1",
                          c, quiet=True)
                yset(ydb, REC_GLOBAL, (REC_FAMILY, wid),
                     "oljson~openlibrary.org~%s~" % asof)
                c["writes"] += 1
                enriched_this_run.add(wid)
                c["records"] += 1
            if args.max and c["records"] >= args.max:
                break
        if args.max and c["records"] >= args.max:
            break

    elapsed = time.perf_counter() - t0
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "asof"), str(ts))
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "catalog"),
         "%d/%d" % (n_keyed, n_catalog))
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "runs", str(ts)),
         "%s,%d,%d,%d,%d,%d,%.0f/s,%s"
         % (asof, c["editions"], c["matched"], c["records"],
            c["writes"], c["skips"],
            c["editions"] / elapsed if elapsed > 0 else 0.0,
            "partial" if (args.max and c["records"] >= args.max)
            else "full"))

    print("Open Library load: catalog=%d keyed=%d" % (n_catalog, n_keyed))
    print("  editions scanned=%d matched=%d records enriched=%d"
          % (c["editions"], c["matched"], c["records"]))
    print("  writes: applied=%d skipped-unchanged=%d"
          % (c["writes"], c["skips"]))
    print("  rate: %.0f editions/s over %.1fs"
          % (c["editions"] / elapsed if elapsed > 0 else 0.0, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
