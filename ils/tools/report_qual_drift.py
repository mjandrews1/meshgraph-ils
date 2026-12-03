"""report_qual_drift.py - NLM qual-drift report artifact (staff tool,
queue item 4 slice B, Mark's confirmed policy: MAP AND REPORT, BOTH).

Generates the NLM-side document artifact from the live corpus: a
per-source Markdown report of every catalog-vs-thesaurus drift class
the census named, with PER-INSTANCE RECORD EVIDENCE (the 001 catkey),
so NLM can locate and correct its records. Delivery to NLM is Mark's
action; this tool only writes the artifact.

Slice-A close (Dec 3 2026, live counterfactual census) names the
report remainder exactly; this tool re-derives it live:
  * report-only unresolved $a headings (live: 49 instances, typos and
    non-preferred forms) - REPORT-ONLY BY POLICY, never mapped: a
    heading alias would change which node a record attaches to
    (blast radius the qualifier aliases never touch);
  * unresolved $x residue post-map (live: 25 instances - deliberately
    ambiguous forms, glued dirt, and the unmapped truncation class);
  * nonallowable (dui,qui) residue post-map (live: 294 instances,
    led by Suicide Attempted+prevention & control and the
    trends-class) - catalog-vs-thesaurus drift the adjudicated
    exceptions do not cover;
  * parent-unresolved and no-$a evidence fields (small, recorded).

Mirrors diag_qual_x.py's classification EXACTLY (same loader parse
imported from ../load/marc_loader.py, same authority maps, same
alias/exception semantics, same bucket order) but collects instances
with catkeys instead of aggregate counts, and the MAP IS ALWAYS IN
FORCE here: the artifact reports the post-map state - what the gate
fixed (alias-mapped with landing buckets, exception-allowed) and what
it leaves behind (the reportable remainder).

Offline on the files, read-only on the engine: get/subscript_next
only, NO writes - safe to run any time (diag_qual_x contract).

Usage (inside the ils guest):
  env ydb_dist=/usr/local/lib/yottadb/r204 \\
      ydb_gbldir=/var/lib/yottadb/ols/ils.gld \\
      ydb_routines="/usr/local/lib/yottadb/r204 \\
      /usr/local/lib/yottadb/r204/utf8 ." \\
      /opt/meshgraph-ils/.venv/bin/python \\
      /opt/meshgraph-ils/ils/tools/report_qual_drift.py \\
      --source catline --pin <meshgraph-ils sha> \\
      --out /var/lib/ils/reports/qual_drift_catline_2026-12.md \\
      /var/lib/ils/data/marc/catplusbase1of4.2026.marcxml.xml [...]

--pin is provenance honesty: the tool cannot know the guest checkout's
sha, so the run passes it and the artifact carries it.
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
    contract, unchanged (diag_qual_x pattern).
    """
    return mod.ensure_ydb_env()


def _x_count_in_evidence(raw):
    """$x instances inside a missing-heading evidence string (the
    loader's own construction; diag_qual_x helper, mirrored)."""
    n = 0
    for part in raw.split("~")[1:]:
        if part.startswith("x:"):
            n += 1
    return n


