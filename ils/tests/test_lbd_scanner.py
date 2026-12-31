"""lbd_scanner tests (queue 13f) - the fake-pytest harness over the
REAL tool, against a synthetic SemMedDB-shaped corpus that encodes the
13c probe structure plus the two traps the instrument exists to catch.

THE FIXTURE IS THE PROOF SHAPE (read it as the probe list):
  A  = C0026896 (myasthenia gravis)
  B1 = C_COMP   (complement)      -> C_AMD   (the textbook shape)
  B2 = C_RITUX  (rituximab)       -> C_MEMN  (the Raynaud shape)
  B3 = C_FQ     (fluoroquinolone) -> C_AORTA (the NEG_-polarity
                                           hazard shape)
  TRAP 1 (popularity floor): C_GENERIC, a huge-corpus generic B with
    A-evidence - must DEMOTE via spec, never outrank the specific
    B's (the load-bearing weighting).
  TRAP 2 (non-gap): C_THYM -> C_MYOC with A-C evidence OVER the gate
    (the thymoma-myocarditis shape) - must be EXCLUDED by the
    separation gate, never flagged.
"""

import os
import sys
import tempfile

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
sys.path.insert(0, TOOLS_PATH)

import lbd_scanner as ls  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}

A = "C0026896"
B_COMP = "C_COMPLEMENT"
C_AMD = "C_AMD"
B_RITUX = "C_RITUXIMAB"
C_MEMN = "C_MEMBRANOUS"
B_FQ = "C_FLUOROQUINOLONE"
C_AORTA = "C_AORTA"
B_GENERIC = "C_GENERIC"
C_GENERIC_SIDE = "C_GENERIC_C"
B_THYM = "C_THYMOMA"
C_MYOC = "C_MYOCARDITIS"

HEADER = ("PMID,SENT_ID,PREDICATE,SUBJECT_CUI,SUBJECT_NAME,"
          "SUBJECT_SEMTYPE,GENERATOR_ID,SUBJECT_NOVELTY,"
          "OBJECT_CUI,OBJECT_NAME,OBJECT_SEMTYPE,OBJECT_NOVELTY\n")


def _row(i, subj, obj, pred):
    return ('%d,0,%s,%s,"S %s",aabb,GN,0,%s,"O %s",ccdd,0\n'
            % (i, pred, subj, subj, obj, obj))


def _corpus():
    """Build the synthetic predications corpus; returns its text."""
    rows = [HEADER]
    n = [0]

    def add(subj, obj, pred, count=1):
        for _ in range(count):
            n[0] += 1
            rows.append(_row(n[0], subj, obj, pred))

    # --- the Swanson shapes (A-B strong, B-C strong, A-C weak)
    add(A, B_COMP, "PROCESS_OF", 12)            # AB=12
    add(B_COMP, C_AMD, "PART_OF", 15)           # BC=15, AC=0
    add(A, B_RITUX, "TREATS", 14)               # AB=14
    add(B_RITUX, C_MEMN, "TREATS", 11)          # BC=11, AC=0
    add(A, B_FQ, "NEG_TREATS", 9)               # AB=9 NEG side
    add(B_FQ, C_AORTA, "NEG_TREATS", 16)        # BC=16 NEG, AC=0
    # --- TRAP 1: the generic B (floor) - A-evidence present but the
    # B's corpus total dwarfs it: spec ~ 12/2000, far under B_COMP's
    # spec ~ 12/16
    add(A, B_GENERIC, "ASSOCIATED_WITH", 12)    # AB=12
    add(B_GENERIC, C_GENERIC_SIDE, "ASSOCIATED_WITH", 18)  # BC=18
    add(B_GENERIC, "C_NOISE_%d", "ASSOCIATED_WITH", 0)  # (no-op line)
    for i in range(200):
        add(B_GENERIC, "C_FLOOR%d" % i, "ASSOCIATED_WITH", 10)
    # --- TRAP 2: the non-gap - A-C evidence OVER the gate
    add(A, B_THYM, "ASSOCIATED_WITH", 20)       # AB=20
    add(B_THYM, C_MYOC, "ASSOCIATED_WITH", 12)  # BC=12
    add(A, C_MYOC, "ASSOCIATED_WITH", 30)       # AC=30 >> max_ac
    # --- direct A-C rows for the flagged C's, UNDER the gate (the
    # separation is weak, not zero - honest)
    add(A, C_AMD, "ASSOCIATED_WITH", 2)          # AC=2 <= 5
    return "".join(rows)


