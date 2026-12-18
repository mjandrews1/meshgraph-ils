#!/usr/bin/env python3
"""lbd_coindex.py - LBD pilot 13c supplement: the MeSH CO-INDEXING
traversal (the library layer's evidence; authored Dec 19 2026).

The 13c hazards result measured SemMedDB's blind spot honestly: the
case-report drug-hazard classes (macrolides, fluoroquinolones,
aminoglycosides, penicillins, beta-blockers, magnesium) have neither
direct predication edges nor mechanism-mediated routes to the MG
anchors. This supplement asks the question the EXTRACTION layer cannot:
does the CORPUS's own MeSH indexing see them? A work indexed to both
D009157 (Myasthenia Gravis) and a drug descriptor is a co-occurrence
that required no sentence to parse - indexing is the library layer's
own semantic extraction, and the corpus holds it for every citation.

SINGLE PASS over ^meshEdge (work_id, dui, ver): for each work, collect
its descriptor list; if the list carries the anchor DUI, count the work
in the MG set and tally every co-carried DUI (the anchor itself
excluded). Family split printed (PMID_ citations vs other work
families). Names resolve via ^entity("mesh", dui); missing names are
counted never dropped (the dangling-UI class). MG-subtree option: with
--subtree, a second tiny walk of the mesh tree leaves grows the anchor
set to every descriptor whose tree number descends from the anchor's
(exclusive: tn or tn+"."), so "MG co-indexing" means the MG family, not
just the leaf descriptor - both counts printed, the artifact records
which set produced them.

KNOWN-18-CO CHECK (the instrument, library layer edition): the same 18
categories from the 13c instrument (Sheikh et al. 2021), matched against
the co-indexed DESCRIPTOR names by member-drug patterns AND class-name
patterns (the class descriptors - "Aminoglycosides", "Macrolides",
"Penicillins", "Adrenergic beta-Antagonists" - are exactly the
library-layer signal the extraction layer lacked; the matched
descriptors and counts are listed so the check is auditable).

Engine-side read-only (get/subscript_next only - the diag tool
contract; safe to run any time). Rehearsed in-sandbox against a FakeYDB
seam (the diag_shared_l precedent; staff tool, docstring-documented).

Usage (inside the ils guest; the tool sets its own YottaDB env):
  /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/lbd_coindex.py \
      --pin <meshgraph-ils sha> [--anchor-descriptor D009157] \
      [--subtree] [--top 30] [--out /var/lib/ils/reports/lbd_coindex_<date>.tsv]

--pin is provenance honesty (the report contract): the artifact carries
the sha of the checkout it ran from.
"""
import argparse
import os
import re
import sys
import time
from collections import Counter

GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
ENTITY_GLOBAL = "^entity"
MESHEDGE_GLOBAL = "^meshEdge"
MESH_FAMILY = "mesh"
NODEEND = 150156048  # YDB_ERR_NODEEND
NODEEND_TEXT = "NODEEND"
MG_DUI = "D009157"
PMID_PREFIX = "PMID_"

