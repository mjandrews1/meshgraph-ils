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

--with-map COUNTERFACTUAL (queue item 4, Dec 3 2026): with the flag,
the census additionally loads the loader's validated alias/exception
map (load_qual_alias, ../load/qual_alias.json by default, --qual-alias
to override) and re-derives every $x as a FUTURE load will resolve it:
alias hits and adjudicated exceptions are moved into the allowed class
and reported as would-counters (would-alias-mapped, would-exception-
allowed) so the pre-map census (already recorded at this pin) and the
post-map state are both visible in one run. WITHOUT the flag the
output is byte-identical to the pre-map census - the map is never
silently in force here. The residue lists (unresolved forms,
nonallowable pairs) are POST-map under the flag: what the gate leaves
behind is the reportable remainder (slice B).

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
    ap.add_argument("--with-map", action="store_true",
                    help="counterfactual: re-derive as a FUTURE load "
                         "resolves (alias/exception map in force); "
                         "default off = the recorded pre-map census, "
                         "byte-identical output")
    ap.add_argument("--qual-alias", default=mod.QUAL_ALIAS_PATH,
                    help="map path under --with-map (default: the "
                         "loader's qual_alias.json)")
    ap.add_argument("files", nargs="+", metavar="file.marcxml.xml",
                    help="MARCXML/XML.GZ lease file(s) to census")
    args = ap.parse_args(argv)

    yottadb = _engine_connect(mod)
    rev, dcoll = mod.build_mesh_reverse_map(yottadb)
    qrev, qcoll = mod.build_qual_reverse_map(yottadb)
    rel = yottadb.get(mod.LOAD_GLOBAL, (mod.MESH_FAMILY, "release"))

    aliases, exceptions, map_warn = {}, {}, []
    map_rev = None
    if args.with_map:
        aliases, exceptions, map_warn = mod.load_qual_alias(
            args.qual_alias, yottadb, qrev)
        if os.path.exists(args.qual_alias):
            import json
            with open(args.qual_alias, "r", encoding="utf-8") as f:
                map_rev = json.load(f).get("map_rev", "?")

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
    # with-map would-counters (all zero without the flag)
    would_alias = wa_allowable = wa_nonallowable = 0
    wa_parent = wa_exception = would_exception = exception_allowed = 0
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
                        alias_mapped = False
                        if qui is None and aliases:
                            target = aliases.get(comp)
                            if target is not None:
                                q2 = qrev.get(target)
                                if q2 is not None:
                                    qui = q2
                                    alias_mapped = True
                                    would_alias += 1
                        if dui is None:
                            parent_unres += 1
                            if alias_mapped:
                                wa_parent += 1
                        elif qui is None:
                            qual_unres += 1
                            unres_x[comp] = unres_x.get(comp, 0) + 1
                        elif pair_allowable(dui, qui):
                            allowable += 1
                            if alias_mapped:
                                wa_allowable += 1
                        elif exceptions and (dui, qui) in exceptions:
                            # adjudicated catalog practice (queue item 4):
                            # post-map this is the allowed class
                            exception_allowed += 1
                            if alias_mapped:
                                wa_exception += 1
                            else:
                                would_exception += 1
                        else:
                            nonallowable += 1
                            if alias_mapped:
                                wa_nonallowable += 1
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
    for w in map_warn:
        print("  WARNING: %s" % w)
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
        if args.with_map:
            resolvable = allowable + exception_allowed + nonallowable
            print("  with map: rev=%s aliases=%d exceptions=%d "
                  "(loader-validated; %d warned+excluded)"
                  % (map_rev, len(aliases), len(exceptions),
                     len(map_warn)))
            print("  with map: would-alias-mapped=%d (allowable=%d "
                  "exception=%d nonallowable=%d parent-unresolved=%d) "
                  "would-exception-allowed=%d"
                  % (would_alias, wa_allowable, wa_exception,
                     wa_nonallowable, wa_parent, would_exception))
            print("  with map: POST-MAP buckets: allowable=%d "
                  "exception-allowed=%d nonallowable=%d "
                  "qual-unresolved=%d parent-unresolved=%d "
                  "(resolvable=%d, %.2f%% of it drift)"
                  % (allowable, exception_allowed, nonallowable,
                     qual_unres, parent_unres, resolvable,
                     (100.0 * nonallowable / resolvable)
                     if resolvable else 0.0))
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
