#!/usr/bin/env python3
r"""lbd_scanner.py - the generalized Swanson scanner (queue item 13f,
shape A: the per-A scanner; 13c authored parameterized so this falls
out of the pilot).

THE QUESTION IT ANSWERS (Mark, Dec 31 2026): can the database support
an ARBITRARY pairwise analysis of ABC triples, flagging interesting
Swanson-shaped results? The instrument: for a chosen A (any SemMedDB
concept, MG C0026896 the pilot's default), find (B, C) pairs where

    A - B   strongly predicated   (A's literature is rich in B)
    B - C   strongly predicated   (B's literature is rich in C)
    A - C   weakly connected      (few or no direct predications)

- the Swanson shape (Raynaud - fish oil - migraine). Scoring is
B-SPECIFICITY WEIGHTED, and the weighting is LOAD-BEARING, not a
refinement: the measured popularity floor (generic B's at 27-31k
evidence rows vs Family suidae wB=11377) floods an unweighted scan;
spec = AB / B_total demotes generic connectors by construction.

THE SEPARATION TEST IS PREDICATION-LEVEL (recorded honestly): a direct
A-C predication count at or under --max-ac. This is the corpus-native
version of the PubMed co-mention scan that scoped the 13c probe list
(MG-complement-AMD 285/1382/9 etc.); it is STRONGER than co-mention
(a predication is a subject-predicate-object assertion, not two words
in one abstract) and WEAKER than the pilot's full evidence tiers
(Neg, the trials/RxNorm legs join engine-side read-only later).

POLARITY: NEG_ predicates (NEG_PROCESS_OF etc., 3,038,972 NEG_ rows
measured in VER43) ride VERBATIM - pairs are counted pos/neg split,
and the hazard-class (Query 1) evidence keeps its polarity visible,
never averaged away.

SHAPE (three streaming passes over the predications CSV, stdlib only):

  pass 1 (A-leg): rows where A is subject or object ->
        AB counts, predicate/polarity census, and the DIRECT AC
        counts (A's counterpart concepts) - one dict, bounded by
        A's literature.
  pass 2 (B-adjacency): rows where either side is a B-set member ->
        B totals (corpus-wide rows per B, the specificity
        denominator) + (b, c, polarity) rows streamed to a pairs
        TSV on disk (memory-light at corpus scale: the MG expansion
        measured 62.6M C-side evidence rows / 4.24GB pairs - the
        disk, not RAM, is the working set).
  pass 3 (aggregate + rank): external sort on the pairs TSV
        (POSIX sort, present on the guest and storage), then the
        gate: AB >= min_ab, BC >= min_bc, AC <= max_ac; score =
        (AB * AB/B_total) * BC - specificity-scaled A-evidence times
        C-evidence. Top-N by score, deterministic (score desc, then
        B, C asc).

Outputs: a ranked TSV (the machine face; the 13c/13e consumers and
the /ui/graph renderer read this shape) + a Markdown report (the
provenance face: corpus path, row counts, thresholds PREREGISTERED -
the flag gate is declared before the scan, the known-list recovery
instrument stays 13c's honesty gate).

THE TRUSTED-SOURCE GATE (the doctrine, five events and counting):
the header is read and REQUIRED COLUMNS mapped by name (PMID,
PREDICATE, SUBJECT_CUI, OBJECT_CUI; names optional); a corpus without
them aborts LOUD, never guesses positions.

RUNTIME HONESTY: pass 1 and pass 2 each walk the whole corpus (two
passes); at VER43's 130,480,195 rows the Python csv reader is
HOURS-CLASS (measured doctrine: record, never guess). The census's
awk passes are faster; a sort|awk fast path is a recorded TODO if
the cadence ever matters. --a multiple times scans several anchors
over the SAME two passes (the B-union is computed per pass).

Env: none. Read-only over staged files; ZERO engine writes (the
pilot's no-new-database constraint holds).

Run (guest, after the SemMedDB files land at the loader default):
  ils/tools/lbd_scanner.py --a C0026896 \
      --corpus /var/lib/ils/data/semmed/semmedVER43_R_PREDICATION.csv \
      --out /var/lib/ils/reports/lbd_scan_mg_<date>.tsv
Exit 0 on a completed scan (the scan itself never "fails" on thin
literature - an A with no predications is an honest-empty report).
"""

