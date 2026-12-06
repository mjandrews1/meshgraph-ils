#!/usr/bin/env python3
r"""lbd_anchor_census.py - LBD pilot item 13a: read-only engine-side anchor
census (queue item 13, slice 13a; scoping recorded Dec 4, both legs live:
item 14 SCR C-nodes + mapped_to leaves at e4ed689, item 15 RxNorm crosswalk
+ rel leaves at 2826512).

Decision-gate tool: it SIZES the MG neighborhood the 13c/13d queries will
traverse and prints the availability verdicts that decide how 13c anchors
its A-side and B-side. It assumes NOTHING: every shape it depends on is
probed from the engine and printed, never guessed (the printed-not-assumed
doctrine; the rxn_stype lesson - field-name-derived literals are not
corpus facts).

Legs (all globals-only at this pin; the Tarantool projections are
deliberately NOT read - globals are the system of record and every leg
below has its evidence engine-side):

  A-LEG (anchor): ^entity("mesh", <anchor>) term; its "tree" evidence
      leaves; then ONE walk of the whole mesh family classifies nodes
      D/Q/C by UI prefix (the item-14 c6/c9 classes) and collects every
      "tree" leaf, so the MG subtree (tree-number descendants of the
      anchor's tree numbers, exclusive: tn or tn+".") is measured, not
      estimated.

  CITATION-LEG: ^entity("work") depth-1 classifies PMID_* citations vs
      MARC work nodes; ^meshEdge depth-1/depth-2 gives the indexing-edge
      census: PMIDs with edges, distinct DUIs, the DUI-prefix census (the
      SCR-citation-edge probe: PubMed SCR minor headings would appear
      here as C-prefix second subscripts IF the pubmed loader's DUI gate
      ever admitted them - printed, not assumed), MG-subtree-indexed
      PMID count (the pilot's A-side literature), and top DUIs by edge
      count.

  SCR-LEG: every SCR C-node's "mapped_to" leaves (values "D..." or
      "D...~Q...") and "rxnorm" crosswalk leaves. The MG neighborhood is
      the join: SCRs whose mapped_to D-target sits inside the A-leg
      subtree. A small or empty neighborhood is a REAL decision-gate
      verdict (the pilot's SCR seeds then come from the pilot plan's
      hand-list / the SemMedDB 37 name-matched A-anchors, not from a
      mapped_from expansion) - zero is an answer, never an error.

  RXNORM-LEG: for the seed set (MG-neighborhood SCRs plus any --scr
      list), each crosswalk RXCUI's canonical name + tty leaf, and its
      1-hop "rel" neighborhood (label census, neighbor tty census,
      edge count) - the b-to-c plumbing sizes 13c queries against
      measured numbers.

Usage (inside the ils guest; the tool sets its own YottaDB env):
  /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/lbd_anchor_census.py \
      --pin <meshgraph-ils sha> [--anchor-descriptor D009157] \
      [--scr C000002,C000003] [--sample 10] \
      [--out /var/lib/ils/reports/lbd_anchor_census_<date>.md]

--pin is provenance honesty (the report_qual_drift contract): the tool
cannot know the guest checkout's sha, so the run passes it and the
artifact carries it.

Read-only on the engine: get/subscript_next only, NO writes - safe to
run any time (the diag tool contract). The mesh-family walk is
~355k nodes + ~2M engine calls (minutes-class); the citation-leg walk is
~200k calls. Stdout is the census (greppable "<leg>:" lines); the
artifact is the durable record.
"""
import argparse
import os
import re
import sys
import time

GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
ENTITY_GLOBAL = "^entity"
MESHEDGE_GLOBAL = "^meshEdge"
LOAD_GLOBAL = "^load"
MESH_FAMILY = "mesh"
WORK_FAMILY = "work"
RXNORM_FAMILY = "rxnorm"
NODEEND = 150156048  # YDB_ERR_NODEEND; subscript_next signals end-of-level
NODEEND_TEXT = "NODEEND"
DUI_RE = re.compile(r"^D\d{6,9}$")
QUI_RE = re.compile(r"^Q\d{6,9}$")
CUI_RE = re.compile(r"^C\d{6,9}$")  # item-14 census: C-UIs at 6 AND 9 digits
PMID_PREFIX = "PMID_"
REPORT_DIR = "/var/lib/ils/reports"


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
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb  # lazy: only after the env is set

    return yottadb


