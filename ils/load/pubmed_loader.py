#!/usr/bin/env python3
r"""pubmed_loader.py - PubMed/MEDLINE citation load (Phase 2 catalog slice).

Loads a PubMed subject subset (default: the myasthenia gravis MeSH
literature - the LBD pilot corpus; live count 18,578 at authoring time,
Dec 1 2026) into the Phase 2 citation strata globals.

Design contracts honored (recorded decisions, not re-derived here):
  * Loaders WRITE GLOBALS ONLY (projections derive via the trigger-fed
    sync path). The citation strata land as:
      ^entity("work", "PMID_<pmid>")                 = ArticleTitle
      ^entity("work", "PMID_<pmid>", "indexing_status") = medline_indexed
                                                       | in_process
                                                       | never_indexed
      ^entity("work", "PMID_<pmid>", "doi"|"pmcid"|"raw_issn"|"issn_linking"
              |"year"|"availability")               = attribute
      ^entity("work", "PMID_<pmid>", "author", "<n>") = name~kind[~init_only]
      ^meshEdge("PMID_<pmid>", <dui>, <ver>)         = indexing_status
      ^meshEdge("PMID_<pmid>", <dui>, <ver>, <qui>) = major | minor
      ^record("pubmed", "PMID_<pmid>") = format~source~date~parentId
    (binding ER schema, ils-design.md: ^entity("work",PMID_...) core +
    indexing_status; ^meshEdge(work,dui,ver); ^record(node).)
  * QUALIFIER LEAVES (item 13, qualifier-enrichment slice, Mark's
    confirmed edge-shape decision): the bare descriptor edge
    (wid,dui,ver)=indexing_status stays EXACTLY as it was (churn-free:
    existing leaves untouched, status never re-valued); each
    MeshHeading/QualifierName adds a depth-4 leaf whose VALUE is the
    MajorTopicYN verdict mapped to the verdict vocabulary {"major",
    "minor"} (anything but Y/N is a trusted-source abort). The verdict
    vocabulary is a NEW vocabulary, deliberately NOT an indexing
    status, and never mixes into one field. STATUS IS NEVER DUPLICATED
    on the leaf: it is inherited from the parent bare edge (node-
    invariant by construction - one source per node). Descriptor-level
    MajorTopicYN (the Y/N on DescriptorName itself) stays DEFERRED:
    capturing it would re-value the bare edge, violating the
    churn-free decision; that is a later slice's call to make.
  * indexing_status exists on EVERY citation (binding rule 1: MeSH-layer
    queries never silently mix indexed and unindexed populations). The
    status also rides ALONG each mesh edge so the gate works per-edge.
  * Every mesh edge is version-stamped with the MeSH release IN FORCE at
    load time (^load("mesh","release"); binding rule 2). The loader
    FAILS LOUD before any mutation when no release is in force (a MeSH
    load must precede a citation load). Per-citation
    release-at-indexing-time reconstruction is NOT attempted here: it is
    an inference job for a later slice, and at one-release scale the
    release in force at load IS the honest stamp.
  * Serial identity: raw ISSN is stored as an ATTRIBUTE ONLY (binding
    rule 3). This loader NEVER keys a serial on a raw ISSN and writes
    no serial entities or joins - the ISSN-L join belongs to the
    CatLine/SerLine slice that owns the serial authority. The linking
    ISSN itself is stored as its own attribute "issn_linking" (decision
    Dec 1 2026): MedlineJournalInfo/ISSNLinking - live-grounded, it
    lives under MedlineJournalInfo, NOT under Journal - carries the
    ISSN-L directly (live: 1526-632X tagged electronic vs 0028-3878
    linking in one fixture record), is join evidence for the serial
    slice, and is NEVER a serial key; raw_issn stays the tagged variant.
  * Authors are typed, citation-scoped evidence, NOT identities: no
    agent entities, no ^link rows, no matching (binding rule: only the
    offline linking job writes weighted linking records). "init_only"
    (ForeName absent, or ForeName is itself initials - the pre-1988
    shape, live-verified: old records carry "<ForeName>K</ForeName>")
    marks evidence eligible for the capped-weight ceiling; it is a
    flag, never a score. Corporate/group authors are their own kind.
  * Superseded edges are kept: the loader only ever SETs; it never
    kills. Refresh is additive; deleted-citation handling belongs to
    the daily-update-files slice. A re-run of the same subset is a
    no-op (skip-if-unchanged gates, no ^zchg churn, same contract as
    mesh_loader).

Source shape (live-grounded Dec 1 2026, eutils.ncbi.nlm.nih.gov):
  * E-utilities esearch retmax ceiling is 9,999 and PubMed HISTORY
    retrieval is capped at the FIRST 9,999 records of a query
    (retstart > 9998 is a hard server error, caught live). Arbitrary-
    size retrieval needs EDirect-style date-split batching, which this
    loader implements: recursive year-range [pdat] buckets, each kept
    under the cap (SPLIT_THRESHOLD 9000 leaves headroom for live
    growth between the count probe and the fetch).
  * Multi-date records (e.g. epub-ahead-of-print with ppub in another
    year) match MORE THAN ONE date bucket: the bucket counts sum to
    MORE than the plain query count (live: MG buckets summed 18,878
    against 18,578; the union is the real set). Cross-bucket duplicate
    PMIDs are therefore EXPECTED: skipped as dupes within a run, never
    an abort. A duplicate within ONE bucket file remains a trusted-
    source abort.
  * efetch retmode=xml wraps records as PubmedArticleSet/PubmedArticle
    (same DTD family as the annual baseline files, so --file accepts
    baseline-shaped data too, plain or gzip). Baseline
    NonPubmedArticle wrappers are also handled (PubmedData fields
    absent there: pmcid simply not written for such records).
  * ArticleTitle may carry inline markup (<i>, <sup>...): the FULL
    flattened text is stored (itertext), not just the leading text
    node (live: "CD4+ and CD8+ T Cells" in the fixture record).
  * ReferenceList subtrees inflate efetch pages ~4x (the MG subset is
    ~420MB across buckets vs ~100MB of consumed fields); the parser
    streams with elem.clear() per record, never materializing the tree.

Failure posture: one-shot trusted tool, LOUD (nonzero exit, full
traceback) - same contract as mesh_loader. An abort mid-run leaves a
partial load that a re-run completes (writes are keyed and idempotent).
A dangling descriptor UI (edge whose DUI is not in ^entity("mesh",...))
is counted and WARNED, never silently dropped: referential integrity is
enforce-closed at the query choke point, and the warning line carries
the count so a stale or partial MeSH load cannot hide.
"""
import argparse
import gzip
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_TERM = "Myasthenia Gravis[MeSH Terms]"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
DATA_DIR = os.environ.get("ILS_DATA_DIR", "/var/lib/ils/data/pubmed")
ENTITY_GLOBAL = "^entity"
WORK_FAMILY = "work"
MESH_FAMILY = "mesh"
LOAD_GLOBAL = "^load"
MESHEDGE_GLOBAL = "^meshEdge"
RECORD_GLOBAL = "^record"
LOAD_FAMILY = "pubmed"
PMID_RE = re.compile(r"^\d{1,9}$")
DUI_RE = re.compile(r"^D\d{6,9}$")
QUI_RE = re.compile(r"^Q\d{6,9}$")
# MajorTopicYN -> the verdict vocabulary (item 13): a NEW vocabulary,
# deliberately NOT an indexing status; the depth-4 leaf value.
VERDICT = {"Y": "major", "N": "minor"}
YEAR_MIN = 1800
YEAR_MAX = 2100          # outer [pdat] range; live-verified: 2 epub-dated
                          # MG records sit in 2027:2100; 2100 is safe margin