def collect(mod, yottadb, args):
    """One pass over the files: every $x instance bucketed exactly as
    diag_qual_x --with-map does (map in force), but per-instance
    evidence (catkeys) collected for the reportable classes."""
    rev, dcoll = mod.build_mesh_reverse_map(yottadb)
    qrev, qcoll = mod.build_qual_reverse_map(yottadb)
    rel = yottadb.get(mod.LOAD_GLOBAL, (mod.MESH_FAMILY, "release"))
    dui_term = {dui: term for term, dui in rev.items()}
    qui_term = {qui: term for term, qui in qrev.items()}

    aliases, exceptions, map_warn = mod.load_qual_alias(
        args.qual_alias, yottadb, qrev)
    map_rev = "?"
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

    rep = {
        "source": args.source,
        "pin": args.pin,
        "files": [],
        "release": rel.decode("utf-8") if rel is not None else "MISSING",
        "descriptors": len(rev),
        "qualifiers": len(qrev),
        "d_collisions": len(dcoll),
        "q_collisions": len(qcoll),
        "map_rev": map_rev,
        "map_aliases": dict(aliases),
        "map_exceptions": {k: v for k, v in exceptions.items()},
        "map_warnings": list(map_warn),
        "dui_term": dui_term,
        "qui_term": qui_term,
        "ok": 0, "kinds": {"serial": 0, "work": 0},
        "skip_owner": 0, "skip_idx": 0, "eof_streams": 0,
        "fields": 0, "no_a_fields": 0, "no_a_x": 0, "unres_a_fields": 0,
        "total_x": 0,
        "allowable": 0, "exception_allowed": 0, "nonallowable": 0,
        "qual_unres": 0, "parent_unres": 0,
        "would_alias": 0,
        "wa_allowable": 0, "wa_exception": 0, "wa_nonallowable": 0,
        "wa_parent": 0, "would_exception": 0,
        "alias_used": {},     # comparable form -> {"raw": first raw, "count": n,
                              #   "land": {"allowable|exception|nonallowable|parent": n},
                              #   "cids": [catkey, ...]}
        "exception_used": {},  # (dui, qui) -> {"count": n, "cids": [first 3]}
        "unres_a": {},        # heading -> {"count": n, "cids": [all]}
        "unres_x": {},        # comparable form -> {"raw": first raw, "count": n, "cids": [all]}
        "unres_pairs": {},    # (dui, qui) -> {"count": n, "cids": [all]}
        "parent_inst": {},    # (heading, raw x) -> {"count": n, "cids": [all]}
        "no_a_inst": [],      # (cid, raw evidence)
    }

    def bump(d, key, cid, sub, cap=None):
        ent = d.setdefault(key, {"count": 0, "cids": []})
        ent["count"] += 1
        if cap is None or len(ent["cids"]) < cap:
            if cid not in ent["cids"]:
                ent["cids"].append(cid)
        if sub is not None and "raw" not in ent:
            ent["raw"] = sub

    for path in args.files:
        rep["files"].append((path, os.path.getsize(path)
                             if os.path.exists(path) else -1))
        with mod._open_stream(path) as f:
            for status, kind, payload in mod.iter_records(f, args.source):
                if status == "eof":
                    rep["eof_streams"] += 1
                    continue
                if status != "ok":
                    if kind == "idxdel":
                        rep["skip_idx"] += 1
                    else:
                        rep["skip_owner"] += 1
                    continue
                rep["ok"] += 1
                rep["kinds"][payload["kind"]] += 1
                rep["fields"] += len(payload["headings"])
                cid = payload["cid"]
                for raw in payload.get("missing_headings", ()):
                    rep["no_a_fields"] += 1
                    rep["no_a_x"] += _x_count_in_evidence(raw)
                    rep["no_a_inst"].append((cid, raw))
                for heading, xs in payload["headings"]:
                    dui = mod.resolve_heading(heading, rev)
                    if dui is None:
                        rep["unres_a_fields"] += 1
                        bump(rep["unres_a"], heading, cid, None)
                    if not xs:
                        continue
                    for x in xs:
                        rep["total_x"] += 1
                        comp = mod.trim_qualifier(x)
                        qui = mod.resolve_qualifier(x, qrev)
                        alias_mapped = False
                        if qui is None and aliases:
                            target = aliases.get(comp)
                            if target is not None:
                                q2 = qrev.get(target)
                                if q2 is not None:
                                    qui = q2
                                    alias_mapped = True
                                    rep["would_alias"] += 1
                                    bump(rep["alias_used"], comp, cid, x)
                        if dui is None:
                            rep["parent_unres"] += 1
                            if alias_mapped:
                                rep["wa_parent"] += 1
                                ent = rep["alias_used"][comp]
                                ent["land"] = ent.get("land", {})
                                ent["land"]["parent"] = (
                                    ent["land"].get("parent", 0) + 1)
                            bump(rep["parent_inst"],
                                 (heading, x), cid, None)
                        elif qui is None:
                            rep["qual_unres"] += 1
                            bump(rep["unres_x"], comp, cid, x)
                        elif pair_allowable(dui, qui):
                            rep["allowable"] += 1
                            if alias_mapped:
                                rep["wa_allowable"] += 1
                                ent = rep["alias_used"][comp]
                                ent["land"] = ent.get("land", {})
                                ent["land"]["allowable"] = (
                                    ent["land"].get("allowable", 0) + 1)
                        elif exceptions and (dui, qui) in exceptions:
                            rep["exception_allowed"] += 1
                            bump(rep["exception_used"], (dui, qui),
                                 cid, None, cap=3)
                            if alias_mapped:
                                rep["wa_exception"] += 1
                                ent = rep["alias_used"][comp]
                                ent["land"] = ent.get("land", {})
                                ent["land"]["exception"] = (
                                    ent["land"].get("exception", 0) + 1)
                            else:
                                rep["would_exception"] += 1
                        else:
                            rep["nonallowable"] += 1
                            if alias_mapped:
                                rep["wa_nonallowable"] += 1
                                ent = rep["alias_used"][comp]
                                ent["land"] = ent.get("land", {})
                                ent["land"]["nonallowable"] = (
                                    ent["land"].get("nonallowable", 0) + 1)
                            bump(rep["unres_pairs"], (dui, qui),
                                 cid, None)
    return rep


