#!/usr/bin/env python3
"""ref_loader.py - the citation-layer loader: in-subset PMID->PMID cites
edges from the staged PubMed bucket files into the engine (Dec 19 2026;
namespace fix the same night).

The 13a measure-before-committing pattern, continued. ref_census.py sized
this slice (92,601 in-subset edges from 97,988 references among 8,337
works, Dec 19); THIS loader captures it. The extraction contract is
lifted VERBATIM from the census (same Reference walk at any depth, same
ArticleId IdType precedence - pubmed first, else doi, else bare Citation
string, same PMID keep-first dedupe, same bucket-shaped globs, same gzip
magic sniffing, same name-and-skip on file errors), so the two tools
cannot disagree by construction.

THE WORK-ID NAMESPACE (the Dec 19 live fix, recorded in full): edges
are written in the WORK-ID form "PMID_<pmid>" - the same namespace the
citation space and the record view use (PMID_43045207), the convention
abstract_loader proves. The FIRST walk wrote BARE PMIDs; the rendering
slice caught it live (a provably-citing work answered citations_total=0
because the OPAC scans PMID_-prefixed keys); the heal was kill+rewrite
of ^citeEdge with this version. The SUBSET and the self-cite compare
stay in BARE pmid form (the XML's own text); ONLY the write path
prefixes.

TWO PASSES over the same staged files (both read-only passes over the
same evidence the census measured; NOTHING is fetched):
  pass 1 (subset): every record PMID seen IS the corpus slice (the
    census's self-derived-subset rule; no engine access needed)
  pass 2 (edges): every record's cited PMIDs resolve in-subset or
    out-subset; in-subset pairs become cites edges, out-subset pairs
    are counted (the corpus-growth question), never fetched.

Self-citations (a record citing itself) are counted and named, never
written (a self-edge is noise, and the count explains any difference
from the census's edge arithmetic).

ENGINE CONTRACT (the meshEdge precedent, pubmed_loader.py:119-124;
write globals only - projections derive via the daemon; caret-form
global names per engine_access.py, values str never bytes):
  ^citeEdge(src_wid, dst_wid) = "pubmed"   edge, WORK-ID form
    (PMID_<pmid> both sides), provenance value
  ^load("cites", "asof") = str(ts)           bookkeeping family
  ^load("cites", "edges") = str(count)       in-subset edges measured
  ^load("cites", "runs", ts) = summary       the honest one-liner
KEEP semantics at the edge level: yget before yset; unchanged edges
skip. Bookkeeping keys rewrite every run (they are state, not data).

--max N stops pass 2 after N processed records (smoke shape; the
summary prints flag=partial). --dry-run measures without touching the
write path at all (the rehearsal stance over real data: run it first;
its numbers must match the census before anything is written).

Usage (inside the ils guest):
  cd /opt/meshgraph-ils
  .venv/bin/python ils/load/ref_loader.py [--dir DIR] [--max N] [--dry-run]
"""
import argparse
import glob
import gzip
import os
import sys
import time
import xml.etree.ElementTree as ET

DATA_DIR = "/var/lib/ils/data/pubmed"
CITE_EDGE_GLOBAL = "^citeEdge"
LOAD_GLOBAL = "^load"
LOAD_FAMILY = "cites"
EDGE_PROVENANCE = "pubmed"
WORK_ID_PREFIX = "PMID_"


# ---------------------------------------------------------------- writers
class NullWriter(object):
    """--dry-run: get_edge always reports absent (every in-subset pair
    counts as a would-write); set_* are no-ops; nothing is written."""
    dry = True

    def get_edge(self, src, dst):
        return None

    def set_edge(self, src, dst, value):
        pass

    def set_book(self, key, value):
        pass

    def set_run(self, ts, summary):
        pass


class EngineWriter(object):
    """The real write path, via engine_access (the abstract/avail
    loader idiom: same-dir import, ensure the env, yget/yset by name;
    ensure_ydb_env() returns the binding; yget decodes; yset takes str)."""
    dry = False

    def __init__(self):
        import engine_access  # same-dir script import (the loader idiom)
        self._ea = engine_access
        self.ydb = engine_access.ensure_ydb_env()

    def get_edge(self, src, dst):
        return self._ea.yget(self.ydb, CITE_EDGE_GLOBAL, (src, dst))

    def set_edge(self, src, dst, value):
        self._ea.yset(self.ydb, CITE_EDGE_GLOBAL, (src, dst), value)

    def set_book(self, key, value):
        self._ea.yset(self.ydb, LOAD_GLOBAL, (LOAD_FAMILY, key), value)

    def set_run(self, ts, summary):
        self._ea.yset(self.ydb, LOAD_GLOBAL,
                      (LOAD_FAMILY, "runs", str(ts)), summary)


