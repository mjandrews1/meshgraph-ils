"""test_coverage_ledger.py - the refresh-coverage ledger check tests
(issue 3): schedule reconciliation verdicts (OK / PENDING /
NOT-LOADED / MISSING / UNKNOWN), the pubmed per-term runs-leaf walk
(and the flapping ^load("pubmed","term") leaf NEVER read), the
implicit-intermediate subscript_next semantics of the fake, and
the exit contract (TIMER-ERA RULING Dec 30 2026, aligned with the
tool's own header: exit 0 whenever the census RAN - alarms are the
WARN data block, never a nonzero exit, because exit 1 would loop
Restart=on-failure forever under systemd supervision; nonzero is
reserved for the census-itself-cannot-run class).
Self-contained FakeYDB."""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "load"))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import coverage_ledger as cl  # noqa: E402

TERM_BASE = "Myasthenia Gravis[MeSH Terms]"
TERM_SUPP = "myasthenia gravis AND pubmednotmedline[sb]"


class YDBNodeEnd(Exception):
    pass


class FakeYDB(object):
    """get/set/subscript_next seam. subscript_next mirrors the real
    binding: implicit intermediate nodes exist, subscripts come back
    as bytes, exhaustion raises YDBNodeEnd."""

    YDBNodeEnd = YDBNodeEnd

    def __init__(self):
        self.d = {}

    def set(self, name, subs, value):
        self.d[(name, subs)] = value

    def get(self, name, subs):
        v = self.d.get((name, subs))
        return v.encode("utf-8") if isinstance(v, str) else v

    def subscript_next(self, name, subs):
        prefix = subs[:-1]
        cur = subs[-1]
        kids = set()
        for (n, s) in self.d:
            if n != name or len(s) <= len(prefix):
                continue
            if s[:len(prefix)] != tuple(prefix):
                continue
            k = s[len(prefix)]
            if k > cur:
                kids.add(k)
        if not kids:
            raise YDBNodeEnd()
        return sorted(kids)[0].encode("utf-8")


def add_pubmed(ydb, runs):
    """runs: {ts: term} -> ^load("pubmed","runs",ts) leaves with the
    term as the value's first field, plus the flapping term leaf."""
    for ts, term in runs.items():
        ydb.set("^load", ("pubmed", "runs", ts),
                "%s,100,100,10,90,10/s,full" % term)
    if runs:
        last = runs[max(runs)]
        ydb.set("^load", ("pubmed", "term"), last)  # the flap leaf


def add_family(ydb, fam, asof="1796833138"):
    ydb.set("^load", (fam, "asof"), asof)
    ydb.set("^load", (fam, "release"), "2026-12-09")


GREEN_NOW = 1796834338   # Dec 9 2026 ~05:58 UTC: every green-fixture
                        # evidence is hours old, well inside budget


def run(ydb, now=GREEN_NOW):
    prints = []
    ec = cl.cmd_check(ydb, out=prints.append, now=now)
    return ec, "\n".join(prints)


def test_ledger_clean_green():
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE, "1796833200": TERM_SUPP})
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    ec, text = run(ydb)
    assert ec == 0, text
    assert "coverage ledger clean" in text
    # every scheduled entry OK; pending entries are alarm-free states
    # (PENDING when loaded, NOT-LOADED when the baseline has not run -
    # euctr today)
    for fam, term, status, _note, _age in cl.SCHEDULE:
        hit = [l for l in text.splitlines()
               if l.strip().startswith(fam)
               and (term is None or ("term=%r" % term) in l)]
        assert hit, (fam, term, text)
        verdict = hit[0].split()[1]
        if status == "scheduled":
            assert verdict == "OK", (hit[0], "OK")
        else:
            assert verdict in ("PENDING", "NOT-LOADED", "OK"), hit[0]


def test_unknown_family_alarms():
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE, "1796833200": TERM_SUPP})
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    ydb.set("^load", ("preprints", "asof"), "1796900000")
    ec, text = run(ydb)
    # TIMER-ERA CONTRACT (Dec 30 2026 ruling): the census RAN, so the
    # exit is 0 and the alarm is the WARN data block it printed.
    assert ec == 0, text
    assert "WARN:" in text and "coverage alarms" in text
    assert "UNKNOWN" in text
    assert "preprints" in text
    assert "loaded family with no schedule entry" in text


def test_unknown_pubmed_term_alarms():
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE,
                     "1796833200": TERM_SUPP,
                     "1796900001": "gastroparesis[MeSH Terms]"})
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    ec, text = run(ydb)
    # TIMER-ERA CONTRACT (Dec 30 2026 ruling): the census RAN, so the
    # exit is 0 and the alarm is the WARN data block it printed.
    assert ec == 0, text
    assert "WARN:" in text and "coverage alarms" in text
    assert "gastroparesis" in text
    assert "loaded term with no schedule entry" in text


