#!/usr/bin/env python3
r"""ctgov_loader.py - CT.gov v2 bulk-zip baseline load (queue item 16
leg 1, the ranked load program's third slice; staged Dec 7 2026 at
sha256 bc557d33b556e7f47efb08d555f0a8b442b242f4acc95df82675a85d30efd
d44, 2,806,094,233 bytes, all hops verified; the loader NEVER
downloads: the bulk zip is Mark-supplied at --zip-file and its
sha256 is recorded in ^load("ctgov","zip_sha256") as the run's
provenance anchor) into the NEW ^entity family "ctgov" (Mark's Dec 7
per-registry ruling: ^entity("ctgov",...) now, ^entity("ctis",...) at
leg 2 - the mesh/pubmed/rxnorm per-source convention), ZERO new
plumbing: every write sits inside the existing ilszce1-6 ^entity
trigger contract (any family, depths 1-6), and the sync daemon SKIPS
the unknown "ctgov" family BY DESIGN (checkpoint advances, no
projection; a future serving projection backfills by
rebuild-from-globals).

MARK'S DECEMBER 7 RULINGS THIS DESIGN CONSUMES: (1) resultsSection ->
GLOBALS LEAVES (not staging-side); (2) browse ancestor chains ->
IMPORTED WITH PROVENANCE (the authority-faithful doctrine); (3)
per-registry families.

THE MODULE-SERIALIZE CONTRACT (the Dec 7 census-grounded shape; every
number below was measured off the staged zip by ctg_results_census,
never guessed): each protocolSection/resultsSection module instance
lands as ONE leaf whose value is the authority's own compact JSON -
  ^entity("ctgov", <nct>, "proto", <module>)          [dict instance]
  ^entity("ctgov", <nct>, "proto", <module>, <i>)     [list instance]
  ^entity("ctgov", <nct>, "results", <module>[, <i>])
protocolSection measured 13 keys (12 + ipdSharingStatementModule,
records=328,517 - the census corrected probe 1's sample-of-one), all
dict-typed, 7,238,520 instances; resultsSection 5 keys
(adverseEventsModule present on 81,134 of the 81,337 hasResults
records - honest variation; baselineCharacteristics/moreInfo/
outcomeMeasures/participantFlow on all), 406,482 instances.

THE SPLIT DESIGN (the census answered the ceiling question YES: 26
instances exceed YDB MAX_STRLEN 1,048,576 - 17 adverseEventsModule,
max 2,400,198 bytes NCT01772004; 9 outcomeMeasuresModule, max
2,659,527 NCT03278067): an instance whose compact JSON exceeds
SPLIT_AT (1,000,000 bytes, margin under the ceiling) writes a MARKER
leaf "CHUNKED:<n>" at the instance subscript plus n chunk leaves at
(..., "c", <k>) for k=1..n, each chunk encoding to <= SPLIT_AT
bytes. Chunking is at CHARACTER boundaries with binary shrink so
utf-8 never splits a codepoint; the consumer reassembles by walking
the "c" subscripts in numeric order and concatenating - BYTE-EXACT
the authority's compact JSON (deterministic, no length fields). All
shapes stay at depth <= 6 inside the trigger contract; a shape that
would need depth 7 (a list-typed results instance needing a split -
measured zero live) ABORTS LOUD rather than writing past the trigger
contract.

ATTRIBUTE LEAVES (the query-serving facet tier, depth 3; empty values
are SKIPPED and counted, never invented):
  ^entity("ctgov", <nct>, "status") = overallStatus (14 distinct
      values measured, all 615,006 records carry statusModule)
  ^entity("ctgov", <nct>, "phase") = the designModule phases list
      joined "," in sorted order (NA/PHASE2/...; 991 records lack
      designModule - skipped, counted)
  ^entity("ctgov", <nct>, "type") = studyType (INTERVENTIONAL 469,352
      OBSERVATIONAL 143,582 EXPANDED_ACCESS 1,081, empty 991)
  ^entity("ctgov", <nct>, "asof") = miscInfoModule.versionHolder (ONE
      distinct value measured: 2026-12-07, all 615,006 - the
      per-record as-of watermark the refresh design diffs against)
  ^entity("ctgov", <nct>, "has_results") = "1" (written ONLY on
      hasResults=True records: 81,337 measured)
START/COMPLETION DATE ATTRIBUTES ARE DELIBERATELY ABSENT: the census
measured startDateStruct/primaryCompletionDateStruct carrying NO
year/month/day keys on any of the 615,006 records, refuting the
assumed shape - the dates live inside the serialized statusModule
leaf, and a later slice canonicalizes them off the REAL shape (the
census sample dumps are the reference).

BROWSE LEAVES (ctgov-SIDE ONLY - the no-mirroring doctrine: CT.gov
browse ships trial->mesh in one direction, like RXNREL; a mesh-side
DUI->trials index is deferred to the query slice where its
per-record mesh-family projection cost gets measured against actual
13c/13d need). Identity-in-subscript + tilde echo (the rxn rel
precedent), BOTH D- and C-UIs admitted with per-class census counters
(the fifth trusted-source-gate-class event: a D-only gate would have
silently dropped 115,881 browse edges):
  ^entity("ctgov", <nct>, "cond_browse", <ui>) = "<ui>~<term>"
  ^entity("ctgov", <nct>, "cond_browse_anc", <ui>) = "<ui>~<term>"
  ^entity("ctgov", <nct>, "interv_browse", <ui>) = "<ui>~<term>"
  ^entity("ctgov", <nct>, "interv_browse_anc", <ui>) = "<ui>~<term>"
measured: c_D=848,517 c_C=7,411 anc D-ONLY (c_anc_D=3,595,036
c_anc_C=0); i_D=371,228 i_C=108,470 (i_anc_D=2,107,783 i_anc_C=0);
total 7,038,445 leaves. Ancestors land at MODULE level exactly as
the archive publishes them (not re-attributed per mesh - the
authority-faithful doctrine). A browse id that is neither D- nor
C-prefixed is counted + WARNed + skipped (measured zero live). The
engine-side join census: each DISTINCT ui is checked against
^entity("mesh",<ui>) ONCE per run (cached); missing uis are counted
per class + WARNed + KEPT (the Dec 7 probe-3 join check measured 33
missing of 20,672 = 99.84% - the dominant class new-style extended
UIs, the minority retired/merged C-UIs - WARN+kept evidence, the
rxn_loader pattern).

NODE: ^entity("ctgov", <nct>) = briefTitle, falling back to
officialTitle (measured: zero fallbacks needed live), aborting if
both are empty (trusted source, the rxn empty-STR precedent).

PROVENANCE / BOOKKEEPING (the rxn eight-node mirror, "ctgov" family):
^load("ctgov","release"/"source"/"zip_sha256"/"asof") same-key plus
"nodes"/"attrs"/"proto"/"results"/"browse" ts-keyed census strings.
--release is DERIVED from the first record's own versionHolder (the
archive's as-of stamp; the zip NAME carries no date, unlike RxNorm);
--release overrides; neither present aborts (the version-in-force
binding requirement).

RESIDUE (skipped by design, recorded): per-item conditions/
interventions decomposition (their serialized module leaves already
carry them; a value scan is not a subscript walk - 2.1M leaves
saved); date attributes (see above); secondaryIdInfos decomposition
(the EU-CT linking evidence, EUDRACT_NUMBER=18,372 measured, stays
inside the serialized identificationModule leaf - the linking
slice owns its shape); the semantic-agnostic mesh-side mirror;
weekly refresh / supersede semantics (the LastUpdatePostDate
watermark crawl is a later slice; this load is the FIRST, into a
fresh family).

Failure posture: one-shot trusted tool, LOUD failures (nonzero
exit, full traceback; malformed NCT, missing protocolSection,
unparseable members, both-titles-empty, a depth-7 split shape all
abort). Re-runs are cheap and safe: every leaf write is
skip-unchanged, so an interrupted load resumes as unchanged-skips
plus the unwritten remainder.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import zipfile

DEFAULT_DATA_DIR = os.environ.get("ILS_DATA_DIR_CTG",
                                  "/var/lib/ils/data/ctgov")
DEFAULT_ZIP = os.path.join(DEFAULT_DATA_DIR, "ctg-studies.json.zip")
ENTITY_GLOBAL = "^entity"
LOAD_GLOBAL = "^load"
FAMILY = "ctgov"
MESH_FAMILY = "mesh"
GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
NCT_RE = re.compile(r"^NCT\d{4,12}$")
UI_RE = re.compile(r"^[DdCc]\d{6,9}$")
YDB_MAX_STRLEN = 1048576
SPLIT_AT = 1000000
PROGRESS_EVERY = 25000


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
    """Set the full YottaDB env BEFORE the first engine call, then
    import the binding lazily (tests import this module without the
    binding)."""
    d = resolve_ydb_dist()
    if d is None:
        raise RuntimeError("cannot resolve ydb installdir (known-paths probe)")
    os.environ["ydb_dist"] = d
    os.environ["ydb_gbldir"] = GBLDIR
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb  # lazy: only after the env is set

    return yottadb


def _needs_write(cur, val):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != val.encode("utf-8")


def _bump(stats, key):
    stats[key] = stats.get(key, 0) + 1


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


def _compact(val):
    """The authority's own serialization, compact and non-escaped."""
    return json.dumps(val, ensure_ascii=False, separators=(",", ":"))