def _walk_level(yottadb, name, subs):
    """Iterate subscripts of name at the level AFTER subs (YDBTP protocol:
    subscript_next(name, subs + (cur,)) = $ORDER-style next; "" is the
    start; NODEEND signals end-of-level). LIVE BINDING FACT (guest smoke
    Dec 1 2026, YottaDB r204 python wrapper 2.0.1): node-end raises the
    dedicated exported yottadb.YDBNodeEnd, which is NOT a YDBError
    subclass (the canonical catch is the one in ils/sync/rebuild.py).
    Bindings without the dedicated class signal via YDBError with
    code=YDB_ERR_NODEEND or the %YDB-E-NODEEND token; anything else
    re-raises."""
    cur = ""
    node_end = getattr(yottadb, "YDBNodeEnd", None)
    while True:
        try:
            nxt = yottadb.subscript_next(name, subs + (cur,))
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


def _get_str(yottadb, name, subs):
    """get() -> decoded str | None (binding returns None on undef)."""
    v = yottadb.get(name, subs)
    if v is None:
        return None
    return v.decode("utf-8") if isinstance(v, bytes) else str(v)


# ------------------------------------------------------------ census legs

def census_mesh(yottadb, anchor):
    """ONE walk of the mesh family: node classes, tree leaves, SCR
    mapped_to + rxnorm crosswalk evidence. Returns a dict of census
    facts (the A-leg and SCR-leg together; the walk is shared because it
    is the expensive part)."""
    stats = {
        "nodes": 0, "d": 0, "q": 0, "c": 0, "other": 0,
        "tree_nodes": 0, "tree_leaves": 0,
        "scr_mapped": 0, "scr_mapped_pairs": 0, "scr_rxnorm": 0,
        "scr_rxnorm_pairs": 0,
    }
    tnum_of = {}       # dui -> set(tree numbers)   (D and Q nodes both)
    scr_map = {}       # scr -> set(target DUIs, the ~qui half stripped)
    scr_rx = {}        # scr -> set(RXCUIs)
    for node in _walk_level(yottadb, ENTITY_GLOBAL, (MESH_FAMILY,)):
        stats["nodes"] += 1
        prefix = node[:1]
        if DUI_RE.match(node):
            stats["d"] += 1
        elif QUI_RE.match(node):
            stats["q"] += 1
        elif CUI_RE.match(node):
            stats["c"] += 1
        else:
            stats["other"] += 1
            continue  # no known evidence class probes an other-class node
        base = (MESH_FAMILY, node)
        if prefix in ("D", "Q"):
            tns = list(_walk_level(yottadb, ENTITY_GLOBAL, base + ("tree",)))
            if tns:
                stats["tree_nodes"] += 1
                stats["tree_leaves"] += len(tns)
                tnum_of[node] = set(tns)
        else:  # C: SCR evidence leaves
            targets = set()
            for n in _walk_level(yottadb, ENTITY_GLOBAL, base + ("mapped_to",)):
                v = _get_str(yottadb, ENTITY_GLOBAL, base + ("mapped_to", n))
                if v:
                    targets.add(v.split("~", 1)[0])
            if targets:
                stats["scr_mapped"] += 1
                stats["scr_mapped_pairs"] += len(targets)
                scr_map[node] = targets
            rxs = list(_walk_level(yottadb, ENTITY_GLOBAL, base + ("rxnorm",)))
            if rxs:
                stats["scr_rxnorm"] += 1
                stats["scr_rxnorm_pairs"] += len(rxs)
                scr_rx[node] = set(rxs)
    return stats, tnum_of, scr_map, scr_rx


def anchor_facts(yottadb, anchor, tnum_of):
    """A-leg: the anchor's own term + tree numbers, and the subtree
    classification over the collected tree evidence."""
    term = _get_str(yottadb, ENTITY_GLOBAL, (MESH_FAMILY, anchor))
    if term is None:
        raise SystemExit(
            "anchor descriptor %s has no ^entity(\"mesh\",...) node - "
            "wrong pin or wrong UI (trusted-source abort)" % anchor)
    tns = sorted(tnum_of.get(anchor, ()))
    subtree = set()
    for dui, dtns in tnum_of.items():
        for tn in dtns:
            for a in tns:
                if tn == a or tn.startswith(a + "."):
                    subtree.add(dui)
                    break
            else:
                continue
            break
    return term, tns, subtree