_CORPUS_PATH = None


def _corpus_path():
    global _CORPUS_PATH
    if _CORPUS_PATH is None:
        d = tempfile.mkdtemp(prefix="lbd_scan_test_")
        _CORPUS_PATH = os.path.join(d, "pred.csv")
        with open(_CORPUS_PATH, "w", encoding="utf-8") as f:
            f.write(_corpus())
    return _CORPUS_PATH


def _scan(tag, **over):
    kw = {"min_ab": 5, "min_bc": 5, "max_ac": 5, "top": 20}
    kw.update(over)
    out = tempfile.mkdtemp(prefix="lbd_out_")
    return ls.scan(_corpus_path(), {A}, kw["min_ab"], kw["min_bc"],
                   kw["max_ac"], kw["top"], out, tag)


def _tsv(tsv_path):
    with open(tsv_path, encoding="utf-8") as f:
        head = f.readline().rstrip("\n").split("\t")
        return head, [dict(zip(head, r.rstrip("\n").split("\t")))
                      for r in f if r.strip()]


# ---- the gate (fail loud, never guessed positions)

def test_01_corpus_shape_gate_bites():
    d = tempfile.mkdtemp()
    bad = os.path.join(d, "bad.csv")
    with open(bad, "w", encoding="utf-8") as f:
        f.write("PMID,WRONG,HEADER\n1,2,3\n")
    try:
        ls.a_leg(bad, {A})
        raise AssertionError("the shape gate did not bite")
    except ls.CorpusShapeError as exc:
        assert "SUBJECT_CUI" in str(exc), exc


def test_02_missing_corpus_loud():
    try:
        ls.scan("/nonexistent/pred.csv", {A}, 5, 5, 5, 10,
                tempfile.mkdtemp())
        raise AssertionError("absent corpus did not fail loud")
    except ls.CorpusShapeError:
        pass


def test_03_empty_corpus_loud():
    d = tempfile.mkdtemp()
    empty = os.path.join(d, "empty.csv")
    with open(empty, "w", encoding="utf-8") as f:
        f.write("")
    try:
        ls.a_leg(empty, {A})
        raise AssertionError("empty corpus did not fail loud")
    except ls.CorpusShapeError:
        pass


# ---- the instrument (the three probe shapes)

def test_04_complement_amd_flagged():
    tsv, _, n, _ = _scan("t4")
    head, rows = _tsv(tsv)
    assert any(r["b"] == B_COMP and r["c"] == C_AMD for r in rows), rows


def test_05_rituximab_membranous_flagged():
    tsv, _, _, _ = _scan("t5")
    _, rows = _tsv(tsv)
    assert any(r["b"] == B_RITUX and r["c"] == C_MEMN for r in rows)


def test_06_fq_aorta_flagged_with_neg_polarity():
    tsv, _, _, _ = _scan("t6")
    _, rows = _tsv(tsv)
    hit = [r for r in rows if r["b"] == B_FQ and r["c"] == C_AORTA]
    assert hit, rows
    assert int(hit[0]["bc_neg"]) == 16, hit  # polarity rides verbatim
    assert int(hit[0]["bc_pos"]) == 0


def test_07_separation_gate_counts_direct_ac():
    tsv, _, _, _ = _scan("t7")
    _, rows = _tsv(tsv)
    amd = [r for r in rows if r["c"] == C_AMD][0]
    assert int(amd["ac"]) == 2, amd  # the direct rows are counted


# ---- the traps (the instrument's whole point)

def test_08_popularity_floor_demoted():
    """The generic B must NOT outrank the specific B's despite equal
    A-evidence and even better B-C evidence: spec = AB/B_total."""
    tsv, _, _, _ = _scan("t8")
    _, rows = _tsv(tsv)
    comp = [r for r in rows if r["b"] == B_COMP and r["c"] == C_AMD][0]
    gen = [r for r in rows if r["b"] == B_GENERIC
           and r["c"] == C_GENERIC_SIDE]
    assert gen, ("the floor pair should still PASS the gate (its "
                 "evidence is real); the DEMOTION is in the score")
    assert float(gen[0]["score"]) < float(comp["score"]), (
        "the generic B outranked a specific B - the load-bearing"
        " weighting failed")
    assert float(gen[0]["spec_ab"]) < 0.01, gen[0]
    # B_COMP's own A-rows count in its corpus total (AB=12 of
    # b_total=27: the A-rows plus the 15 B-C rows), so spec=0.44 -
    # still an order of magnitude above the generic's 0.006
    assert 0.4 <= float(comp["spec_ab"]) < 0.5, comp