def test_scheduled_family_missing_alarms():
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE, "1796833200": TERM_SUPP})
    # no ctis / marc bookkeeping at all
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    ec, text = run(ydb)
    # TIMER-ERA CONTRACT (Dec 30 2026 ruling): the census RAN, so the
    # exit is 0 and the alarm is the WARN data block it printed.
    assert ec == 0, text
    assert "WARN:" in text and "coverage alarms" in text
    assert "ctis" in text and "MISSING" in text
    assert "marc" in text and "MISSING" in text


def test_scheduled_pubmed_term_missing_alarms():
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE})  # supplement never ran
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    ec, text = run(ydb)
    # TIMER-ERA CONTRACT (Dec 30 2026 ruling): the census RAN, so the
    # exit is 0 and the alarm is the WARN data block it printed.
    assert ec == 0, text
    assert "WARN:" in text and "coverage alarms" in text
    assert "MISSING" in text
    assert "term=%r" % TERM_SUPP in text


def test_flapping_term_leaf_never_read():
    """The ^load("pubmed","term") leaf is overwritten by whichever
    loader run went LAST; under a two-term schedule it flaps weekly.
    The ledger must read ONLY the runs leaves."""
    ydb = FakeYDB()
    # term leaf says the SUPPLEMENT ran last; runs leaves agree per term
    add_pubmed(ydb, {"1796699401": TERM_BASE, "1796833200": TERM_SUPP})
    ydb.set("^load", ("pubmed", "term"), TERM_SUPP)  # the flap state
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    ec, text = run(ydb)
    assert ec == 0, text
    assert "coverage ledger clean" in text
    # and with the leaf saying the BASELINE ran last: still clean
    ydb.set("^load", ("pubmed", "term"), TERM_BASE)
    ec2, text2 = run(ydb)
    assert ec2 == 0, text2


def test_pending_not_loaded_is_not_an_alarm():
    """PENDING + NOT-LOADED prints as a state, never pages: pre-baseline
    is honest, not a failure (the euctr leg today)."""
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE, "1796833200": TERM_SUPP})
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    # ctgov/mesh/rxn/euctr never loaded
    ec, text = run(ydb)
    assert ec == 0, text
    assert "NOT-LOADED" in text
    lines = text.splitlines()
    for fam in ("ctgov", "mesh", "rxnorm", "euctr", "avail"):
        assert any(l.strip().startswith(fam) for l in lines), fam
    assert "coverage ledger clean" in text


def test_stale_evidence_alarms():
    """The dead-cron class: the schedule is complete and everything
    HAS run - but the last run is older than its cadence budget. The
    weekly check cannot be more punctual than the weekly refresh, so
    this is the alarm a dead cron finally leaves behind."""
    ydb = FakeYDB()
    add_pubmed(ydb, {"1796699401": TERM_BASE, "1796833200": TERM_SUPP})
    add_family(ydb, "ctis")
    add_family(ydb, "marc")
    add_family(ydb, "openlibrary")
    add_family(ydb, "ctgov")
    add_family(ydb, "mesh")
    add_family(ydb, "rxnorm")
    # one week + 100s past the evidence: everything reads STALE
    now = GREEN_NOW + 7 * 86400 + 100
    ec, text = run(ydb, now=now)
    # TIMER-ERA CONTRACT (Dec 30 2026 ruling): the census RAN, so the
    # exit is 0 and the alarm is the WARN data block it printed.
    assert ec == 0, text
    assert "WARN:" in text and "coverage alarms" in text
    assert text.count("STALE") >= 3
    assert "last run 7.0d ago" in text
    # marc's 35-day budget absorbs the same week: NOT stale
    marc_line = [l for l in text.splitlines()
                 if l.strip().startswith("marc")][0]
    assert "OK" in marc_line, marc_line


def test_walk_subs_semantics():
    """The 13a idiom on the fake: from-top (empty start), advance,
    exhaustion via YDBNodeEnd, byte subscripts decoded."""
    ydb = FakeYDB()
    ydb.set("^load", ("b", "asof"), "1")
    ydb.set("^load", ("a", "asof"), "2")
    ydb.set("^load", ("a", "runs", "5"), "x")
    ydb.set("^load", ("a", "runs", "9"), "y")
    fams = cl._walk_subs(ydb, "^load", ())
    assert fams == ["a", "b"], fams
    runs = cl._walk_subs(ydb, "^load", ("a", "runs"))
    assert runs == ["5", "9"], runs
    assert cl._walk_subs(ydb, "^load", ("zzz",)) == []
    terms = cl.pubmed_term_evidence(ydb)  # no pubmed family: empty
    assert terms == {}