class DictWriter(object):
    """Rehearsal writer: the same interface over a dict, so the fixture
    suite exercises the full load path with zero engine access."""
    dry = False

    def __init__(self, seed=None):
        self.store = dict(seed or {})
        self.sets = 0

    def get_edge(self, src, dst):
        return self.store.get(("edge", str(src), str(dst)))

    def set_edge(self, src, dst, value):
        self.store[("edge", str(src), str(dst))] = value
        self.sets += 1

    def set_book(self, key, value):
        self.store[("load", LOAD_FAMILY, key)] = value
        self.sets += 1

    def set_run(self, ts, summary):
        self.store[("load", LOAD_FAMILY, "runs", str(ts))] = summary
        self.sets += 1


# ------------------------------------------- extraction (the census contract,
# lifted verbatim in behavior from ils/tools/ref_census.py)
def _open_text(path):
    """gzip-magic sniffing stream (the mesh loader contract)."""
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic == b"\x1f\x8b":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def _record_pmid(record):
    """The citation-level PMID (the census's first-PMID rule)."""
    for el in record.iter("PMID"):
        return (el.text or "").strip()
    return None


def _extract_refs(record):
    """One PubmedArticle -> (refs_total, cited_pmids, doi_only, bare,
    empty). The Reference walk, the IdType precedence, and the empty-
    element counting are the census's, unchanged."""
    refs = 0
    cited = []
    doi_only = 0
    bare = 0
    empty = 0
    for ref in record.iter("Reference"):
        refs += 1
        has_cit = ref.findtext("Citation")
        ref_pmid = None
        ref_doi = None
        for aid in ref.iter("ArticleId"):
            idt = (aid.get("IdType") or "").strip().lower()
            val = (aid.text or "").strip()
            if not val:
                continue
            if idt == "pubmed" and ref_pmid is None:
                ref_pmid = val
            elif idt == "doi" and ref_doi is None:
                ref_doi = val
        if ref_pmid:
            cited.append(ref_pmid)
        elif ref_doi:
            doi_only += 1
        elif has_cit:
            bare += 1
        else:
            empty += 1
    return refs, cited, doi_only, bare, empty


def _bucket_files(data_dir):
    """Bucket-shaped names only (the census lesson: the dir carries
    companions that are not XML; a bare * glob died on file two)."""
    return sorted(set(
        f for pat in ("*.xml", "*.xml.gz")
        for f in glob.glob(os.path.join(data_dir, pat))
        if os.path.isfile(f)
    ))


def pass_subset(files, log):
    """Pass 1: the self-derived subset (every record PMID seen IS the
    slice) plus per-file partial counts. Name-and-skip, never abort."""
    subset = set()
    skipped = []
    for path in files:
        n = 0
        try:
            with _open_text(path) as fh:
                for _event, elem in ET.iterparse(fh, events=("end",)):
                    if elem.tag == "PubmedArticle":
                        pmid = _record_pmid(elem)
                        if pmid:
                            subset.add(pmid)
                        n += 1
                        elem.clear()
        except Exception as exc:
            skipped.append((os.path.basename(path), n, str(exc)[:90]))
            log("  FILE SKIPPED (partial %d records kept): %s -- %s"
                % (n, os.path.basename(path), str(exc)[:90]))
            continue
        log("  subset file done: %s (%d records)"
            % (os.path.basename(path), n))
    return subset, skipped


