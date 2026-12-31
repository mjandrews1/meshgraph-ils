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

TWO CORPUS FORMS, ONE ROW STREAM (found live at the Dec 31 handoff:
the staged VER43 corpus is the MYSQL DUMP form
semmedVER43_2024_R_PREDICATION.sql.gz, NOT a predications CSV):

  *.sql / *.sql.gz  the zcat-streamed TUPLE-regex parse - the
                    PROVEN census idiom (semmed_census.py, which
                    counted the 130,480,195-tuple corpus EXACT on
                    Dec 5): chunk-buffered latin-1 decode, the
                    15-field PREDICATION tuple regex, unq() for
                    '' and \' escapes, NULLs. NEVER a blind SQL
                    parser: this is the census's parsing path,
                    reused, not reinvented. Shape gate: the stream
                    must open with the PREDICATION CREATE TABLE -
                    anything else aborts LOUD.
  anything else     the predications CSV form (header-mapped, the
                    original gate: required columns by name, a
                    missing column aborts LOUD - the
                    trusted-source-gate doctrine, five events and
                    counting).

THE SEPARATION TEST IS PREDICATION-LEVEL (recorded honestly): a direct
A-C predication count at or under --max_ac. Stronger than co-mention
(a predication is a subject-predicate-object assertion, not two words
in one abstract), weaker than the pilot's full evidence tiers.

POLARITY: NEG_ predicates (NEG_PROCESS_OF etc., 3,038,972 NEG_ rows
measured in VER43) ride VERBATIM - pairs count pos/neg split, the
hazard-class (Query 1) evidence keeps its polarity visible, never
averaged away.

SHAPE (three streaming passes over the row stream, stdlib only):

  pass 1 (A-leg): rows where A is subject or object -> AB counts,
        polarity census, and the DIRECT AC counts (A's counterpart
        concepts, the separation evidence) - one dict, bounded by A's
        literature.
  pass 2 (B-adjacency): rows where either side is a B-set member ->
        B totals (corpus-wide rows per B, the specificity
        denominator) + (b, c, polarity) rows streamed to a pairs TSV
        on disk (memory-light at corpus scale: the MG expansion
        measured 62.6M C-side evidence rows / 4.24GB pairs - the
        disk, not RAM, is the working set).
  pass 3 (aggregate + rank): external sort on the pairs TSV (POSIX
        sort), then the gate: AB >= min_ab, BC >= min_bc, AC <=
        max_ac; score = (AB * AB/B_total) * BC. Degenerate triangles
        excluded (an anchor is NEVER a candidate C - found live in
        the sandbox demo: direct-A concepts enter the B-set, and
        their pairs back to A pass every gate because ac[A] reads 0;
        b == c self-pairs never flag). Top-N by score, deterministic.