SPLIT_THRESHOLD = 9000    # < the 9,999 hard cap, headroom for live growth
EFETCH_PAGE = 9999
STATUS = {"MEDLINE": "medline_indexed",
          "PubMed-not-MEDLINE": "never_indexed",
          "In-Process": "in_process",   # capital P: live-verified real bytes
                                       # (the canvas skeleton's "In-process"
                                       # is wrong; the fixture caught it)
          "Publisher": "in_process"}    # live-verified Dec 17 2026, the n1334
                                       # capacity probe (first record,
                                       # PMID 41605286): the newest PMID
                                       # range carries publisher-supplied
                                       # records absent from MeSH-queried
                                       # slices. Publisher = awaiting NLM
                                       # review, carries no MeSH headings,
                                       # the pipeline's earliest stage -> the
                                       # in_process population (binding rule 1
                                       # holds: no mesh edges, so the per-edge
                                       # status gate agrees by construction).
                                       # OLDMEDLINE stays deliberately ABSENT:
                                       # fail-closed catches it if the
                                       # oldest-file bracket ever runs, and
                                       # that mapping is ruled with the record
                                       # in hand, not pre-guessed.


def resolve_ydb_dist():
    """Known-paths installdir probe (same contract as conftest/deploy)."""
    import glob
    candidates = (
        sorted(glob.glob("/usr/local/lib/yottadb/*"), reverse=True)
        + sorted(glob.glob("/usr/lib/yottadb/*"), reverse=True)
        + ["/opt/yottadb/current"]
    )
    for d in candidates:
        if os.path.isfile(os.path.join(d, "ydb")) and os.path.isfile(
            os.path.join(d, "mumps")
        ):
            return d
    return None