import argparse
import csv
import os
import subprocess
import sys
import tempfile
import time

REQUIRED_COLUMNS = ("PMID", "PREDICATE", "SUBJECT_CUI", "OBJECT_CUI")
# The published VER43 predications header (the census's own corpus).
KNOWN_HEADER = (
    "PMID", "SENT_ID", "PREDICATE", "SUBJECT_CUI", "SUBJECT_NAME",
    "SUBJECT_SEMTYPE", "GENERATOR_ID", "SUBJECT_NOVELTY",
    "OBJECT_CUI", "OBJECT_NAME", "OBJECT_SEMTYPE", "OBJECT_NOVELTY",
)


class CorpusShapeError(RuntimeError):
    """The corpus file does not carry the required columns - fail
    loud, never guess positions (the trusted-source-gate doctrine)."""


def _polarity(pred):
    """The pilot's recorded rule: NEG_ prefix on the PREDICATE value
    (the Dec 5 finding - polarity reads off the predicate string)."""
    return "NEG" if pred.startswith("NEG_") else "POS"


def open_corpus(path):
    """Header-mapped csv reader; the gate. Returns (reader, cols).

    GZIP-TRANSPARENT (found at the live-run handoff, Dec 31 2026):
    the staged SemMedDB download on storage is the .gz form
    (semmedVER43_R_PREDICATION.csv.gz) - a .gz suffix opens through
    gzip.open with the SAME csv machinery, never a manual gunzip of a
    10GB-class file. The runtime note doubles for gz (decompression
    is cpu-included, still hours-class).
    """
    if path.endswith(".gz"):
        import gzip
        fh = gzip.open(path, "rt", encoding="utf-8",
                      errors="replace", newline="")
    else:
        fh = open(path, encoding="utf-8", errors="replace",
                  newline="")
    reader = csv.reader(fh)
    try:
        header = next(reader)
    except StopIteration:
        fh.close()
        raise CorpusShapeError("corpus is empty (no header row)")
    cols = {}
    for i, name in enumerate(header):
        cols.setdefault(name.strip(), i)
    missing = [c for c in REQUIRED_COLUMNS if c not in cols]
    if missing:
        fh.close()
        raise CorpusShapeError(
            "corpus missing required column(s) %r; header was %r"
            % (missing, header[:12]))
    return fh, reader, cols


def a_leg(path, anchors):
    """Pass 1: A's predications -> (AB counts, AC counts, preds census).

    AB counts: for every row with A on one side, the OTHER side is a
    B candidate (direction-agnostic, both roles counted - the Swanson
    B is a shared concept, not a direction). AC counts: the same
    other side, kept as the DIRECT-connection evidence for the
    separation gate (pass 3 compares against it). One walk, two
    records, no double-counting: each row contributes exactly once to
    each dict it touches.
    """
    ab, ac, preds = {}, {}, {}
    rows = 0
    fh, reader, cols = open_corpus(path)
    ci, cp, cs, co = (cols["PMID"], cols["PREDICATE"],
                      cols["SUBJECT_CUI"], cols["OBJECT_CUI"])
    try:
        for row in reader:
            rows += 1
            s, o = row[cs], row[co]
            if s in anchors:
                ab[o] = ab.get(o, 0) + 1
                ac[o] = ac.get(o, 0) + 1
            if o in anchors:
                ab[s] = ab.get(s, 0) + 1
                ac[s] = ac.get(s, 0) + 1
            p = _polarity(row[cp])
            preds[p] = preds.get(p, 0) + 1
    finally:
        fh.close()
    return ab, ac, preds, rows