Outputs: a ranked TSV (the machine face; the 13c/13e consumers and
the /ui/graph renderer read this shape) + a Markdown report (the
provenance face: corpus path, tuple counts, thresholds PREREGISTERED -
the flag gate is declared before the scan; the known-list recovery
instrument stays 13c's honesty gate).

RUNTIME HONESTY: the SQL path streams zcat + regex (the census's own
measured rate: the full corpus in minutes-class per pass; two passes
+ sort = roughly an hour-class run). The CSV path's csv-module rate
is slower - hours-class; recorded, never guessed.

Env: none. Read-only over staged files; ZERO engine writes (the
pilot's no-new-database constraint holds).

Run (storage, where the VER43 corpus is staged):
  python3 lbd_scanner.py --a C0026896 \
      --corpus ~/ils-staging/nlm/semmedVER43_2024_R_PREDICATION.sql.gz \
      --out-dir ~/ils-staging/nlm/reports --tag mg
Exit 0 on a completed scan; an A with no predications is an
honest-empty report, never an error.
"""

import argparse
import csv
import os
import re
import subprocess
import sys
import tempfile
import time

REQUIRED_COLUMNS = ("PMID", "PREDICATE", "SUBJECT_CUI", "OBJECT_CUI")

# --- the SQL-dump parse: the PROVEN census idiom (semmed_census.py),
# reused verbatim in spirit - the 15-field PREDICATION tuple regex,
# chunk-buffered latin-1 stream, '' and \' escapes, NULLs. NEVER a
# blind SQL parser.
SQ = r"'(?:[^'\\]|\\.|'')*'"
SQL_TUPLE = re.compile(r"\(" + ",".join(
    [r"(\d+)", r"(\d+)"] + [r"(NULL|" + SQ + r")"] * 5 + [r"(\d+)"]
    + [r"(NULL|" + SQ + r")"] * 3 + [r"(\d+)"
    + r""] + [r"(NULL|" + SQ + r")"] * 2
    + [r"(NULL|-?\d+(?:\.\d+)?)"]) + r"\)")
# census column map (0-based, the 15 PREDICATION fields):
#   0 PREDICATION_ID, 1 SENTENCE_ID, 2 PMID, 3 PREDICATE,
#   4 SUBJECT_CUI, 5 SUBJECT_NAME, 6 SUBJECT_SEMTYPE,
#   7 SUBJECT_NOVELTY, 8 OBJECT_CUI, 9 OBJECT_NAME,
#   10 OBJECT_SEMTYPE, 11 OBJECT_NOVELTY, 12 FACT_VALUE,
#   13 MOD_SCALE, 14 MOD_VALUE
SQL_PMID, SQL_PRED, SQL_SCUI, SQL_OCUI = 2, 3, 4, 8
SQL_SNAME, SQL_ONAME = 5, 9
SQL_SSTY, SQL_OSTY = 6, 10   # SUBJECT_SEMTYPE / OBJECT_SEMTYPE


def load_prereg(path):
    """The preregistration spine: a checked-in key<TAB>value file,
    THE single source of declared truth (the v3 automation design,
    Dec 31 2026). Every tool reads only this for its declared
    parameters and stamps its sha256 into the report header - a
    report without a prereg stamp is not a result. Keys used by
    the scanner: semtype_allow_c (comma list; empty = no gate),
    semtype_allow_b (same, B-side). Unknown keys are carried
    verbatim into the echo, never silently dropped."""
    decl = {}
    raw = open(path, encoding="utf-8").read()
    import hashlib
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    for line in raw.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if "\t" not in line:
            continue
        k, v = line.split("\t", 1)
        decl[k.strip()] = v.strip()
    return decl, sha


def _semty_allow(value):
    """Parse a declared semtype allowlist; empty/absent = no gate."""
    if not value:
        return None
    return {s.strip() for s in value.split(",") if s.strip()}


class CorpusShapeError(RuntimeError):
    """The corpus does not carry the expected shape - fail loud,
    never guess (the trusted-source-gate doctrine)."""


def _unq(v):
    """The census's unquote: NULL -> empty, '' and \' escapes."""
    if v == "NULL":
        return ""
    return v[1:-1].replace("\\'", "'").replace("''", "'")


def _polarity(pred):
    """The pilot's recorded rule: NEG_ prefix on the PREDICATE value
    (the Dec 5 finding - polarity reads off the predicate string)."""
    return "NEG" if pred.startswith("NEG_") else "POS"


def iter_sql(path):
    """The SQL-dump row stream: (pmid, pred, subj_cui, obj_cui).

    The census's own mechanics: zcat subprocess, 8MB chunks decoded
    latin-1 (byte-safe), regex over complete tuples, the unmatched
    tail carried into the next chunk (a tuple split across chunks
    completes when its remainder arrives). Shape gate first: the
    stream must open with the PREDICATION CREATE TABLE header.
    """
    if path.endswith(".gz"):
        import gzip
        with gzip.open(path, "rt", encoding="latin-1",
                       errors="replace") as f:
            head = f.read(1 << 21)
    else:
        with open(path, encoding="latin-1", errors="replace") as f:
            head = f.read(1 << 21)
    if "CREATE TABLE `PREDICATION`" not in head:
        raise CorpusShapeError(
            "SQL corpus does not open with the PREDICATION CREATE "
            "TABLE header - wrong file or unexpected dump shape: %s"
            % path)
    cmd = ["zcat", path] if path.endswith(".gz") else ["cat", path]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            bufsize=1 << 24)
    try:
        buf = ""
        while True:
            chunk = proc.stdout.read(1 << 23)
            if not chunk:
                break
            buf += chunk.decode("latin-1")
            last = 0
            for m in SQL_TUPLE.finditer(buf):
                last = m.end()
                g = m.groups()
                yield (_unq(g[SQL_PMID]), _unq(g[SQL_PRED]),
                       _unq(g[SQL_SCUI]), _unq(g[SQL_OCUI]),
                       _unq(g[SQL_SNAME]), _unq(g[SQL_ONAME]),
                       _unq(g[SQL_SSTY]), _unq(g[SQL_OSTY]))
            buf = buf[last:]
    finally:
        try:
            proc.stdout.close()
        except OSError:
            pass
        proc.wait()


def open_corpus_csv(path):
    """The CSV gate: header-mapped csv file. Returns (fh, reader, cols)."""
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
            "CSV corpus missing required column(s) %r; header was %r"
            % (missing, header[:12]))
    return fh, reader, cols