def test_09_non_gap_excluded_by_separation():
    """A-C evidence over the gate = NOT a Swanson shape; must never
    be flagged (the thymoma-myocarditis shape)."""
    tsv, _, _, _ = _scan("t9")
    _, rows = _tsv(tsv)
    assert not any(r["c"] == C_MYOC for r in rows), (
        "a non-gap (AC=30 >> max_ac=5) was flagged")


def test_10_thresholds_gate_the_scan():
    tsv, _, _, _ = _scan("t10", min_ab=15)
    _, rows = _tsv(tsv)
    # FQ (AB=9) and complement (AB=12) fall below min_ab=15; only
    # rituximab (14) also falls; thymoma (20) survives but its C is
    # gated by AC. Expect zero or near-zero flags - honest empties.
    for r in rows:
        assert int(r["ab"]) >= 15, r


def test_11_max_ac_zero_still_flags_the_textbook_shape():
    """A tighter gate (max_ac=0) must drop AMD (AC=2) but keep
    membranous (AC=0)."""
    tsv, _, _, _ = _scan("t11", max_ac=0)
    _, rows = _tsv(tsv)
    assert not any(r["c"] == C_AMD for r in rows)
    assert any(r["c"] == C_MEMN for r in rows)


# ---- the artifacts and their honesty

def test_12_report_carries_preregistered_gate():
    _, md, _, _ = _scan("t12")
    with open(md, encoding="utf-8") as f:
        text = f.read()
    assert "Preregistered gate" in text
    assert "min_ab: 5, min_bc: 5, max_ac: 5, top: 20" in text
    assert "Gate arithmetic" in text
    assert "Honest disclosures" in text
    assert "predication-level" in text


def test_13_determinism_same_scan_same_output():
    tsv1, _, _, _ = _scan("t13a")
    tsv2, _, _, _ = _scan("t13b")
    with open(tsv1, encoding="utf-8") as f:
        a = f.read()
    with open(tsv2, encoding="utf-8") as f:
        b = f.read()
    # the a-tag differs inside the rows; compare the non-a columns
    a = "\n".join(l.split("\t", 1)[1] for l in a.splitlines())
    b = "\n".join(l.split("\t", 1)[1] for l in b.splitlines())
    assert a == b, "two identical scans ranked differently"


def test_14_top_cap_holds():
    tsv, _, _, _ = _scan("t14", top=2)
    _, rows = _tsv(tsv)
    assert len(rows) == 2


def test_15_empty_anchor_honest_empty():
    """An anchor absent from the corpus is an honest-empty report,
    never an error and never an invented flag."""
    out = tempfile.mkdtemp()
    tsv, md, n, tot = ls.scan(_corpus_path(), {"C_NO_SUCH_A"}, 5, 5,
                              5, 10, out, "t15")
    assert n == 0 and tot == 0
    _, rows = _tsv(tsv)
    assert rows == []
    with open(md, encoding="utf-8") as f:
        assert "honest empty" in f.read()


def test_16_polarity_census_in_report():
    _, md, _, _ = _scan("t16")
    with open(md, encoding="utf-8") as f:
        text = f.read()
    assert "'NEG':" in text and "'POS':" in text