def b_adjacency(path, bset, pairs_path):
    """Pass 2: rows involving a B-set member -> B totals + pairs TSV.

    B totals are CORPUS-WIDE (every row the B participates in, A-side
    or not) - the specificity denominator; a generic connector shows
    its true corpus weight and demotes itself in pass 3. The pairs
    TSV carries (b, c, polarity) one row per evidence row; pass 3
    externally sorts and counts it (memory-light at 62M-row scale).
    """
    btot = {}
    n = 0
    fh, reader, cols = open_corpus(path)
    ci, cp, cs, co = (cols["PMID"], cols["PREDICATE"],
                      cols["SUBJECT_CUI"], cols["OBJECT_CUI"])
    out = open(pairs_path, "w", encoding="utf-8")
    try:
        for row in reader:
            s, o = row[cs], row[co]
            b_side = None
            if s in bset:
                b_side, other = s, o
                btot[s] = btot.get(s, 0) + 1
            if o in bset:
                b_side, other = o, s
                btot[o] = btot.get(o, 0) + 1
            if b_side is None:
                continue
            if s in bset and o in bset:
                # both sides are B-set members: the pair is evidence
                # in BOTH directions (b1->b2 and b2->b1) - each row
                # writes two pairs, one per direction, honest.
                out.write("%s\t%s\t%s\n" % (s, o, _polarity(row[cp])))
                out.write("%s\t%s\t%s\n" % (o, s, _polarity(row[cp])))
                n += 2
                continue
            out.write("%s\t%s\t%s\n" % (b_side, other,
                                        _polarity(row[cp])))
            n += 1
    finally:
        fh.close()
        out.close()
    return btot, n


def aggregate_pairs(pairs_path):
    """Pass 3a: external sort + count of the pairs TSV."""
    cmd = ["sort", pairs_path]
    counts = {}
    with subprocess.Popen(cmd, stdout=subprocess.PIPE,
                          encoding="utf-8") as p:
        for line in p.stdout:
            b, c, pol = line.rstrip("\n").split("\t")
            k = (b, c)
            d = counts.get(k)
            if d is None:
                d = counts[k] = {"POS": 0, "NEG": 0}
            d[pol] += 1
    return counts


def rank(anchors, ab, ac, btot, pairs, min_ab, min_bc, max_ac, top):
    """Pass 3b: the gate + the specificity-weighted score.

    score = (AB * AB/B_total) * BC  - the A-evidence scaled by how
    SELECTIVE the B is for A (the load-bearing weighting), times the
    B-C evidence. Deterministic order: score desc, then B asc, then
    C asc (the report's rows never shuffle between runs).
    """
    rows = []
    for (b, c), d in pairs.items():
        # THE DEGENERATE-TRIANGLE EXCLUSIONS (found live in the
        # sandbox demo, Dec 31 2026): (1) an anchor is NEVER a
        # candidate C - direct A-connected concepts (e.g. C_MYOC
        # with AC=30) enter the B-set legitimately, and their pairs
        # back to A would pass every gate (ac[A] reads 0: A is
        # trivially unconnected to itself) and dominate the ranking
        # as A-B-A triangles - never a Swanson shape; (2) b == c is
        # a self-pair, never evidence.
        if c in anchors or b == c:
            continue
        abn = ab.get(b, 0)
        if abn < min_ab:
            continue
        bc = d["POS"] + d["NEG"]
        if bc < min_bc:
            continue
        if ac.get(c, 0) > max_ac:
            continue
        bt = btot.get(b, 0) or 1
        spec = abn / float(bt)
        score = (abn * spec) * bc
        rows.append({
            "a": ",".join(sorted(anchors)), "b": b, "c": c,
            "ab": abn, "b_total": bt, "spec": spec, "bc": bc,
            "bc_pos": d["POS"], "bc_neg": d["NEG"],
            "ac": ac.get(c, 0), "score": score,
        })
    rows.sort(key=lambda r: (-r["score"], r["b"], r["c"]))
    return rows[:top], len(rows)