def ensure_ydb_env():
    """Set the full YottaDB env BEFORE the first engine call, then import
    the binding lazily (tests import this module without the binding)."""
    d = resolve_ydb_dist()
    if d is None:
        raise RuntimeError("cannot resolve ydb installdir (known-paths probe)")
    os.environ["ydb_dist"] = d
    os.environ["ydb_gbldir"] = GBLDIR
    # conftest form: the trigger's ZCHGTRIG routine must resolve.
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb  # lazy: only after the env is set

    return yottadb


# ---------------------------------------------------------------- source IO

def _fetch_url(url, dest, sleep=0.5):
    """Polite NCBI fetch: retry x3, validate the payload, atomic rename.

    Validation is LIVE-GROUNDED: a failing E-utilities call returns
    HTTP 200 with an <ERROR> element (the retstart>9998 bite returned
    exactly that), so the check is on the body, not the status code.
    """
    tmp = dest + ".tmp"
    last_exc = None
    for attempt in range(3):
        try:
            time.sleep(sleep)  # politeness: <= ~2 req/s without an API key
            with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            with open(tmp, "rb") as f:
                body = f.read()
            if b"<ERROR>" in body:
                raise RuntimeError(
                    "E-utilities error for %s: %s" % (url, body[:500]))
            os.replace(tmp, dest)
            return dest
        except Exception as exc:  # noqa: BLE001 - retry loop, last one re-raises
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("download failed after 3 attempts: %s" % last_exc)


def _eutil(endpoint, params, dest, sleep=0.5):
    params = dict(params)
    params.setdefault("tool", "meshgraph-ils")
    url = "%s/%s?%s" % (EUTILS, endpoint, urllib.parse.urlencode(params))
    return _fetch_url(url, dest, sleep=sleep)


def _esearch_count(term, data_dir, sleep):
    dest = os.path.join(data_dir, "esearch_count.tmp.xml")
    _eutil("esearch.fcgi", {"db": "pubmed", "term": term, "retmax": 0},
           dest, sleep=sleep)
    tree = ET.parse(dest)
    count = int(tree.getroot().findtext("Count"))
    os.unlink(dest)
    return count


def _esearch_history(term, data_dir, tag, sleep):
    """(WebEnv, QueryKey) for a term via usehistory=y."""
    dest = os.path.join(data_dir, "esearch_%s.xml" % tag)
    _eutil("esearch.fcgi",
           {"db": "pubmed", "term": term, "retmax": 0, "usehistory": "y"},
           dest, sleep=sleep)
    tree = ET.parse(dest)
    os.unlink(dest)
    return tree.getroot().findtext("WebEnv"), tree.getroot().findtext("QueryKey")


