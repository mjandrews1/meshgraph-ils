"""issn_conflict_apply.py - write explicit ISSN conflict nodes (staff tool).

Item 14 (Dec 2 2026). diag_shared_l.py adjudicates the loader's shared-
ISSN-L merges into same-title / lineage-linked / anomaly; the anomaly
class (distinct titles, no NLM cross-reference: genuine ISSN-L reuse,
or rename families without succession data) is the ONLY candidate set
for explicit conflict nodes (the recorded decision). This tool is the
adjudication's write side, and the loader's merge WARN points here:

  for every shared key it classifies with diag_shared_l's OWN
  classify() (imported, so the adjudication cannot drift from the
  census tool), and for ANOMALY keys only it writes, per claimant,

      ^entity("serial", key, "conflict", cid) = title

Depth-4 ^entity evidence, the same unlogged evidence class as
unresolved_heading (beyond the ilszce trigger defs): never logged,
never daemon-projected. The issn_conflict Tarantool space is
REBUILD-BACKED ONLY (the succession/issn_redirect pattern) - re-run
ils/sync/rebuild_catalog.py after this tool, and restart ils-opac if
serve.py changed in the same pull.

The doctrine is untouched: one key, one entity, NEVER split. Conflict
nodes are evidence + serving disambiguation, never a fork. Examined
keys that classify same-title or lineage-linked (merge CORRECT) are
pruned of any stale conflict subtree (self-healing re-runs; counted).
Anomaly keys absent from the engine are skipped-unloaded, counted,
never written: evidence names loaded records (the idxdel doctrine).

Usage (inside the ils guest):
  env ydb_dist=/usr/local/lib/yottadb/r204 \
      ydb_gbldir=/var/lib/yottadb/ols/ils.gld \
      ydb_routines="/usr/local/lib/yottadb/r204 /usr/local/lib/yottadb/r204/utf8 ." \
      /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/issn_conflict_apply.py \
      /var/lib/ils/data/marc/serfilebase.2026.marcxml.xml
"""
import importlib.util
import os
import sys

import yottadb

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
DIAG_PATH = os.path.join(TOOL_DIR, "diag_shared_l.py")

ENTITY_GLOBAL = "^entity"
SERIAL_FAMILY = "serial"
CONFLICT_SUB = "conflict"


def _diag():
    spec = importlib.util.spec_from_file_location("diag_shared_l", DIAG_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def apply_conflicts(shared, classify, norm_issn, norm_lccn):
    """Shared-key census -> (write stats, per-class histogram).

    The engine side of the contract: anomaly keys get one gated
    ^entity("serial", key, "conflict", cid) = title per claimant
    (skip when identical, so re-runs are idempotent); examined keys
    that classify away are pruned of stale conflict subtrees;
    unloaded anomaly keys are counted, never written.
    """
    stats = {"keys": 0, "nodes": 0, "writes": 0, "skipped": 0,
             "pruned": 0, "unloaded": 0}
    hist = {"same-title": 0, "lineage-linked": 0, "anomaly": 0}
    for key in sorted(shared):
        claimants = shared[key]
        cls = classify(key, claimants, norm_issn, norm_lccn)
        hist[cls] += 1
        if yottadb.data(ENTITY_GLOBAL, (SERIAL_FAMILY, key)) == 0:
            # No live serial entity: the census is file truth, but
            # conflict evidence names loaded records only.
            if cls == "anomaly":
                stats["unloaded"] += len(claimants)
            continue
        if cls != "anomaly":
            # Merge is correct: no conflict nodes belong here, and a
            # stale subtree from an earlier census of a different file
            # set is pruned so a re-run converges to the current
            # adjudication.
            if yottadb.data(ENTITY_GLOBAL,
                            (SERIAL_FAMILY, key, CONFLICT_SUB)):
                yottadb.delete_tree(
                    ENTITY_GLOBAL, (SERIAL_FAMILY, key, CONFLICT_SUB))
                stats["pruned"] += 1
            continue
        stats["keys"] += 1
        for c in claimants:
            stats["nodes"] += 1
            subs = (SERIAL_FAMILY, key, CONFLICT_SUB, c["cid"])
            val = c["title"].encode("utf-8")
            if yottadb.get(ENTITY_GLOBAL, subs) == val:
                stats["skipped"] += 1
            else:
                yottadb.set(ENTITY_GLOBAL, subs, val)
                stats["writes"] += 1
    return stats, hist


def main(argv=None):
    diag = _diag()
    mod = diag._loader()
    argv = sys.argv[1:] if argv is None else argv
    files = [a for a in argv if not a.startswith("-")]
    if not files:
        print("usage: issn_conflict_apply.py <serfile.marcxml.xml[.gz]> [...]",
              file=sys.stderr)
        return 2
    scanned = skipped = no_l = 0
    groups = {}  # issn_l -> claimant dicts (diag_shared_l's census shape)
    for path in files:
        with mod._open_stream(path) as f:
            for status, kind, payload in mod.iter_records(f, "serline"):
                if status != "ok":
                    skipped += 1
                    continue
                scanned += 1
                if payload["kind"] != "serial" or not payload["issn_l"]:
                    no_l += 1  # local-key records never merge by construction
                    continue
                groups.setdefault(payload["issn_l"], []).append({
                    "cid": payload["cid"], "lccn": payload["lccn"],
                    "title": payload["title"], "raw": payload["raw_issns"],
                    "suc": payload["succession"],
                })
    shared = {k: cs for k, cs in groups.items() if len(cs) > 1}
    claimants = sum(len(cs) for cs in shared.values())
    stats, hist = apply_conflicts(shared, diag.classify,
                                  mod.norm_issn, mod.norm_lccn)

    print("issn_conflict_apply: shared-ISSN-L conflict adjudication (WRITES)")
    print("  scanned: %d serial records (%d non-ok skipped, %d without"
          " a mergeable ISSN-L key)" % (scanned, skipped, no_l))
    print("  shared keys: %d  claimant records: %d"
          % (len(shared), claimants))
    print("  adjudication: same-title=%d lineage-linked=%d anomaly=%d"
          % (hist["same-title"], hist["lineage-linked"], hist["anomaly"]))
    print("  conflicts: %d keys / %d claimant nodes"
          " (writes=%d skipped-unchanged=%d)"
          % (stats["keys"], stats["nodes"], stats["writes"], stats["skipped"]))
    print("  pruned: %d stale conflict subtrees (re-classified away)"
          % stats["pruned"])
    if stats["unloaded"]:
        print("  skipped-unloaded: %d anomaly claimants on keys absent"
              " from the engine" % stats["unloaded"])
    print("  next: re-run ils/sync/rebuild_catalog.py (the issn_conflict"
          " space is rebuild-backed; restart ils-opac if serve.py changed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