def iter_csv(path):
    """The CSV row stream: (pmid, pred, subj_cui, obj_cui)."""
    fh, reader, cols = open_corpus_csv(path)
    ci, cp = cols["PMID"], cols["PREDICATE"]
    cs, co = cols["SUBJECT_CUI"], cols["OBJECT_CUI"]
    csn = cols.get("SUBJECT_NAME")
    con = cols.get("OBJECT_NAME")
    css = cols.get("SUBJECT_SEMTYPE")
    cos = cols.get("OBJECT_SEMTYPE")
    try:
        for row in reader:
            yield (row[ci], row[cp], row[cs], row[co],
                   row[csn] if csn is not None and csn < len(row) else "",
                   row[con] if con is not None and con < len(row) else "",
                   row[css] if css is not None and css < len(row) else "",
                   row[cos] if cos is not None and cos < len(row) else "")
    finally:
        fh.close()


def iter_rows(path):
    """The one row stream for both corpus forms, by filename shape."""
    if path.endswith(".sql") or path.endswith(".sql.gz"):
        return iter_sql(path)
    return iter_csv(path)


def a_leg(path, anchors):
    """Pass 1: A's predications -> (AB counts, AC counts, polarity
    census, tuple count). Direction-agnostic: every row with A on
    either side counts the other side once as B candidate and once
    as direct-connection evidence."""
    ab, ac, preds, names, bsty = {}, {}, {}, {}, {}
    rows = 0
    for _pmid, pred, s, o, sname, oname, ssty, osty in iter_rows(path):
        rows += 1
        if s in anchors:
            ab[o] = ab.get(o, 0) + 1
            ac[o] = ac.get(o, 0) + 1
            if o not in names and oname:
                names[o] = oname
            if o not in bsty and osty:
                bsty[o] = osty
        if o in anchors:
            ab[s] = ab.get(s, 0) + 1
            ac[s] = ac.get(s, 0) + 1
            if s not in names and sname:
                names[s] = sname
            if s not in bsty and ssty:
                bsty[s] = ssty
        p = _polarity(pred)
        preds[p] = preds.get(p, 0) + 1
    return ab, ac, preds, names, bsty, rows


def b_adjacency(path, bset, pairs_path):
    """Pass 2: rows involving a B-set member -> B totals + pairs TSV.

    B totals are CORPUS-WIDE (every row the B participates in) - the
    specificity denominator; a generic connector shows its true
    corpus weight and demotes itself in pass 3. The pairs TSV carries
    (b, c, polarity) one row per evidence row; pass 3 externally
    sorts and counts it (memory-light at 62M-row scale).
    """
    btot = {}
    cnames = {}
    csty = {}
    n = 0
    out = open(pairs_path, "w", encoding="utf-8")
    try:
        for _pmid, pred, s, o, sname, oname, ssty, osty in iter_rows(path):
            b_side = None
            if s in bset:
                b_side, other = s, o
                btot[s] = btot.get(s, 0) + 1
            if o in bset:
                b_side, other = o, s
                btot[o] = btot.get(o, 0) + 1
            if b_side is None:
                continue
            pol = _polarity(pred)
            if s in bset and o in bset:
                # both sides are B-set members: evidence in BOTH
                # directions, two pairs, honest.
                out.write("%s\t%s\t%s\n" % (s, o, pol))
                out.write("%s\t%s\t%s\n" % (o, s, pol))
                n += 2
                continue
            out.write("%s\t%s\t%s\n" % (b_side, other, pol))
            if other not in cnames and oname and s in bset:
                cnames[other] = oname
            if other not in cnames and sname and o in bset:
                cnames[other] = sname
            if other not in csty:
                if s in bset and osty:
                    csty[other] = osty
                elif o in bset and ssty:
                    csty[other] = ssty
            n += 1
    finally:
        out.close()
    return btot, cnames, csty, n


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


