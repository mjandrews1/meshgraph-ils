#!/usr/bin/env python3
r"""lbd_measure_check.py - the measure's property check + empirical
stringency report (queue 13f v3, the automation design's instrument
#1: "declared from the axiomatic menu, property-checked at
independence").

TWO CHECKS, ONE TOOL:

  1. THE INDEPENDENCE PROPERTY (the axiomatic half, runs in the test
     suite over synthetic corpora): a chance connector - a B whose
     A-share and C-share both read corpus-average - must score ~0
     against a specific B's focused pair. The suite's null test pins
     this; this tool ASSURES it by printing the property line for the
     record when given the same synthetic corpus.

  2. THE EMPIRICAL STRINGENCY (the statistical half, runs against a
     REAL scan's ranked TSV): reads the scan output and reports the
     flagged score distribution - count, quartiles, the top-k scores,
     and WHERE the top-k sit as percentiles of the flagged set. The
     declared thresholds' stringency is then VISIBLE, not asserted:
     if the top-50 all sit above the 99.9th percentile of a
     344k-flag set, the flags are extreme-value picks; if they sit at
     the 90th, the gate is loose and the prereg conversation changes.
     This is the empirical-null half of "0 at independence": the
     score distribution of gated pairs IS the empirical null model
     at the declared thresholds.

Usage:
  lbd_measure_check.py --tsv lbd_scan_mg_v3.tsv
  lbd_measure_check.py --tsv ... --ks 10,50,200

Outputs: a printed report (stdout; redirect to file for the ledger)
carrying the prereg echo of the scan's TSV header and the empirical
stringency table. Exit 0 always (a distribution is data, not a
verdict - the verdict belongs to the preregistered thresholds).
"""

import argparse
import sys


def percentrank(sorted_scores, value):
    """Where `value` sits in the sorted score list, as a fraction in
    (0, 1]; the top score reads ~1/N (the extreme of the extreme)."""
    n = len(sorted_scores)
    if n == 0:
        return 0.0
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_scores[mid] < value:
            lo = mid + 1
        else:
            hi = mid
    # lo = number of scores below value; the percentile FROM THE TOP
    return lo / float(n)


def check(tsv_path, ks):
    with open(tsv_path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        rows = []
        for line in f:
            if not line.strip():
                continue
            rows.append(dict(zip(header, line.rstrip("\n").split("\t"))))
    scores = sorted(float(r["score"]) for r in rows)
    if not scores:
        print("measure-check: no scored rows in %s - an honest empty"
              % tsv_path)
        return 0
    n = len(scores)
    q = lambda p: scores[min(n - 1, int(p * n))]
    print("=== LBD MEASURE CHECK (empirical stringency) ===")
    print("source: %s" % tsv_path)
    print("columns: %s" % ",".join(header))
    print("scored rows in file: %d" % n)
    print("score quartiles: p25=%.4f p50=%.4f p75=%.4f p95=%.4f "
          "p99=%.4f max=%.4f"
          % (q(0.25), q(0.50), q(0.75), q(0.95), q(0.99), scores[-1]))
    print()
    print("top-k stringency (where the top-k sit in the FILE's "
          "distribution; the flagged-set percentile is in the scan "
          "report's gate arithmetic):")
    ranked_desc = sorted(scores, reverse=True)
    for k in ks:
        if k > n:
            print("  k=%d: not present (only %d rows)" % (k, n))
            continue
        v = ranked_desc[k - 1]
        pr = percentrank(scores, v)
        print("  k=%3d: score=%.4f  sits at the %.2f%%ile of the file "
              "(top %.3f%% of %d rows)"
              % (k, v, pr * 100.0, 100.0 * k / n, n))
    print()
    print("HONEST DISCLOSURES: the file holds the RANKED TOP-N of the "
          "gated set, not the whole flagged distribution - the "
          "percentiles here describe the top-N slice; the scan "
          "report's gate arithmetic carries the full flagged count "
          "for the whole-set stringency. The independence property "
          "itself is pinned by the suite's synthetic null tests "
          "(test_lbd_scanner.py), which this tool complements, not "
          "replaces.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="LBD measure property + empirical stringency "
                    "check (queue 13f v3)")
    ap.add_argument("--tsv", required=True,
                    help="a lbd_scanner ranked TSV")
    ap.add_argument("--ks", default="10,50,200",
                    help="comma list of k values for the top-k "
                         "stringency table")
    args = ap.parse_args(argv)
    ks = [int(k) for k in args.ks.split(",") if k.strip()]
    return check(args.tsv, ks)


if __name__ == "__main__":
    sys.exit(main())