# the 18 categories (Sheikh et al. 2021; the 13c instrument), each with
# a member-drug pattern AND a class-name pattern (the class descriptors
# are the library-layer signal)
KNOWN18_CO = [
    ("Immune checkpoint inhibitors", "Definite",
     re.compile(r"nivolumab|pembrolizumab|ipilimumab|atezolizumab|"
                r"checkpoint", re.I),
     re.compile(r"immune checkpoint", re.I)),
    ("D-Penicillamine", "Definite",
     re.compile(r"penicillamine", re.I),
     re.compile(r"penicillamine", re.I)),
    ("Tyrosine kinase inhibitors", "Doubtful",
     re.compile(r"imatinib|dasatinib|sunitinib|nilotinib|sorafenib|"
                r"erlotinib|gefitinib|ibrutinib|ruxolitinib", re.I),
     re.compile(r"protein.?kinase inhibitor|tyrosine.?kinase", re.I)),
    ("Interferons", "Possible",
     re.compile(r"interferon", re.I),
     re.compile(r"interferon", re.I)),
    ("Statins", "Probable",
     re.compile(r"atorvastatin|simvastatin|rosuvastatin|pravastatin|"
                r"lovastatin|fluvastatin|statin", re.I),
     re.compile(r"hydroxymethylglutaryl|statin", re.I)),
    ("Macrolides", "Definite",
     re.compile(r"azithromycin|erythromycin|clarithromycin|"
                r"roxithromycin|spiramycin|telithromycin", re.I),
     re.compile(r"macrolide", re.I)),
    ("Fluoroquinolones", "Probable",
     re.compile(r"ciprofloxacin|levofloxacin|moxifloxacin|ofloxacin|"
                r"gatifloxacin|norfloxacin", re.I),
     re.compile(r"fluoroquinolone|quinolone", re.I)),
    ("Aminoglycosides", "Definite",
     re.compile(r"gentamicin|tobramycin|amikacin|streptomycin|"
                r"neomycin|kanamycin|netilmicin", re.I),
     re.compile(r"aminoglycoside", re.I)),
    ("Penicillins", "Probable",
     re.compile(r"penicillin|amoxicillin|ampicillin|piperacillin|"
                r"nafcillin|oxacillin", re.I),
     re.compile(r"penicillin", re.I)),
    ("beta-adrenergic blockers", "Possible",
     re.compile(r"propranolol|atenolol|metoprolol|carvedilol|"
                r"bisoprolol|nebivolol|sotalol|timolol|nadolol", re.I),
     re.compile(r"adrenergic beta|beta.?blocker|beta.?antagonist", re.I)),
    ("L-type calcium channel blockers", "Possible",
     re.compile(r"verapamil|diltiazem|nifedipine|amlodipine|"
                r"felodipine|nitrendipine|nimodipine|nicardipine", re.I),
     re.compile(r"calcium channel", re.I)),
    ("Class Ia antiarrhythmics", "Definite",
     re.compile(r"quinidine|procainamide|disopyramide|quinine", re.I),
     re.compile(r"anti.?arrhythm", re.I)),
    ("Magnesium", "Definite",
     re.compile(r"magnesium", re.I),
     re.compile(r"magnesium", re.I)),
    ("Neuromuscular blockers/inhalation anesthetics", "Definite",
     re.compile(r"tubocurarine|vecuronium|rocuronium|atracurium|"
                r"cisatracurium|pancuronium|succinylcholine|"
                r"isoflurane|sevoflurane|halothane", re.I),
     re.compile(r"neuromuscular block|anesthetic|anesthetic agent", re.I)),
    ("Antipsychotics", "Possible",
     re.compile(r"haloperidol|chlorpromazine|risperidone|olanzapine|"
                r"quetiapine|aripiprazole|clozapine|fluphenazine|"
                r"thioridazine|phenothiazine", re.I),
     re.compile(r"antipsychotic|neuroleptic", re.I)),
    ("Lithium", "Probable",
     re.compile(r"lithium", re.I),
     re.compile(r"lithium", re.I)),
    ("Corticosteroids", "Definite",
     re.compile(r"prednisone|prednisolone|methylprednisolone|"
                r"dexamethasone|hydrocortisone|cortisone|"
                r"betamethasone|triamcinolone", re.I),
     re.compile(r"corticosteroid|adrenal cortex|glucocorticoid", re.I)),
    ("Botulinum toxin", "Definite",
     re.compile(r"botulinum", re.I),
     re.compile(r"botulinum", re.I)),
]


def resolve_ydb_dist():
    """Known-paths installdir probe (the loader contract, unchanged)."""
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


def engine_connect():
    """Set the full YottaDB env BEFORE the first engine call, then
    import the binding lazily (the rehearsal patches THIS seam)."""
    d = resolve_ydb_dist()
    if d is None:
        raise RuntimeError("cannot resolve ydb installdir (known-paths probe)")
    os.environ["ydb_dist"] = d
    os.environ["ydb_gbldir"] = GBLDIR
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb
    return yottadb


def _walk_level(ydb, name, subs):
    """Iterate subscripts at the level AFTER subs (YDBTP protocol;
    node-end via the dedicated class or the legacy code/text - the
    live-binding fact from the 13a census)."""
    cur = ""
    node_end = getattr(ydb, "YDBNodeEnd", None)
    while True:
        try:
            nxt = ydb.subscript_next(name, subs + (cur,))
        except Exception as exc:
            if node_end is not None and isinstance(exc, node_end):
                return
            if getattr(exc, "code", None) == NODEEND or NODEEND_TEXT in str(exc):
                return
            raise
        if nxt is None:
            return
        cur = nxt.decode("utf-8") if isinstance(nxt, bytes) else str(nxt)
        yield cur


def _get_str(ydb, name, subs):
    v = ydb.get(name, subs)
    if v is None:
        return None
    return v.decode("utf-8") if isinstance(v, bytes) else str(v)


def anchor_set(ydb, anchor, subtree):
    """The anchor DUI plus (with --subtree) every mesh node whose tree
    number descends from one of the anchor's (exclusive)."""
    anchors = {anchor}
    tns = []
    for leaf in _walk_level(ydb, ENTITY_GLOBAL, (MESH_FAMILY, anchor, "tree")):
        val = _get_str(ydb, ENTITY_GLOBAL, (MESH_FAMILY, anchor, "tree", leaf))
        if val:
            tns.append(val)
    if not subtree:
        return anchors, tns, 0
    grown = 0
    for node in _walk_level(ydb, ENTITY_GLOBAL, (MESH_FAMILY,)):
        if not node.startswith("D"):
            continue
        for leaf in _walk_level(ydb, ENTITY_GLOBAL, (MESH_FAMILY, node, "tree")):
            val = _get_str(ydb, ENTITY_GLOBAL, (MESH_FAMILY, node, "tree", leaf))
            if not val:
                continue
            for tn in tns:
                if val == tn or val.startswith(tn + "."):
                    if node not in anchors:
                        anchors.add(node)
                        grown += 1
                    break
    return anchors, tns, grown