def test_19_gzip_corpus_transparent():
    """The staged corpus on storage is the .gz form (the live-run
    handoff found it Dec 31): a gzipped corpus must scan IDENTICALLY
    to its plain form - same gates, same flags, same counts."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "pred.csv.gz")
    with gzip.open(gz, "wt", encoding="utf-8") as f:
        f.write(_corpus())
    out = os.path.join(d, "out")
    tsv, _, n, tot = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t19")
    _, rows = _tsv(tsv)
    assert n > 0 and tot > 0
    assert any(r["b"] == B_COMP and r["c"] == C_AMD for r in rows)
    assert not any(r["c"] == A for r in rows)   # triangle fix holds


# ---- the SQL-dump form (the staged VER43 corpus, found live at the
# Dec 31 handoff: semmedVER43_2024_R_PREDICATION.sql.gz is a MySQL
# dump, NOT a CSV - the scanner reuses the census's PROVEN tuple
# regex rather than a blind SQL parser)

def _sql_dump(rows):
    """Wrap probe rows as PREDICATION INSERT tuples (the census's
    15-field shape), with quote escapes to exercise unq()."""
    out = ["-- MySQL dump 10.13  Distrib 8.0.27",
           "CREATE TABLE `PREDICATION` (",
           "  `PREDICATION_ID` int unsigned NOT NULL,",
           "  `SENTENCE_ID` int unsigned NOT NULL,",
           "  `PMID` varchar(20), `PREDICATE` varchar(50),",
           "  `SUBJECT_CUI` varchar(255), `SUBJECT_NAME` varchar(999),",
           "  `SUBJECT_SEMTYPE` varchar(50), `SUBJECT_NOVELTY` tinyint(1),",
           "  `OBJECT_CUI` varchar(255), `OBJECT_NAME` varchar(999),",
           "  `OBJECT_SEMTYPE` varchar(50), `OBJECT_NOVELTY` tinyint(1),",
           "  `FACT_VALUE` char(20), `MOD_SCALE` char(20), `MOD_VALUE` float(3,2)",
           ") ENGINE=InnoDB;",
           "INSERT INTO `PREDICATION` VALUES "]
    tuples = []
    for i, row in enumerate(rows, 1):
        subj, obj, pred = row[0], row[1], row[2]
        ssty = row[3] if len(row) > 3 else "aabb"
        osty = row[4] if len(row) > 4 else "ccdd"
        # an embedded escaped quote exercises unq()'s \' handling
        sname = "S %s O\\'Brien" % subj
        oname = "O %s O\\'Neil" % obj   # the escape rides the
        # OBJECT name, which the v2 name joins read for C
        tuples.append("(%d,0,'1','%s','%s','%s','%s',0,'%s','%s',"
                      "'%s',0,NULL,NULL,NULL)"
                      % (i, pred, subj, sname, ssty, obj, oname, osty))
    out.append(",\n".join(tuples) + ";\n")
    return "\n".join(out)


def _probe_rows():
    """The raw probe rows (subject, object, predicate), repeatable."""
    rows = []

    def add(s, o, p, n):
        rows.extend([(s, o, p)] * n)

    add(A, B_COMP, "PROCESS_OF", 12)
    add(B_COMP, C_AMD, "PART_OF", 15)
    add(A, B_RITUX, "TREATS", 14)
    add(B_RITUX, C_MEMN, "TREATS", 11)
    add(A, B_FQ, "NEG_TREATS", 9)
    add(B_FQ, C_AORTA, "NEG_TREATS", 16)
    add(A, B_GENERIC, "ASSOCIATED_WITH", 12)
    add(B_GENERIC, C_GENERIC_SIDE, "ASSOCIATED_WITH", 18)
    for i in range(200):
        add(B_GENERIC, "C_FLOOR%d" % i, "ASSOCIATED_WITH", 10)
    add(A, B_THYM, "ASSOCIATED_WITH", 20)
    add(B_THYM, C_MYOC, "ASSOCIATED_WITH", 12)
    add(A, C_MYOC, "ASSOCIATED_WITH", 30)
    add(A, C_AMD, "ASSOCIATED_WITH", 2)
    return rows


def test_20_sql_dump_form_flags_identically():
    """The SQL-dump corpus (the staged VER43 form) must produce the
    SAME flags as the CSV form - the two readers agree on the row
    stream, escapes and all."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "semmedVER43_R_PREDICATION.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows()))
    out = os.path.join(d, "out")
    tsv, md, n, tot = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t20")
    _, rows = _tsv(tsv)
    order = [(r["b"], r["c"]) for r in rows]
    assert order[0] == (B_RITUX, C_MEMN), order
    assert order[1] == (B_COMP, C_AMD), order
    assert (B_FQ, C_AORTA) in order[:4], order
    fq = [r for r in rows if r["b"] == B_FQ and r["c"] == C_AORTA][0]
    assert int(fq["bc_neg"]) == 16 and int(fq["bc_pos"]) == 0
    assert not any(r["c"] == A for r in rows)
    assert not any(r["c"] == C_MYOC for r in rows)  # the non-gap holds
    assert order[-1][0] == B_GENERIC, order          # the floor holds
    with open(md, encoding="utf-8") as f:
        assert "SQL dump" in f.read()


