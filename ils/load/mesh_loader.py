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
^entity("mesh", <dui>, "qual", <qui>) = <authority name>, (queue
item 7, tree-number slice) the descriptor record's TreeNumberList into
^entity("mesh", <dui>, "tree", <tree number>) = <tree number>, and
(queue item 14, SCR slice) the supplementary concept records
supp{release}.gz into ^entity("mesh", <SCRUI>) = preferred name with
the record's HeadingMappedTo evidence as
^entity("mesh", <cui>, "mapped_to", <n>) = <dui> (or <dui>~<qui> when
the mapping carries a QualifierReferredTo).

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

SCR design (queue item 14; the chemicals authority, the LBD pilot's
chemical/drug intermediate layer):
  * SCRs are the SAME node class as descriptors and qualifiers, in
    the SAME family: ^entity("mesh", C...) = preferred name; the
    D/Q/C prefix disjointness makes the shared family safe by
    construction (the recorded item-13 rationale). The daemon's
    per-id truth walk projects EVERY mesh-family node id into
    mesh_desc as (id, version, value), so mesh_desc DELIBERATELY
    grows from 31,186 to ~271k rows (D + Q + C: the MeSH
    authority-node space; every consumer is keyed by DUI and CUIs
    are prefix-disjoint, the browse route answers an SCR name for a
    CUI look-up at no extra cost; memtx impact ~20MB against an
    18GiB quota). No trigger, daemon, schema or rebuild change: the
    depth-2 node write and the depth-4 mapped_to leaf write are both
    exactly the proven adjacency/tree classes (540k change records
    of the 633,885-adjacency drain class, minutes).
  * Each record's HeadingMappedTo evidence lands as a depth-4 leaf:
    value = <dui>, or <dui>~<qui> when the mapping carries a
    QualifierReferredTo (the tilde join convention, the issn
    form-conflict precedent). The leaf subscript n is the
    FIRST-OCCURRENCE index over the record's DISTINCT (dui, qui)
    pairs: a duplicated pair within a record is counted + WARNed and
    kept ONCE - deliberately NOT the tree-number abort, because
    mappings are cross-reference evidence, not structural identity
    (the 022-$l / 6XX-no-$a / eof lessons: trusted-source gates get
    disproven by the real corpus; the census prints what it finds).
  * A record with no HeadingMappedToList yields () mappings -
    counted + WARNed, never an abort (the DTD requires the list, but
    a hard gate would bet the whole load on NLM's DTD discipline).
  * Cross-checks counted + WARNed, never dropped (the dangling-probe
    analog): mapped DUIs not loaded in THIS run (spurious under
    --max, the flag is printed), mapping DescriptorName disagreeing
    with the loaded descriptor term (per distinct DUI), mapping
    QualifierName disagreeing with the loaded qualifier term (per
    distinct QUI). SCR census: C+6 vs C+9 UI mix, non-ascii names
    count (never an abort), records-with-no-mapping count, and the
    leading-asterisk census below.
  * The live corpus prints in-band NLM notation the DTD-derived
    fixture could not carry (first live abort, Dec 4 2026:
    "*D001561" mapped on C000002 - the DTD defines DescriptorUI as
    plain content, but NLM ships a leading asterisk there; the
    published XML data-elements pages carry no asterisk note, so
    the notation is recorded from the corpus itself): a SINGLE
    leading "*" on the SupplementalRecordUI, a mapped DescriptorUI,
    or a mapped QualifierUI is STRIPPED at parse time and counted
    per position in the SCR census (star-cui/star-dui/star-qui) -
    never written, because node and leaf keys must be plain UIs to
    join with mesh_desc. The strip is one asterisk only: what
    remains passes the same character-safety gates, so "**D..." or
    "*X..." aborts exactly as before (fail loud; the 022-$l /
    6XX-no-$a lesson, a third time).
  * SKIPPED BY DESIGN (recorded residue): SCRClass (the 1-6
    attribute), Note, Frequency, DateIntroduced,
    PreviousIndexingList, IndexingInformationList, SourceList, and
    the ConceptList entry terms (a future reverse-map slice if
    matching ever wants them). PharmacologicalActionList is the one
    skip with pilot value (mechanism B-terms): pa{release}.xml is a
    standalone file at the same nlmpubs directory, a natural next
    slice. The SCR<->RxNorm crosswalk the pilot plan names
    (SCR<->RR mapped_from) is NOT in the supp XML (no RxNorm elements
    exist in the DTD) - it lands with the RxNorm slice.
  * Verified against the real supp authority shape (Dec 4 2026):
    supp{release}.gz AND supp{release}.xml BOTH exist at
    MESH_FILES/xmlmesh (unlike qual, which has NO .gz variant; the
    .gz form is downloaded, mirroring desc), and the element shape is
    grounded from NLM's published DTD
    nlmsupplementalrecordset_20270101.dtd (fetched Dec 4 2026; its
    revision notes read "20260101 to 20270101 No changes", so the
    2026 file carries the same shape):
    SupplementalRecordSet/SupplementalRecord{SCRClass attr,
    SupplementalRecordUI, SupplementalRecordName/String,
    HeadingMappedToList+/HeadingMappedTo{DescriptorReferredTo{
    DescriptorUI, DescriptorName/String}, QualifierReferredTo?{
    QualifierUI, QualifierName/String}}}. The parse test fixture is
    DTD-DERIVED SYNTHETIC (the sandbox cannot reach the ~100MB
    authority); the real-byte gate is the live run, whose census
    lines verify against the recorded expectations.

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
SUPP_URL_TEMPLATE = ("https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/"
                    "xmlmesh/supp{release}.gz")
GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
DATA_DIR = os.environ.get("ILS_DATA_DIR", "/var/lib/ils/data/mesh")
ENTITY_GLOBAL = "^entity"
ENTITY_FAMILY = "mesh"
LOAD_GLOBAL = "^load"
DUI_RE = re.compile(r"^D\d{6,9}$")
QUI_RE = re.compile(r"^Q\d{6,9}$")
# SCR UIs mirror the descriptor/qualifier pools: C + 6 digits classic,
# C + 9 for newer records (same pool-exhaustion pattern as D and Q;
# the census prints the live mix instead of assuming it).
CUI_RE = re.compile(r"^C\d{6,9}$")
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


def _open_text(path):
    """Open a MeSH XML file as a utf-8 text stream, sniffing the magic.

    supp ships BOTH a .gz and a plain form at nlmpubs (verified Dec 4
    2026), so a hand-placed --supp-file may be either; desc stays
    gzip-only and qual plain-only (their own open calls are unchanged).
    """
    with open(path, "rb") as f:
        head = f.read(2)
    if head == b"\x1f\x8b":
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, "rt", encoding="utf-8")