def pass_edges(files, writer, subset, max_records=0, log=None):
    """Pass 2 over the same files: the honest counts + the KEEP-gated
    edge writes. Returns the summary dict (the print and the
    bookkeeping both derive from it; one source of truth)."""
    log = log or (lambda _s: None)
    out = {
        "records": 0, "dupes": 0, "works_with_refs": 0,
        "refs_total": 0, "refs_cited_pmid": 0,
        "in_subset": 0, "out_subset": 0, "self_cites": 0,
        "written": 0, "skipped_unchanged": 0,
        "doi_only": 0, "bare": 0, "empty": 0,
        "flag": "full",
    }
    processed = set()
    budget_hit = False
    for path in files:
        if budget_hit:
            break
        n = 0
        try:
            with _open_text(path) as fh:
                for _event, elem in ET.iterparse(fh, events=("end",)):
                    if elem.tag != "PubmedArticle":
                        continue
                    n += 1
                    if max_records and out["records"] >= max_records:
                        out["flag"] = "partial"
                        budget_hit = True
                        elem.clear()
                        break
                    pmid = _record_pmid(elem)
                    # extract BEFORE clear (the census discipline: the
                    # tree is the evidence; clear only after reading it)
                    refs = cited = None
                    if pmid:
                        refs, cited, doi_o, bare, empty = \
                            _extract_refs(elem)
                    elem.clear()
                    if not pmid:
                        continue
                    if pmid in processed:
                        out["dupes"] += 1
                        continue
                    processed.add(pmid)
                    out["records"] += 1
                    if refs:
                        out["works_with_refs"] += 1
                        out["refs_total"] += refs
                        out["refs_cited_pmid"] += len(cited)
                        out["doi_only"] += doi_o
                        out["bare"] += bare
                        out["empty"] += empty
                    for dst in cited or []:
                        if dst == pmid:
                            out["self_cites"] += 1
                        elif dst in subset:
                            out["in_subset"] += 1
                            # WORK-ID namespace: the engine's work ids
                            # are PMID_-prefixed (the citation space's
                            # convention); the XML's bare pmid is
                            # prefixed at the write boundary only
                            src_wid = WORK_ID_PREFIX + pmid
                            dst_wid = WORK_ID_PREFIX + dst
                            if writer.get_edge(src_wid, dst_wid) == \
                                    EDGE_PROVENANCE:
                                out["skipped_unchanged"] += 1
                            elif getattr(writer, "dry", False):
                                # would-write: counted, never a write call
                                out["written"] += 1
                            else:
                                writer.set_edge(src_wid, dst_wid,
                                                EDGE_PROVENANCE)
                                out["written"] += 1
                        else:
                            out["out_subset"] += 1
        except Exception as exc:
            log("  FILE SKIPPED in pass 2 (partial kept): %s -- %s"
                % (os.path.basename(path), str(exc)[:90]))
            continue
        log("  edges file done: %s (%d records)"
            % (os.path.basename(path), n))
    return out


def main(argv=None, writer=None):
    ap = argparse.ArgumentParser(
        description="Citation-layer loader: in-subset PMID->PMID cites "
                    "edges from the staged PubMed bucket files.")
    ap.add_argument("--dir", default=DATA_DIR)
    ap.add_argument("--max", type=int, default=0,
                    help="stop after N processed records (smoke; "
                         "the summary prints flag=partial)")
    ap.add_argument("--dry-run", action="store_true",
                    help="measure and report only; nothing is written")
    args = ap.parse_args(argv)

    files = _bucket_files(args.dir)
    if not files:
        print("NO INPUT FILES in %s (absent = an empty answer here, "
              "never an error - check --dir)" % args.dir)
        return 0
    print("cite load: dir=%s files=%d%s"
          % (args.dir, len(files),
             " DRY-RUN (nothing will be written)" if args.dry_run else ""),
          flush=True)

    if writer is None:
        writer = NullWriter() if args.dry_run else EngineWriter()

    t0 = time.time()
    print("pass 1 (subset): every record PMID seen IS the slice",
          flush=True)
    subset, skipped = pass_subset(files, lambda s: print(s, flush=True))
    print("  subset: %d distinct record PMIDs" % len(subset), flush=True)

    print("pass 2 (edges): in-subset cited PMIDs become cites edges",
          flush=True)
    s = pass_edges(files, writer, subset, max_records=args.max,
                   log=lambda m: print(m, flush=True))
    elapsed = time.time() - t0

    summary = ("cite load: records=%d dupes=%d works-with-refs=%d "
               "refs=%d"
               % (s["records"], s["dupes"], s["works_with_refs"],
                  s["refs_total"]))
    print("\n" + summary)
    print("  cited-pmid refs=%d -> in-subset=%d "
          "(written=%d skipped-unchanged=%d) out-subset=%d self-cites=%d"
          % (s["refs_cited_pmid"], s["in_subset"], s["written"],
             s["skipped_unchanged"], s["out_subset"], s["self_cites"]))
    print("  doi-only=%d bare=%d empty=%d"
          % (s["doi_only"], s["bare"], s["empty"]))
    if skipped:
        print("  files skipped (named, partials kept):")
        for name, n, err in skipped:
            print("    %s (partial %d) -- %s" % (name, n, err))
    print("  rate: %.1f records/s over %.1fs, flag=%s"
          % (s["records"] / elapsed if elapsed else 0.0, elapsed,
             s["flag"]))

    if not getattr(writer, "dry", False):
        ts = int(time.time())
        writer.set_book("asof", str(ts))
        writer.set_book("edges", str(s["in_subset"]))
        writer.set_run(ts, summary
                       + " in-subset=%d written=%d out-subset=%d"
                       % (s["in_subset"], s["written"], s["out_subset"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
