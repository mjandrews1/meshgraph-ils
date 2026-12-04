"""diag_issn_forms.py - raw-ISSN-form redirect-collision census (staff tool).

Item 6 (Dec 4 2026). The serline load writes one ^issn redirect per raw
022 $a/$y/$z form (normalized, the loader's own shape) whose form
differs from the record's own serial key; ^issn is
last-gated_set-wins. The item-9 census arithmetic (32,444 redirect
writes onto 31,435 distinct forms) implies ~1009 forms were claimed by
more than one record. This census names them and splits the classes:

  same-target       every claimant's write points at one serial key
                    (e.g. shared-ISSN-L claimants of one key):
                    BENIGN - counted, no evidence, no serving
                    ambiguity (one serial serves either way)
  different-target  the claimants' serial keys differ: the earlier
                    writer's redirect was silently overwritten, so the
                    serving path resolves the form to ONE serial with
                    zero hint of the other - the form-side twin of the
                    item-14 shared-$l wrong

different-target groups are adjudicated with diag_shared_l's OWN
classify() (imported, so the adjudication cannot drift): same-title /
lineage-linked are CORRECT by the item-14 doctrine and stay
last-writer-served; the anomaly class is the candidate set for
explicit form-conflict evidence (written by the sibling tool
issn_form_conflict_apply.py).

Claimants are counted with the loader's EXACT redirect-write condition
(record_key != form): a form equal to a record's own key writes no
redirect for that record, so the census never invents a claim the
loader never wrote.

Offline and read-only: files in, stdout out; NO engine access, NO
writes. Runs on any machine that can read the file.

Usage (inside the ils guest; the engine env is NOT needed):
  /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/diag_issn_forms.py \
      /var/lib/ils/data/marc/serfilebase.2026.marcxml.xml
"""
import importlib.util
import os
import sys

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
DIAG_PATH = os.path.join(TOOL_DIR, "diag_shared_l.py")


def _mods():
    """(diag_shared_l, marc_loader) imported by path so neither the
    adjudication nor the record shapes can drift from the census."""
    spec = importlib.util.spec_from_file_location("diag_shared_l", DIAG_PATH)
    diag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(diag)
    return diag, diag._loader()


def census(files):
    """(forms, scanned, skipped) - the raw-form census.

    forms: raw form -> list of claimant dicts (diag_shared_l's census
    shape plus "key", the claimant's own serial key from the loader's
    record_key). A record claims every raw form in its raw_issns
    EXCEPT its own key (the loader's redirect-write condition,
    verbatim); works never write redirects and are not claimants.
    """
    _diag, mod = _mods()
    scanned = skipped = 0
    forms = {}
    for path in files:
        with mod._open_stream(path) as f:
            for status, kind, payload in mod.iter_records(f, "serline"):
                if status != "ok":
                    skipped += 1
                    continue
                scanned += 1
                if payload["kind"] != "serial":
                    continue
                key = mod.record_key(payload, "serline")
                for raw in payload["raw_issns"]:
                    if raw == key:
                        continue  # the key form is not a redirect
                    forms.setdefault(raw, []).append({
                        "cid": payload["cid"], "lccn": payload["lccn"],
                        "title": payload["title"],
                        "raw": payload["raw_issns"],
                        "suc": payload["succession"], "key": key,
                    })
    return forms, scanned, skipped


def split(forms):
    """(multi, same_target, contested): multi-claimant forms, the
    benign same-target subset, and the different-target contested
    subset (the collision class)."""
    multi = {f: cs for f, cs in forms.items() if len(cs) > 1}
    same_target = {f: cs for f, cs in multi.items()
                   if len({c["key"] for c in cs}) == 1}
    contested = {f: cs for f, cs in multi.items() if f not in same_target}
    return multi, same_target, contested


def main(argv=None):
    diag, mod = _mods()
    argv = sys.argv[1:] if argv is None else argv
    files = [a for a in argv if not a.startswith("-")]
    if not files:
        print("usage: diag_issn_forms.py <serfile.marcxml.xml[.gz]> [...]",
              file=sys.stderr)
        return 2
    forms, scanned, skipped = census(files)
    multi, same_target, contested = split(forms)
    hist = {"same-title": 0, "lineage-linked": 0, "anomaly": 0}
    classified = {}
    for f in sorted(contested):
        cls = diag.classify(f, contested[f], mod.norm_issn, mod.norm_lccn)
        hist[cls] += 1
        classified[f] = cls
    claimants = sum(len(cs) for cs in multi.values())

    print("diag_issn_forms: raw-ISSN-form redirect-collision census "
          "(read-only)")
    print("  scanned: %d serial records (%d non-ok skipped)"
          % (scanned, skipped))
    print("  forms asserted: %d (multi-claimant: %d, claimant records: %d)"
          % (len(forms), len(multi), claimants))
    print("  same-target forms: %d (benign: one serial key, no evidence)"
          % len(same_target))
    print("  different-target forms: %d (contested: the collision class)"
          % len(contested))
    print("  adjudication: same-title=%d lineage-linked=%d anomaly=%d"
          % (hist["same-title"], hist["lineage-linked"], hist["anomaly"]))
    for cls in ("anomaly", "lineage-linked", "same-title"):
        samples = [f for f in sorted(contested) if classified[f] == cls][:12]
        if not samples:
            continue
        print("  %s samples:" % cls)
        for f in samples:
            for c in contested[f]:
                print("    %s  %s  key=%s  %s"
                      % (f, c["cid"], c["key"], c["title"]))
    if hist["anomaly"]:
        print("  NOTE: anomalies stay last-writer-served in ^issn (the "
              "doctrine); explicit form-conflict evidence for this "
              "class is written by "
              "ils/tools/issn_form_conflict_apply.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
