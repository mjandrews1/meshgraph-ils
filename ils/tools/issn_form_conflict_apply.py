"""issn_form_conflict_apply.py - write explicit raw-form conflict nodes
(staff tool).

Item 6 (Dec 4 2026). diag_issn_forms.py censuses the raw-ISSN-form
redirect collisions: same-target forms are benign (one serial key
either way), different-target forms are contested, and the contested
forms adjudicate via diag_shared_l's classify() into same-title /
lineage-linked / anomaly. The ANOMALY class (distinct titles, no NLM
cross-reference) is the ONLY candidate set for explicit evidence (the
item-14 doctrine verbatim); this tool is the adjudication's write
side, and the loader's redirect-collision residue points here:

  for every contested form it classifies with the census tools' OWN
  classify() (imported through diag_issn_forms, so the adjudication
  cannot drift), and for ANOMALY forms only it writes, per claimant,

      ^entity("issn", form, "conflict", cid) = "title~target"

The "issn" family is a NEW ^entity family, deliberately NOT ^issn
itself (subscripting the redirect global would pollute the ^issn
walks) and NOT the serial family (rebuild_serials walks
^entity("serial",*) and would misread forms as serial keys). Depth-4
evidence beyond the ilszce trigger defs: never logged, never
daemon-projected (and unknown families are skipped by design). target
is the claimant's OWN serial key, tilde-packed with its title (the ^suc
precedent; keys are tilde-free by construction, unpacked by the
rebuild with rpartition so a "~" inside a title can never corrupt the
target), so a patron who fetches by the contested form can fetch the
other serial next. The issn_form_conflict Tarantool space is
REBUILD-BACKED ONLY - re-run ils/sync/rebuild_catalog.py after this
tool, and restart ils-opac if serve.py changed in the same pull.

The doctrine is untouched: ^issn stays last-writer-wins, one form,
one redirect, never split. Evidence nodes are disambiguation, never a
fork. Examined forms that classify away (benign or correct) are
pruned of any stale conflict subtree (self-healing re-runs; counted).
Anomaly forms absent from ^issn (never loaded, or no longer a redirect
form) are skipped-unloaded, counted, never written: evidence names
loaded records (the idxdel doctrine).

Usage (inside the ils guest; the engine env IS needed):
  env ydb_dist=/usr/local/lib/yottadb/r204 \
      ydb_gbldir=/var/lib/yottadb/ols/ils.gld \
      ydb_routines="/usr/local/lib/yottadb/r204 /usr/local/lib/yottadb/r204/utf8 ." \
      /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/issn_form_conflict_apply.py \
      /var/lib/ils/data/marc/serfilebase.2026.marcxml.xml
"""
import importlib.util
import os
import sys

import yottadb

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
DIAG_FORMS_PATH = os.path.join(TOOL_DIR, "diag_issn_forms.py")

ENTITY_GLOBAL = "^entity"
FORM_FAMILY = "issn"          # the NEW ^entity family for form evidence
CONFLICT_SUB = "conflict"
ISSN_GLOBAL = "^issn"


def _diag_forms():
    spec = importlib.util.spec_from_file_location(
        "diag_issn_forms", DIAG_FORMS_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def apply_conflicts(files):
    """Form census -> (stats, hist, scanned, skipped).

    The engine side of the contract: anomaly-class contested forms get
    one gated ^entity("issn", form, "conflict", cid) = "title~target"
    per claimant (skip when identical, so re-runs are idempotent);
    benign and correct forms are pruned of stale conflict subtrees
    (self-healing); anomaly forms absent from ^issn are counted,
    never written.
    """
    diagf = _diag_forms()
    diag, mod = diagf._mods()
    # keys (the direct-hit subclass, forms that are also serial keys)
    # are NOT filtered here: the evidence is written for every
    # anomaly form present in ^issn - under the recorded redirect-
    # path serving scope it stays unreachable for that subclass (the
    # route answers the key-owner serial first), but it is cheap,
    # self-healing, and already correct if the serving scope is ever
    # widened; the census names the subclass.
    forms, scanned, skipped, _keys = diagf.census(files)
    multi, _same_target, _contested = diagf.split(forms)
    stats = {"forms": 0, "nodes": 0, "writes": 0, "skipped": 0,
             "pruned": 0, "unloaded": 0}
    hist = {"same-title": 0, "lineage-linked": 0, "anomaly": 0}
    for form in sorted(multi):
        claimants = multi[form]
        targets = {c["key"] for c in claimants}
        if len(targets) == 1:
            # Benign: every writer points at one serial key; a stale
            # subtree from an earlier census of a different file set
            # still converges to empty.
            if yottadb.data(ENTITY_GLOBAL,
                            (FORM_FAMILY, form, CONFLICT_SUB)):
                yottadb.delete_tree(
                    ENTITY_GLOBAL, (FORM_FAMILY, form, CONFLICT_SUB))
                stats["pruned"] += 1
            continue
        cls = diag.classify(form, claimants, mod.norm_issn, mod.norm_lccn)
        hist[cls] += 1
        if cls != "anomaly":
            # Correct by the item-14 doctrine (same serial re-cataloged
            # or lineage-linked): last-writer-served, no evidence, and
            # a stale subtree is pruned so a re-run converges.
            if yottadb.data(ENTITY_GLOBAL,
                            (FORM_FAMILY, form, CONFLICT_SUB)):
                yottadb.delete_tree(
                    ENTITY_GLOBAL, (FORM_FAMILY, form, CONFLICT_SUB))
                stats["pruned"] += 1
            continue
        if not yottadb.get(ISSN_GLOBAL, (form,)):
            # No live redirect for the form: evidence names loaded
            # records only.
            stats["unloaded"] += len(claimants)
            continue
        stats["forms"] += 1
        for c in claimants:
            stats["nodes"] += 1
            subs = (FORM_FAMILY, form, CONFLICT_SUB, c["cid"])
            val = (c["title"] + "~" + c["key"]).encode("utf-8")
            if yottadb.get(ENTITY_GLOBAL, subs) == val:
                stats["skipped"] += 1
            else:
                yottadb.set(ENTITY_GLOBAL, subs, val)
                stats["writes"] += 1
    return stats, hist, scanned, skipped


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    files = [a for a in argv if not a.startswith("-")]
    if not files:
        print("usage: issn_form_conflict_apply.py "
              "<serfile.marcxml.xml[.gz]> [...]",
              file=sys.stderr)
        return 2
    stats, hist, scanned, skipped = apply_conflicts(files)

    print("issn_form_conflict_apply: raw-form redirect conflict "
          "adjudication (WRITES)")
    print("  scanned: %d serial records (%d non-ok skipped)"
          % (scanned, skipped))
    print("  adjudication: same-title=%d lineage-linked=%d anomaly=%d"
          % (hist["same-title"], hist["lineage-linked"], hist["anomaly"]))
    print("  form conflicts: %d forms / %d claimant nodes "
          "(writes=%d skipped-unchanged=%d)"
          % (stats["forms"], stats["nodes"], stats["writes"],
             stats["skipped"]))
    print("  pruned: %d stale form-conflict subtrees "
          "(benign or re-classified away)" % stats["pruned"])
    if stats["unloaded"]:
        print("  skipped-unloaded: %d anomaly claimants on forms absent "
              "from ^issn" % stats["unloaded"])
    print("  next: re-run ils/sync/rebuild_catalog.py (the "
          "issn_form_conflict space is rebuild-backed; restart ils-opac "
          "if serve.py changed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