def split_buckets(term, count_fn, lo=YEAR_MIN, hi=YEAR_MAX):
    """Year-range [pdat] buckets, each under the 9,999-history cap.

    Pure: takes a count_fn(lo, hi) so the splitting logic is testable
    without network. count_fn is probed once per range; a range over the
    threshold is halved recursively; a single overflowing YEAR raises
    (the honest answer for a term that dense is a narrower --term, not
    silent truncation).
    """
    n = count_fn(lo, hi)
    if n == 0:
        return []
    if n > SPLIT_THRESHOLD and lo < hi:
        mid = (lo + hi) // 2
        return (split_buckets(term, count_fn, lo, mid)
                + split_buckets(term, count_fn, mid + 1, hi))
    if n > SPLIT_THRESHOLD:
        raise RuntimeError(
            "single year %d has %d records (> %d cap): use a narrower "
            "--term (silent truncation is not an option)" % (lo, n, SPLIT_THRESHOLD))
    return [(lo, hi, n)]


def fetch_buckets(term, data_dir, sleep=0.5):
    """Split, then esearch+efetch each bucket to its own cached file.

    Per-bucket esearch happens immediately before its efetch (WebEnv
    sessions are short-lived); bucket files land in data_dir as the
    run's evidence and are re-parseable via --file without network.
    """
    reference = _esearch_count(term, data_dir, sleep)
    buckets = split_buckets(term, lambda lo, hi: _esearch_count(
        "%s AND %d:%d[pdat]" % (term, lo, hi), data_dir, sleep))
    files = []
    for lo, hi, n in buckets:
        sub = "%s AND %d:%d[pdat]" % (term, lo, hi)
        webenv, qkey = _esearch_history(sub, data_dir, "%d-%d" % (lo, hi), sleep)
        dest = os.path.join(data_dir, "pubmed_%d-%d.xml" % (lo, hi))
        _eutil("efetch.fcgi",
               {"db": "pubmed", "retmode": "xml", "retmax": EFETCH_PAGE,
                "WebEnv": webenv, "query_key": qkey},
               dest, sleep=sleep)
        # Consumption-seam validation (defense in depth: _fetch_url already
        # rejects <ERROR> bodies, but this check must hold even if the page
        # arrived by any other route - a dead history must never parse as
        # an empty, "successful" bucket).
        with open(dest, "rb") as f:
            head = f.read(65536)
        if b"<ERROR>" in head:
            raise RuntimeError(
                "efetch page %s carries an E-utilities <ERROR> body (expired "
                "history or server rejection): %r" % (dest, head[:200]))
        files.append((dest, lo, hi, n))
    return reference, files


# ------------------------------------------------------------------ parsing

def _open_stream(path):
    """Plain or gzip XML stream (baseline files are .xml.gz)."""
    f = open(path, "rb")
    if f.read(2) == b"\x1f\x8b":
        f.seek(0)
        return gzip.GzipFile(fileobj=f)
    f.seek(0)
    return f


def _author_flag(forename):
    """init_only: the pre-1988 evidence shape (binding rule: capped
    weight ceiling applies when the offline job links on it). ForeName
    absent, or ForeName is itself initials ("K", "A B").
    """
    if not forename:
        return "init_only"
    if all(len(tok) <= 2 for tok in forename.split()):
        return "init_only"
    return ""