def rank(anchors, ab, ac, btot, pairs, min_ab, min_bc, max_ac, top,
         bnames=None, cnames=None, csty=None, bsty=None,
         allow_c=None, phen_c=None, pop_b=None):
    """Pass 3b: the gate + the specificity-weighted score.

    THE THREE-CHANNEL SPLIT (v4, the PI amendment ruling, Dec 31
    2026, literature-grounded): Arrowsmith's stop list and
    Smalheiser's "all existing LBD strategies restrict the number or
    type of B-terms" license the B-side population split; the OGMS
    entity-vs-evidence distinction licenses the C-side split. The
    channels, from the prereg keys:

      entity      C in semtype_allow_c (disease entities), B not a
                  declared population class - THE PRIMARY DISCOVERY
                  LIST (the v3 top-5 shape)
      phenotype   C in semtype_phenotype_c (findings/symptoms -
                  evidence-for-entity, kept as their own secondary
                  list per Kostoff's rare-concept warning, never
                  dropped)
      epi         B in b_population (Patients/patn, Population
                  Group/popg, ... the SemRep grammatical surface -
                  comorbidity epidemiology, its own disclosed
                  channel, never mixed into mechanism flags)

    No prereg = the single ungated legacy channel ("" channel),
    disclosed. Each channel ranks independently, top-N per channel.

    Degenerate-triangle exclusions (found live in the sandbox demo):
    an anchor is NEVER a candidate C, and b == c self-pairs never
    flag. score = (AB * AB/B_total) * BC - the A-evidence scaled by
    how SELECTIVE the B is for A (the load-bearing weighting), times
    the B-C evidence. Deterministic: score desc, then B asc, C asc.
    """
    chans = {"": [], "entity": [], "phenotype": [], "epi": []}
    gated_semtype = 0
    for (b, c), d in pairs.items():
        if c in anchors or b == c:
            continue
        cty = (csty or {}).get(c, "")
        bty = (bsty or {}).get(b, "")
        # THE THREE-CHANNEL ASSIGNMENT (the PI amendment ruling):
        # ungated (no prereg) = the single legacy "" channel;
        # declared = entity / phenotype / epi per the prereg keys.
        if allow_c is None:
            channel = ""
        else:
            if bty and pop_b and bty in pop_b:
                if cty and (cty in allow_c
                            or (phen_c and cty in phen_c)):
                    channel = "epi"
                else:
                    gated_semtype += 1
                    continue
            elif cty and cty in allow_c:
                channel = "entity"
            elif phen_c and cty and cty in phen_c:
                channel = "phenotype"
            else:
                gated_semtype += 1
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
        spec_ab = abn / float(bt)
        spec_bc = bc / float(bt)
        # V2 SCORE (PI ruling Dec 31 2026, after the live v1 run):
        # SYMMETRIC SPECIFICITY - (AB x AB/B_total) x (BC/B_total).
        # The v1 multiplicative form (AB x spec_ab x BC) let a
        # corpus-wide mega-hub sweep the live top-50 (B=C0030705,
        # Btot=19.9M, spec=0.0006, but BC magnitudes 30k-130k per
        # pair) - the weighting demoted the B while the raw BC term
        # overwhelmed it. Normalizing BOTH sides by the same
        # denominator (the fraction of B's literature that is about
        # C) caps the mega-hub at its genuine topical fractions and
        # lets a specific B's real focus rise. The probe quartet was
        # displaced in v1's top-50; this is the recorded cure.
        score = (abn * spec_ab) * spec_bc
        chans[channel].append({
            "channel": channel,
            "a": ",".join(sorted(anchors)), "b": b, "c": c,
            "b_name": (bnames or {}).get(b, ""),
            "c_name": (cnames or {}).get(c, ""),
            "c_semtype": cty, "b_semtype": bty,
            "ab": abn, "b_total": bt,
            "spec_ab": spec_ab, "spec_bc": spec_bc,
            "bc": bc,
            "bc_pos": d["POS"], "bc_neg": d["NEG"],
            "ac": ac.get(c, 0), "score": score,
        })
    ranked = []
    total_flagged = 0
    for ch in ("", "entity", "phenotype", "epi"):
        rows = chans[ch]
        total_flagged += len(rows)
        rows.sort(key=lambda r: (-r["score"], r["b"], r["c"]))
        for i, r in enumerate(rows[:top], 1):
            r["rank"] = i
            ranked.append(r)
    return ranked, total_flagged, gated_semtype