def test_21_sql_shape_gate_bites():
    """A .sql.gz that is NOT the PREDICATION dump aborts LOUD -
    never a silent misparse (the trusted-source-gate doctrine)."""
    import gzip
    d = tempfile.mkdtemp()
    bad = os.path.join(d, "wrong_table.sql.gz")
    with gzip.open(bad, "wt", encoding="latin-1") as f:
        f.write("-- MySQL dump\nCREATE TABLE `SENTENCE` (x int);\n"
                "INSERT INTO `SENTENCE` VALUES (1);\n")
    try:
        next(ls.iter_sql(bad))   # iter_sql is a GENERATOR - consume
        # to force the shape gate (found in rehearsal: a bare call
        # only creates the generator and the gate never runs)
        raise AssertionError("the SQL shape gate did not bite")
    except ls.CorpusShapeError as exc:
        assert "PREDICATION" in str(exc), exc


def test_22_sql_tuple_split_across_chunks_completes():
    """The census's chunk-boundary carry: a tuple split across two
    read chunks must still parse (the unmatched tail carries into
    the next chunk)."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "split.sql.gz")
    text = _sql_dump(_probe_rows())
    cut = text.find("INSERT INTO") + 200   # mid-first-tuple
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(text[:cut] + "\n" + text[cut:])
    out = os.path.join(d, "out")
    tsv, _, n, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t22")
    assert n > 0
    _, rows = _tsv(tsv)
    assert any(r["b"] == B_COMP and r["c"] == C_AMD for r in rows)


def test_17_anchor_never_a_candidate_c():
    """THE DEGENERATE TRIANGLE (found live in the sandbox demo): a
    direct-A concept (myocarditis, AC=30) enters the B-set, and its
    pairs BACK TO A would pass every gate (ac[A] reads 0) and top
    the ranking as A-B-A - never a Swanson shape. The anchor must
    never appear as C, and no triangle row may flag."""
    tsv, _, n, tot = _scan("t17")
    _, rows = _tsv(tsv)
    for r in rows:
        assert r["c"] != A, ("the anchor flagged as its own C: %r" % r)
        assert r["b"] != r["c"], ("a self-pair flagged: %r" % r)


def test_18_the_real_flags_top_after_the_triangle_fix():
    """Post-fix, the ranked output is the real Swanson shapes in
    score order, with the floor trap demoted at the bottom."""
    tsv, _, _, _ = _scan("t18", top=10)
    _, rows = _tsv(tsv)
    order = [(r["b"], r["c"]) for r in rows]
    assert order[0] == (B_RITUX, C_MEMN), order
    assert order[1] == (B_COMP, C_AMD), order
    assert (B_FQ, C_AORTA) in order[:4], order
    assert order[-1][0] == B_GENERIC, order  # the floor sits last





B_MEGA = "C_MEGAHUB"
C_MEGA_SIDE = "C_MEGA_C"


def _mega_corpus_rows():
    """THE PRODUCTION-FINDING TRAP (live v1 run, Dec 31: B=C0030705,
    Btot=19.9M, swept the whole top-50 because raw BC magnitudes
    overwhelmed spec): a mega-hub with a huge-BC pair must NOT
    outrank a specific B's focused pair under the V2 symmetric
    score, though it WOULD under v1."""
    rows = []
    def add(s, o, p, n):
        rows.extend([(s, o, p)] * n)
    add(A, B_COMP, "PROCESS_OF", 12)
    add(B_COMP, C_AMD, "PART_OF", 15)          # focused pair
    add(A, B_MEGA, "ASSOCIATED_WITH", 12)      # same AB as complement
    add(B_MEGA, C_MEGA_SIDE, "ASSOCIATED_WITH", 2000)  # huge BC
    add(B_MEGA, "C_MNOISE%d", "ASSOCIATED_WITH", 0)
    for i in range(2988):                       # inflate the hub total
        add(B_MEGA, "C_MNOISE%d" % i, "ASSOCIATED_WITH", 1)
    return rows


def test_23_v2_symmetric_score_demotes_the_mega_hub():
    """The live v1 failure, pinned: under v1 the mega pair scores
    (12 x 12/3000) x 2000 = 96 - above complement->AMD's 80; under
    v2 it scores 12 x (12/3000) x (2000/3000) = 0.032 vs the focused
    pair's 12 x 0.444 x 0.556 = 2.96 - demoted ~90x."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "mega.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_mega_corpus_rows()))
    out = os.path.join(d, "out")
    tsv, _, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t23")
    _, rows = _tsv(tsv)
    comp = [r for r in rows if r["b"] == B_COMP and r["c"] == C_AMD][0]
    mega = [r for r in rows if r["b"] == B_MEGA
            and r["c"] == C_MEGA_SIDE]
    assert mega, "the mega pair should PASS the gates - the demotion"
    " is in the score"
    assert float(mega[0]["score"]) < float(comp["score"]), (
        "the mega-hub outranked a focused pair - v2 symmetric "
        "weighting failed")
    # and the ranking reflects it
    order = [(r["b"], r["c"]) for r in rows]
    assert order[0] == (B_COMP, C_AMD), order