def _parse_article(elem):
    """One PubmedArticle/NonPubmedArticle -> record dict. LOUD on any
    trusted-source contract violation (mesh_loader posture)."""
    mc = elem.find("MedlineCitation")
    if mc is None:
        raise ValueError("wrapper without MedlineCitation (trusted source, aborting)")
    pmid = mc.findtext("PMID") or ""
    if not PMID_RE.match(pmid):
        raise ValueError("malformed PMID %r (trusted source, aborting)" % pmid)
    raw_status = mc.get("Status", "")
    status = STATUS.get(raw_status)
    if status is None:
        raise ValueError(
            "unknown MedlineCitation Status %r for PMID %s (trusted source, aborting)"
            % (raw_status, pmid))
    title_el = mc.find("Article/ArticleTitle")
    title = "".join(title_el.itertext()) if title_el is not None else ""
    if not title:
        # Live-verified Dec 17 2026 (the n1334 capacity probe): in-flight
        # publisher records can carry <ArticleTitle/> empty (n1334: 14 of
        # 4,989 records, all Publisher-status). A title IS the work node's
        # core value, so a titleless record is NOT loaded - but it is a
        # counted-and-warned SKIP class (the dangling-descriptor precedent),
        # never a silent drop: iter_citations records it in stats and the
        # run summary warns with the count and first PMIDs. The daily update
        # files complete these records; until then the corpus honestly
        # lacks them. NOT an abort: this shape is 0.3% of the real corpus,
        # and the trusted-source abort stays armed for every OTHER
        # unexpected form.
        return None

    doi = None
    for el in mc.findall("Article/ELocationID"):
        if el.get("EIdType") == "doi" and el.text:
            doi = el.text
            break
    pd = elem.find("PubmedData")   # absent inside NonPubmedArticle
    pmcid = None
    if pd is not None:
        if doi is None:
            for aid in pd.findall("ArticleIdList/ArticleId"):
                if aid.get("IdType") == "doi" and aid.text:
                    doi = aid.text
                    break
        for aid in pd.findall("ArticleIdList/ArticleId"):
            if aid.get("IdType") == "pmc" and aid.text:
                pmcid = aid.text
                break

    authors = []
    for i, au in enumerate(mc.findall("Article/AuthorList/Author"), start=1):
        collective = au.findtext("CollectiveName")
        if collective:
            authors.append((i, collective, "corporate", ""))
        else:
            last = au.findtext("LastName") or ""
            fore = au.findtext("ForeName") or ""
            name = " ".join(x for x in (last, fore) if x)
            authors.append((i, name, "person", _author_flag(fore)))
    if not all(a[1] for a in authors):
        raise ValueError("author with empty name for PMID %s (trusted source, aborting)" % pmid)

    mesh = []
    for h in mc.findall("MeshHeadingList/MeshHeading"):
        d = h.find("DescriptorName")
        ui = (d.get("UI") if d is not None else "") or ""
        if not DUI_RE.match(ui):
            raise ValueError("malformed DescriptorName UI %r for PMID %s (trusted source, aborting)"
                             % (ui, pmid))
        quals = []
        for q in h.findall("QualifierName"):
            qui = q.get("UI") or ""
            if not QUI_RE.match(qui):
                raise ValueError(
                    "malformed QualifierName UI %r for PMID %s (trusted source, aborting)"
                    % (qui, pmid))
            yn = q.get("MajorTopicYN") or ""
            if yn not in ("Y", "N"):
                raise ValueError(
                    "malformed MajorTopicYN %r for PMID %s qualifier %s "
                    "(trusted source, aborting)" % (yn, pmid, qui))
            quals.append((qui, yn))
        mesh.append((ui, tuple(quals)))
    return {
        "pmid": pmid,
        "status": status,
        "title": title,
        "doi": doi,
        "pmcid": pmcid,
        "issn": mc.findtext("Article/Journal/ISSN") or "",
        "issn_linking": mc.findtext("MedlineJournalInfo/ISSNLinking") or "",
        "year": mc.findtext("Article/Journal/JournalIssue/PubDate/Year") or "",
        "authors": authors,
        "mesh": mesh,
    }


def iter_citations(stream, stats=None):
    """Stream parsed citation records from a PubMed XML byte stream.

    Matches the wrapper, not MedlineCitation, because the doi/pmcid
    live in PubmedData (a SIBLING of MedlineCitation inside
    PubmedArticle). NonPubmedArticle (baseline files) is handled too.
    A PMID appearing twice within ONE stream is a trusted-source abort
    here at the parse contract (cross-bucket duplicates are a FETCH
    property, expected and deduped in main, never an abort).
    elem.clear() after every record: iterparse RETAINS the tree by
    default and the MG subset is ~420MB (mesh_loader's OOM lesson).
    """
    seen = set()
    for _event, elem in ET.iterparse(stream, events=("end",)):
        if elem.tag not in ("PubmedArticle", "NonPubmedArticle"):
            continue
        try:
            rec = _parse_article(elem)
            if rec is None:
                # the titleless skip class: counted in stats (passed by
                # main; never a silent drop), elem cleared by the finally.
                if stats is not None:
                    stats["titleless"] += 1
                    if len(stats["titleless_pmids"]) < 10:
                        stats["titleless_pmids"].append(
                            elem.findtext("MedlineCitation/PMID") or "?")
                continue
            if rec["pmid"] in seen:
                raise ValueError(
                    "duplicate PMID %s within one stream (trusted source, aborting)"
                    % rec["pmid"])
            seen.add(rec["pmid"])
        finally:
            elem.clear()
        yield rec