def _bump(stats, key):
    """Count one parse-layer census fact into the optional stats dict."""
    if stats is not None:
        stats[key] = stats.get(key, 0) + 1


def iter_supplementals(stream, stats=None):
    """Stream (SCRUI, preferred name, mappings) from supp{release}.xml.

    mappings is a tuple of (dui, dui_name, qui, qui_name) in FILE
    order, flattened across the record's HeadingMappedToList blocks
    (the DTD allows one or more blocks, each with one or more
    HeadingMappedTo); qui and qui_name are "" when the mapping carries
    no QualifierReferredTo. Gates mirror the descriptor/qualifier
    gates (C\\d{6,9} on the SCR UI, D\\d{6,9} on every mapped DUI,
    Q\\d{6,9} on every mapped QUI, empty text aborts): a
    QualifierReferredTo that is PRESENT with an empty UI aborts too
    (an empty element is not the same as an absent one - fail loud,
    never silently treated as "no qualifier"). A duplicated (dui, qui)
    pair within a record is yielded AS-IS: dedupe is main()'s job
    (counted + WARNed there, kept once - deliberately not the
    tree-number abort; see the module docstring). Same streaming
    contract as iter_descriptors: the supp file decompresses larger
    than desc, and elem.clear() after every record is load-bearing.

    NLM in-band notation (live corpus fact, first live abort Dec 4
    2026): a SINGLE leading "*" on the SupplementalRecordUI, a mapped
    DescriptorUI, or a mapped QualifierUI is stripped at parse time
    and counted into stats (an optional dict the caller supplies) as
    star_cui/star_dui/star_qui - the yielded SCRUI and mapping carry
    the PLAIN UIs, because node and leaf keys must join with
    mesh_desc; the annotation is a census fact, never a written
    value. The strip is one asterisk only; what remains faces the
    same character-safety gates, so "**D..." or "*X..." aborts.
    """
    for _event, elem in ET.iterparse(stream, events=("end",)):
        if elem.tag != "SupplementalRecord":
            continue
        try:
            cui = elem.findtext("SupplementalRecordUI") or ""
            if cui.startswith("*"):
                cui = cui[1:]
                _bump(stats, "star_cui")
            label = elem.findtext("SupplementalRecordName/String") or ""
            mappings = []
            for mt in elem.findall("HeadingMappedToList/HeadingMappedTo"):
                dui = mt.findtext("DescriptorReferredTo/DescriptorUI") or ""
                if dui.startswith("*"):
                    dui = dui[1:]
                    _bump(stats, "star_dui")
                dname = (
                    mt.findtext("DescriptorReferredTo/DescriptorName/String")
                    or "")
                qref = mt.find("QualifierReferredTo")
                if qref is None:
                    qui = qname = ""
                else:
                    qui = qref.findtext("QualifierUI") or ""
                    if qui.startswith("*"):
                        qui = qui[1:]
                        _bump(stats, "star_qui")
                    qname = qref.findtext("QualifierName/String") or ""
                    if not QUI_RE.match(qui):
                        raise ValueError(
                            "malformed mapped QualifierUI %r on %r "
                            "(trusted source, aborting)" % (qui, cui))
                    if not qname:
                        raise ValueError(
                            "empty mapped qualifier name for %r/%r "
                            "(trusted source, aborting)" % (cui, qui))
                mappings.append((dui, dname, qui, qname))
        finally:
            elem.clear()
        if not CUI_RE.match(cui):
            raise ValueError(
                "malformed SupplementalRecordUI %r (trusted source, aborting)"
                % cui)
        if not label:
            raise ValueError(
                "empty supplemental name for %r (trusted source, aborting)"
                % cui)
        for dui, dname, qui, qname in mappings:
            if not DUI_RE.match(dui):
                raise ValueError(
                    "malformed mapped DescriptorUI %r on %r "
                    "(trusted source, aborting)" % (dui, cui))
            if not dname:
                raise ValueError(
                    "empty mapped descriptor name for %r/%r "
                    "(trusted source, aborting)" % (cui, dui))
        yield cui, label, tuple(mappings)