def _sorted_by_count(d):
    return sorted(d, key=lambda k: (-d[k]["count"], str(k)))


def _esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def render(mod, rep):
    """rep dict -> Markdown artifact text (the NLM deliverable)."""
    out = []
    a = out.append
    a("# NLM catalog MeSH-qualifier drift report (MeshGraph-ILS)")
    a("")
    a("Generated: %s UTC" % rep["asof"])
    a("Tool: ils/tools/report_qual_drift.py (read-only; repo pin: %s)"
      % rep["pin"])
    a("Source: **%s** (NLM lease MARCXML, leader-source ownership rule "
      "as the loader)" % rep["source"])
    for path, size in rep["files"]:
        a("File scanned: `%s` (%s bytes)" % (path, size))
    a("")
    a("## Authority in force")
    a("")
    a("MeSH release **%s** - descriptors: %d (collisions: %d); "
      "qualifiers: %d (collisions: %d)."
      % (rep["release"], rep["descriptors"], rep["d_collisions"],
         rep["qualifiers"], rep["q_collisions"]))
    a("Alias/exception map rev **%s**: %d qualifier form aliases, "
      "%d allowability exceptions in force (loader-validated against "
      "the live authority; %d warned+excluded)."
      % (rep["map_rev"], len(rep["map_aliases"]),
         len(rep["map_exceptions"]), len(rep["map_warnings"])))
    for w in rep["map_warnings"]:
        a("")
        a("> WARNING (map entry excluded): %s" % w)
    a("")
    a("## Method")
    a("")
    a("Read-only re-derivation of every 6XX ind2=2 subdivision ($x) "
      "resolution the loader applies, using the loader's own parse and "
      "the MeSH 2026 authority (descriptor reverse map exact-cased, "
      "qualifier reverse map lowercased, AllowableQualifiersList "
      "adjacency). The alias/exception map is IN FORCE for this report: "
      "the gate is what future loads resolve with (existing records keep "
      "exactly what they loaded; nothing was repaired, nothing dropped "
      "- every record below is kept, named, and NLM's to correct).")
    a("")
    a("## Summary (%d ok records scanned; skipped: ownership=%d "
      "idxdel=%d; eof-no-root-close streams=%d)"
      % (rep["ok"], rep["skip_owner"], rep["skip_idx"], rep["eof_streams"]))
    a("")
    a("| bucket | instances |")
    a("|---|---|")
    a("| 6XX fields with $a | %d |" % rep["fields"])
    a("| $x total | %d |" % rep["total_x"])
    a("| allowable | %d |" % rep["allowable"])
    a("| exception-allowed (map adjudication) | %d |"
      % rep["exception_allowed"])
    a("| alias-mapped (map resolution) | %d |" % rep["would_alias"])
    a("| nonallowable (post-map drift residue) | %d |" % rep["nonallowable"])
    a("| qual-unresolved (post-map) | %d |" % rep["qual_unres"])
    a("| parent-unresolved | %d |" % rep["parent_unres"])
    a("| unresolved $a fields (report-only) | %d |" % rep["unres_a_fields"])
    a("| no-$a 6XX evidence fields | %d (carrying %d $x) |"
      % (rep["no_a_fields"], rep["no_a_x"]))
    a("")
    if rep["would_alias"]:
        a("Alias-mapped landings: allowable=%d exception=%d "
          "nonallowable=%d parent-unresolved=%d (the map resolves FORMS, "
          "never allowability - a mapped form still lands in the drift "
          "residue when its pair is nonadjacent and unexcepted)."
          % (rep["wa_allowable"], rep["wa_exception"],
             rep["wa_nonallowable"], rep["wa_parent"]))
        a("")
    a("## Adjudicated resolutions in force")
    a("")
    a("### Qualifier form aliases (%d)" % len(rep["map_aliases"]))
    a("")
    a("| $x form (comparable) | resolves to | live instances | landing | "
      "sample catkeys (001) |")
    a("|---|---|---|---|---|")
    for form in sorted(rep["map_aliases"]):
        target = rep["map_aliases"][form]
        used = rep["alias_used"].get(form)
        n = used["count"] if used else 0
        land = used.get("land", {}) if used else {}
        land_s = ", ".join("%s=%d" % (k, land[k])
                           for k in sorted(land)) if land else "-"
        cids = ", ".join(used["cids"][:3]) if used else "-"
        a("| %s | %s | %d | %s | %s |"
          % (_esc(form), _esc(target), n, land_s, cids))
    a("")
    a("### Allowability exceptions (%d)" % len(rep["map_exceptions"]))
    a("")
    a("| dui | descriptor | qui | qualifier | live instances | "
      "sample catkeys (001) | adjudication |")
    a("|---|---|---|---|---|---|---|")
    for dui, qui in sorted(rep["map_exceptions"]):
        used = rep["exception_used"].get((dui, qui))
        n = used["count"] if used else 0
        cids = ", ".join(used["cids"][:3]) if used else "-"
        a("| %s | %s | %s | %s | %d | %s | %s |"
          % (dui, _esc(rep["dui_term"].get(dui, "?")), qui,
             _esc(rep["qui_term"].get(qui, "?")), n, cids,
             _esc(rep["map_exceptions"][(dui, qui)])))
    a("")
    a("## Report-only: unresolved $a headings (%d instances over %d "
      "forms)" % (sum(e["count"] for e in rep["unres_a"].values()),
                  len(rep["unres_a"])))
    a("")
    a("REPORT-ONLY BY POLICY, never mapped: a heading alias would "
      "change which descriptor node a record attaches to. Corrections "
      "are NLM's action.")
    a("")
    if rep["unres_a"]:
        a("| $a heading (as typed) | instances | catkeys (001) |")
        a("|---|---|---|")
        for h in _sorted_by_count(rep["unres_a"]):
            e = rep["unres_a"][h]
            a("| %s | %d | %s |"
              % (_esc(h), e["count"], ", ".join(e["cids"])))
        a("")
    a("## Report-only: unresolved $x residue post-map (%d instances "
      "over %d forms)"
      % (sum(e["count"] for e in rep["unres_x"].values()), len(rep["unres_x"])))
    a("")
    if rep["unres_x"]:
        a("| $x form (comparable) | raw sample | instances | catkeys (001) |")
        a("|---|---|---|---|")
        for form in _sorted_by_count(rep["unres_x"]):
            e = rep["unres_x"][form]
            a("| %s | %s | %d | %s |"
              % (_esc(form), _esc(e.get("raw", "")), e["count"],
                 ", ".join(e["cids"])))
        a("")
    a("## Nonallowable (dui,qui) residue post-map (%d instances over "
      "%d pairs)"
      % (sum(e["count"] for e in rep["unres_pairs"].values()),
         len(rep["unres_pairs"])))
    a("")
    a("Both $a and $x resolve, but the pair is absent from the "
      "descriptor's AllowableQualifiersList and outside the adjudicated "
      "exceptions: catalog-vs-thesaurus drift, kept as loaded and named "
      "here.")
    a("")
    if rep["unres_pairs"]:
        a("| dui | descriptor | qui | qualifier | instances | "
          "catkeys (001) |")
        a("|---|---|---|---|---|---|")
        for dui, qui in _sorted_by_count(rep["unres_pairs"]):
            e = rep["unres_pairs"][(dui, qui)]
            a("| %s | %s | %s | %s | %d | %s |"
              % (dui, _esc(rep["dui_term"].get(dui, "?")), qui,
                 _esc(rep["qui_term"].get(qui, "?")), e["count"],
                 ", ".join(e["cids"])))
        a("")
    a("## Parent-unresolved $x (%d instances)"
      % sum(e["count"] for e in rep["parent_inst"].values()))
    a("")
    a("The field's own $a does not resolve, so no pair check is "
      "possible; the $x is kept as evidence with its heading.")
    a("")
    if rep["parent_inst"]:
        a("| $a heading | $x (raw) | instances | catkeys (001) |")
        a("|---|---|---|---|")
        for h, x in _sorted_by_count(rep["parent_inst"]):
            e = rep["parent_inst"][(h, x)]
            a("| %s | %s | %d | %s |"
              % (_esc(h), _esc(x), e["count"], ", ".join(e["cids"])))
        a("")
    a("## No-$a 6XX evidence fields (%d)" % len(rep["no_a_inst"]))
    a("")
    a("6XX ind2=2 fields with no $a (the preceding heading subdivided "
      "again without restating it, a live corpus fact): no DUI, no "
      "edge possible; kept as typed evidence.")
    a("")
    if rep["no_a_inst"]:
        a("| catkey (001) | raw field evidence |")
        a("|---|---|")
        for cid, raw in rep["no_a_inst"]:
            a("| %s | %s |" % (cid, _esc(raw)))
        a("")
    a("---")
    a("")
    a("End of report. Generated by MeshGraph-ILS (staff tool, "
      "read-only); records are kept as loaded - kept, never dropped, "
      "never silently repaired.")
    return "\n".join(out) + "\n"


