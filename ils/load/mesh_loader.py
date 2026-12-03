#!/usr/bin/env python3
r"""mesh_loader.py - MeSH foundation load (the first data load, born under test).

Loads the annual MeSH descriptor release (NLM XML, production year 2026
at authoring time; the 2027 files are NOW POSTED at nlmpubs but stay
out of scope until a MeSH refresh slice swaps the release in force)
into ^entity("mesh", <DescriptorUI>) = preferred term, plus (item 13,
qualifier-enrichment slice) the qualifier authority qual{release}.xml
into ^entity("mesh", <QualifierUI>) = preferred term and the
descriptor-qualifier adjacency from the desc file's
AllowableQualifiersList into
^entity("mesh", <dui>, "qual", <qui>) = <authority name>, and (queue
item 7, tree-number slice) the descriptor record's TreeNumberList into
^entity("mesh", <dui>, "tree", <tree number>) = <tree number>.

Tree-number design (queue item 7; the thesaurus HIERARCHY, the
Swanson/LBD pilot's traversal layer):
  * Each tree number lands as a depth-4 evidence leaf under the
    descriptor: ^entity("mesh", dui, "tree", tnum) = tnum (the
    adjacency precedent exactly - inside the existing ilszce4
    trigger contract, benign daemon upserts proven live at 633,885
    adjacency writes; the leaf VALUE is the number itself so re-runs
    are exact skip-unchanged, no ^zchg churn).
  * The parse gate is CHARACTER SAFETY, not case: TREE_RE accepts a
    letter root then dot-separated alphanumeric tokens (case
    tolerant), because the live corpus is PRINTED, not assumed: the
    loader reports the noncanonical census (every tree number off
    the classic ^[A-Z]digits(.digits)* shape, with examples). The
    recorded "Ccd"-class residue question resolves from that printed
    census; noncanonical shapes are KEPT either way (never dropped,
    never repaired - the kept-never-dropped doctrine).
  * A tree number carried by TWO descriptors is an NLM
    cross-record fact: counted + WARNed, kept (the name_mismatch
    precedent). A descriptor with no TreeNumberList is legitimate
    empty (same class as a missing AllowableQualifiersList).

Design contracts honored (recorded decisions, not re-derived here):
  * MeSH thesaurus is the graph FOUNDATION layer; NLM's authority is
    consumed, never re-derived. The DescriptorUI (D#####) is the node
    id; the preferred term is the Phase-1 node value. Qualifiers are
    the same kind of authority node (Q#####; the D/Q prefix disjointness
    makes the shared "mesh" family safe by construction). The adjacency
    write is a depth-4 ^entity write, INSIDE the existing ilszce4
    trigger contract, zero new plumbing; the daemon's mesh reconcile
    reads the node VALUE only, so adjacency writes are benign upserts
    of identical mesh_desc tuples (the tree evidence write is the
    same depth-4 shape and the same benign class). Remaining
    descriptor record (version-structured indexing edges) lands with
    later slices; mesh_desc's version-structured shape is owned by the
    rebuild slice.
  * Loaders write globals; the ZCHGTRIG trigger publishes every write
    to ^zchg; the sync daemon projects into mesh_desc ("loaders write
    globals, change-log publishes"). A bulk load IS the designed
    burst case: the daemon drains its whole backlog in one poll
    (sync_pass walks cur+1..head unbatched), so a ~31k-record burst
    clears within seconds - MeshSyncLag (>10 for 5m) should NOT fire.
  * Loaders are trusted paths, deliberately outside the RBAC choke
    points. ydb_routines MUST include the installdir or trigger writes
    fail closed (ZLINKFILE FILENOTFND, live-verified Nov 29 2026);
    this loader sets the full env itself, same contract as conftest.
  * loader_rate is an OBSERVATION band (no synthetic rehearsals): the
    real rate of this run is printed and recorded in ^load.
  * Refresh policy: MeSH descriptors are ANNUAL. The release actually
    loaded is recorded in ^load("mesh") with the source URL, so the
    MeSH version-in-force is always known (binding requirement: the
    version an edge was created under is a first-class fact).

Verified against the real desc2026 file (downloaded and inspected
Nov 29 2026, nlmpubs.nlm.nih.gov): 31,110 DescriptorRecords; the XML is
DescriptorRecordSet/DescriptorRecord{DescriptorUI, DescriptorName/String};
DescriptorUIs are D + 6 digits for the classic pool and D + 9 digits
for newer descriptors (4,328 of them in 2026; the 6-digit pool is
exhausted) - caught live in rehearsal, gate is D\d{6,9}; ALL preferred terms are pure ASCII (the file's 312 non-ASCII lines are
entry-term synonyms, not DescriptorName) - the non-ASCII scan below
records the live count in case a future release changes that.

Verified against the real qual2026 file (downloaded and inspected
Dec 2 2026): PLAIN XML, no .gz variant exists at nlmpubs (a guessed
qual2026.gz 302s to an archive-error page), 76 QualifierRecords,
QualifierRecordSet/QualifierRecord{QualifierUI, QualifierName/String};
ALL 76 qualifier preferred terms are lowercase (a live fact: the
descriptor reverse map stays exact-cased, the QUALIFIER reverse map is
lowercase-keyed); qualifier UIs are Q + 6 digits except ONE Q + 9
(Q000000981 "diagnostic imaging"), gate is Q\d{6,9} (mirroring the
descriptor gate). The desc file's AllowableQualifiersList carries
633,885 pairs live (the measured adjacency size; the largest single
trigger burst to date - the daemon's designed drain case, expected to
clear in minutes).

Failure posture: this is a one-shot trusted tool, NOT a probe or a
daemon - failures are LOUD (nonzero exit, full traceback). Re-runs are
cheap and safe: an existing label equal to the incoming one is
skipped (no ^zchg churn), so an interrupted load resumes as
unchanged-skips plus the unwritten remainder.
"""
import argparse
import glob
import gzip
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_RELEASE = "2026"
URL_TEMPLATE = "https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc{release}.gz"
QUAL_URL_TEMPLATE = ("https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/"
                    "xmlmesh/qual{release}.xml")
GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
DATA_DIR = os.environ.get("ILS_DATA_DIR", "/var/lib/ils/data/mesh")
ENTITY_GLOBAL = "^entity"
ENTITY_FAMILY = "mesh"
LOAD_GLOBAL = "^load"
DUI_RE = re.compile(r"^D\d{6,9}$")
QUI_RE = re.compile(r"^Q\d{6,9}$")
# Tree-number shape gate (character safety, case-tolerant: see the
# module docstring's census contract). Malformed = trusted-source
# abort, same class as the DUI/QUI gates.
TREE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(\.[A-Za-z0-9]+)*$")
# The classic MeSH tree shape (single uppercase-letter family root,
# dot-separated digit groups). Purely a CENSUS reference - matching
# failures are counted + reported, never dropped.
CANONICAL_TREE_RE = re.compile(r"^[A-Z]\d+(\.\d+)*$")


def resolve_ydb_dist():
    """Known-paths installdir probe (same contract as conftest/deploy)."""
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


def download(url, dest, expect_gzip=True):
    """Fetch the release file once; reuse a present, magic-valid file.

    Atomic .tmp + rename so an interrupted download never parses.
    desc is gzip (magic \\x1f\\x8b); qual is PLAIN XML (no .gz variant
    exists at nlmpubs - verified Dec 2 2026), so its magic check is a
    leading '<' after BOM/whitespace.
    """
    if os.path.exists(dest):
        with open(dest, "rb") as f:
            head = f.read(8)
        ok = head[:2] == b"\x1f\x8b" if expect_gzip else (
            head.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<")
        if ok:
            return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".tmp"
    last_exc = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            with open(tmp, "rb") as f:
                head = f.read(8)
            ok = head[:2] == b"\x1f\x8b" if expect_gzip else (
                head.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<")
            if not ok:
                raise RuntimeError(
                    "downloaded file is not %s (bad URL?)"
                    % ("gzip" if expect_gzip else "XML"))
            os.replace(tmp, dest)
            return dest
        except Exception as exc:  # noqa: BLE001 - retry loop, last one re-raises
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("download failed after 3 attempts: %s" % last_exc)


def iter_descriptors(stream):
    """Stream (DescriptorUI, preferred term, adjacency, tree numbers)
    from the MeSH XML.

    adjacency is a tuple of (QualifierUI, name) pairs from the record's
    AllowableQualifiersList (the authority's name at descriptor-record
    level); a record with no list yields () - legitimate, not an abort
    (not every descriptor allows qualifiers). trees is the record's
    TreeNumberList in file order; a record with no list yields () -
    legitimate too (not every descriptor sits in the tree). elem.clear()
    after every record: iterparse RETAINS the tree by
    default, and the full release is ~300 MB decompressed (an
    extraction script OOMed live in rehearsal exactly this way).
    """
    for _event, elem in ET.iterparse(stream, events=("end",)):
        if elem.tag != "DescriptorRecord":
            continue
        try:
            dui = elem.findtext("DescriptorUI") or ""
            label = elem.findtext("DescriptorName/String") or ""
            quals = tuple(
                (qr.findtext("QualifierReferredTo/QualifierUI") or "",
                 qr.findtext("QualifierReferredTo/QualifierName/String") or "")
                for qr in elem.findall("AllowableQualifiersList/AllowableQualifier"))
            trees = tuple(
                (tn.text or "")
                for tn in elem.findall("TreeNumberList/TreeNumber"))
        finally:
            elem.clear()
        if not DUI_RE.match(dui):
            raise ValueError("malformed DescriptorUI %r (trusted source, aborting)" % dui)
        if not label:
            raise ValueError("empty preferred term for %r (trusted source, aborting)" % dui)
        for qui, name in quals:
            if not QUI_RE.match(qui):
                raise ValueError(
                    "malformed QualifierUI %r on %r (trusted source, aborting)"
                    % (qui, dui))
            if not name:
                raise ValueError(
                    "empty qualifier name for %r/%r (trusted source, aborting)"
                    % (dui, qui))
        for tnum in trees:
            if not tnum or not TREE_RE.match(tnum):
                raise ValueError(
                    "malformed tree number %r on %r (trusted source, aborting)"
                    % (tnum, dui))
        if len(set(trees)) != len(trees):
            raise ValueError(
                "duplicate tree number within record %r (trusted source, aborting)"
                % dui)
        yield dui, label, quals, trees


def iter_qualifiers(stream):
    """Stream (QualifierUI, preferred term) pairs from qual{release}.xml.

    Same streaming contract as iter_descriptors (the qual file is small
    at 76 records but the discipline is uniform). Gates mirror the
    descriptor gates: Q\\d{6,9} (the 2026 file's one 9-digit UI is
    Q000000981 "diagnostic imaging"), empty term aborts.
    """
    for _event, elem in ET.iterparse(stream, events=("end",)):
        if elem.tag != "QualifierRecord":
            continue
        try:
            qui = elem.findtext("QualifierUI") or ""
            label = elem.findtext("QualifierName/String") or ""
        finally:
            elem.clear()
        if not QUI_RE.match(qui):
            raise ValueError("malformed QualifierUI %r (trusted source, aborting)" % qui)
        if not label:
            raise ValueError("empty preferred term for %r (trusted source, aborting)" % qui)
        yield qui, label


def _needs_write(cur, label):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != label.encode("utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="MeSH foundation load (first data load)")
    ap.add_argument("--release", default=DEFAULT_RELEASE)
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--qual-file", default=None,
                    help="parse this qualifier XML instead of downloading "
                    "(the desc download stays; --data-dir reuse applies)")
    ap.add_argument("--max", type=int, default=0,
                    help="load only the first N descriptors (smoke run); 0 = all")
    args = ap.parse_args(argv)

    url = URL_TEMPLATE.format(release=args.release)
    dest = os.path.join(args.data_dir, "desc%s.gz" % args.release)
    qurl = QUAL_URL_TEMPLATE.format(release=args.release)
    qdest = args.qual_file or os.path.join(
        args.data_dir, "qual%s.xml" % args.release)
    yottadb = ensure_ydb_env()
    download(url, dest)
    download(qurl, qdest, expect_gzip=False)

    # Qualifier authority first: the nodes the adjacency evidence refers
    # to, so the post-load cross-check can name missing QUIs honestly.
    qseen = qwritten = qunchanged = 0
    qual_terms = {}
    with open(qdest, "rb") as stream:
        for qui, label in iter_qualifiers(stream):
            qseen += 1
            if qui in qual_terms:
                raise ValueError(
                    "duplicate QualifierUI %r (trusted source, aborting)" % qui)
            qual_terms[qui] = label
            if _needs_write(yottadb.get(ENTITY_GLOBAL, (ENTITY_FAMILY, qui)), label):
                yottadb.set(ENTITY_GLOBAL, (ENTITY_FAMILY, qui), label)
                qwritten += 1
            else:
                qunchanged += 1

    seen = written = unchanged = 0
    adjpairs = adjwritten = adjunchanged = name_mismatch = 0
    duis = set()
    adj_names = {}
    nonascii = 0
    nonascii_example = ""
    treewritten = treeunchanged = 0
    tree_dupe_pairs = 0
    tree_noncanon = 0
    tree_noncanon_example = ""
    no_tree_descriptors = 0
    tree_owner = {}
    t0 = time.perf_counter()
    with gzip.open(dest, "rt", encoding="utf-8") as stream:
        for dui, label, quals, trees in iter_descriptors(stream):
            seen += 1
            if dui in duis:
                raise ValueError("duplicate DescriptorUI %r (trusted source, aborting)" % dui)
            duis.add(dui)
            if any(ord(c) > 127 for c in label):
                nonascii += 1
                nonascii_example = nonascii_example or label
            if _needs_write(yottadb.get(ENTITY_GLOBAL, (ENTITY_FAMILY, dui)), label):
                yottadb.set(ENTITY_GLOBAL, (ENTITY_FAMILY, dui), label)
                written += 1
            else:
                unchanged += 1
            for qui, name in quals:
                adjpairs += 1
                first = adj_names.setdefault(qui, name)
                if first != name:
                    # same QUI, two names across descriptors: an NLM
                    # cross-record fact, counted, never repaired
                    name_mismatch += 1
                if _needs_write(
                        yottadb.get(ENTITY_GLOBAL, (ENTITY_FAMILY, dui, "qual", qui)),
                        name):
                    yottadb.set(ENTITY_GLOBAL, (ENTITY_FAMILY, dui, "qual", qui), name)
                    adjwritten += 1
                else:
                    adjunchanged += 1
            if not trees:
                # no TreeNumberList: legitimate authority shape (same
                # class as a missing AllowableQualifiersList), recorded
                # in the census, never an abort
                no_tree_descriptors += 1
            for tnum in trees:
                if not CANONICAL_TREE_RE.match(tnum):
                    tree_noncanon += 1
                    tree_noncanon_example = tree_noncanon_example or tnum
                first_owner = tree_owner.setdefault(tnum, dui)
                if first_owner != dui:
                    # one tree number, two descriptors: an NLM
                    # cross-record fact, counted + WARNed, kept
                    tree_dupe_pairs += 1
                if _needs_write(
                        yottadb.get(ENTITY_GLOBAL, (ENTITY_FAMILY, dui, "tree", tnum)),
                        tnum):
                    yottadb.set(ENTITY_GLOBAL, (ENTITY_FAMILY, dui, "tree", tnum), tnum)
                    treewritten += 1
                else:
                    treeunchanged += 1
            if args.max and seen >= args.max:
                break
    elapsed = time.perf_counter() - t0
    rate = seen / elapsed if elapsed > 0 else 0.0
    flag = "partial" if (args.max and seen >= args.max) else "full"

    # NLM internal-consistency cross-checks: counted + WARNed, never
    # dropped (the dangling-probe analog; facts about the authority).
    # Both checks are per distinct QUI (the name is a property of the
    # qualifier; a per-pair check would count the same fact 20x).
    missing = sorted(set(adj_names) - set(qual_terms))
    term_mismatch = 0
    for qui, name in adj_names.items():
        if qui in qual_terms and qual_terms[qui] != name:
            term_mismatch += 1
    ts = str(int(time.time()))
    yottadb.set(LOAD_GLOBAL, ("mesh", "release"), args.release)
    yottadb.set(LOAD_GLOBAL, ("mesh", "source"), url)
    yottadb.set(LOAD_GLOBAL, ("mesh", "qual_source"), qurl)
    yottadb.set(LOAD_GLOBAL, ("mesh", "asof"), ts)
    yottadb.set(LOAD_GLOBAL, ("mesh", "runs", ts),
                "%s,%d,%d,%d,%.0f/s,%s" % (args.release, seen, written, unchanged, rate, flag))
    yottadb.set(LOAD_GLOBAL, ("mesh", "quals", ts),
                "%s,%d,%d,%d,%d,%d,%d,%s" % (
                    args.release, qseen, qwritten, qunchanged,
                    adjpairs, adjwritten, adjunchanged, flag))
    yottadb.set(LOAD_GLOBAL, ("mesh", "trees", ts),
                "%s,%d,%d,%d,%d,%d,%d,%s" % (
                    args.release, treewritten + treeunchanged, treewritten,
                    treeunchanged, tree_dupe_pairs, tree_noncanon,
                    no_tree_descriptors, flag))

    print("MeSH load release=%s source=%s" % (args.release, url))
    print("  descriptors: seen=%d written=%d unchanged=%d (%s)" % (seen, written, unchanged, flag))
    print("  qualifiers: seen=%d written=%d unchanged=%d" % (qseen, qwritten, qunchanged))
    print("  adjacency: pairs=%d written=%d unchanged=%d" % (adjpairs, adjwritten, adjunchanged))
    print("  tree numbers: total=%d written=%d unchanged=%d no-tree-descriptors=%d"
          % (treewritten + treeunchanged, treewritten, treeunchanged,
             no_tree_descriptors))
    if tree_dupe_pairs:
        print("  WARNING: %d tree number(s) carried by more than one descriptor "
              "(kept as written per descriptor; NLM cross-record fact)"
              % tree_dupe_pairs)
    print("  tree census: noncanonical=%d%s" % (
        tree_noncanon,
        " e.g. %r" % tree_noncanon_example if tree_noncanon_example
        else " (0: every number matches the classic letter+digits shape)"))
    if missing:
        print("  WARNING: %d adjacency QUIs name qualifiers never loaded %s "
              "(kept as adjacency evidence; NLM cross-file fact)"
              % (len(missing), missing[:5]))
    if name_mismatch:
        print("  WARNING: %d adjacency names disagree across descriptors "
              "(kept as written per descriptor; NLM cross-record fact)"
              % name_mismatch)
    if term_mismatch:
        print("  WARNING: %d adjacency names disagree with the qualifier "
              "term (kept as written; NLM cross-file fact)" % term_mismatch)
    print("  non-ascii preferred terms: %d%s" % (nonascii,
          " e.g. %r" % nonascii_example if nonascii_example else " (expected 0: verified against desc2026)"))
    print("  rate: %.0f/s over %.1fs -> %s" % (rate, elapsed, dest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
