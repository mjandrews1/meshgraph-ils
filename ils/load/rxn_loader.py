#!/usr/bin/env python3
r"""rxn_loader.py - RxNorm native-release load (queue item 15; the ranked
load program's second slice; scoping closed Dec 5 2026 on Mark's
native-fork confirmation).

Loads the NATIVE RxNorm full monthly release (RxNorm_full_11022026.zip,
verified on storage at sha256 5e5de3438d45d6f4ab500f79960e3c3c35b2d8eb58e
ccfb8b3f61c707ea00f27; the loader NEVER downloads: the full release is
licensed (UMLS Metathesaurus License + UTS authentication, both Mark's,
both recorded in the item-15 queue entry), so the zip is STAGED at
--zip-file and its sha256 is recorded in ^load("rxnorm","zip_sha256")
as the run's provenance anchor) into a NEW ^entity family, three
passes, ZERO new plumbing: every write sits inside the existing
ilszce2/ilszce3/ilszce4/ilszce5 ^entity trigger contract (zchgtrig.trg
at e4ed689 fires at depths 1-6 for ANY family), and the sync daemon
SKIPS the unknown "rxnorm" family BY DESIGN (daemon.py at e4ed689:
unknown-family records advance the checkpoint without projection; a
future serving projection backfills by rebuild-from-globals, not
replay). RxNorm is GLOBALS-ONLY at this pin, the recorded
mapped_to-leaves posture. The one daemon-visible class is the
crosswalk pass's mesh-side leaves: family "mesh" writes project
per-id, so each crosswalk leaf is a benign identical mesh_desc upsert
of the SCR node's own tuple (the proven 633,885-adjacency class).

Measured scoping facts this design consumes (all printed by the Dec 5
sha-gated probes, never guessed): native RXNCONSO 1,214,380 rows /
415,636 distinct RXCUI, RXNORM-SAB 364,650 rows (level-0's RXNORM
atoms for comparison: 363,732 rows / 229,921 RXCUI); RXNREL 7,509,763
rows / 51 RELA incl. the 1.7M inactive-ingredient class; the co-CUI
crosswalk artifact scrx_scr_rx_pairs.tsv: 6,048 pairs joining 4,114
SCR-UIs to 6,024 RXCUIs (derived evidence, staged at --xwalk-file).
Column positions (0-based, live-validated by the probes against the
Nov 2026 release): RXNCONSO RXCUI=0 LAT=1 SAB=11 TTY=12 STR=14
SUPPRESS=16 CVF=17 (19 pipe-fields with trailing empties); RXNREL
RXCUI1=0 STYPE1=2 REL=3 RXCUI2=4 STYPE2=6 RELA=7 SAB=10 (17
pipe-fields).

NODE PASS (RXNCONSO, SAB=RXNORM ONLY - the license consequence
recorded at scoping: the engine layer loads RXNORM-SAB atoms as
first-class nodes; every other SAB stays staging-side, counted in the
census, never loaded, never gated):
  * ^entity("rxnorm", <RXCUI>) = ONE canonical name per RXCUI. The
    canonical is a deterministic choice over the authority's own
    atoms: highest TTY_PRIORITY class first (SCD, SBD, GPCK, BPCK,
    PIN, IN, MIN, PSN, BN, SYN, SY, TMSY; unlisted TTYs rank last),
    then current atoms before suppressed ones (SUPPRESS != "N"),
    then LAT "ENG" before others, then first-in-file. The priority
    tuple is a DESIGN CHOICE over the authority (the "RxNorm name" of
    a concept is its semantic clinical/branded drug or ingredient
    name, not a synonym), and the live TTY census prints the real
    RXNORM-SAB mix so the choice is auditable against bytes.
  * ^entity("rxnorm", <RXCUI>, "tty") = the canonical atom's TTY (the
    work-family "year"/"indexing_status" attribute shape). The
    products-vs-chemicals node-class requirement reads OFF THIS LEAF:
    SCD/SBD/GPCK/BPCK = products, IN/PIN/MIN = ingredients/chemicals,
    the name/synonym classes = names (the measured TTY census the
    queue entry names). The mapping is consumer-side by the
    authority-faithful doctrine: the loader stores the authority's
    own TTY, never a re-derived class.
  * Same-class atoms whose STR diverges from the kept one are counted
    + WARNed, kept-first (the NLM cross-record fact class); the
    suppressed-canonical and non-ENG-canonical counts print too.
  * Gates fire where a value becomes a KEY (load-scope rows only):
    malformed (non-numeric) RXCUI aborts, empty STR aborts, the
    mesh-loader trusted-source class. Non-RXNORM rows are census-only:
    no gate of theirs can abort a load they do not enter (an MMSL
    atom's empty STR is NLM's fact about MMSL, not a gate on ours).
    The mechanical shape contract is uniform: an RXNCONSO row with
    fewer than 18 pipe fields aborts whatever its SAB (file shape,
    before any semantics; the probes measured 0 odd rows live).

REL PASS (RXNREL, SAB=RXNORM, CUI-level only):
  * ^entity("rxnorm", <RXCUI1>, "rel", <label>, <RXCUI2>) =
    "<label>~<RXCUI2>" - IDENTITY IN THE SUBSCRIPT, the tree-number
    precedent (^entity("mesh", dui, "tree", tnum) = tnum: re-runs are
    exact skip-unchanged, and the pair space is directly walkable by
    consumers, no index bookkeeping). The tilde-echo VALUE is the
    mapped_to precedent, so one get() answers "relation and target".
    label = RELA, falling back to REL (the Metathesaurus slice's
    736,380 empty-RELA isa rows are the recorded live case); a row
    with BOTH empty is KEPT with an empty label (relations are
    cross-reference evidence, kept-never-dropped) and counted
    unlabeled.
  * The queue entry names the ingredient-product classes as the
    PILOT's need; the loader loads the FULL published RXNORM CUI-level
    relation set (the full-build doctrine: has_ingredient,
    has_tradename, doseform, isa and the rest land together, the RELA
    census prints the live mix, consumers filter by label). The file
    bounds the write set: the native RXNORM CUI-level class is
    MEASURED 1,686,608 rows (the Dec 6 rxn_stype probe; the
    Metathesaurus MRREL 2.42M-row slice is its DERIVED CUI join, not
    the native's own), minutes at loader rates.
  * CUI-level selection is by the file's OWN type fields with the
    literals the corpus uses: STYPE1 == STYPE2 == "CUI" - NOT "RXCUI"
    as the column NAMES suggest. The Dec 6 rxn_stype probe measured
    the Nov 2026 release's SAB=RXNORM rows: 1,686,608 CUI/CUI +
    588,261 AUI/AUI, zero other literals, and the CUI/CUI class
    carries BOTH RXCUI fields populated while AUI/AUI carries both
    empty (the cross-tab is exact, no mixed rows). The first gate
    build compared against "RXCUI", matched NOTHING, and the Dec 5
    live run wrote ZERO edges with cui-level=0 - the bug class the
    odd-typed counter now separates. AUI-level rows (the measured
    empty-RXCUI shape) are counted, skipped - they cannot join node
    keys. ANY OTHER STYPE pair is counted + WARNed + skipped as
    odd-typed (a future release's literal drift is a census fact,
    never a silent zero-edges load). A row TYPED CUI with an empty
    RXCUI field is an odd fact: counted +
    WARNed + skipped (a reference that cannot become a key is a
    dangling-probe fact, not a load gate; a row's OWN malformed key
    aborts, a reference's emptiness is NLM's fact).
  * DUPLICATE rows (the same (RXCUI1, label, RXCUI2) asserted twice)
    are HARMLESS BY CONSTRUCTION: the second write is an
    unchanged-skip, and the census prints rows AND leaves so the
    delta is the duplicate-row count (on a fresh run; on a re-run
    unchanged = the whole set). No per-pair dedupe memory is paid at
    millions-scale - deliberately unlike the supp mapped_to dedupe
    (436k pairs fit a set; RXNREL CUI-level is millions-class and the
    value-identity shape makes the memory pointless).
  * No mirroring: rows load in the published direction only (the
    non-directional linking-record doctrine; RXNREL ships both
    directions as separate rows anyway).
  * Cross-checks counted + WARNed, never dropped: relation target
    RXCUIs not loaded this run (spurious under --max), relation
    source RXCUIs not loaded this run.

XWALK PASS (scrx_scr_rx_pairs.tsv, our own Dec 5 co-CUI artifact):
  * ^entity("mesh", <SCRUI>, "rxnorm", <RXCUI>) = <RXCUI> - the
    crosswalk evidence lands on the MESH side, under the live SCR
    C-nodes (item 14's 324,046; the LBD pilot's 13a reads SCR-side),
    identity-in-subscript again. A header line is tolerated (a first
    line whose first field is neither a C-UI nor an RXCUI and reads
    "scr...": counted, skipped); every pair row is gated BOTH ways
    (C\d{6,9} on the SCR UI, numeric on the RXCUI - our own artifact,
    the gates must hold trivially; abort loud otherwise).
  * Cross-checks counted + WARNed, never dropped: an SCR not present
    in the engine (spurious under --max or without a mesh load), an
    RXCUI not loaded this run (the artifact's 6,024 RXCUIs are
    level-0/prescribable-class, so a small count here is the
    expected vintage gap, printed as measured).

SKIPPED BY DESIGN (recorded residue): RXNSTY semantic types (a future
B-term slice), RXNSAT attributes, RXNATOMARCHIVE, the weekly patch
zips, the prescribable-subset duplicate members inside the same zip,
non-canonical STRs (synonyms - a future matching slice), the 185,715
non-prescribable RXCUIs' alternative bridges (recorded open in the
queue), MTHSPL/NDDF/NDC/SNOMEDCT_US atoms (staging-side under the
recorded license terms). The CVF=4096 prescribable flag is
census-printed, never loaded.

Refresh policy: RxNorm is MONTHLY. The release actually loaded is
recorded in ^load("rxnorm","release") (--release, defaulting to the
zip name's date), so the version-in-force binding requirement holds; a
monthly refresh slice owns supersede semantics later - this load is
the first, into a fresh family.

Failure posture: one-shot trusted tool, LOUD failures (nonzero exit,
full traceback). Re-runs are cheap and safe: node and leaf writes are
value-exact skip-unchanged, so an interrupted load resumes as
unchanged-skips plus the unwritten remainder.
"""
import argparse
import hashlib
import io
import os
import re
import sys
import time
import zipfile