# -------------------------------------------------------------- engine writes

def _needs_write(cur, value):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != value.encode("utf-8")


def apply_record(rec, yottadb, version, asof, dangling_probe=True):
    """Write one citation's globals; returns (writes, skips, edges,
    qualedges, dangling, qdangling).

    ALLOWED WRITE FAMILIES (anti-fix audit harness relies on this):
    ^entity("work",...), ^meshEdge(...), ^record("pubmed",...), ^load.
    This loader NEVER writes ^link, ^linkIdx, agent/serial entities, or
    any identity/merge decision (binding rules; the offline linking job
    owns those).
    """
    wid = "PMID_" + rec["pmid"]
    writes = skips = edges = qualedges = dangling = qdangling = 0

    def gated_set(name, subs, value):
        nonlocal writes, skips
        if _needs_write(yottadb.get(name, subs), value):
            yottadb.set(name, subs, value)
            writes += 1
        else:
            skips += 1

    gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid), rec["title"])
    for key, val in (("indexing_status", rec["status"]),
                     ("availability", "paywalled" if rec["doi"] is None else "unknown")):
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, key), val)
    if rec["doi"]:
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "doi"), rec["doi"])
    if rec["pmcid"]:
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "pmcid"), rec["pmcid"])
    if rec["issn"]:
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "raw_issn"), rec["issn"])
    if rec["issn_linking"]:
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "issn_linking"), rec["issn_linking"])
    if rec["year"]:
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "year"), rec["year"])
    for n, name, kind, flag in rec["authors"]:
        gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "author", str(n)),
                  "~".join(x for x in (name, kind, flag) if x))
    for ui, quals in rec["mesh"]:
        gated_set(MESHEDGE_GLOBAL, (wid, ui, version), rec["status"])
        edges += 1
        if dangling_probe and yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, ui)) is None:
            dangling += 1
        for qui, yn in quals:
            # depth-4 qualifier leaf: bare edge first (parent exists by
            # construction), verdict in the value, status inherited.
            gated_set(MESHEDGE_GLOBAL, (wid, ui, version, qui), VERDICT[yn])
            qualedges += 1
            if dangling_probe and yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, qui)) is None:
                qdangling += 1
    gated_set(RECORD_GLOBAL, (LOAD_FAMILY, wid),
              "pubmed-xml~pubmed~%s~%s" % (asof, wid))
    return writes, skips, edges, qualedges, dangling, qdangling


