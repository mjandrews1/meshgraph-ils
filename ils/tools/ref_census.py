#!/usr/bin/env python3
"""ref_census.py - reference-coverage census probe over the staged
PubMed bucket files (Dec 19 2026; the 13a measure-before-committing
pattern).

THE QUESTION SET (Mark's, Dec 19): the citation-record view's outbound
links point at pages carrying abstracts and reference lists; are the
references worth capturing, can they be related to what is already
stored, is it legal, is it worth doing? The legality and the design
answer are recorded in the project log (lawful bulk sources only:
PubMed XML public domain, OpenCitations COCI CC0, Crossref serves what
publishers permit; never scrape publisher pages). THIS probe sizes the
capture honestly before any slice is committed:

  1. What fraction of the MG-subset records carry a ReferenceList?
  2. How many references carry the CITED article's PMID (NLM recommends
     including it) - and of those, how many point INSIDE the subset
     (direct PMID-PMID edges today) vs OUTSIDE (the corpus-growth
     question)?
  3. How many references carry a DOI (the OpenCitations COCI join path
     - CC0 DOI-to-DOI edges, no string matching needed)?
  4. How many are bare reference STRINGS (the citation-matching
     stratum, the probabilistic machinery class)?
  5. The per-year coverage profile (the modern-era expectation, and
     the exact boundary where the citation layer stops and the MARC
     monograph stratum owns the field).

INPUT: the staged PubMed bucket evidence files (--dir, default
/var/lib/ils/data/pubmed) - the same evidence the loader measured at
~420MB BECAUSE of the ReferenceList subtrees; NOTHING is fetched. Only
bucket-shaped names are globbed (*.xml, *.xml.gz - the first live run
taught the lesson: the dir also carries companions/sidecars that are
NOT XML and a bare * glob died on the second file), every file is
sniffed (gzip magic -> stream-decompress), parsed with the streaming
iterparse + elem.clear() discipline, and WRAPPED: a file that fails to
parse is NAMED, its partial record count kept, and the census continues
(name-and-skip, never abort - the absent-is-an-answer doctrine; the
skipped list prints in the summary).

Cross-bucket duplicate records (~300 expected, the original fetch's
date-bucket overlap) dedupe by PMID, counted, never aborted (the
loader's precedent).

The SUBSET is self-derived: the set of record PMIDs seen in the files
IS the corpus slice, so in-subset/out-subset needs no engine access.

Output: bounded stdout summary + optional per-year TSV (--out) + the
headline verdicts (in-subset edges today, the COCI-joinable count, the
citation-matching remainder).

Usage (inside the ils guest):
  /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/ref_census.py \
      [--dir /var/lib/ils/data/pubmed] [--out /var/lib/ils/reports/ref_census_<date>.tsv]
"""
import argparse
import glob
import gzip
import os
import re
import sys
import time
import xml.etree.ElementTree as ET


def _open_text(path):
    """gzip-magic sniffing stream (the mesh loader contract)."""
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic == b"\x1f\x8b":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def _year(record):
    """Article/Journal/JournalIssue/PubDate/Year, MedlineDate fallback
    (the first 4 digits), else None - the per-year profile needs a
    year, never a guess."""
    for pd in record.iter("PubDate"):
        y = pd.findtext("Year")
        if y and y.strip():
            return y.strip()
        md = pd.findtext("MedlineDate")
        if md:
            m = re.match(r"(\d{4})", md.strip())
            if m:
                return m.group(1)
    return None


