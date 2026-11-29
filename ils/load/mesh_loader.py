#!/usr/bin/env python3
r"""mesh_loader.py - MeSH foundation load (the first data load, born under test).

Loads the annual MeSH descriptor release (NLM XML, production year 2026
at authoring time; 2027 DTDs are pre-posted but the 2027 data files are
not live yet) into ^entity("mesh", <DescriptorUI>) = preferred term.

Design contracts honored (recorded decisions, not re-derived here):
  * MeSH thesaurus is the graph FOUNDATION layer; NLM's authority is
    consumed, never re-derived. The DescriptorUI (D#####) is the node
    id; the preferred term is the Phase-1 node value. The full
    descriptor record (tree numbers, qualifiers, version-stamped
    indexing edges) lands with the Phase 2 graph slices; mesh_desc's
    version-structured shape is owned by the rebuild slice.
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
GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
DATA_DIR = os.environ.get("ILS_DATA_DIR", "/var/lib/ils/data/mesh")
ENTITY_GLOBAL = "^entity"
ENTITY_FAMILY = "mesh"
LOAD_GLOBAL = "^load"
DUI_RE = re.compile(r"^D\d{6,9}$")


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


def download(url, dest):
    """Fetch the release .gz once; reuse a present, gzip-magic file.
    Atomic .tmp + rename so an interrupted download never parses."""
    if os.path.exists(dest):
        with open(dest, "rb") as f:
            if f.read(2) == b"\x1f\x8b":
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
                if f.read(2) != b"\x1f\x8b":
                    raise RuntimeError("downloaded file is not gzip (bad URL?)")
            os.replace(tmp, dest)
            return dest
        except Exception as exc:  # noqa: BLE001 - retry loop, last one re-raises
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("download failed after 3 attempts: %s" % last_exc)


def iter_descriptors(stream):
    """Stream (DescriptorUI, preferred term) pairs from the MeSH XML.

    elem.clear() after every record: iterparse RETAINS the tree by
    default, and the full release is ~300 MB decompressed (an
    extraction script OOMed live in rehearsal exactly this way).
    """
    for _event, elem in ET.iterparse(stream, events=("end",)):
        if elem.tag != "DescriptorRecord":
            continue
        try:
            dui = elem.findtext("DescriptorUI") or ""
            label = elem.findtext("DescriptorName/String") or ""
        finally:
            elem.clear()
        if not DUI_RE.match(dui):
            raise ValueError("malformed DescriptorUI %r (trusted source, aborting)" % dui)
        if not label:
            raise ValueError("empty preferred term for %r (trusted source, aborting)" % dui)
        yield dui, label


def _needs_write(cur, label):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != label.encode("utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="MeSH foundation load (first data load)")
    ap.add_argument("--release", default=DEFAULT_RELEASE)
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--max", type=int, default=0,
                    help="load only the first N descriptors (smoke run); 0 = all")
    args = ap.parse_args(argv)

    url = URL_TEMPLATE.format(release=args.release)
    dest = os.path.join(args.data_dir, "desc%s.gz" % args.release)
    yottadb = ensure_ydb_env()
    download(url, dest)

    seen = written = unchanged = 0
    duis = set()
    nonascii = 0
    nonascii_example = ""
    t0 = time.perf_counter()
    with gzip.open(dest, "rt", encoding="utf-8") as stream:
        for dui, label in iter_descriptors(stream):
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
            if args.max and seen >= args.max:
                break
    elapsed = time.perf_counter() - t0
    rate = seen / elapsed if elapsed > 0 else 0.0
    flag = "partial" if (args.max and seen >= args.max) else "full"

    ts = str(int(time.time()))
    yottadb.set(LOAD_GLOBAL, ("mesh", "release"), args.release)
    yottadb.set(LOAD_GLOBAL, ("mesh", "source"), url)
    yottadb.set(LOAD_GLOBAL, ("mesh", "asof"), ts)
    yottadb.set(LOAD_GLOBAL, ("mesh", "runs", ts),
                "%s,%d,%d,%d,%.0f/s,%s" % (args.release, seen, written, unchanged, rate, flag))

    print("MeSH load release=%s source=%s" % (args.release, url))
    print("  descriptors: seen=%d written=%d unchanged=%d (%s)" % (seen, written, unchanged, flag))
    print("  non-ascii preferred terms: %d%s" % (nonascii,
          " e.g. %r" % nonascii_example if nonascii_example else " (expected 0: verified against desc2026)"))
    print("  rate: %.0f/s over %.1fs -> %s" % (rate, elapsed, dest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