def _split_chunks(s, budget=SPLIT_AT):
    """Chunk a compact-JSON string at CHARACTER boundaries so each
    chunk's utf-8 encoding stays <= budget bytes (binary shrink: no
    codepoint is ever split). Concatenating the chunks in order is
    byte-exact the original string - the reassembly contract."""
    chunks = []
    i = 0
    n = len(s)
    while i < n:
        j = min(n, i + budget)
        while len(s[i:j].encode("utf-8")) > budget:
            j2 = i + (j - i) // 2
            if j2 <= i:
                # only reachable with a budget below one codepoint's
                # utf-8 size; fail loud rather than loop forever
                raise ValueError(
                    "split budget %d cannot fit one codepoint" % budget)
            j = j2
        chunks.append(s[i:j])
        i = j
    return chunks


def _write_leaf(ydb, subs, value, counters):
    """One value-exact leaf write; returns True when written."""
    if _needs_write(ydb.get(ENTITY_GLOBAL, subs), value):
        ydb.set(ENTITY_GLOBAL, subs, value)
        counters["written"] = counters.get("written", 0) + 1
        return True
    counters["unchanged"] = counters.get("unchanged", 0) + 1
    return False


def _write_instance(ydb, base_subs, val, counters, max_depth):
    """Write ONE module instance under base_subs with the split
    contract; aborts if the split shape would exceed the trigger
    depth contract (measured zero live)."""
    s = _compact(val)
    if len(s.encode("utf-8")) <= SPLIT_AT:
        _write_leaf(ydb, base_subs, s, counters)
        return
    counters["split"] = counters.get("split", 0) + 1
    chunks = _split_chunks(s)
    if len(base_subs) + 2 > max_depth:
        raise ValueError(
            "split of a %d-deep instance would exceed the depth-%d "
            "trigger contract (a shape change the census did not "
            "measure; trusted source, aborting): %r"
            % (len(base_subs), max_depth, base_subs[-2:]))
    _write_leaf(ydb, base_subs, "CHUNKED:%d" % len(chunks), counters)
    for k, chunk in enumerate(chunks, 1):
        _write_leaf(ydb, base_subs + ("c", str(k)), chunk, counters)
    counters["chunks"] = (counters.get("chunks", 0)
                          + len(chunks))