def test_24_names_ride_the_output():
    """The v2 display refinement: b_name/c_name joined from the
    corpus tuples (first-seen name, the escaped-quote test path)."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "names.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows()))
    out = os.path.join(d, "out")
    tsv, md, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t24")
    _, rows = _tsv(tsv)
    hit = [r for r in rows if r["b"] == B_COMP and r["c"] == C_AMD][0]
    assert hit["b_name"].startswith("O C_COMPLEMENT"), hit
    assert "O'Neil" in hit["b_name"], hit  # the unq() escape path
    assert "O'Neil" in hit["c_name"], hit
    with open(md, encoding="utf-8") as f:
        assert "O'Neil" in f.read()  # names ride the report

# ---- v3: the preregistration spine + the declared semtype gate
# (the automation design, Dec 31 2026: declared-not-tuned)

def _probe_rows_v3():
    """The probe corpus WITH semtypes: the v2 noise classes encoded
    as their real UMLS classes so the declared gate can bite them -
    dsyn diseases pass, orgm animals / bdsu specimens / spat anatomy
    / orgf functions all fall to the declared allowlist."""
    rows = []
    def add(s, o, p, n, ss, os_):
        rows.extend([(s, o, p, ss, os_)] * n)
    # the discovery-class shapes (all dsyn C's)
    add(A, B_COMP, "PROCESS_OF", 12, "dsyn", "aapp")
    add(B_COMP, C_AMD, "PART_OF", 15, "aapp", "dsyn")
    add(A, B_RITUX, "TREATS", 14, "dsyn", "phsu")
    add(B_RITUX, C_MEMN, "TREATS", 11, "phsu", "dsyn")
    # the v2 noise classes with their real semtypes
    add(A, B_GENERIC, "ASSOCIATED_WITH", 12, "dsyn", "bdsu")
    add(B_GENERIC, C_GENERIC_SIDE, "ASSOCIATED_WITH", 18, "bdsu", "orgm")
    add(A, "C_THYM", "ASSOCIATED_WITH", 20, "dsyn", "neop")
    add("C_THYM", "C_CAVIA", "ASSOCIATED_WITH", 30, "neop", "orgm")
    add(A, "C_MUSCL", "ASSOCIATED_WITH", 20, "dsyn", "tisu")
    add("C_MUSCL", "C_DIAPH", "ASSOCIATED_WITH", 30, "tisu", "spat")
    return rows


def _prereg_file(tmpdir, allow_c, phen="", popb=""):
    path = os.path.join(tmpdir, "lbd_prereg.tsv")
    with open(path, "w", encoding="utf-8") as f:
        f.write("# synthetic prereg for tests\n"
                "measure\tsymmetric_specificity_v2\n"
                "semtype_allow_c\t%s\n"
                "semtype_allow_b\t\n"
                "semtype_phenotype_c\t%s\n"
                "b_population\t%s\n"
                % (allow_c, phen, popb))
    return path


def test_25_declared_semtype_gate_bites():
    """The declared gate excludes the noise classes by their REAL
    semtypes: orgm (Cavia), spat (diaphragm) fall; dsyn (AMD,
    membranous) pass. The report carries the prereg sha + the
    allowlist echo; the TSV carries c_semtype."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "probe_v3.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v3()))
    pr = _prereg_file(d, "dsyn,neop")
    out = os.path.join(d, "out")
    tsv, md, n, tot = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t25",
                             *ls.load_prereg(pr))
    _, rows = _tsv(tsv)
    cs = {r["c"] for r in rows}
    assert C_AMD in cs and C_MEMN in cs, cs       # dsyn passes
    assert "C_CAVIA" not in cs, cs                # orgm gated out
    assert "C_DIAPH" not in cs, cs                # spat gated out
    assert "C_GENERIC_SIDE" not in cs, cs         # orgm gated out
    with open(md, encoding="utf-8") as f:
        text = f.read()
    assert "prereg file sha256:" in text
    assert "semtype_allow_c: dsyn,neop" in text
    assert "excluded by the declared semtype gate:" in text
    amd = [r for r in rows if r["c"] == C_AMD][0]
    assert amd["c_semtype"] == "dsyn", amd


