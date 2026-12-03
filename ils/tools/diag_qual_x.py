"""diag_qual_x.py - 6XX $x subdivision census (staff tool, read-only).

Item-13 follow-up (Dec 3 2026, post-close queue item 3): the loaders
report the $x story in aggregate (qual-edges, unresolved subdivisions,
nonallowable pairs), and this census is the named-value view those
aggregates point at: it re-derives every 6XX $x resolution the loader
would make, using the loader's OWN parse (imported from
../load/marc_loader.py, so the shapes cannot drift) and the same
authority maps (descriptor reverse map exact-cased, qualifier reverse
map lowercased, adjacency ^entity("mesh",dui,"qual",qui)), and buckets
each $x instance exactly as apply_record does:

  allowable         $a and $x resolve and the (dui,qui) pair is in
                    the MeSH adjacency -> the qual-edge class
  nonallowable      both resolve, pair absent from the adjacency ->
                    kept, WARNed by the loader (catalog-vs-thesaurus
                    drift is a recorded fact, not a repair)
  qual-unresolved   $x does not resolve against the qualifier
                    authority -> unresolved_subdivision evidence
  parent-unresolved the $a itself does not resolve -> the whole field
                    is unresolved_heading evidence; NO $x leaf is
                    possible (a None DUI never reaches a pair check)

FIELD-SCOPED BY CONSTRUCTION (the pitfall this tool exists to avoid):
780/785 $x carry ISSN succession forms and 950 $x carries local subject
strings; neither is a MeSH qualifier and neither is counted - the
loader's parse only emits 6XX ind2=2 per-field pairs, and this census
reads only payload["headings"]. 6XX fields with NO $a (the missing-
heading evidence class) are counted as fields; the $x instances they
carry are counted separately (the loader never resolves those: no
DUI, no leaf possible).

Cross-check contract (the tool's whole point: independent re-derivation
of the loader's live counters at the same pin): total $x instances
MUST equal a same-pin full-file loader pass's qual-edges +
unresolved-subdivisions EXACTLY (serfilebase.2026: 16733 + 1 = 16734;
catplusbase1of4.2026: 219893 + 21 = 219914) - the loader's
nonallowable counter is a SUBSET of qual-edges (both increment in the
same branch of apply_record), never additive; and
qual-unresolved + parent-unresolved MUST equal the loader's
unresolved-subdivision count, and unresolved $a fields MUST equal the
loader's unresolved-headings count.

Offline on the files, read-only on the engine: get/subscript_next only,
NO writes, no churn gates, no ^load bookkeeping - safe to run any time.

Usage (inside the ils guest):
  env ydb_dist=/usr/local/lib/yottadb/r204 \
      ydb_gbldir=/var/lib/yottadb/ols/ils.gld \
      ydb_routines="/usr/local/lib/yottadb/r204 \
      /usr/local/lib/yottadb/r204/utf8 ." \
      /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/diag_qual_x.py \
      --source catline \
      /var/lib/ils/data/marc/catplusbase1of4.2026.marcxml.xml

(env vars needed for the engine read; --source is the same
leader-source ownership rule as the loader, records owned by the
other line are skipped and counted.)
"""
import argparse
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


def _engine_connect(mod):
    """Loader's own engine bootstrap (env + lazy binding import).

    Rehearsal seam: the fake-pytest harness monkeypatches THIS
    function to inject a FakeYDB; the default path is the loader
    contract, unchanged.
    """
    return mod.ensure_ydb_env()


def _x_count_in_evidence(raw):
    """$x instances inside a missing-heading evidence string.

    The evidence value is the loader's own construction:
    "~".join([tag] + ["%s:%s" % (c, v) for c, v in subs if c]) - so
    every "~"-separated part after the tag that starts "x:" is one $x
    instance the loader kept as evidence and never resolved.
    """
    n = 0
    for part in raw.split("~")[1:]:
        if part.startswith("x:"):
            n += 1
    return n