def census_works(yottadb):
    """CITATION-LEG part 1: the work family by key class."""
    pmids = 0
    others = 0
    other_samples = []
    for key in _walk_level(yottadb, ENTITY_GLOBAL, (WORK_FAMILY,)):
        if key.startswith(PMID_PREFIX):
            pmids += 1
        else:
            others += 1
            if len(other_samples) < 3:
                other_samples.append(key)
    return {"pmids": pmids, "others": others,
            "other_samples": other_samples}


def census_mesh_edge(yottadb, subtree, sample):
    """CITATION-LEG part 2: the ^meshEdge indexing-edge census, including
    the SCR-citation-edge probe (second-subscript prefix census)."""
    pmids = set()
    dui_counts = {}
    prefix_counts = {}
    mg_indexed = set()
    for pmid in _walk_level(yottadb, MESHEDGE_GLOBAL, ()):
        pmids.add(pmid)
        for dui in _walk_level(yottadb, MESHEDGE_GLOBAL, (pmid,)):
            dui_counts[dui] = dui_counts.get(dui, 0) + 1
            p = dui[:1]
            prefix_counts[p] = prefix_counts.get(p, 0) + 1
            if dui in subtree:
                mg_indexed.add(pmid)
    top = sorted(dui_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:sample]
    return {
        "pmids": pmids, "dui_counts": dui_counts,
        "prefix_counts": prefix_counts, "mg_indexed": mg_indexed,
        "top": top,
    }


def scr_neighborhood(scr_map, subtree):
    """SCR-LEG join: SCRs whose mapped_from D-target sits inside the
    A-leg subtree."""
    nb = {}
    for scr, targets in scr_map.items():
        hit = targets & subtree
        if hit:
            nb[scr] = hit
    return nb


def census_rxnorm(yottadb, seed_rxcuis, sample):
    """RXNORM-LEG: per-seed 1-hop rel neighborhood (label census, neighbor
    tty census, edge count). Read-only; bounded by the seed set."""
    out = {}
    for rxcui in sorted(seed_rxcuis):
        name = _get_str(yottadb, ENTITY_GLOBAL, (RXNORM_FAMILY, rxcui))
        if name is None:
            out[rxcui] = {"missing": True}
            continue
        tty = _get_str(yottadb, ENTITY_GLOBAL, (RXNORM_FAMILY, rxcui, "tty"))
        labels = {}
        neighbors = {}
        edges = 0
        nbr_samples = []
        for label in _walk_level(
                yottadb, ENTITY_GLOBAL, (RXNORM_FAMILY, rxcui, "rel")):
            for cui2 in _walk_level(
                    yottadb, ENTITY_GLOBAL,
                    (RXNORM_FAMILY, rxcui, "rel", label)):
                edges += 1
                labels[label] = labels.get(label, 0) + 1
                ntty = _get_str(
                    yottadb, ENTITY_GLOBAL, (RXNORM_FAMILY, cui2, "tty"))
                nkey = (cui2, ntty if ntty is not None else "?")
                neighbors[nkey] = neighbors.get(nkey, 0) + 1
                if len(nbr_samples) < sample:
                    nbr_samples.append((cui2, label, ntty))
        out[rxcui] = {
            "missing": False, "name": name, "tty": tty, "edges": edges,
            "labels": labels, "neighbors": neighbors,
            "nbr_samples": nbr_samples,
        }
    return out


# ------------------------------------------------------------ report

def _fmt_sorted(d, n):
    return ", ".join("%s=%d" % kv for kv in
                     sorted(d.items(), key=lambda x: (-x[1], x[0]))[:n])