def main(argv=None):
    ap = argparse.ArgumentParser(description="PubMed subject-subset citation load (Phase 2)")
    ap.add_argument("--term", default=DEFAULT_TERM,
                    help="PubMed query defining the subset (default: the MG pilot corpus)")
    ap.add_argument("--file", action="append", default=[],
                    help="parse this PubMed XML/XML.GZ instead of fetching "
                         "(repeatable; baseline files and saved buckets accepted)")
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--max", type=int, default=0,
                    help="stop after N records parsed (smoke run); 0 = all. "
                         "Note: with the fetch path the buckets are still "
                         "downloaded whole; use --file for a network-free smoke")
    args = ap.parse_args(argv)

    yottadb = ensure_ydb_env()

    # Version-in-force gate BEFORE any mutation (fail-before-mutation):
    # mesh edges are stamped with it, and it is never invented.
    ver_b = yottadb.get(LOAD_GLOBAL, (MESH_FAMILY, "release"))
    if ver_b is None:
        raise RuntimeError(
            'no ^load("mesh","release") in force: run the MeSH foundation load '
            "(mesh_loader.py) first - citation mesh edges are version-stamped "
            "with the release in force and none may be invented")
    version = ver_b.decode("utf-8")

    t0 = time.perf_counter()
    ts = int(time.time())
    # Session date for the ^record provenance stamp (date granularity: a
    # same-day re-run is a true no-op under the skip-unchanged gates).
    asof = time.strftime("%Y-%m-%d", time.gmtime())
    if args.file:
        files = [(p, None, None, None) for p in args.file]
        reference = None
    else:
        os.makedirs(args.data_dir, exist_ok=True)
        reference, files = fetch_buckets(args.term, args.data_dir)

    seen = distinct = dupes = writes = skips = edges = dangling = authors = 0
    qualedges = qdangling = 0
    titleless_stats = {"titleless": 0, "lesspmids": []}
    titleless_stats = {"titleless": 0, "titleless_pmids": []}
    run_pmids = set()
    for path, lo, hi, n in files:
        with _open_stream(path) as stream:
            for rec in iter_citations(stream, titleless_stats):
                seen += 1
                if rec["pmid"] in run_pmids:
                    # cross-bucket duplicate: EXPECTED (multi-date records
                    # match more than one [pdat] bucket); never an abort.
                    # (A repeat WITHIN one stream already aborted in
                    # iter_citations, the parse contract.)
                    dupes += 1
                    continue
                run_pmids.add(rec["pmid"])
                w, s, e, qe, d, qd = apply_record(rec, yottadb, version, asof)
                writes += w
                skips += s
                edges += e
                qualedges += qe
                dangling += d
                qdangling += qd
                authors += len(rec["authors"])
                distinct += 1
                if args.max and distinct >= args.max:
                    break
        if args.max and distinct >= args.max:
            break
    elapsed = time.perf_counter() - t0
    rate = distinct / elapsed if elapsed > 0 else 0.0
    flag = "partial" if (args.max and distinct >= args.max) else "full"

    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "term"), args.term)
    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "mesh_release"), version)
    if reference is not None:
        yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "count"), str(reference))
    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "asof"), str(ts))
    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "runs", str(ts)),
                "%s,%d,%d,%d,%d,%.0f/s,%s" % (args.term, seen, distinct, writes,
                                              skips, rate, flag))

    print("PubMed load term=%s" % args.term)
    print("  esearch count: %s" % (reference if reference is not None else "(--file mode)"))
    if not args.file:
        print("  buckets: %d (year-range split, cap %d)" % (len(files), SPLIT_THRESHOLD))
    print("  citations: seen=%d distinct=%d dupes-across-buckets=%d (%s)"
          % (seen, distinct, dupes, flag))
    print("  writes: applied=%d skipped-unchanged=%d mesh-edges=%d qual-edges=%d authors=%d"
          % (writes, skips, edges, qualedges, authors))
    if reference is not None and distinct < reference:
        print("  WARNING: distinct %d < esearch count %d (delta %d): date-bucket "
              "fetch is a heuristic partition; a re-run converges"
              % (distinct, reference, reference - distinct))
    if dangling:
        print("  WARNING: %d mesh edges reference a descriptor UI not in "
              "^entity(\"mesh\",...): edges kept (fail-closed at the query "
              "choke point); check the MeSH load" % dangling)
    if qdangling:
        print("  WARNING: %d qualifier edges reference a qualifier UI not in "
              "^entity(\"mesh\",...): edges kept (fail-closed at the query "
              "choke point); check the MeSH load (qual{release}.xml)" % qdangling)
    if titleless_stats["titleless"]:
        print("  WARNING: %d titleless records SKIPPED, not loaded (in-flight "
              "publisher records, <ArticleTitle/> empty - a title is the work "
              "node's core value; never a silent drop, the daily update files "
              "complete them; first: %s)"
              % (titleless_stats["titleless"],
                 ", ".join(titleless_stats["titleless_pmids"])))
    print("  rate: %.0f/s over %.1fs" % (rate, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