def main(argv=None):
    mod = _loader()
    ap = argparse.ArgumentParser(
        description="6XX $x subdivision census (read-only; the loader's "
                    "own parse and authority maps)")
    ap.add_argument("--source", required=True, choices=mod.SOURCES,
                    help="leader-source ownership routing, same rule as "
                         "the loader (records owned by the other line "
                         "are skipped and counted)")
    ap.add_argument("files", nargs="+", metavar="file.marcxml.xml",
                    help="MARCXML/XML.GZ lease file(s) to census")
    args = ap.parse_args(argv)

    yottadb = _engine_connect(mod)
    rev, dcoll = mod.build_mesh_reverse_map(yottadb)
    qrev, qcoll = mod.build_qual_reverse_map(yottadb)
    rel = yottadb.get(mod.LOAD_GLOBAL, (mod.MESH_FAMILY, "release"))

    adj_cache = {}

    def pair_allowable(dui, qui):
        key = (dui, qui)
        if key not in adj_cache:
            adj_cache[key] = yottadb.get(
                mod.ENTITY_GLOBAL, (mod.MESH_FAMILY, dui, "qual", qui)
            ) is not None
        return adj_cache[key]

    ok = skip_owner = skip_idx = eof_streams = 0
    kinds = {"serial": 0, "work": 0}
    fields = no_a_fields = no_a_x = unres_a_fields = 0
    total_x = allowable = nonallowable = qual_unres = parent_unres = 0
    x_distinct = {}   # comparable (trimmed) $x form -> instance count
    unres_x = {}      # comparable form -> count (qual-unresolved only)
    unres_pairs = {}  # (dui, qui) -> count (nonallowable)
    unres_a = {}      # heading text -> count (fields, $a unresolved)
    for path in args.files:
        with mod._open_stream(path) as f:
            for status, kind, payload in mod.iter_records(f, args.source):
                if status == "eof":
                    eof_streams += 1
                    continue
                if status != "ok":
                    if kind == "idxdel":
                        skip_idx += 1
                    else:
                        skip_owner += 1
                    continue
                ok += 1
                kinds[payload["kind"]] += 1
                fields += len(payload["headings"])
                for raw in payload.get("missing_headings", ()):
                    no_a_fields += 1
                    no_a_x += _x_count_in_evidence(raw)
                for heading, xs in payload["headings"]:
                    dui = mod.resolve_heading(heading, rev)
                    if dui is None:
                        unres_a_fields += 1
                        unres_a[heading] = unres_a.get(heading, 0) + 1
                    if not xs:
                        continue
                    for x in xs:
                        total_x += 1
                        comp = mod.trim_qualifier(x)
                        x_distinct[comp] = x_distinct.get(comp, 0) + 1
                        qui = mod.resolve_qualifier(x, qrev)
                        if dui is None:
                            parent_unres += 1
                        elif qui is None:
                            qual_unres += 1
                            unres_x[comp] = unres_x.get(comp, 0) + 1
                        elif pair_allowable(dui, qui):
                            allowable += 1
                        else:
                            nonallowable += 1
                            unres_pairs[(dui, qui)] = (
                                unres_pairs.get((dui, qui), 0) + 1)

    def top(table, n=12):
        return sorted(table, key=lambda k: (-table[k], str(k)))[:n]

    dui_term = {dui: term for term, dui in rev.items()}
    qui_term = {qui: term for term, qui in qrev.items()}

    print("diag_qual_x: 6XX $x subdivision census (read-only)")
    print("  authority: release=%s descriptors=%d qualifiers=%d "
          "(collisions: descriptor=%d qualifier=%d)"
          % (rel.decode("utf-8") if rel is not None else "MISSING",
             len(rev), len(qrev), len(dcoll), len(qcoll)))
    print("  scanned: %d ok records (serial=%d work=%d; skipped: "
          "ownership=%d idxdel=%d, eof-no-root-close streams=%d)"
          % (ok, kinds["serial"], kinds["work"],
             skip_owner, skip_idx, eof_streams))
    print("  6XX fields: %d with $a (unresolved $a: %d) | no-$a evidence "
          "fields: %d (carrying %d $x the loader never resolves: no DUI, "
          "no leaf possible)"
          % (fields, unres_a_fields, no_a_fields, no_a_x))
    print("  $x: total=%d distinct-comparable=%d"
          % (total_x, len(x_distinct)))
    if total_x:
        resolvable = allowable + nonallowable
        print("  $x resolution: allowable=%d (%.1f%%) nonallowable=%d "
              "(%.2f%% of resolvable) qual-unresolved=%d (%.1f%%) "
              "parent-unresolved=%d"
              % (allowable, 100.0 * allowable / total_x,
                 nonallowable,
                 (100.0 * nonallowable / resolvable) if resolvable else 0.0,
                 qual_unres, 100.0 * qual_unres / total_x, parent_unres))
        print("  cross-check vs loader counters (same-pin full-file pass):"
              " total $x %d == qual-edges + unresolved-sub (the loader's"
              " nonallowable is a SUBSET of qual-edges, never additive);"
              " unresolved-sub == %d (qual) + %d (parent)"
              % (total_x, qual_unres, parent_unres))
    if unres_a:
        print("  unresolved $a headings (top, count):")
        for h in top(unres_a):
            print("    %r: %d" % (h, unres_a[h]))
    if unres_x:
        print("  unresolved $x values (comparable form, top, count):")
        for v in top(unres_x):
            print("    %r: %d" % (v, unres_x[v]))
    if unres_pairs:
        print("  nonallowable (dui,qui) pairs (descriptor + qualifier):")
        for dui, qui in top(unres_pairs):
            print("    %s %r + %s %r: %d"
                  % (dui, dui_term.get(dui, "?"),
                     qui, qui_term.get(qui, "?"), unres_pairs[(dui, qui)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
