"""meshgraph ILS abstracts loader (the abstracts slice, Dec 18 2026).

Staged-file walker over the SAME PubMed XML the pubmed_loader consumed
(stage per its runbook; this walker never fetches): extracts each
MedlineCitation's <AbstractText> and writes the abstract as ONE truth
node, ^entity("abstract", "PMID_<pmid>") = the full verbatim text.

READERS-NEVER-NEW-TRUTH (the whole slice's design): nothing is
projected by this loader. The citation tuple's abs_ptr (field 5, empty
since the citation slice BY DESIGN) gains its pointer semantics from
this slice - the daemon and rebuild fill abs_ptr = the work id when an
abstract node exists, "" when none - and the SIDECAR
(ils/abs/sidecar.py, loopback 8081) serves the text on demand straight
from the globals. Abstracts are NEVER in memtx at full scale (the
recorded capacity sentence).

Honesty contracts (all precedented):
  * no <Abstract>/<AbstractText> content: a COUNTED skip (the titleless
    precedent), never a silent drop, never an invented text.
  * a staged PMID with NO work node in the store (the titleless-skipped
    or never-loaded classes): a COUNTED ORPHAN skip - no orphan truth
    (the dangling-descriptor precedent).
  * structured abstracts (Label attributes): the labels are PRESERVED
    IN THE TEXT ("Label: text", sections joined by one blank line) -
    flat storage, zero information loss; section-aware rendering is
    display-side and needs no storage change later.
  * duplicate or malformed PMID within one stream: loud abort (the
    trusted-source doctrine).
  * re-runs are churn-free (skip-if-unchanged: no ^zchg record when the
    stored text is identical - the OL/avail re-run precedent).

Bookkeeping (the avail CSV shape): ^load("abs","asof") = <epoch> and
^load("abs","runs",<asof>) =
  "<YYYY-MM-DD>,<works>,<writes>,<skips>,<no-abstract>,<orphans>,<rate>/s,<flag>"
flag = partial when --max stopped the walk early, else full.

Env: ILS_GBLDIR via engine_access (the shared helpers; item 21's
structural form). Usage:
  .venv/bin/python ils/load/abstract_loader.py --file <xml[.gz]> [--file ...]
      [--data-dir DIR] [--max N]
"""
import argparse
import gzip
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from ils.load.engine_access import ensure_ydb_env, yget, yset  # noqa: E402

ENTITY_GLOBAL = "^entity"
WORK_FAMILY = "work"
ABS_FAMILY = "abstract"
LOAD_GLOBAL = "^load"
LOAD_FAMILY = "abs"
PMID_RE = re.compile(r"^\d{1,9}$")
DATA_DIR = os.environ.get("ILS_DATA_DIR", "/var/lib/ils/data/pubmed")


def parse_abstract_text(mc):
    """The full verbatim abstract from one MedlineCitation element:
    structured sections keep their labels ("Label: text", blank-line
    joined); unstructured returns its single text; NO abstract content
    returns None (the counted skip class - never invented). Inline
    markup is flattened via itertext (the ArticleTitle precedent)."""
    texts = []
    for el in mc.findall("Article/Abstract/AbstractText"):
        label = (el.get("Label") or "").strip()
        body = "".join(el.itertext()).strip()
        if not body:
            continue
        texts.append(("%s: %s" % (label, body)) if label else body)
    return "\n\n".join(texts) if texts else None


def iter_abstracts(stream):
    """Yield (pmid, text-or-None) per staged article; loud abort on a
    duplicate or malformed PMID (trusted source). elem.clear() after
    every record (the iterparse OOM lesson)."""
    seen = set()
    for _event, elem in ET.iterparse(stream, events=("end",)):
        if elem.tag not in ("PubmedArticle", "NonPubmedArticle"):
            continue
        try:
            pmid = elem.findtext("MedlineCitation/PMID") or ""
            if not PMID_RE.match(pmid):
                raise ValueError(
                    "malformed PMID %r (trusted source, aborting)" % pmid)
            if pmid in seen:
                raise ValueError(
                    "duplicate PMID %s within one stream "
                    "(trusted source, aborting)" % pmid)
            seen.add(pmid)
            mc = elem.find("MedlineCitation")
            if mc is None:
                raise ValueError(
                    "no MedlineCitation for PMID %s (trusted source, "
                    "aborting)" % pmid)
            yield pmid, parse_abstract_text(mc)
        finally:
            elem.clear()


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="PubMed abstracts load (the abstracts slice)")
    ap.add_argument("--file", action="append", default=[],
                    help="staged PubMed XML (.xml or .xml.gz), repeatable")
    ap.add_argument("--data-dir", default=DATA_DIR,
                    help="default dir for bare --file names")
    ap.add_argument("--max", type=int, default=0,
                    help="stop after N writes (0 = no cap)")
    args = ap.parse_args(argv)
    if not args.file:
        ap.error("no --file given: stage the PubMed XML per the pubmed "
                 "runbook (this walker never fetches)")
    files = []
    for f in args.file:
        path = (f if os.path.isabs(f) or os.path.sep in f
                else os.path.join(args.data_dir, f))
        files.append(path)

    ydb = ensure_ydb_env()
    works = writes = skips = noabs = orphans = 0
    flag = "full"
    t0 = time.time()
    stop = False
    for path in files:
        if stop:
            break
        op = gzip.open if path.endswith(".gz") else open
        with op(path, "rb") as stream:
            for pmid, text in iter_abstracts(stream):
                if args.max and writes >= args.max:
                    flag = "partial"
                    stop = True
                    break
                works += 1
                if text is None:
                    noabs += 1
                    continue
                wid = "PMID_" + pmid
                # no orphan truth: only works the store already carries
                if yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid)) is None:
                    orphans += 1
                    continue
                if yget(ydb, ENTITY_GLOBAL, (ABS_FAMILY, wid)) == text:
                    skips += 1
                    continue
                yset(ydb, ENTITY_GLOBAL, (ABS_FAMILY, wid), text)
                writes += 1
    dt = max(time.time() - t0, 0.001)
    rate = (works + skips + noabs + orphans) / dt
    ts = str(int(time.time()))
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "asof"), ts)
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "runs", ts),
         "%s,%d,%d,%d,%d,%d,%.1f/s,%s" % (
             time.strftime("%Y-%m-%d", time.gmtime()),
             works, writes, skips, noabs, orphans, rate, flag))
    print("abs load: works=%d writes=%d skipped-unchanged=%d "
          "no-abstract=%d orphans=%d"
          % (works, writes, skips, noabs, orphans))
    print("  rate: %.1f records/s over %.1fs, flag=%s" % (rate, dt, flag))
    return 0


if __name__ == "__main__":
    sys.exit(main())