def census_record(record, out):
    """One PubmedArticle: its PMID, year, and per-reference facts."""
    pmid = None
    for el in record.iter("PMID"):
        pmid = (el.text or "").strip()
        break
    if not pmid:
        out["records_no_pmid"] += 1
        return
    if pmid in out["seen"]:
        out["dupes"] += 1
        return
    out["seen"].add(pmid)
    year = _year(record)
    refs = 0
    with_pmid = 0
    with_doi = 0
    bare = 0
    cited = []
    doirefs = 0
    # every Reference element at any depth (ReferenceList may nest -
    # sectioned lists); the record-level ArticleIdList is NOT a
    # reference and is excluded by only walking Reference elements.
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
            with_pmid += 1
            cited.append(ref_pmid)
        elif ref_doi:
            with_doi += 1
            doirefs += 1
        elif has_cit:
            bare += 1
        else:
            # a Reference element with neither text nor ids: counted,
            # never dropped (absent = an empty answer, never an error)
            out["refs_empty"] += 1
        if ref_doi:
            out["refs_doi_any"] += 1
    out["records"] += 1
    if refs:
        out["refs_total"] += refs
        out["refs_with_cited_pmid"] += with_pmid
        out["refs_doi_only"] += doirefs
        out["refs_bare"] += bare
        for c in cited:
            out["cited_all"].add(c)
        out["cited_rows"].extend(cited)
    yk = year if year else "unknown"
    yr = out["per_year"].setdefault(yk, {"records": 0, "with_refs": 0,
                                         "refs": 0, "pmid_refs": 0})
    yr["records"] += 1
    if refs:
        out["records_with_refs"] += 1
        yr["with_refs"] += 1
        yr["refs"] += refs
        yr["pmid_refs"] += with_pmid


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Reference-coverage census over the staged PubMed "
                    "bucket files (read-only, engine-free)")
    ap.add_argument("--dir", default="/var/lib/ils/data/pubmed")
    ap.add_argument("--out", default=None,
                    help="per-year coverage TSV (default: stdout only)")
    args = ap.parse_args(argv)

    # bucket-shaped names only (the first live run found companions in
    # the dir; a bare * glob died on a non-XML second file)
    files = sorted(set(
        f for pat in ("*.xml", "*.xml.gz")
        for f in glob.glob(os.path.join(args.dir, pat))
        if os.path.isfile(f)
    ))
    if not files:
        print("NO INPUT FILES in %s (absent = an empty answer here, "
              "never an error - check --dir)" % args.dir)
        return 0
    print("input: %d bucket file(s) in %s" % (len(files), args.dir),
          flush=True)

    out = {
        "records": 0, "records_with_refs": 0, "records_no_pmid": 0,
        "refs_total": 0, "refs_with_cited_pmid": 0, "refs_doi_only": 0,
        "refs_bare": 0, "refs_empty": 0, "refs_doi_any": 0,
        "seen": set(), "dupes": 0,
        "cited_all": set(), "cited_rows": [],
        "per_year": {},
    }
    skipped = []
    t0 = time.time()
    for path in files:
        n = 0
        try:
            with _open_text(path) as fh:
                for event, elem in ET.iterparse(fh, events=("end",)):
                    if elem.tag == "PubmedArticle":
                        census_record(elem, out)
                        n += 1
                        elem.clear()
                        if n % 2000 == 0:
                            print("  %s: %d records (%.1fs)"
                                  % (os.path.basename(path), n,
                                     time.time() - t0), flush=True)
        except Exception as exc:
            # name-and-skip, never abort: the file is named, its partial
            # records kept, the census continues; the skip prints here
            # AND in the summary (the absent-is-an-answer doctrine)
            skipped.append((os.path.basename(path), n, str(exc)[:90]))
            print("  FILE SKIPPED (partial %d records kept): %s -- %s"
                  % (n, os.path.basename(path), str(exc)[:90]), flush=True)
            continue
        print("  file done: %s (%d records)" % (os.path.basename(path), n),
              flush=True)

    # the subset is the distinct record PMIDs seen in the files
    subset = out["seen"]
    in_subset = [c for c in out["cited_rows"] if c in subset]
    out_subset = len(out["cited_rows"]) - len(in_subset)
    total = out["records"]
    withrefs = out["records_with_refs"]

    print("\nREFERENCE COVERAGE CENSUS:")
    print("  records walked: %d (distinct PMIDs %d; cross-bucket dupes %d)"
          % (total + out["dupes"], len(subset), out["dupes"]))
    print("  records WITH ReferenceList: %d (%.1f%%)"
          % (withrefs, 100.0 * withrefs / total if total else 0.0))
    print("  reference elements total: %d" % out["refs_total"])
    print("  refs with CITED PMID: %d (%.1f%% of refs)"
          % (out["refs_with_cited_pmid"],
             100.0 * out["refs_with_cited_pmid"] / out["refs_total"]
             if out["refs_total"] else 0.0))
    print("    -> citing edges to IN-subset PMIDs (loadable today): %d"
          % len(in_subset))
    print("    -> citing edges to OUT-subset PMIDs (corpus-growth "
          "question): %d" % out_subset)
    print("    -> distinct cited PMIDs: %d (in-subset %d)"
          % (len(out["cited_all"]),
             len(set(in_subset))))
    print("  refs with DOI (COCI-joinable, no string matching): %d "
          "(doi-any %d)" % (out["refs_doi_only"], out["refs_doi_any"]))
    print("  refs bare strings (citation-matching stratum): %d "
          "(empty elements %d)" % (out["refs_bare"], out["refs_empty"]))
    if skipped:
        print("  SKIPPED FILES (kept out of the census, named for the "
              "record):")
        for name, n, err in skipped:
            print("    %s (partial %d records) -- %s" % (name, n, err))

    print("\nTHE PER-YEAR PROFILE (records / with-refs / refs / pmid-refs):")
    for yk in sorted(out["per_year"]):
        yr = out["per_year"][yk]
        print("  %s: %d / %d / %d / %d"
              % (yk, yr["records"], yr["with_refs"], yr["refs"],
                 yr["pmid_refs"]))

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("year\trecords\twith_refs\trefs\trefs_with_cited_pmid\n")
            for yk in sorted(out["per_year"]):
                yr = out["per_year"][yk]
                f.write("%s\t%d\t%d\t%d\t%d\n"
                        % (yk, yr["records"], yr["with_refs"], yr["refs"],
                           yr["pmid_refs"]))
        print("\nper-year TSV written: %s" % args.out)

    print("\nTHE VERDICTS (the slice-sizing answers):")
    print("  modern-era structured coverage: %.1f%% of records carry refs"
          % (100.0 * withrefs / total if total else 0.0))
    print("  direct in-subset PMID-PMID edges today: %d" % len(in_subset))
    print("  COCI join work: %d doi-carrying refs" % out["refs_doi_only"])
    print("  citation-matching work: %d bare strings" % out["refs_bare"])
    print("total %.1fs" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