def write_report(path, pin, args, mesh, term, tns, subtree, works, edge,
                 nb, rxn, asof, release):
    """The durable artifact (Markdown, the report_qual_drift shape):
    every census fact with provenance, plus the decision-gate section
    13c consumes. Atomic .tmp+rename (the emitter contract)."""
    L = []
    A = L.append
    A("# LBD pilot anchor census (item 13a)")
    A("")
    A("* generated: %s" % asof)
    A("* meshgraph-ils pin: `%s`" % pin)
    A("* anchor descriptor: `%s` (%s)" % (args.anchor_descriptor, term))
    A("* engine: globals-only, read-only (get/subscript_next); "
      "version in force: %s" % release)
    A("")
    A("## A-leg: anchor + subtree")
    A("")
    A("* mesh family nodes: %d (D=%d Q=%d C=%d other=%d)" % (
        mesh["nodes"], mesh["d"], mesh["q"], mesh["c"], mesh["other"]))
    A("* anchor tree numbers: %s" % (", ".join(tns) if tns else "NONE"))
    A("* tree evidence: %d nodes / %d leaves" % (
        mesh["tree_nodes"], mesh["tree_leaves"]))
    A("* anchor subtree (tree-number descendants, inclusive): "
      "**%d descriptors**" % len(subtree))
    A("")
    A("## Citation-leg: works + indexing edges")
    A("")
    A("* work family: %d PMIDs, %d non-PMID work nodes%s" % (
        works["pmids"], works["others"],
        " (%s)" % ", ".join(works["other_samples"])
        if works["other_samples"] else ""))
    A("* ^meshEdge: %d PMIDs with edges, %d distinct DUIs" % (
        len(edge["pmids"]), len(edge["dui_counts"])))
    A("* second-subscript prefix census: %s" % (
        _fmt_sorted(edge["prefix_counts"], 10) or "(none)"))
    A("* SCR citation edges (C-prefix second subscripts): %d" % (
        edge["prefix_counts"].get("C", 0)))
    A("* PMIDs indexed into the anchor subtree: **%d of %d**" % (
        len(edge["mg_indexed"]), len(edge["pmids"])))
    A("* top DUIs by edge count: %s" % (
        ", ".join("%s=%d" % kv for kv in edge["top"]) or "(none)"))
    A("")
    A("## SCR-leg: mapped_from expansion + crosswalk")
    A("")
    A("* SCRs with mapped_to evidence: %d of %d (%d target DUIs)" % (
        mesh["scr_mapped"], mesh["c"], mesh["scr_mapped_pairs"]))
    A("* SCRs with RxNorm crosswalk evidence: %d (%d RXCUIs)" % (
        mesh["scr_rxnorm"], mesh["scr_rxnorm_pairs"]))
    A("* MG-neighborhood SCRs (mapped_to target inside the subtree): "
      "**%d**" % len(nb))
    if nb:
        for scr in sorted(nb)[:20]:
            A("  * %s -> %s" % (scr, ", ".join(sorted(nb[scr]))))
    A("")
    A("## RxNorm-leg: seed 1-hop neighborhoods")
    A("")
    if rxn:
        for rxcui, d in rxn.items():
            if d.get("missing"):
                A("* %s: MISSING (crosswalk target not a loaded rxnorm "
                  "node - counted fact)" % rxcui)
                continue
            A("* %s (%s, tty=%s): %d rel edges; labels: %s; "
              "neighbor ttys: %s" % (
                  rxcui, d["name"], d["tty"], d["edges"],
                  _fmt_sorted(d["labels"], 8),
                  _fmt_sorted({t: sum(v for (c, t2), v in
                                      d["neighbors"].items()
                                      if t2 == t)
                               for (c, t) in d["neighbors"]}, 8)))
    else:
        A("* (no seed RXCUIs - empty MG neighborhood and no --scr seeds)")
    A("")
    A("## Decision gate (what 13c may anchor on)")
    A("")
    A("* A-side subtree: %d descriptors; MG-indexed literature: %d "
      "PMIDs." % (len(subtree), len(edge["mg_indexed"])))
    A("* SCR seeds via mapped_from expansion into the subtree: %d. "
      "If 0, the pilot's SCR seed list comes from the pilot plan's "
      "hand-list and the SemMedDB name-matched A-anchors, NOT from a "
      "mapped_from expansion (a verdict, not an error)." % len(nb))
    A("* SCR citation edges in ^meshEdge: %d. If 0, the pubmed "
      "loader's DUI gate admits only D-UIs and SCR indexing is NOT an "
      "engine-side A-side anchor (13c anchors SCR seeds by UI list, "
      "not by citation traversal)." % edge["prefix_counts"].get("C", 0))
    A("* RxNorm b-to-c plumbing: seed neighborhoods above are the "
      "measured 1-hop sizes 13c queries traverse.")
    A("")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    os.replace(tmp, path)