def test_26_no_prereg_means_gated_undeclared():
    """No prereg file = NO semtype gate, and the report SAYS so
    (an ungated scan, disclosed) - never a silent default gate."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "probe_v3b.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v3()))
    out = os.path.join(d, "out")
    tsv, md, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t26")
    _, rows = _tsv(tsv)
    assert any(r["c"] == "C_CAVIA" for r in rows)   # ungated: passes
    with open(md, encoding="utf-8") as f:
        assert "prereg: NONE" in f.read()


def test_27_empty_allowlist_is_no_gate():
    """A prereg with an EMPTY semtype_allow_c = ungated, declared
    as such (the empty string parses to None)."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "probe_v3c.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v3()))
    pr = _prereg_file(d, "")
    out = os.path.join(d, "out")
    tsv, md, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t27",
                            *ls.load_prereg(pr))
    _, rows = _tsv(tsv)
    assert any(r["c"] == "C_CAVIA" for r in rows)
    with open(md, encoding="utf-8") as f:
        assert "semtype_allow_c: " in f.read()


def test_28_independence_property_chance_connector_scores_zero():
    """The axiomatic half (the suite's synthetic null): a CHANCE
    connector - B's A-share and C-share both at corpus average -
    scores orders of magnitude below a specific B's focused pair.
    score(chance) ~ AB x (AB/Btot) x (BC/Btot) where both fractions
    are ~corpus average; the focused pair's fractions are 10-100x
    above it."""
    import gzip
    d = tempfile.mkdtemp()
    rows = []
    # the CHANCE connector: uniformly connected (both fractions at
    # corpus average) - 10 A's x 100 rows + 10 D's x 100 rows
    for i in range(1000):
        rows.append(("C_A%d" % (i % 10), "C_CHANCE", "ASSOC",
                     "dsyn", "aapp"))
        rows.append(("C_CHANCE", "C_D%d" % (i % 10), "ASSOC",
                     "aapp", "dsyn"))
    # the FOCUSED pair: B_COMP attends to A0 and AMD almost
    # exclusively (both fractions near their ceiling)
    rows.extend([("C_A0", B_COMP, "PROCESS_OF", "dsyn", "aapp")] * 50)
    rows.extend([(B_COMP, C_AMD, "PART_OF", "aapp", "dsyn")] * 20)
    gz = os.path.join(d, "null.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(rows))
    out = os.path.join(d, "out")
    tsv, _, _, _ = ls.scan(gz, {"C_A0"}, 5, 5, 5, 10, out, "t28")
    _, ranked = _tsv(tsv)
    focused = [r for r in ranked if r["b"] == B_COMP
               and r["c"] == C_AMD]
    chance = [r for r in ranked if r["b"] == "C_CHANCE"]
    assert focused, ranked
    fs = float(focused[0]["score"])
    if chance:
        cs = max(float(r["score"]) for r in chance)
        # focused: 50 x (50/70) x (20/70) ~= 10.2; chance:
        # 100 x 0.05 x 0.05 = 0.25 - an order of magnitude apart
        assert cs < fs / 10.0, (
            "the chance connector scored within an order of"
            " magnitude of the focused pair - the independence"
            " property failed: %r vs %r" % (cs, fs))


def test_29_measure_check_reports_stringency():
    import gzip
    import io
    import contextlib
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "mc.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows()))
    out = os.path.join(d, "out")
    tsv, _, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t29")
    sys.path.insert(0, TOOLS_PATH)
    import lbd_measure_check as mc
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mc.check(tsv, [1, 5])
    text = buf.getvalue()
    assert rc == 0
    assert "score quartiles:" in text
    assert "top-k stringency" in text
    assert "k=  1:" in text
    assert "HONEST DISCLOSURES" in text


# ---- v4: the three-channel split (the PI amendment ruling)
# (entity = primary discovery; phenotype = finding/symptom
# secondary; epi = population-B comorbidity; ungated = legacy)

def _probe_rows_v4():
    """The v3 probe corpus plus the three channel archetypes:
    - Patients-class B (patn) bridging to a disease (the epi shape)
    - a finding C (fndg) on a normal B (the phenotype shape)
    - the entity shapes as before."""
    rows = list(_probe_rows_v3())
    # the anchor-side rows carry A as SUBJECT (the fixture-authoring
    # slip: C_A0 never entered the B-set and both channel tests
    # failed on their own fixture)
    rows.extend([(A, "C_PATIENTS", "ASSOC", "dsyn", "patn")] * 12)
    rows.extend([("C_PATIENTS", "C_CANCER", "ASSOC", "patn", "neop")]
                * 20)
    rows.extend([(B_COMP, "C_TREMOR", "PART_OF", "aapp", "fndg")] * 12)
    return rows


def test_30_patients_b_lands_in_epi_channel():
    """The SemRep grammatical surface (B semtype patn): its disease
    C's route to the EPI channel, never mixed into entity flags."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "v4a.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v4()))
    pr = _prereg_file(d, "dsyn,neop", phen="fndg,acab,sosy",
                      popb="patn,popg,human")
    out = os.path.join(d, "out")
    tsv, md, n, tot = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t30",
                             *ls.load_prereg(pr))
    _, rows = _tsv(tsv)
    epi = [r for r in rows if r["channel"] == "epi"]
    assert epi, rows
    assert all(r["b"] == "C_PATIENTS" for r in epi), epi
    assert any(r["c"] == "C_CANCER" for r in epi), epi
    ent = [r for r in rows if r["channel"] == "entity"]
    assert all(r["b"] != "C_PATIENTS" for r in ent), ent
    with open(md, encoding="utf-8") as f:
        text = f.read()
    assert "channel: epi" in text and "channel: entity" in text
    assert "b_population: patn,popg,human" in text


def test_31_fndg_c_lands_in_phenotype_channel():
    """A finding C (fndg) on a normal B routes to phenotype, its own
    secondary ranking - kept per Kostoff's warning, never dropped."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "v4b.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v4()))
    pr = _prereg_file(d, "dsyn,neop", phen="fndg,acab,sosy",
                      popb="patn,popg,human")
    out = os.path.join(d, "out")
    tsv, _, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t31",
                           *ls.load_prereg(pr))
    _, rows = _tsv(tsv)
    phen = [r for r in rows if r["channel"] == "phenotype"]
    assert any(r["c"] == "C_TREMOR" for r in phen), rows
    assert all(int(r["rank"]) >= 1 for r in phen), phen  # TSV strings