DEFAULT_RELEASE = "11022026"
DEFAULT_DATA_DIR = os.environ.get("ILS_DATA_DIR_RXN",
                                  "/var/lib/ils/data/rxnorm")
DEFAULT_ZIP = os.path.join(DEFAULT_DATA_DIR,
                           "RxNorm_full_%s.zip" % DEFAULT_RELEASE)
DEFAULT_XWALK = os.path.join(DEFAULT_DATA_DIR, "scrx_scr_rx_pairs.tsv")
CONSO_MEMBER = "rrf/RXNCONSO.RRF"
REL_MEMBER = "rrf/RXNREL.RRF"
ENTITY_GLOBAL = "^entity"
LOAD_GLOBAL = "^load"
FAMILY = "rxnorm"
MESH_FAMILY = "mesh"
GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
RXCUI_RE = re.compile(r"^\d+$")
SCRUI_RE = re.compile(r"^C\d{6,9}$")
RELEASE_RE = re.compile(r"RxNorm_full_(\d+)\.zip", re.IGNORECASE)
# Canonical-name priority among RXNORM-SAB term types (see the module
# docstring: a DESIGN CHOICE over the authority, audited by the live TTY
# census the loader prints).
TTY_PRIORITY = ("SCD", "SBD", "GPCK", "BPCK", "PIN", "IN", "MIN",
                "PSN", "BN", "SYN", "SY", "TMSY")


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
                os.path.join(d, "mumps")):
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
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb  # lazy: only after the env is set

    return yottadb