# ------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="read-only LBD anchor census (item 13a)")
    ap.add_argument("--pin", required=True,
                    help="meshgraph-ils sha the run executes at "
                         "(provenance honesty)")
    ap.add_argument("--anchor-descriptor", default="D009157",
                    help="anchor MeSH descriptor UI (default: D009157, "
                         "Myasthenia Gravis)")
    ap.add_argument("--scr", default="",
                    help="comma-separated SCR UIs to census regardless of "
                         "the neighborhood (the pilot seed list)")
    ap.add_argument("--sample", type=int, default=10,
                    help="sample sizes in the census output")
    ap.add_argument("--out", default="",
                    help="report artifact path (default: "
                         "/var/lib/ils/reports/lbd_anchor_census_<date>.md)")
    args = ap.parse_args(argv)

    yottadb = ensure_ydb_env()

    print("a_leg: walking mesh family (355k-class nodes, minutes-class)")
    mesh, tnum_of, scr_map, scr_rx = census_mesh(yottadb, args.anchor_descriptor)
    print("a_leg: nodes=%d d=%d q=%d c=%d other=%d tree_leaves=%d" % (
        mesh["nodes"], mesh["d"], mesh["q"], mesh["c"], mesh["other"],
        mesh["tree_leaves"]))
    term, tns, subtree = anchor_facts(yottadb, args.anchor_descriptor, tnum_of)
    print("a_leg: anchor=%s (%s) tns=%d subtree=%d" % (
        args.anchor_descriptor, term, len(tns), len(subtree)))

    print("citation_leg: walking work family + ^meshEdge")
    works = census_works(yottadb)
    edge = census_mesh_edge(yottadb, subtree, args.sample)
    print("citation_leg: pmids=%d others=%d edge_pmids=%d duis=%d "
          "prefixes=%s mg_indexed=%d" % (
              works["pmids"], works["others"], len(edge["pmids"]),
              len(edge["dui_counts"]),
              _fmt_sorted(edge["prefix_counts"], 5),
              len(edge["mg_indexed"])))

    nb = scr_neighborhood(scr_map, subtree)
    print("scr_leg: mapped=%d rxnorm_scrs=%d neighborhood=%d" % (
        mesh["scr_mapped"], mesh["scr_rxnorm"], len(nb)))

    seed_scrs = set(nb) | {s.strip() for s in args.scr.split(",")
                           if s.strip()}
    seed_rxcuis = set()
    missing_scrs = []
    for scr in sorted(seed_scrs):
        if scr in scr_rx:
            seed_rxcuis |= scr_rx[scr]
        elif scr not in scr_map and scr not in nb:
            # an explicitly requested seed absent from the engine
            if scr in {s.strip() for s in args.scr.split(",") if s.strip()}:
                missing_scrs.append(scr)
    if missing_scrs:
        print("scr_leg: WARN requested seeds absent from engine: %s"
              % ",".join(missing_scrs))
    print("rxnorm_leg: seed_rxcuis=%d" % len(seed_rxcuis))
    rxn = census_rxnorm(yottadb, seed_rxcuis, args.sample)
    for rxcui, d in rxn.items():
        if d.get("missing"):
            print("rxnorm_leg: %s MISSING" % rxcui)
        else:
            print("rxnorm_leg: %s (%s, tty=%s) edges=%d labels=%s" % (
                rxcui, d["name"], d["tty"], d["edges"],
                _fmt_sorted(d["labels"], 5)))

    rel = _get_str(yottadb, LOAD_GLOBAL, (MESH_FAMILY, "release"))
    release = rel if rel else "(no ^load(\"mesh\",\"release\"))"
    print("decision_gate: subtree=%d mg_indexed_pmids=%d "
          "scr_neighborhood=%d scr_citation_edges=%d" % (
              len(subtree), len(edge["mg_indexed"]), len(nb),
              edge["prefix_counts"].get("C", 0)))

    out = args.out or os.path.join(
        REPORT_DIR, "lbd_anchor_census_%s.md" % time.strftime("%Y-%m-%d"))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    write_report(out, args.pin, args, mesh, term, tns, subtree, works,
                 edge, nb, rxn, time.strftime("%Y-%m-%d %H:%M:%S %Z"),
                 release)
    print("artifact: %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
