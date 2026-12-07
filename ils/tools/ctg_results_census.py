#!/usr/bin/env python3
r"""ctg_results_census.py - resultsSection/protocolSection structure
census off the staged CT.gov v2 bulk zip (queue item 16, pre-loader
probe; the rxn_stype precedent: read-only, stdlib-only, streams staged
zip members, printed-not-assumed).

WHY THIS PROBE EXISTS (the Dec 7 rulings): Mark ruled resultsSection
-> GLOBALS LEAVES (not staging-side). The loader's leaf shape must be
MEASURED, not guessed off probe 1's single hasResults=False sample.
This census measures, off every byte of the 81,337 hasResults=True
payloads and all 615,006 records:

  * RESULTS MODULE CENSUS - every distinct resultsSection key, per key:
    record count, top-level type (list/dict/scalar), instance count
    (list elements, else 1), serialized compact-JSON size stats (total,
    avg, max + the NCT id holding the max), max nesting depth, and the
    >64k/>256k/>1m size buckets (the YDB MAX_STRLEN 1,048,576 value
    ceiling is the loader's hard bound: any instance over it forces a
    split design; measured here, decided before authoring).
  * PROTO MODULE CENSUS - the same per-key stats for all
    protocolSection keys (the module-serialize contract covers both
    sections uniformly; the Dec 7 probe-1 module list is the
    expectation: identificationModule, statusModule,
    sponsorCollaboratorsModule, oversightModule, descriptionModule,
    conditionsModule, designModule, armsInterventionsModule,
    outcomesModule, eligibilityModule, contactsLocationsModule,
    referencesModule).
  * LEAF-COUNT PREDICTION - per-record module-instance totals
    (proto+results) so the baseline load's write set is sized BEFORE
    the run: nodes, attr leaves, proto+results instance leaves, browse
    tagged+ancestor leaves (reconciled against the probe-2 measured
    counts: c_D=848,517 c_C=7,411 i_D=371,228 i_C=108,470 anc_D=
    3,595,036; the C-side ancestor total was never counted - measured
    here for the first time).
  * ATTRIBUTE-SHAPE CENSUS for the canonical attribute set:
    briefTitle/officialTitle presence (fallback order),
    overallStatus values, phases values, studyType, startDateStruct /
    primaryCompletionDateStruct (year,month,day) presence combos (the
    canonicalizer's input shape), miscInfoModule.versionHolder
    distinct-value census (the per-record as-of watermark),
    conditionsModule.conditions string counts, armsInterventionsModule
    .interventions object counts + key combos, and
    identificationModule.secondaryIdInfos presence + type census (the
    cross-registry EU-CT linking-record input, the two-leg design).
  * SAMPLE DUMPS (--samples-dir, default ./ctg_samples): ONE full
    pretty-printed JSON sample per distinct module key, both sections,
    bounded by the module set (~12 proto + the results key set), so
    loader authoring reads real inner shapes, not guesses.

Fixture honesty (the supp_sample.xml precedent): the corpus here is
the REAL staged zip; the sandbox rehearsal runs the same code over a
SYNTHETIC zip with the same member layout (one JSON per shard-dir
member). The real-byte gate is Mark's live run on the guest venv.

Usage (guest, venv python, the zip staged at the loader default):
  /opt/meshgraph-ils/.venv/bin/python ils/probes/ctg_results_census.py
  /opt/meshgraph-ils/.venv/bin/python ils/probes/ctg_results_census.py \
      --zip-file /var/lib/ils/data/ctgov/ctg-studies.json.zip --max 5000
"""
import argparse
import json
import os
import sys
import time
import zipfile

DEFAULT_ZIP = "/var/lib/ils/data/ctgov/ctg-studies.json.zip"
YDB_MAX_STRLEN = 1048576  # YottaDB r2.x value ceiling; the split question


def _bump(d, key):
    d[key] = d.get(key, 0) + 1