def coindex_pass(ydb, anchors):
    """One pass over ^meshEdge: per work, collect its DUIs; if the work
    carries an anchor DUI, tally every co-carried DUI."""
    tally = Counter()
    mg_works = 0
    mg_pmid = 0
    mg_other = 0
    edges_total = 0
    works_total = 0
    t0 = time.time()
    for work in _walk_level(ydb, MESHEDGE_GLOBAL, ()):
        works_total += 1
        duis = []
        hit = False
        for dui in _walk_level(ydb, MESHEDGE_GLOBAL, (work,)):
            edges_total += 1
            duis.append(dui)
            if dui in anchors:
                hit = True
        if not hit:
            continue
        mg_works += 1
        if work.startswith(PMID_PREFIX):
            mg_pmid += 1
        else:
            mg_other += 1
        for dui in duis:
            if dui in anchors:
                continue
            tally[dui] += 1
        if works_total % 100000 == 0:
            print("  works %dk (%.1fs)" % (works_total // 1000,
                                            time.time() - t0), flush=True)
    return tally, mg_works, mg_pmid, mg_other, edges_total, works_total


def known18_check(names_counts):
    """names_counts: list of (name, count) for co-indexed descriptors."""
    rows = []
    hits = 0
    for cat, adr, rx_member, rx_class in KNOWN18_CO:
        found = []
        for name, count in names_counts:
            if rx_member.search(name) or rx_class.search(name):
                found.append((name, count))
        found.sort(key=lambda t: (-t[1], t[0]))
        if found:
            hits += 1
        rows.append((cat, adr, found))
    return rows, hits


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="LBD pilot 13c supplement: MeSH co-indexing traversal")
    ap.add_argument("--pin", required=True,
                    help="meshgraph-ils sha the run is from (provenance)")
    ap.add_argument("--anchor-descriptor", default=MG_DUI)
    ap.add_argument("--subtree", action="store_true",
                    help="grow the anchor to the MG subtree (tree descendants)")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--out", default=None,
                    help="census TSV path (default: stdout summary only)")
    args = ap.parse_args(argv)

    t0 = time.time()
    ydb = engine_connect()
    anchors, tns, grown = anchor_set(ydb, args.anchor_descriptor, args.subtree)
    print("pin=%s anchor=%s subtree=%s anchor-set=%d (grown %d, tree numbers %d)"
          % (args.pin, args.anchor_descriptor, args.subtree, len(anchors),
             grown, len(tns)), flush=True)

    tally, mg_works, mg_pmid, mg_other, edges, works = coindex_pass(
        ydb, anchors)
    print("meshEdge pass: works=%d edges=%d (%.1fs)" % (
        works, edges, time.time() - t0), flush=True)
    print("MG-indexed works: %d (PMID %d, other families %d)" % (
        mg_works, mg_pmid, mg_other), flush=True)
    print("distinct co-indexed descriptors: %d" % len(tally), flush=True)

    # resolve names (missing names counted, never dropped)
    names = {}
    missing = 0
    for dui in tally:
        val = _get_str(ydb, ENTITY_GLOBAL, (MESH_FAMILY, dui))
        if val is None:
            missing += 1
        names[dui] = val if val else dui
    print("name resolution: %d resolved, %d missing (kept as raw DUI)" % (
        len(tally) - missing, missing), flush=True)

    names_counts = sorted(((names[d], c) for d, c in tally.items()),
                          key=lambda t: (-t[1], t[0]))

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("# lbd_coindex census; pin=%s; anchor=%s; subtree=%s\n"
                    % (args.pin, args.anchor_descriptor, args.subtree))
            f.write("dui\tname\tcoindexed_mg_works\n")
            for dui, c in sorted(tally.items(), key=lambda t: (-t[1], t[0])):
                f.write("%s\t%s\t%d\n" % (dui, names[dui], c))
        print("census TSV written: %s" % args.out, flush=True)

    print("\nTOP-%d CO-INDEXED WITH %s:" % (args.top, args.anchor_descriptor))
    for name, c in names_counts[:args.top]:
        print("  %-46s %d" % (name[:46], c))

    rows, hits = known18_check(names_counts)
    print("\nKNOWN-18 CO-INDEXING CHECK (the library layer's evidence):")
    for cat, adr, found in rows:
        if found:
            show = ", ".join("%s(%d)" % (n[:28], c) for n, c in found[:3])
            print("  %-42s %-8s CO-HIT  %s" % (cat, adr, show))
        else:
            print("  %-42s %-8s CO-MISS" % (cat, adr))
    verdict = "PASS" if hits >= 15 else "FAIL"
    print("co-indexing recovery: %d/18 (%.0f%%) -> %s the >=80%% bar" % (
        hits, 100.0 * hits / 18.0, verdict))
    print("total %.1fs" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