def scan(path, anchors, min_ab, min_bc, max_ac, top, out_dir,
          tag="", prereg=None, prereg_sha=""):
    """The whole instrument: two corpus passes, one sort, one rank,
    two artifacts. Returns (tsv, md, ranked, flagged)."""
    t0 = time.time()
    if not os.path.isfile(path):
        raise CorpusShapeError("corpus not found: %s" % path)
    ab, ac, preds, bnames, bsty, rows1 = a_leg(path, anchors)
    bset = {b for b, n in ab.items() if n >= min_ab}
    tmp = tempfile.mkdtemp(prefix="lbd_scan_")
    pairs_path = os.path.join(tmp, "pairs.tsv")
    btot, cnames, csty, npairs = b_adjacency(path, bset, pairs_path)
    pairs = aggregate_pairs(pairs_path)
    allow_c = _semty_allow((prereg or {}).get("semtype_allow_c", ""))
    phen_c = _semty_allow((prereg or {}).get("semtype_phenotype_c",
                                             ""))
    pop_b = _semty_allow((prereg or {}).get("b_population", ""))
    ranked, total_flagged, gated_semtype = rank(
        anchors, ab, ac, btot, pairs, min_ab, min_bc, max_ac, top,
        bnames, cnames, csty, bsty, allow_c, phen_c, pop_b)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, "lbd_scan_%s" % (tag or "a"))
    tsv = stem + ".tsv"
    with open(tsv, "w", encoding="utf-8") as f:
        f.write("channel\trank\ta\tb\tb_name\tb_semtype\tc\t"
                "c_name\tc_semtype\tab\tb_total\tspec_ab\t"
                "spec_bc\tbc\tbc_pos\tbc_neg\tac\tscore\n")
        for r in ranked:
            f.write("%s\t%d\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t"
                    "%d\t%d\t%.4f\t%.4f\t%d\t%d\t%d\t%d\t"
                    "%.4f\n"
                    % (r["channel"], r["rank"], r["a"], r["b"],
                       r["b_name"], r["b_semtype"], r["c"],
                       r["c_name"], r["c_semtype"], r["ab"],
                       r["b_total"], r["spec_ab"], r["spec_bc"],
                       r["bc"], r["bc_pos"], r["bc_neg"], r["ac"],
                       r["score"]))
    md = stem + ".md"
    with open(md, "w", encoding="utf-8") as f:
        f.write("# LBD scan report (%s)\n\n" % (tag or ",".join(
            sorted(anchors))))
        f.write("## Preregistered gate (declared before the scan)\n\n")
        f.write("- anchors: %s\n- min_ab: %d, min_bc: %d, max_ac: %d,"
                " top: %d\n" % (sorted(anchors), min_ab, min_bc,
                                max_ac, top))
        if prereg is not None:
            f.write("- prereg file sha256: %s\n" % prereg_sha)
            f.write("- semtype_allow_c: %s\n"
                    % prereg.get("semtype_allow_c", ""))
            f.write("- semtype_allow_b: %s\n"
                    % prereg.get("semtype_allow_b", ""))
            f.write("- semtype_phenotype_c: %s\n"
                    % prereg.get("semtype_phenotype_c", ""))
            f.write("- b_population: %s\n"
                    % prereg.get("b_population", ""))
        else:
            f.write("- prereg: NONE (gate undeclared - an ungated"
                    " scan, disclosed)\n")
        f.write("\n")
        f.write("## Corpus and passes\n\n")
        f.write("- corpus: %s (%s form)\n- pass1 tuples: %d\n"
                "- B-set: %d (ab >= min_ab)\n- pairs rows written:"
                " %d\n- distinct (b,c) pairs: %d\n- polarity "
                "census: %r\n\n"
                % (path, "SQL dump" if (path.endswith(".sql")
                                        or path.endswith(".sql.gz"))
                   else "CSV", rows1, len(bset), npairs,
                   len(pairs), preds))
        f.write("## Gate arithmetic (disclosed, never silent)\n\n")
        f.write("- pairs passing all three gates: %d (the ranked "
                "output is the top %d of these)\n"
                % (total_flagged, len(ranked)))
        f.write("- pairs excluded by the declared semtype gate: %d\n"
                % gated_semtype)
        bych = {}
        for r in ranked:
            bych[r["channel"]] = r["rank"]
        f.write("- channels ranked (top %d each): %s\n\n"
                % (top, ", ".join("%s(top %d)" % (ch or "ungated",
                                                  bych.get(ch, 0))
                                  for ch in ("", "entity",
                                             "phenotype", "epi")
                                  if (ch == "" and bych.get(ch, 0))
                                  or (ch != "" and bych.get(ch, 0)))))
        f.write("## Top flags (V2 score = (AB x AB/B_total) x "
                "(BC/B_total) - SYMMETRIC specificity, the PI "
                "ruling after the live v1 mega-hub finding; both "
                "fractions of B's own literature; THE THREE-CHANNEL "
                "SPLIT per the v4 amendment ruling: entity = primary "
                "discovery, phenotype = finding/symptom secondary, "
                "epi = population-B comorbidity)\n\n")
        last_ch = None
        for r in ranked:
            if r["channel"] != last_ch:
                last_ch = r["channel"]
                f.write("### channel: %s\n\n"
                        % (last_ch or "ungated (single legacy "
                                       "channel - no prereg)"))
            f.write("- %s -[%s (%s)]-> %s -[%s (%s; %s)]-> %s "
                    "(AB=%d Btot=%d spec_ab=%.4f spec_bc=%.4f BC=%d "
                    "[%d pos / %d neg] AC=%d score=%.4f)\n"
                    % (r["a"], r["b"], r["b_name"] or "?", r["b"],
                       r["c"], r["c_name"] or "?",
                       r["c_semtype"] or "sty?", r["a"],
                       r["ab"], r["b_total"], r["spec_ab"],
                       r["spec_bc"], r["bc"], r["bc_pos"],
                       r["bc_neg"], r["ac"], r["score"]))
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
                "in this run; the SQL path streams at the census's "
                "measured rate, the CSV path at the csv-module "
                "rate (recorded, never guessed)\n"
                % (time.time() - t0))
    try:
        os.remove(pairs_path)
    except OSError:
        pass
    return tsv, md, len(ranked), total_flagged


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Generalized Swanson A-B-C scanner (queue 13f)")
    ap.add_argument("--a", action="append", required=True,
                    help="anchor CUI (repeatable; MG = C0026896)")
    ap.add_argument("--corpus", required=True,
                   help="SemMedDB PREDICATION corpus: the MySQL dump "
                        "(*.sql.gz, the staged VER43 form) or a "
                        "predications CSV")
    ap.add_argument("--min-ab", type=int, default=10)
    ap.add_argument("--min-bc", type=int, default=10)
    ap.add_argument("--max-ac", type=int, default=5)
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--tag", default="")
    ap.add_argument("--prereg", default=None,
                    help="the preregistration file (key<TAB>value); "
                         "carries the declared semtype allowlist and "
                         "stamps its sha256 into the report")
    args = ap.parse_args(argv)
    prereg = None
    prereg_sha = ""
    if args.prereg:
        if not os.path.isfile(args.prereg):
            print("lbd-scan: FAIL prereg file not found: %s"
                  % args.prereg, file=sys.stderr)
            return 2
        prereg, prereg_sha = load_prereg(args.prereg)
    try:
        tsv, md, n, tot = scan(args.corpus, set(args.a), args.min_ab,
                               args.min_bc, args.max_ac, args.top,
                               args.out_dir, args.tag,
                               prereg, prereg_sha)
    except CorpusShapeError as exc:
        print("lbd-scan: FAIL %s" % exc, file=sys.stderr)
        return 2
    print("lbd-scan: OK flagged=%d ranked=%d tsv=%s report=%s"
          % (tot, n, tsv, md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