def main(argv=None):
    ap = argparse.ArgumentParser(description="MeSH foundation load (first data load)")
    ap.add_argument("--release", default=DEFAULT_RELEASE)
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--qual-file", default=None,
                    help="parse this qualifier XML instead of downloading "
                    "(the desc download stays; --data-dir reuse applies)")
    ap.add_argument("--supp-file", default=None,
                    help="parse this supplemental XML (plain or gzip) "
                    "instead of downloading; the file must exist")
    ap.add_argument("--max", type=int, default=0,
                    help="load only the first N descriptors and SCRs "
                    "(smoke run); 0 = all")
    args = ap.parse_args(argv)

    url = URL_TEMPLATE.format(release=args.release)
    dest = os.path.join(args.data_dir, "desc%s.gz" % args.release)
    qurl = QUAL_URL_TEMPLATE.format(release=args.release)
    qdest = args.qual_file or os.path.join(
        args.data_dir, "qual%s.xml" % args.release)
    surl = SUPP_URL_TEMPLATE.format(release=args.release)
    if args.supp_file:
        sdest = args.supp_file
        if not os.path.exists(sdest):
            raise SystemExit("--supp-file not found: %s" % sdest)
    else:
        sdest = os.path.join(args.data_dir, "supp%s.gz" % args.release)
    yottadb = ensure_ydb_env()
    download(url, dest)
    download(qurl, qdest, expect_gzip=False)
    if not args.supp_file:
        download(surl, sdest)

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
    desc_terms = {}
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
            desc_terms[dui] = label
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

    # --- Supplemental records (SCRs, queue item 14) ---
    # Runs AFTER the descriptor pass so the cross-checks can name
    # unloaded DUIs honestly (under --max the warning is spurious by
    # construction; the flag is printed on every line that carries it).
    sseen = swritten = sunchanged = 0
    sleaf_written = sleaf_unchanged = s_dupes = 0
    s_ui6 = s_ui9 = s_nonascii = s_no_mapping = 0
    s_nonascii_example = ""
    s_mapped_duis = set()
    s_dnames = {}
    s_qnames = {}
    scuis = set()
    sstats = {}
    st0 = time.perf_counter()
    with _open_text(sdest) as stream:
        for cui, label, mappings in iter_supplementals(stream, sstats):
            sseen += 1
            if cui in scuis:
                raise ValueError(
                    "duplicate SupplementalRecordUI %r (trusted source, aborting)"
                    % cui)
            scuis.add(cui)
            if len(cui) == 7:
                s_ui6 += 1
            else:
                s_ui9 += 1
            if any(ord(c) > 127 for c in label):
                s_nonascii += 1
                s_nonascii_example = s_nonascii_example or label
            if _needs_write(yottadb.get(ENTITY_GLOBAL, (ENTITY_FAMILY, cui)), label):
                yottadb.set(ENTITY_GLOBAL, (ENTITY_FAMILY, cui), label)
                swritten += 1
            else:
                sunchanged += 1
            if not mappings:
                # counted + WARNed, never an abort (the DTD requires
                # the list; a hard gate would bet the load on NLM's
                # DTD discipline - the census prints it if it fires)
                s_no_mapping += 1
            pairs = []
            seen_pairs = set()
            for dui, dname, qui, qname in mappings:
                s_mapped_duis.add(dui)
                # names census per distinct DUI/QUI as SETS: a setdefault
                # keyed on the first sighting would MASK a later record's
                # divergent name (order-dependent, caught in rehearsal),
                # and the cross-check counts per distinct DUI/QUI with
                # "ANY name disagrees" so the same fact is never
                # counted 20x
                s_dnames.setdefault(dui, set()).add(dname)
                if qui:
                    s_qnames.setdefault(qui, set()).add(qname)
                if (dui, qui) in seen_pairs:
                    # the same (dui, qui) pair twice in one record: NLM
                    # cross-reference fact, counted + kept once - NOT
                    # the tree-number abort (mappings are cross-
                    # reference evidence, not structural identity)
                    s_dupes += 1
                    continue
                seen_pairs.add((dui, qui))
                pairs.append((dui, qui))
            for n, (dui, qui) in enumerate(pairs, 1):
                value = dui if not qui else "%s~%s" % (dui, qui)
                if _needs_write(
                        yottadb.get(ENTITY_GLOBAL,
                                    (ENTITY_FAMILY, cui, "mapped_to", str(n))),
                        value):
                    yottadb.set(ENTITY_GLOBAL,
                                (ENTITY_FAMILY, cui, "mapped_to", str(n)), value)
                    sleaf_written += 1
                else:
                    sleaf_unchanged += 1
            if args.max and sseen >= args.max:
                break
    selapsed = time.perf_counter() - st0
    s_rate = sseen / selapsed if selapsed > 0 else 0.0
    s_missing = sorted(s_mapped_duis - duis)
    s_name_mismatch = 0
    for dui, names in s_dnames.items():
        if dui in desc_terms and any(n != desc_terms[dui] for n in names):
            s_name_mismatch += 1
    s_qual_mismatch = 0
    for qui, names in s_qnames.items():
        if qui in qual_terms and any(n != qual_terms[qui] for n in names):
            s_qual_mismatch += 1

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
    yottadb.set(LOAD_GLOBAL, ("mesh", "supp_source"), surl)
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
    yottadb.set(LOAD_GLOBAL, ("mesh", "scrs", ts),
                "%s,%d,%d,%d,%d,%d,%d,%d,%d,%d,%s" % (
                    args.release, sseen, swritten, sunchanged,
                    sleaf_written, sleaf_unchanged, s_dupes,
                    sstats.get("star_cui", 0), sstats.get("star_dui", 0),
                    sstats.get("star_qui", 0), flag))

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
    print("  supplemental records: seen=%d written=%d unchanged=%d (%s)"
          % (sseen, swritten, sunchanged, flag))
    print("  mapped-to: pairs=%d written=%d unchanged=%d dupes=%d"
          % (sleaf_written + sleaf_unchanged, sleaf_written, sleaf_unchanged,
             s_dupes))
    print("  scr census: c6=%d c9=%d no-mapping=%d nonascii=%d "
          "star-cui=%d star-dui=%d star-qui=%d%s"
          % (s_ui6, s_ui9, s_no_mapping, s_nonascii,
             sstats.get("star_cui", 0), sstats.get("star_dui", 0),
             sstats.get("star_qui", 0),
             " e.g. %r" % s_nonascii_example if s_nonascii_example
             else ""))
    if s_missing:
        print("  WARNING: %d mapped-to DUIs name descriptors not loaded "
              "this run %s (kept as mapped_to evidence; NLM cross-file "
              "fact; spurious under --max)"
              % (len(s_missing), s_missing[:5]))
    if s_name_mismatch:
        print("  WARNING: %d mapped-to descriptor names disagree with the "
              "loaded descriptor term (kept as written; NLM cross-record "
              "fact)" % s_name_mismatch)
    if s_qual_mismatch:
        print("  WARNING: %d mapped-to qualifier names disagree with the "
              "loaded qualifier term (kept as written; NLM cross-record "
              "fact)" % s_qual_mismatch)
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
    print("  scr rate: %.0f/s over %.1fs -> %s" % (s_rate, selapsed, sdest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