def test_32_entity_channel_keeps_the_discovery_flags():
    """The primary list is unchanged by the split: AMD and MEMN stay
    rank 1-2 of entity, exactly the v3 shape."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "v4c.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v4()))
    pr = _prereg_file(d, "dsyn,neop", phen="fndg,acab,sosy",
                      popb="patn,popg,human")
    out = os.path.join(d, "out")
    tsv, _, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t32",
                           *ls.load_prereg(pr))
    _, rows = _tsv(tsv)
    ent = [r for r in rows if r["channel"] == "entity"]
    assert [(r["b"], r["c"]) for r in ent][:2] == [(B_RITUX, C_MEMN),
                                                  (B_COMP, C_AMD)], ent


def test_33_ungated_legacy_channel_without_prereg():
    """No prereg = the single ungated legacy channel (channel ""),
    back-compat with every v1-v3 scan - the split NEVER applies
    silently."""
    import gzip
    d = tempfile.mkdtemp()
    gz = os.path.join(d, "v4d.sql.gz")
    with gzip.open(gz, "wt", encoding="latin-1") as f:
        f.write(_sql_dump(_probe_rows_v4()))
    out = os.path.join(d, "out")
    tsv, md, _, _ = ls.scan(gz, {A}, 5, 5, 5, 10, out, "t33")
    _, rows = _tsv(tsv)
    assert all(r["channel"] == "" for r in rows), rows
    with open(md, encoding="utf-8") as f:
        assert "ungated" in f.read()


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                RESULTS["pass"] += 1
                print("PASS %s" % name)
            except AssertionError as exc:
                RESULTS["fail"] += 1
                print("FAIL %s: %s" % (name, exc))
    print("\n%d passed, %d failed"
          % (RESULTS["pass"], RESULTS["fail"]))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())