def _depth(v):
    """Max nesting depth of a JSON value (scalars = 0)."""
    if isinstance(v, dict):
        return 1 + max([_depth(x) for x in v.values()] or [0])
    if isinstance(v, list):
        return 1 + max([_depth(x) for x in v] or [0])
    return 0


class ModuleCensus:
    """Per-module-key stats for one section (proto or results)."""

    def __init__(self):
        self.records = {}   # key -> records carrying it
        self.types = {}     # key -> {type: n} of the top-level value
        self.instances = {}  # key -> instance count total
        self.bytes_total = {}  # key -> serialized bytes total
        self.size_max = {}  # key -> (size, nctid)
        self.depth_max = {}  # key -> depth
        self.over64k = {}
        self.over256k = {}
        self.over1m = {}
        self.samples = {}   # key -> sample value (first occurrence)

    def observe(self, key, val, nctid):
        _bump(self.records, key)
        t = type(val).__name__
        _bump(self.types.setdefault(key, {}), t)
        insts = val if isinstance(val, list) else [val]
        for inst in insts:
            _bump(self.instances, key)
            s = json.dumps(inst, ensure_ascii=False,
                           separators=(",", ":"))
            n = len(s.encode("utf-8"))
            self.bytes_total[key] = self.bytes_total.get(key, 0) + n
            if key not in self.size_max or n > self.size_max[key][0]:
                self.size_max[key] = (n, nctid)
            d = _depth(inst)
            self.depth_max[key] = max(self.depth_max.get(key, 0), d)
            if n > 65536:
                _bump(self.over64k, key)
            if n > 262144:
                _bump(self.over256k, key)
            if n > YDB_MAX_STRLEN:
                _bump(self.over1m, key)
        if key not in self.samples:
            self.samples[key] = val

    def report(self, title, fh):
        keys = sorted(self.records)
        fh.write("  %s modules: %d distinct keys\n" % (title, len(keys)))
        inst_total = 0
        for k in keys:
            inst_total += self.instances[k]
            tcounts = " ".join("%s=%d" % kv
                               for kv in sorted(self.types[k].items()))
            mx, mx_nct = self.size_max[k]
            avg = self.bytes_total[k] // max(1, self.instances[k])
            fh.write(
                "    %-26s records=%-8d insts=%-9d types=%-22s "
                "avgB=%-8d maxB=%d (%s) depth<=%d over64k=%d over256k=%d"
                " over1m=%d\n"
                % (k, self.records[k], self.instances[k], tcounts, avg,
                   mx, mx_nct, self.depth_max[k], self.over64k.get(k, 0),
                   self.over256k.get(k, 0), self.over1m.get(k, 0)))
        fh.write("  %s instances total (the serialize-shape leaf count): "
                 "%d\n" % (title, inst_total))
        return inst_total


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="CT.gov resultsSection/protocol structure census "
                    "(item 16 pre-loader probe, read-only)")
    ap.add_argument("--zip-file", default=DEFAULT_ZIP,
                    help="the staged CT.gov bulk json zip (default: the "
                    "ctgov loader default path)")
    ap.add_argument("--samples-dir", default="ctg_samples",
                    help="one pretty JSON sample per distinct module key "
                    "(default ./ctg_samples; use '' to disable)")
    ap.add_argument("--max", type=int, default=0,
                    help="smoke: only the first N members; 0 = all")
    args = ap.parse_args(argv)

    if not os.path.exists(args.zip_file):
        raise SystemExit("staged zip not found: %s" % args.zip_file)
    zf = zipfile.ZipFile(args.zip_file)
    names = zf.namelist()

    entries = json_entries = odd_entries = 0
    parse_fail = 0
    parse_fail_example = ""
    has_true = has_false = 0
    flag_true_no_section = 0
    flag_false_with_section = 0
    proto_census = ModuleCensus()
    results_census = ModuleCensus()
    derived_keys = {}
    # attribute-shape censuses
    brief_present = brief_empty = 0
    official_fallback = both_empty = 0
    overall_status = {}
    phases = {}
    study_types = {}
    start_shapes = {}
    pcomp_shapes = {}
    version_holders = {}
    cond_records = 0
    cond_strings = 0
    cond_max = 0
    cond_empty = 0
    interv_records = 0
    interv_objects = 0
    interv_max = 0
    interv_keysets = {}
    secid_records = 0
    secid_entries = 0
    secid_types = {}
    no_ident = 0
    per_record_inst_max = 0
    per_record_inst_max_nct = ""
    # browse reconcile (probe-2 expectations)
    br = {"c_D": 0, "c_C": 0, "c_anc_D": 0, "c_anc_C": 0, "c_anc_other": 0,
          "i_D": 0, "i_C": 0, "i_anc_D": 0, "i_anc_C": 0,
          "i_anc_other": 0, "c_bad": 0, "i_bad": 0}

    t0 = time.perf_counter()
    for name in names:
        if name.endswith("/"):
            continue
        entries += 1
        if not name.endswith(".json"):
            odd_entries += 1
            continue
        json_entries += 1
        try:
            rec = json.loads(zf.read(name).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            parse_fail += 1
            parse_fail_example = parse_fail_example or "%s: %s" % (name,
                                                                   exc)
            continue
        ps = rec.get("protocolSection")
        if not isinstance(ps, dict):
            no_ident += 1
            ps = {}
        ident = ps.get("identificationModule") or {}
        nct = ident.get("nctId", "")
        bt = ident.get("briefTitle") or ""
        ot = ident.get("officialTitle") or ""
        if bt:
            brief_present += 1
        else:
            brief_empty += 1
            if ot:
                official_fallback += 1
            else:
                both_empty += 1
        # --- protocol module census ---
        for k, v in ps.items():
            proto_census.observe(k, v, nct)
        # --- status/design attribute shapes ---
        sm = ps.get("statusModule") or {}
        _bump(overall_status, sm.get("overallStatus", "") or "(empty)")
        sds = sm.get("startDateStruct") or {}
        _bump(start_shapes, (bool(sds.get("year")), bool(sds.get("month")),
                             bool(sds.get("day"))))
        pcs = sm.get("primaryCompletionDateStruct") or {}
        _bump(pcomp_shapes, (bool(pcs.get("year")), bool(pcs.get("month")),
                             bool(pcs.get("day"))))
        dm = ps.get("designModule") or {}
        _bump(study_types, dm.get("studyType", "") or "(empty)")
        for ph in dm.get("phases") or []:
            _bump(phases, ph)
        # --- conditions ---
        cm = ps.get("conditionsModule") or {}
        conds = cm.get("conditions") or []
        if conds:
            cond_records += 1
            cond_strings += len(conds)
            cond_max = max(cond_max, len(conds))
            cond_empty += sum(1 for c in conds if not c)
        # --- interventions ---
        am = ps.get("armsInterventionsModule") or {}
        intervs = am.get("interventions") or []
        if intervs:
            interv_records += 1
            interv_objects += len(intervs)
            interv_max = max(interv_max, len(intervs))
            for iv in intervs:
                ks = ",".join(sorted(iv.keys())) if isinstance(iv,
                                                                dict) \
                    else type(iv).__name__
                _bump(interv_keysets, ks)
        # --- secondaryIdInfos (the EU-CT linking input) ---
        sid = ident.get("secondaryIdInfos") or []
        if sid:
            secid_records += 1
            secid_entries += len(sid)
            for s in sid:
                _bump(secid_types,
                      s.get("type", "") or "(empty)"
                      if isinstance(s, dict) else type(s).__name__)
        # --- derivedSection: versionHolder + browse reconcile ---
        ds = rec.get("derivedSection") or {}
        for k in ds:
            _bump(derived_keys, k)
        for k, v in ds.items():
            if k == "miscInfoModule":
                vh = (v or {}).get("versionHolder", "") or "(empty)"
                _bump(version_holders, vh)
        for mkey, tag in (("conditionBrowseModule", "c"),
                          ("interventionBrowseModule", "i")):
            bm = ds.get(mkey) or {}
            for m in bm.get("meshes") or []:
                mid = m.get("id", "") or ""
                if mid.startswith("D"):
                    br[tag + "_D"] += 1
                elif mid.startswith("C"):
                    br[tag + "_C"] += 1
                else:
                    br[tag + "_bad"] += 1
            for a in bm.get("ancestors") or []:
                aid = a.get("id", "") or ""
                if aid.startswith("D"):
                    br[tag + "_anc_D"] += 1
                elif aid.startswith("C"):
                    br[tag + "_anc_C"] += 1
                else:
                    br[tag + "_anc_other"] += 1
        # --- hasResults / resultsSection agreement ---
        hr = rec.get("hasResults")
        rs = rec.get("resultsSection")
        if hr is True:
            has_true += 1
        else:
            has_false += 1
        if hr is True and rs is None:
            flag_true_no_section += 1
        if hr is not True and rs is not None:
            flag_false_with_section += 1
        if rs is not None and not isinstance(rs, dict):
            parse_fail += 1
            parse_fail_example = (parse_fail_example
                                  or "%s: resultsSection is %s"
                                  % (name, type(rs).__name__))
            rs = None
        if rs is not None:
            per_inst = 0
            for k, v in rs.items():
                results_census.observe(k, v, nct)
                per_inst += (len(v) if isinstance(v, list) else 1)
            proto_inst = sum(len(v) if isinstance(v, list) else 1
                             for v in ps.values())
            if per_inst + proto_inst > per_record_inst_max:
                per_record_inst_max = per_inst + proto_inst
                per_record_inst_max_nct = nct
        if args.max and json_entries >= args.max:
            break
        if json_entries % 100000 == 0:
            print("  ... %d members, %.0f/s, %.1fs elapsed"
                  % (json_entries,
                     json_entries / (time.perf_counter() - t0),
                     time.perf_counter() - t0), flush=True)
    elapsed = time.perf_counter() - t0

    # --- sample dumps ---
    if args.samples_dir:
        try:
            os.makedirs(args.samples_dir, exist_ok=True)
            for census, prefix in ((proto_census, "proto"),
                                   (results_census, "results")):
                for k, v in census.samples.items():
                    p = os.path.join(args.samples_dir,
                                     "%s_%s.json" % (prefix, k))
                    with open(p, "w", encoding="utf-8") as fh:
                        json.dump(v, fh, ensure_ascii=False, indent=1)
        except OSError as exc:
            print("WARNING: sample dump failed (%s); census continues"
                  % exc)

    print("CT.gov census source=%s" % args.zip_file)
    print("  entries=%d json=%d odd=%d parse-fail=%d%s "
          "(members=%d total)"
          % (entries, json_entries, odd_entries, parse_fail,
             " e.g. %s" % parse_fail_example if parse_fail_example
             else "", len(names)))
    print("  hasResults: true=%d false=%d | true-without-section=%d "
          "false-with-section=%d (probe-1 measured 0/0; any drift "
          "here is new)"
          % (has_true, has_false, flag_true_no_section,
             flag_false_with_section))
    print("  identification: no-protocolSection=%d briefTitle "
          "present=%d empty=%d (official-fallback=%d both-empty=%d)"
          % (no_ident, brief_present, brief_empty, official_fallback,
             both_empty))
    p_inst = proto_census.report("protocolSection", sys.stdout)
    r_inst = results_census.report("resultsSection", sys.stdout)
    print("  per-record module-instance max: %d (%s)"
          % (per_record_inst_max, per_record_inst_max_nct or "-"))
    print("  derivedSection keys: %s"
          % " ".join("%s=%d" % kv for kv in sorted(derived_keys.items())))
    vh_top = sorted(version_holders.items(),
                    key=lambda kv: (-kv[1], kv[0]))[:6]
    print("  versionHolder census: %d distinct, top: %s"
          % (len(version_holders),
             " ".join("%s=%d" % kv for kv in vh_top)))
    print("  overallStatus: %d distinct, top: %s"
          % (len(overall_status),
             " ".join("%s=%d" % kv for kv in sorted(
                 overall_status.items(), key=lambda kv: (-kv[1],
                                                         kv[0]))[:8])))
    print("  studyType: %s"
          % " ".join("%s=%d" % kv for kv in sorted(
              study_types.items(), key=lambda kv: (-kv[1], kv[0]))[:8]))
    print("  phases: %s"
          % " ".join("%s=%d" % kv for kv in sorted(
              phases.items(), key=lambda kv: (-kv[1], kv[0]))[:10]))
    print("  startDateStruct combos (year,month,day): %s"
          % " ".join("%s=%d" % (kv[0], kv[1]) for kv in
                     sorted(start_shapes.items(),
                            key=lambda kv: -kv[1])))
    print("  primaryCompletionDateStruct combos: %s"
          % " ".join("%s=%d" % (kv[0], kv[1]) for kv in
                     sorted(pcomp_shapes.items(),
                            key=lambda kv: -kv[1])))
    print("  conditions: records=%d strings=%d max/rec=%d empty=%d"
          % (cond_records, cond_strings, cond_max, cond_empty))
    print("  interventions: records=%d objects=%d max/rec=%d"
          % (interv_records, interv_objects, interv_max))
    print("  intervention key combos: %s"
          % " ".join("%s=%d" % kv for kv in sorted(
              interv_keysets.items(), key=lambda kv: (-kv[1],
                                                      kv[0]))[:5]))
    print("  secondaryIdInfos: records=%d entries=%d types: %s"
          % (secid_records, secid_entries,
             " ".join("%s=%d" % kv for kv in sorted(
                 secid_types.items(), key=lambda kv: (-kv[1],
                                                       kv[0]))[:6])))
    print("  browse edges (reconcile vs probe-2): c_D=%d c_C=%d "
          "c_anc_D=%d c_anc_C=%d c_anc_other=%d c_bad=%d | i_D=%d "
          "i_C=%d i_anc_D=%d i_anc_C=%d i_anc_other=%d i_bad=%d"
          % (br["c_D"], br["c_C"], br["c_anc_D"], br["c_anc_C"],
             br["c_anc_other"], br["c_bad"], br["i_D"], br["i_C"],
             br["i_anc_D"], br["i_anc_C"], br["i_anc_other"],
             br["i_bad"]))
    print("  LEAF-COUNT PREDICTION (the module-serialize contract): "
          "nodes=%d proto-insts=%d results-insts=%d browse-leaves="
          "%d (attr leaves = per-record presence; see the censuses "
          "above)"
          % (json_entries, p_inst, r_inst,
             br["c_D"] + br["c_C"] + br["c_anc_D"] + br["c_anc_C"]
             + br["c_anc_other"] + br["i_D"] + br["i_C"]
             + br["i_anc_D"] + br["i_anc_C"] + br["i_anc_other"]))
    over1m_total = sum(proto_census.over1m.values()) + \
        sum(results_census.over1m.values())
    if over1m_total:
        print("  WARNING: %d module instances exceed the YDB "
              "MAX_STRLEN %d value ceiling - the serialize contract "
              "NEEDS a split design (see per-module over1m counts)"
              % (over1m_total, YDB_MAX_STRLEN))
    print("  rate: %.0f members/s over %.1fs"
          % (json_entries / elapsed if elapsed > 0 else 0.0, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