def scan(path, anchors, min_ab, min_bc, max_ac, top, out_dir, tag=""):
    """The whole instrument: two corpus passes, one sort, one rank,
    two artifacts (ranked TSV + Markdown report). Returns the report
    path (printed, not assumed)."""
    t0 = time.time()
    if not os.path.isfile(path):
        raise CorpusShapeError("corpus not found: %s" % path)
    ab, ac, preds, rows1 = a_leg(path, anchors)
    bset = {b for b, n in ab.items() if n >= min_ab}
    tmp = tempfile.mkdtemp(prefix="lbd_scan_")
    pairs_path = os.path.join(tmp, "pairs.tsv")
    btot, npairs = b_adjacency(path, bset, pairs_path)
    pairs = aggregate_pairs(pairs_path)
    ranked, total_flagged = rank(anchors, ab, ac, btot, pairs,
                                 min_ab, min_bc, max_ac, top)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, "lbd_scan_%s" % (tag or "a"))
    tsv = stem + ".tsv"
    with open(tsv, "w", encoding="utf-8") as f:
        f.write("rank\ta\tb\tc\tab\tb_total\tspec\tbc\tbc_pos\t"
                "bc_neg\tac\tscore\n")
        for i, r in enumerate(ranked, 1):
            f.write("%d\t%s\t%s\t%s\t%d\t%d\t%.4f\t%d\t%d\t%d\t"
                    "%d\t%.1f\n"
                    % (i, r["a"], r["b"], r["c"], r["ab"],
                       r["b_total"], r["spec"], r["bc"],
                       r["bc_pos"], r["bc_neg"], r["ac"],
                       r["score"]))
    md = stem + ".md"
    with open(md, "w", encoding="utf-8") as f:
        f.write("# LBD scan report (%s)\n\n" % (tag or ",".join(
            sorted(anchors))))
        f.write("## Preregistered gate (declared before the scan)\n\n")
        f.write("- anchors: %s\n- min_ab: %d, min_bc: %d, max_ac: %d,"
                " top: %d\n\n" % (sorted(anchors), min_ab, min_bc,
                                  max_ac, top))
        f.write("## Corpus and passes\n\n")
        f.write("- corpus: %s\n- pass1 rows: %d\n- B-set: %d"
                " (ab >= min_ab)\n- pairs rows written: %d\n"
                "- distinct (b,c) pairs: %d\n- polarity census:"
                " %r\n\n"
                % (path, rows1, len(bset), npairs, len(pairs), preds))
        f.write("## Gate arithmetic (disclosed, never silent)\n\n")
        f.write("- pairs passing all three gates: %d (the ranked"
                " output is the top %d of these)\n\n" % (total_flagged,
                                                        len(ranked)))
        f.write("## Top flags (score = (AB x AB/B_total) x BC; the"
                " B-specificity weighting is load-bearing)\n\n")
        for r in ranked:
            f.write("- %s -[%s]-> %s -[%s]-> %s (AB=%d Btot=%d "
                    "spec=%.3f BC=%d [%d pos / %d neg] AC=%d "
                    "score=%.1f)\n"
                    % (r["a"], r["b"], r["b"], r["c"], r["a"],
                       r["ab"], r["b_total"], r["spec"], r["bc"],
                       r["bc_pos"], r["bc_neg"], r["ac"],
                       r["score"]))
        if not ranked:
            f.write("(no pairs passed the gate - an honest empty,"
                    " never an invented flag)\n")
        f.write("\n## Honest disclosures\n\n")
        f.write("- separation is predication-level (direct A-C "
                "assertions <= max_ac), stronger than co-mention,"
                " weaker than the full evidence tiers\n- polarity "
                "rides verbatim (NEG_ predicates, never averaged "
                "away)\n- the known-list recovery instrument (13c's"
                " honesty gate) validates this instrument's output"
                " against the recorded known list\n- runtime %.1fs "
                "in this run; corpus-scale runs are hours-class at "
                "the Python csv rate (recorded, never guessed)\n"
                % (time.time() - t0))
    for p in (pairs_path,):
        try:
            os.remove(p)
        except OSError:
            pass
    return tsv, md, len(ranked), total_flagged


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Generalized Swanson A-B-C scanner (queue 13f)")
    ap.add_argument("--a", action="append", required=True,
                    help="anchor CUI (repeatable; MG = C0026896)")
    ap.add_argument("--corpus", required=True,
                    help="SemMedDB predications CSV path")
    ap.add_argument("--min-ab", type=int, default=10)
    ap.add_argument("--min-bc", type=int, default=10)
    ap.add_argument("--max-ac", type=int, default=5)
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--tag", default="")
    args = ap.parse_args(argv)
    try:
        tsv, md, n, tot = scan(args.corpus, set(args.a), args.min_ab,
                               args.min_bc, args.max_ac, args.top,
                               args.out_dir, args.tag)
    except CorpusShapeError as exc:
        print("lbd-scan: FAIL %s" % exc, file=sys.stderr)
        return 2
    print("lbd-scan: OK flagged=%d ranked=%d tsv=%s report=%s"
          % (tot, n, tsv, md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