def main(argv=None):
    mod = _loader()
    ap = argparse.ArgumentParser(
        description="NLM qual-drift report artifact (read-only, map in "
                    "force; per-instance catkey evidence)")
    ap.add_argument("--source", required=True, choices=mod.SOURCES,
                    help="leader-source ownership routing, same rule "
                         "as the loader")
    ap.add_argument("--out", required=True,
                    help="output Markdown artifact path")
    ap.add_argument("--pin", default="unpinned",
                    help="meshgraph-ils sha the run executes at "
                         "(provenance honesty; the tool cannot read the "
                         "guest checkout)")
    ap.add_argument("--asof", default=None,
                    help="generated-asof stamp override (default: now UTC)")
    ap.add_argument("--qual-alias", default=mod.QUAL_ALIAS_PATH,
                    help="map path (default: the loader's qual_alias.json)")
    ap.add_argument("files", nargs="+", metavar="file.marcxml.xml",
                    help="MARCXML/XML.GZ lease file(s) to report on")
    args = ap.parse_args(argv)

    yottadb = _engine_connect(mod)
    rep = collect(mod, yottadb, args)
    import time
    rep["asof"] = args.asof or time.strftime(
        "%Y-%m-%d %H:%M:%S", time.gmtime())

    text = render(mod, rep)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)

    print("report_qual_drift: NLM qual-drift report (read-only, map in force)")
    print("  authority: release=%s descriptors=%d qualifiers=%d "
          "(collisions: descriptor=%d qualifier=%d)"
          % (rep["release"], rep["descriptors"], rep["qualifiers"],
             rep["d_collisions"], rep["q_collisions"]))
    print("  map: rev=%s aliases=%d exceptions=%d (%d warned+excluded)"
          % (rep["map_rev"], len(rep["map_aliases"]),
             len(rep["map_exceptions"]), len(rep["map_warnings"])))
    print("  scanned: %d ok records (serial=%d work=%d; skipped: "
          "ownership=%d idxdel=%d, eof-no-root-close streams=%d)"
          % (rep["ok"], rep["kinds"]["serial"], rep["kinds"]["work"],
             rep["skip_owner"], rep["skip_idx"], rep["eof_streams"]))
    print("  $x: total=%d POST-MAP: allowable=%d exception-allowed=%d "
          "nonallowable=%d qual-unresolved=%d parent-unresolved=%d"
          % (rep["total_x"], rep["allowable"], rep["exception_allowed"],
             rep["nonallowable"], rep["qual_unres"], rep["parent_unres"]))
    print("  map resolutions: alias-mapped=%d (allowable=%d "
          "exception=%d nonallowable=%d parent=%d) exception-allowed=%d"
          % (rep["would_alias"], rep["wa_allowable"], rep["wa_exception"],
             rep["wa_nonallowable"], rep["wa_parent"],
             rep["exception_allowed"]))
    print("  report-only: unresolved-$a fields=%d (%d forms) "
          "qual-unresolved=%d (%d forms) nonallowable=%d (%d pairs)"
          % (rep["unres_a_fields"], len(rep["unres_a"]),
             rep["qual_unres"], len(rep["unres_x"]),
             rep["nonallowable"], len(rep["unres_pairs"])))
    print("  artifact: %s (%d bytes)" % (args.out, len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