def _needs_write(cur, label):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != label.encode("utf-8")


def _bump(stats, key):
    """Count one census fact into a dict."""
    stats[key] = stats.get(key, 0) + 1


def _tty_rank(tty):
    return TTY_PRIORITY.index(tty) if tty in TTY_PRIORITY else len(TTY_PRIORITY)


def _sha256_file(path):
    """Streaming sha256 of the staged zip (the run's provenance anchor)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def iter_conso(stream):
    """Stream (rxcui, lat, sab, tty, stre, suppress, cvf) from RXNCONSO.RRF.

    EVERY row, ALL SABs: the load-scope SAB filter and the semantic gates
    are main()'s (non-RXNORM rows are census-only, never gated - no other
    SAB's discipline can abort a load it does not enter). The mechanical
    shape contract IS uniform: a row with fewer than 18 pipe fields
    aborts whatever its SAB (file shape before semantics; the rxn_scope
    probe measured 19 fields with trailing empties, 0 odd rows, live).
    Column positions are 0-based and probe-validated: RXCUI=0 LAT=1
    SAB=11 TTY=12 STR=14 SUPPRESS=16 CVF=17.
    """
    for line in stream:
        line = line.rstrip("\r\n")
        if not line:
            # a completely blank line (a trailing-newline artifact):
            # skipped, not an abort - a real row still faces the shape
            # gate below (the probes measured 0 odd rows live)
            continue
        fields = line.split("|")
        if len(fields) < 18:
            raise ValueError(
                "RXNCONSO short row (%d pipe fields, expected >= 18; "
                "trusted source, aborting): %r"
                % (len(fields), line[:120]))
        yield (fields[0], fields[1], fields[11], fields[12],
               fields[14], fields[16], fields[17])


def iter_rel(stream):
    """Stream (rxcui1, stype1, rel, rxcui2, stype2, rela, sab) from
    RXNREL.RRF.

    Same mechanical-shape contract (>= 11 pipe fields; the probe measured
    17 with trailing empties, 0 odd rows live). CUI-level selection by
    the file's own STYPE fields, the SAB filter, and the semantic gates
    are main()'s. Positions 0-based: RXCUI1=0 STYPE1=2 REL=3 RXCUI2=4
    STYPE2=6 RELA=7 SAB=10. STYPE VALUES are the literals CUI/AUI
    (rxn_stype probe, Dec 6 live) - NOT RXCUI/RXAUI as the field names
    suggest; main() gates on the corpus literals and counts any other
    pair as odd-typed.
    """
    for line in stream:
        line = line.rstrip("\r\n")
        if not line:
            # a completely blank line: skipped, not an abort (same
            # mechanical-shape tolerance as iter_conso)
            continue
        fields = line.split("|")
        if len(fields) < 11:
            raise ValueError(
                "RXNREL short row (%d pipe fields, expected >= 11; "
                "trusted source, aborting): %r"
                % (len(fields), line[:120]))
        yield (fields[0], fields[2], fields[3], fields[4],
               fields[6], fields[7], fields[10])


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="RxNorm native-release load (queue item 15)")
    ap.add_argument("--release", default=DEFAULT_RELEASE,
                    help="release recorded in ^load (defaults to the "
                    "zip name's date)")
    ap.add_argument("--zip-file", default=DEFAULT_ZIP,
                    help="the staged licensed RxNorm full zip (the "
                    "loader never downloads); must exist")
    ap.add_argument("--xwalk-file", default=DEFAULT_XWALK,
                    help="the SCR<->RxNorm co-CUI crosswalk artifact "
                    "(scrx_scr_rx_pairs.tsv); must exist")
    ap.add_argument("--max", type=int, default=0,
                    help="smoke run: only the first N RXCUIs, relation "
                    "leaves and crosswalk pairs; 0 = all")
    args = ap.parse_args(argv)

    if not os.path.exists(args.zip_file):
        raise SystemExit(
            "staged zip not found: %s (the licensed full release is "
            "Mark-supplied and NEVER downloaded; stage the verified "
            "zip at --zip-file)" % args.zip_file)
    if not os.path.exists(args.xwalk_file):
        raise SystemExit(
            "crosswalk artifact not found: %s (derive it on storage with "
            "the Dec 5 rxn_xpair.py probe, then stage it at --xwalk-file)"
            % args.xwalk_file)
    release = args.release
    m = RELEASE_RE.search(os.path.basename(args.zip_file))
    if m and release == DEFAULT_RELEASE:
        release = m.group(1)
    yottadb = ensure_ydb_env()
    sha = _sha256_file(args.zip_file)
    zf = zipfile.ZipFile(args.zip_file)
    names = zf.namelist()
    for member in (CONSO_MEMBER, REL_MEMBER):
        if member not in names:
            raise SystemExit("zip member %r not in %s (members: %s)"
                             % (member, args.zip_file, names[:8]))

    # --- Pass 1: RXNCONSO -> canonical nodes + tty leaves ---
    # winners: rxcui -> (rank_key, order, name, tty); rank_key =
    # (current_before_suppressed, tty_rank, eng_before_other). Within
    # the best rank_key class the FIRST atom in file order wins, so the
    # choice is deterministic against bytes.
    winners = {}
    sab_counts = {}
    tty_counts = {}
    suppress_counts = {}
    disagree = 0
    lat_noneng = 0
    nonascii = 0
    nonascii_example = ""
    cvf4096 = 0
    conso_rows = 0
    rx_rows = 0
    order = 0
    t0 = time.perf_counter()
    with io.TextIOWrapper(zf.open(CONSO_MEMBER), encoding="utf-8") as stream:
        for rxcui, lat, sab, tty, stre, suppress, cvf in iter_conso(stream):
            conso_rows += 1
            _bump(sab_counts, sab)
            if sab != "RXNORM":
                continue  # staging-side under the license; census only
            rx_rows += 1
            if not RXCUI_RE.match(rxcui):
                raise ValueError(
                    "malformed RXCUI %r on RXNORM row (trusted source, "
                    "aborting)" % rxcui)
            if not stre:
                raise ValueError(
                    "empty STR for RXCUI %r (trusted source, aborting)"
                    % rxcui)
            order += 1
            _bump(tty_counts, tty)
            _bump(suppress_counts, suppress)
            if lat != "ENG":
                lat_noneng += 1
            if "4096" in cvf.split(";"):
                cvf4096 += 1
            if any(ord(c) > 127 for c in stre):
                nonascii += 1
                nonascii_example = nonascii_example or stre
            rank_key = (0 if suppress == "N" else 1, _tty_rank(tty),
                       0 if lat == "ENG" else 1)
            cur = winners.get(rxcui)
            if cur is None or rank_key < cur[0]:
                winners[rxcui] = (rank_key, order, stre, tty)
            elif rank_key == cur[0] and stre != cur[2]:
                # same-class atom, divergent STR: NLM cross-record fact,
                # counted + WARNed, kept-first
                disagree += 1
            if args.max and len(winners) >= args.max:
                break
    conso_elapsed = time.perf_counter() - t0
    node_flag = ("partial" if (args.max and len(winners) >= args.max)
                 else "full")

    nwritten = nunchanged = tleaf_written = tleaf_unchanged = 0
    suppressed_canonical = 0
    tw0 = time.perf_counter()
    for rxcui, (rank_key, _order, stre, tty) in winners.items():
        if rank_key[0]:
            suppressed_canonical += 1
        if _needs_write(yottadb.get(ENTITY_GLOBAL, (FAMILY, rxcui)), stre):
            yottadb.set(ENTITY_GLOBAL, (FAMILY, rxcui), stre)
            nwritten += 1
        else:
            nunchanged += 1
        if _needs_write(yottadb.get(ENTITY_GLOBAL, (FAMILY, rxcui, "tty")),
                        tty):
            yottadb.set(ENTITY_GLOBAL, (FAMILY, rxcui, "tty"), tty)
            tleaf_written += 1
        else:
            tleaf_unchanged += 1
    node_elapsed = time.perf_counter() - tw0

    # --- Pass 2: RXNREL -> CUI-level relation leaves ---
    rel_sab_counts = {}
    rela_counts = {}
    rel_rows = 0
    rel_rx_rows = 0
    rel_aui = 0
    rel_cui_empty = 0
    rel_odd = 0
    odd_example = ""
    unlabeled = 0
    rel_cui_level = 0
    edge_written = edge_unchanged = 0
    missing_target = 0
    missing_source = 0
    missing_target_example = ""
    missing_source_example = ""
    rel_flag = "full"
    rt0 = time.perf_counter()
    with io.TextIOWrapper(zf.open(REL_MEMBER), encoding="utf-8") as stream:
        for rxcui1, stype1, rel, rxcui2, stype2, rela, sab in iter_rel(stream):
            rel_rows += 1
            _bump(rel_sab_counts, sab)
            if sab != "RXNORM":
                continue  # MMSL-class: staging-side, census only
            rel_rx_rows += 1
            if (stype1, stype2) != ("CUI", "CUI"):
                if (stype1, stype2) == ("AUI", "AUI"):
                    rel_aui += 1  # atom-level: cannot join node keys
                else:
                    # unexpected STYPE literal (renamed or mixed): the
                    # Dec 6 live lesson - the first gate build compared
                    # against "RXCUI", the corpus literal is "CUI", the
                    # match was EMPTY and the run wrote zero edges with
                    # cui-level=0. A literal drift is now a COUNTED
                    # census fact + WARN, never a silent zero load
                    rel_odd += 1
                    odd_example = odd_example or "%s/%s" % (stype1, stype2)
                continue
            if not rxcui1 or not rxcui2:
                # typed RXCUI but the field is empty: an odd reference,
                # counted + WARNed + skipped (never a load gate)
                rel_cui_empty += 1
                continue
            if not RXCUI_RE.match(rxcui1):
                raise ValueError(
                    "malformed RXCUI1 %r on CUI-typed RXNREL row "
                    "(trusted source, aborting)" % rxcui1)
            if not RXCUI_RE.match(rxcui2):
                raise ValueError(
                    "malformed RXCUI2 %r on CUI-typed RXNREL row "
                    "(trusted source, aborting)" % rxcui2)
            rel_cui_level += 1
            label = rela or rel
            if not label:
                # both RELA and REL empty: kept-never-dropped, census
                unlabeled += 1
            _bump(rela_counts, label or "(empty)")
            value = "%s~%s" % (label, rxcui2)
            if _needs_write(yottadb.get(
                    ENTITY_GLOBAL, (FAMILY, rxcui1, "rel", label, rxcui2)),
                    value):
                yottadb.set(
                    ENTITY_GLOBAL, (FAMILY, rxcui1, "rel", label, rxcui2),
                    value)
                edge_written += 1
            else:
                edge_unchanged += 1
            if rxcui2 not in winners:
                missing_target += 1
                missing_target_example = missing_target_example or rxcui2
            if rxcui1 not in winners:
                missing_source += 1
                missing_source_example = missing_source_example or rxcui1
            if args.max and edge_written + edge_unchanged >= args.max:
                rel_flag = "partial"
                break
    rel_elapsed = time.perf_counter() - rt0

    # --- Pass 3: the SCR<->RxNorm crosswalk artifact ---
    x_pairs = x_written = x_unchanged = x_header = 0
    x_missing_scr = 0
    x_missing_rxcui = 0
    x_missing_scr_example = ""
    x_missing_rxcui_example = ""
    x_flag = "full"
    first_x_line = True
    with open(args.xwalk_file, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if not line:
                continue
            fields = line.split("\t")
            if first_x_line:
                first_x_line = False
                if (not SCRUI_RE.match(fields[0])
                        and fields[0].lower().startswith("scr")):
                    x_header += 1  # header line: counted, tolerated
                    continue
            scr = fields[0]
            if not SCRUI_RE.match(scr):
                raise ValueError(
                    "malformed crosswalk SCR UI %r (our own artifact, "
                    "aborting)" % scr)
            if len(fields) < 2 or not RXCUI_RE.match(fields[1]):
                raise ValueError(
                    "malformed crosswalk RXCUI %r for %r (our own "
                    "artifact, aborting)"
                    % (fields[1] if len(fields) > 1 else "", scr))
            rxcui = fields[1]
            x_pairs += 1
            if _needs_write(yottadb.get(
                    ENTITY_GLOBAL, (MESH_FAMILY, scr, "rxnorm", rxcui)),
                    rxcui):
                yottadb.set(
                    ENTITY_GLOBAL, (MESH_FAMILY, scr, "rxnorm", rxcui),
                    rxcui)
                x_written += 1
            else:
                x_unchanged += 1
            if yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, scr)) is None:
                x_missing_scr += 1
                x_missing_scr_example = x_missing_scr_example or scr
            if rxcui not in winners:
                x_missing_rxcui += 1
                x_missing_rxcui_example = x_missing_rxcui_example or rxcui
            if args.max and x_pairs >= args.max:
                x_flag = "partial"
                break

    ts = str(int(time.time()))
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "release"), release)
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "source"), args.zip_file)
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "zip_sha256"), sha)
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "xwalk_source"), args.xwalk_file)
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "asof"), ts)
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "nodes", ts),
                "%s,%d,%d,%d,%d,%d,%s" % (
                    release, rx_rows, len(winners), nwritten, nunchanged,
                    tleaf_written, node_flag))
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "rels", ts),
                "%s,%d,%d,%d,%d,%s" % (
                    release, rel_cui_level, edge_written, edge_unchanged,
                    unlabeled, rel_flag))
    yottadb.set(LOAD_GLOBAL, ("rxnorm", "xwalk", ts),
                "%s,%d,%d,%d,%s" % (
                    release, x_pairs, x_written, x_unchanged, x_flag))

    tty_top = sorted(tty_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    sab_top = sorted(sab_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rel_sab_top = sorted(rel_sab_counts.items(),
                         key=lambda kv: (-kv[1], kv[0]))[:4]
    rela_top = sorted(rela_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    suppress_top = sorted(suppress_counts.items(),
                          key=lambda kv: (-kv[1], kv[0]))[:4]

    print("RxNorm load release=%s source=%s" % (release, args.zip_file))
    print("  zip sha256: %s" % sha)
    print("  conso: rows=%d rxnorm-rows=%d rxcuis=%d nodes: written=%d "
          "unchanged=%d (%s)"
          % (conso_rows, rx_rows, len(winners), nwritten, nunchanged,
             node_flag))
    print("  tty leaves: written=%d unchanged=%d" % (tleaf_written,
                                                     tleaf_unchanged))
    print("  rxnorm tty census: %s other=%d"
          % (" ".join("%s=%d" % kv for kv in tty_top),
             rx_rows - sum(v for _k, v in tty_top)))
    print("  conso census: sab-top %s cvf4096=%d non-eng=%d nonascii=%d%s"
          % (" ".join("%s=%d" % kv for kv in sab_top), cvf4096,
             lat_noneng, nonascii,
             " e.g. %r" % nonascii_example if nonascii_example else ""))
    print("  canonical census: suppressed %s canonical-suppressed=%d "
          "disagreements=%d"
          % (" ".join("%s=%d" % kv for kv in suppress_top),
             suppressed_canonical, disagree))
    print("  rel: rows=%d sab-top %s" % (rel_rows,
                                          " ".join("%s=%d" % kv
                                                   for kv in rel_sab_top)))
    print("  rel rxnorm: rows=%d cui-level=%d aui-level=%d cui-empty=%d "
          "unlabeled=%d odd-typed=%d"
          % (rel_rx_rows, rel_cui_level, rel_aui, rel_cui_empty, unlabeled,
             rel_odd))
    print("  rel edges: leaves written=%d unchanged=%d (%s) "
          "[rows minus leaves = within-run duplicate rows, "
          "value-identity no-ops]"
          % (edge_written, edge_unchanged, rel_flag))
    print("  rela census: %s"
          % " ".join("%s=%d" % kv for kv in rela_top))
    print("  xwalk: pairs=%d leaves written=%d unchanged=%d (%s) header=%d"
          % (x_pairs, x_written, x_unchanged, x_flag, x_header))
    if disagree:
        print("  WARNING: %d same-class atoms with a divergent STR "
              "(kept-first; NLM cross-record fact)" % disagree)
    if rel_cui_empty:
        print("  WARNING: %d CUI-typed relation rows with an empty RXCUI "
              "field (skipped, no key to write; NLM oddity census)"
              % rel_cui_empty)
    if rel_odd:
        print("  WARNING: %d RXNREL rows with unexpected STYPE literals "
              "(skipped, counted; a release shape drift is a census "
              "fact, not a load gate) e.g. %s" % (rel_odd, odd_example))
    if missing_target:
        print("  WARNING: %d relation target RXCUIs not loaded this run "
              "(kept as rel evidence; spurious under --max) e.g. %s"
              % (missing_target, missing_target_example))
    if missing_source:
        print("  WARNING: %d relation source RXCUIs not loaded this run "
              "(kept as rel evidence; spurious under --max) e.g. %s"
              % (missing_source, missing_source_example))
    if x_missing_scr:
        print("  WARNING: %d crosswalk SCRs not present in the engine "
              "(kept as evidence; spurious under --max or without a mesh "
              "load) e.g. %s" % (x_missing_scr, x_missing_scr_example))
    if x_missing_rxcui:
        print("  WARNING: %d crosswalk RXCUIs not loaded this run "
              "(kept as evidence; the artifact's level-0 vintage vs the "
              "native release) e.g. %s"
              % (x_missing_rxcui, x_missing_rxcui_example))
    print("  conso rate: %.0f rows/s over %.1fs" % (
        conso_rows / conso_elapsed if conso_elapsed > 0 else 0.0,
        conso_elapsed))
    print("  node writes: %d over %.1fs (%.0f/s)" % (
        len(winners), node_elapsed,
        len(winners) / node_elapsed if node_elapsed > 0 else 0.0))
    print("  rel rate: %.0f rows/s over %.1fs" % (
        rel_rows / rel_elapsed if rel_elapsed > 0 else 0.0, rel_elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