def _browse_edges(ydb, nct, module, tag, counters, ui_exists,
                  missing_warn):
    """Write the tagged meshes and module-level ancestors of one
    browse module as ctgov-side leaves; D AND C admitted, per-class
    census, missing-UI WARN+kept against the live engine."""
    meshes = module.get("meshes") or []
    ancestors = module.get("ancestors") or []
    for m in meshes:
        ui = (m.get("id") or "").strip()
        term = m.get("term") or ""
        if not UI_RE.match(ui):
            counters[tag + "_bad"] = counters.get(tag + "_bad", 0) + 1
            continue
        cls = tag + ("_D" if ui[0] in "Dd" else "_C")
        _bump(counters, cls)
        _write_leaf(ydb, (FAMILY, nct, tag + "_browse", ui),
                    "%s~%s" % (ui, term), counters)
        _ui_join_check(ydb, ui, cls, counters, ui_exists, missing_warn)
    for a in ancestors:
        ui = (a.get("id") or "").strip()
        term = a.get("term") or ""
        if not UI_RE.match(ui):
            counters[tag + "_anc_bad"] = (counters.get(tag + "_anc_bad",
                                                       0) + 1)
            continue
        cls = tag + "_anc_" + ("D" if ui[0] in "Dd" else "C")
        _bump(counters, cls)
        _write_leaf(ydb, (FAMILY, nct, tag + "_browse_anc", ui),
                    "%s~%s" % (ui, term), counters)


