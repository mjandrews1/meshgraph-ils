"""diag_shared_l.py - shared-ISSN-L merge adjudication (staff tool).

Item 12 (Dec 2 2026). The Serfile base carries serial records that share
one 022$l ISSN-L: the census at the item-11 base load was 158 shared
keys / 174 records merged onto an existing key. The loader's contract
is COUNTED, NEVER SPLIT (one ISSN-L, one serial entity; a split would
fork citations across two keys), and this tool is the adjudication the
loader's merge WARN points at: for every shared key it classifies the
claimants using the loader's OWN parse (imported from
../load/marc_loader.py, so the shapes cannot drift from the load):

  same-title      claimants share a catalog title -> one serial,
                  re-cataloged or split cataloged; merge is CORRECT
  lineage-linked  one claimant's 780/785 $x or $w names another
                  claimant's raw ISSN or LCCN -> the claimants are
                  already lineage-linked by NLM's own succession
                  data; merge is CORRECT
  anomaly         distinct titles, no cross-reference -> either ISSN
                  reuse across serials or a cataloging error;
                  RECORDED as a data finding and STILL never split
                  (the doctrine; the explicit conflict evidence for
                  this class is written by the sibling tool
                  issn_conflict_apply.py, which reuses THIS file's
                  classify() so the adjudication cannot drift)

Offline and read-only: files in, stdout out; NO engine access, NO
writes. Runs on any machine that can read the file.

Usage (inside the ils guest):
  env ydb_dist=... ydb_gbldir=... ydb_routines=... \
      /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/diag_shared_l.py \
      /var/lib/ils/data/marc/serfilebase.2026.marcxml.xml

(env vars irrelevant here; shown for copy-paste parity with the
other tools. The engine env is NOT needed: this tool never opens one.)
"""
import importlib.util
import os
import sys

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
LOADER_PATH = os.path.join(os.path.dirname(TOOL_DIR), "load", "marc_loader.py")


def _loader():
    spec = importlib.util.spec_from_file_location("marc_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def classify(key, claimants, norm_issn, norm_lccn):
    """(key, claimants) -> one of same-title | lineage-linked | anomaly.

    Pure adjudication on the loader's parsed payload fields.
    """
    titles = {c["title"].casefold() for c in claimants}
    if len(titles) == 1:
        return "same-title"
    # lineage: a claimant's succession ($x ISSN or $w DLC LCCN) names
    # ANOTHER claimant of the same key (not itself)
    by_lccn = {c["lccn"]: c for c in claimants if c["lccn"]}
    for c in claimants:
        for tag, x, w, _t in c["suc"]:
            xi = norm_issn(x)
            if xi is not None and xi != key:
                for other in claimants:
                    if other["cid"] != c["cid"] and xi in other["raw"]:
                        return "lineage-linked"
            wv = (w or "").replace("(DLC)", "").strip()
            wl = norm_lccn(wv)
            if wl and wl != c["lccn"] and wl in by_lccn:
                return "lineage-linked"
    return "anomaly"


def main(argv=None):
    mod = _loader()
    argv = sys.argv[1:] if argv is None else argv
    files = [a for a in argv if not a.startswith("-")]
    if not files:
        print("usage: diag_shared_l.py <serfile.marcxml.xml[.gz]> [...]",
              file=sys.stderr)
        return 2
    scanned = skipped = no_l = 0
    groups = {}  # issn_l -> list of claimant dicts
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
    hist = {"same-title": 0, "lineage-linked": 0, "anomaly": 0}
    classified = {}
    for k in sorted(shared):
        cls = classify(k, shared[k], mod.norm_issn, mod.norm_lccn)
        hist[cls] += 1
        classified[k] = cls
    claimants = sum(len(cs) for cs in shared.values())

    print("diag_shared_l: shared-ISSN-L merge adjudication (read-only)")
    print("  scanned: %d serial records (%d non-ok skipped, %d without"
          " a mergeable ISSN-L key)"
          % (scanned, skipped, no_l))
    print("  shared keys: %d  claimant records: %d"
          % (len(shared), claimants))
    print("  adjudication: same-title=%d lineage-linked=%d anomaly=%d"
          % (hist["same-title"], hist["lineage-linked"], hist["anomaly"]))
    worst = sorted(shared, key=lambda k: -len(shared[k]))[:10]
    if worst:
        print("  top keys by claimants:")
        for k in worst:
            print("    %s: %d claimants -> %s" % (k, len(shared[k]),
                                                  classified[k]))
    for cls in ("anomaly", "lineage-linked", "same-title"):
        samples = [k for k in sorted(shared) if classified[k] == cls][:12]
        if not samples:
            continue
        print("  %s samples:" % cls)
        for k in samples:
            for c in shared[k]:
                print("    %s  %s  lccn=%s  %s" % (k, c["cid"], c["lccn"],
                                                   c["title"]))
    if hist["anomaly"]:
        print("  NOTE: anomalies are recorded, never split (the doctrine);"
              " explicit conflict evidence for this class is written by"
              " ils/tools/issn_conflict_apply.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