def _ui_join_check(ydb, ui, cls, counters, ui_exists, missing_warn):
    """Per-DISTINCT-ui engine join check, cached: WARN+kept, the
    probe-3 pattern (33 missing of 20,672 measured) - the missing
    counters are per DISTINCT UI (each unknown ui is checked against
    ^entity("mesh",ui) exactly once per run), so the live expectation
    is the probe-3 class itself, never per-edge inflation."""
    if ui not in ui_exists:
        exists = ydb.get(
            ENTITY_GLOBAL, (MESH_FAMILY, ui)) is not None
        ui_exists[ui] = exists
        if not exists:
            _bump(counters, "missing_" + cls)
            missing_warn.setdefault(cls, [])
            if len(missing_warn[cls]) < 5:
                missing_warn[cls].append(ui)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="CT.gov bulk-zip baseline load (queue item 16)")
    ap.add_argument("--release", default="",
                    help="release recorded in ^load (defaults to the "
                    "archive's own first-record versionHolder)")
    ap.add_argument("--zip-file", default=DEFAULT_ZIP,
                    help="the staged CT.gov bulk json zip (the loader "
                    "never downloads); must exist")
    ap.add_argument("--max", type=int, default=0,
                    help="smoke run: only the first N records; 0 = all")
    args = ap.parse_args(argv)

    if not os.path.exists(args.zip_file):
        raise SystemExit(
            "staged zip not found: %s (the bulk baseline is "
            "Mark-supplied and NEVER downloaded; stage the verified "
            "zip at --zip-file)" % args.zip_file)
    release = args.release
    ydb = ensure_ydb_env()
    sha = _sha256_file(args.zip_file)
    zf = zipfile.ZipFile(args.zip_file)
    names = [n for n in zf.namelist() if not n.endswith("/")]

    # census counters (printed, never assumed)
    c = {"records": 0, "nodes_written": 0, "nodes_unchanged": 0,
         "attr_written": 0, "attr_unchanged": 0, "attr_empty": 0,
         "flag_true_no_section": 0, "flag_false_with_section": 0,
         "proto": 0, "results": 0, "proto_list_typed": 0,
         "results_list_typed": 0, "chunks": 0, "split": 0}
    proto_mod = {}
    results_mod = {}
    ui_exists = {}
    missing_warn = {}
    t0 = time.perf_counter()

    def _attr(nct, name, value):
        """Depth-3 attribute leaf; empty values skipped+counted,
        never invented."""
        if not value:
            _bump(c, "attr_empty")
            return
        w = {"written": 0, "unchanged": 0}
        _write_leaf(ydb, (FAMILY, nct, name), value, w)
        c["attr_written"] += w["written"]
        c["attr_unchanged"] += w["unchanged"]

    for name in names:
        if not name.endswith(".json"):
            raise ValueError(
                "unexpected non-JSON member %r (trusted source, "
                "aborting)" % name)
        try:
            rec = json.loads(zf.read(name).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError(
                "unparseable member %r (trusted source, aborting): %s"
                % (name, exc))
        ps = rec.get("protocolSection")
        if not isinstance(ps, dict):
            raise ValueError(
                "member %r carries no protocolSection dict (trusted "
                "source, aborting)" % name)
        ident = ps.get("identificationModule") or {}
        nct = ident.get("nctId") or ""
        if not NCT_RE.match(nct):
            raise ValueError(
                "malformed nctId %r (trusted source, aborting)" % nct)
        c["records"] += 1

        # --- node: briefTitle -> officialTitle fallback ---
        title = ident.get("briefTitle") or ident.get("officialTitle") or ""
        if not title:
            raise ValueError(
                "both briefTitle and officialTitle empty for %s "
                "(trusted source, aborting)" % nct)
        nw = {"written": 0, "unchanged": 0}
        _write_leaf(ydb, (FAMILY, nct), title, nw)
        c["nodes_written"] += nw["written"]
        c["nodes_unchanged"] += nw["unchanged"]

        # --- attribute leaves ---
        _attr(nct, "status", ((ps.get("statusModule") or {})
                               .get("overallStatus") or ""))
        dm = ps.get("designModule") or {}
        _attr(nct, "phase", ",".join(sorted(dm.get("phases") or [])))
        _attr(nct, "type", dm.get("studyType") or "")
        ds = rec.get("derivedSection") or {}
        _attr(nct, "asof", ((ds.get("miscInfoModule") or {})
                             .get("versionHolder") or ""))

        # --- protocol module instances (the serialize contract) ---
        pc = {"written": 0, "unchanged": 0}
        # identificationModule is serialized like any module (its
        # nct/title ARE the node; secondaryIdInfos is linking residue
        # inside the leaf - the linking slice owns its decomposition)
        for key, val in ps.items():
            _bump(proto_mod, key)
            if isinstance(val, dict):
                _write_instance(ydb, (FAMILY, nct, "proto", key),
                                val, pc, 6)
            elif isinstance(val, list):
                _bump(c, "proto_list_typed")
                for i, inst in enumerate(val):
                    _write_instance(
                        ydb, (FAMILY, nct, "proto", key, str(i)),
                        inst, pc, 6)
            else:
                _write_instance(
                    ydb, (FAMILY, nct, "proto", key),
                    val, pc, 6)
        c["proto"] += (pc["written"] + pc["unchanged"])
        c["split"] += pc.get("split", 0)
        c["chunks"] += pc.get("chunks", 0)

        # --- resultsSection (Mark's globals-leaves ruling) ---
        hr = rec.get("hasResults")
        rs = rec.get("resultsSection")
        if rs is not None and not isinstance(rs, dict):
            raise ValueError(
                "resultsSection is not a dict on %r (trusted source, "
                "aborting)" % name)
        if hr is True and rs is None:
            _bump(c, "flag_true_no_section")
        if hr is not True and rs is not None:
            _bump(c, "flag_false_with_section")
        if hr is True:
            _attr(nct, "has_results", "1")
        if rs is not None:
            rc2 = {"written": 0, "unchanged": 0}
            for key, val in rs.items():
                _bump(results_mod, key)
                if isinstance(val, dict):
                    _write_instance(ydb,
                                    (FAMILY, nct, "results", key),
                                    val, rc2, 6)
                elif isinstance(val, list):
                    _bump(c, "results_list_typed")
                    for i, inst in enumerate(val):
                        _write_instance(
                            ydb, (FAMILY, nct, "results", key,
                                  str(i)), inst, rc2, 6)
                else:
                    _write_instance(
                        ydb, (FAMILY, nct, "results", key),
                        val, rc2, 6)
            c["results"] += (rc2["written"] + rc2["unchanged"])
            c["split"] += rc2.get("split", 0)
            c["chunks"] += rc2.get("chunks", 0)

        # --- browse leaves (ctgov-side; D+C admitted) ---
        for mod_key, tag in (("conditionBrowseModule", "cond"),
                             ("interventionBrowseModule", "interv")):
            bm = ds.get(mod_key) or {}
            _browse_edges(ydb, nct, bm, tag, c, ui_exists,
                          missing_warn)

        # --- release derivation: the archive's own first stamp ---
        if not release:
            vh = ((ds.get("miscInfoModule") or {})
                  .get("versionHolder") or "")
            if vh:
                release = vh
        if args.max and c["records"] >= args.max:
            break
        if c["records"] % PROGRESS_EVERY == 0:
            elapsed = time.perf_counter() - t0
            print("  ... %d records, %.0f/s, %.1fs elapsed"
                  % (c["records"], c["records"] / elapsed, elapsed),
                  flush=True)
    elapsed = time.perf_counter() - t0

    if not release:
        raise SystemExit(
            "no --release and no versionHolder stamp in the archive; "
            "the version-in-force binding requirement aborts "
            "(pass --release explicitly)")

    full = not (args.max and c["records"] >= args.max)
    flag = "full" if full else "partial"
    browse_leaves = (c.get("cond_D", 0) + c.get("cond_C", 0)
                     + c.get("cond_anc_D", 0) + c.get("cond_anc_C", 0)
                     + c.get("interv_D", 0) + c.get("interv_C", 0)
                     + c.get("interv_anc_D", 0)
                     + c.get("interv_anc_C", 0))
    missing_total = sum(v for k, v in c.items()
                        if k.startswith("missing_"))

    ts = str(int(time.time()))
    ydb.set(LOAD_GLOBAL, (FAMILY, "release"), release)
    ydb.set(LOAD_GLOBAL, (FAMILY, "source"), args.zip_file)
    ydb.set(LOAD_GLOBAL, (FAMILY, "zip_sha256"), sha)
    ydb.set(LOAD_GLOBAL, (FAMILY, "asof"), ts)
    ydb.set(LOAD_GLOBAL, (FAMILY, "nodes", ts),
                "%s,%d,%d,%d,%s" % (release, c["records"],
                                    c["nodes_written"],
                                    c["nodes_unchanged"], flag))
    ydb.set(LOAD_GLOBAL, (FAMILY, "attrs", ts),
                "%s,%d,%d,%d,%s" % (release, c["attr_written"],
                                    c["attr_unchanged"],
                                    c["attr_empty"], flag))
    ydb.set(LOAD_GLOBAL, (FAMILY, "proto", ts),
                "%s,%d,%d,%s" % (release, c["proto"],
                                 c["proto_list_typed"], flag))
    ydb.set(LOAD_GLOBAL, (FAMILY, "results", ts),
                "%s,%d,%d,%d,%s" % (release, c["results"],
                                    c["split"], c["chunks"], flag))
    ydb.set(LOAD_GLOBAL, (FAMILY, "browse", ts),
                "%s,%d,%d,%s" % (release, browse_leaves,
                                 missing_total, flag))

    print("CT.gov load release=%s source=%s" % (release,
                                                args.zip_file))
    print("  zip sha256: %s" % sha)
    print("  records=%d (%s)" % (c["records"], flag))
    print("  nodes: written=%d unchanged=%d"
          % (c["nodes_written"], c["nodes_unchanged"]))
    print("  attrs: written=%d unchanged=%d skipped-empty=%d"
          % (c["attr_written"], c["attr_unchanged"], c["attr_empty"]))
    print("  proto: instances=%d (%s) list-typed-modules=%d"
          % (c["proto"],
             " ".join("%s=%d" % kv for kv in
                      sorted(proto_mod.items())),
             c["proto_list_typed"]))
    print("  results: instances=%d (%s) list-typed-modules=%d "
          "splits=%d chunks=%d"
          % (c["results"],
             " ".join("%s=%d" % kv for kv in
                      sorted(results_mod.items())),
             c["results_list_typed"], c["split"], c["chunks"]))
    print("  results flags: true-without-section=%d "
          "false-with-section=%d (census measured 0/0)"
          % (c["flag_true_no_section"], c["flag_false_with_section"]))
    print("  browse edges: c_D=%d c_C=%d c_anc_D=%d c_anc_C=%d | "
          "i_D=%d i_C=%d i_anc_D=%d i_anc_C=%d | bad=%d anc_bad=%d "
          "(census pins: 848517/7411/3595036/0 | 371228/108470/"
          "2107783/0 | 0/0)"
          % (c.get("cond_D", 0), c.get("cond_C", 0),
             c.get("cond_anc_D", 0), c.get("cond_anc_C", 0),
             c.get("interv_D", 0), c.get("interv_C", 0),
             c.get("interv_anc_D", 0), c.get("interv_anc_C", 0),
             c.get("cond_bad", 0) + c.get("interv_bad", 0),
             c.get("cond_anc_bad", 0) + c.get("interv_anc_bad", 0)))
    print("  join census: distinct uis=%d missing=%d (probe-3 "
          "measured 33 of 20672; WARN+kept) per-class %s"
          % (len(ui_exists), missing_total,
             " ".join("%s=%d" % (k[8:], v) for k, v in
                      sorted(c.items()) if k.startswith("missing_"))))
    for cls, ex in sorted(missing_warn.items()):
        print("  WARNING: missing %s uis kept as evidence e.g. %s"
              % (cls, ",".join(ex)))
    if c["flag_true_no_section"] or c["flag_false_with_section"]:
        print("  WARNING: results flag/payload disagreement "
              "(census measured 0/0; new drift, kept-never-dropped)")
    if c["proto_list_typed"] or c["results_list_typed"]:
        print("  WARNING: list-typed module instances (census "
              "measured zero; a shape change is a census fact, "
              "handled by the generic instance loop)")
    print("  ^load(ctgov) bookkeeping: 9 nodes at ts=%s" % ts)
    print("  rate: %.0f records/s over %.1fs"
          % (c["records"] / elapsed if elapsed > 0 else 0.0, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
