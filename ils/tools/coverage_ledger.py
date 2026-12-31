#!/usr/bin/env python3
r"""coverage_ledger.py - the refresh-coverage ledger check (issue 3,
the refresh-scheduling slice's missing half: the freshness alarms
(RefreshStale/RefreshFailed) say WHETHER a scheduled run happened;
this tool says whether THE SCHEDULE ITSELF IS COMPLETE AND CURRENT -
the supplement-gap class generalized before CTIS / legacy-EUCTR /
preprints / Crossref re-create it: any source or query that HAS
loaded must be either SCHEDULED or recorded PENDING with a reason,
anything scheduled must have run evidence, and anything scheduled
must have run WITHIN ITS CADENCE).

THE RECONCILIATION (printed-not-assumed; walks the engine, compares
against the in-code SCHEDULE - the schedule definition lives in the
repo so every change to it rides a reviewed push):
  engine side: ^load families (depth-1 walk, caret form) + the pubmed
               per-term runs leaves (the runs VALUE carries the term
               as its first field "term,seen,distinct,writes,skips,
               rate/s,flag"; the runs KEY is the run ts; the
               ^load("pubmed","term") leaf is NEVER read - the last
               loader run overwrites it, so under a two-term schedule
               it flaps weekly and is evidence of nothing).
  schedule side (source, term|None, status, note, max_age_s):
               pubmed  Myasthenia Gravis[MeSH Terms]             scheduled 8d
               pubmed  myasthenia gravis AND pubmednotmedline[sb] scheduled 8d
               ctis    (corpus-level)                          scheduled 8d
               marc    (corpus-level)                          scheduled 35d
               ctgov   (corpus-level)                          pending
               euctr   (corpus-level)                          pending
               mesh    (corpus-level)                          pending
               rxnorm  (corpus-level)                          pending
               avail   (corpus-level)                          pending
               abs     (corpus-level)                          pending
               cites   (corpus-level)                          pending
               openlibrary (corpus-level)                      scheduled 35d
  verdicts: OK           loaded/ran, scheduled, within cadence
            PENDING      loaded, refresh deliberately not yet
                         scheduled (the note carries the reason)
            NOT-LOADED   schedule entry whose source never loaded
                         (no alarm: pre-baseline is a state, not a
                         failure)
            MISSING      SCHEDULED but no run evidence (ALARM)
            STALE        scheduled, evidenced, but the last run is
                         older than its cadence budget (ALARM - the
                         dead-cron class: last week's run is the
                         final evidence a dead cron ever leaves)
            UNKNOWN      loaded but neither scheduled nor pending
                         (ALARM - the silent-staleness class this
                         tool exists to catch)

FRESHNESS SCOPE, RULED (the design decision this tool settles):
cadence freshness lives HERE, not in per-source Prometheus rules -
the ledger runs weekly against a weekly refresh, sees every source
uniformly (the three new issue-3 labels AND future ones), and one
alarm per failure class stays honest. Cost, recorded: a weekly check
cannot be more punctual than the refresh it checks (worst case a
dead cron surfaces at the NEXT Tuesday check), and the ledger cannot
observe ITS OWN death (the deferred RefreshStale{source="coverage"}
rule owns that half; queued for the next observability apply).
RefreshStale{pubmed}/{marc} and RefreshFailed remain live for the
two original sources; overlap on those two is accepted honest noise.

Runs under the ils-refresh.sh wrapper as source "coverage" (the EXIT
trap writes meshgraph_refresh_success{source="coverage"} and
last_success, so RefreshFailed covers a nonzero exit with ZERO new
alert plumbing). Exit 0 whenever the census ran (alarms are data, the WARN block); nonzero only when the census itself could not run. (Timer-era ruling Dec 30 2026; was: exit 1 on any alarm.)

Walk idiom: caret-form varnames, yottadb.subscript_next with the
YDBNodeEnd advance (the 13a live-pinned probe idiom), byte subscripts
decoded. Local helper by design: the tranche-2 ywalk consolidation
point is recorded, not pre-empted (tools keep the blast radius zero).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "load"))
import engine_access  # noqa: E402  (the queue-21 shared helpers)

LOAD_GLOBAL = "^load"
WEEK_S = 691200    # 8 days: weekly Tue cadence + jitter headroom
MONTH_S = 3024000  # 35 days: the marc monthlies precedent
TERM_BASE = "Myasthenia Gravis[MeSH Terms]"
TERM_SUPP = "myasthenia gravis AND pubmednotmedline[sb]"

SCHEDULE = [
    # (family, term_or_None, status, note, max_age_s)
    ("pubmed", TERM_BASE, "scheduled",
     "weekly Tue 03:10 UTC (74-refresh pubmed cron)", WEEK_S),
    ("pubmed", TERM_SUPP, "scheduled",
     "weekly Tue 03:20 UTC (74-refresh pubmed-supplement cron, "
     "Option A)", WEEK_S),
    ("ctis", None, "scheduled",
     "weekly Tue 03:40 UTC (74-refresh ctis cron: refresh + load)",
     WEEK_S),
    ("marc", None, "scheduled",
     "monthly 2nd 03:40 UTC (74-refresh marc cron: monthlies + "
     "join)", MONTH_S),
    ("ctgov", None, "pending",
     "baseline complete; incremental REST watermark crawl un-probed "
     "(the probe slice owns it)", None),
    ("euctr", None, "pending",
     "legacy EU-CTR probe complete (REST-download tier, bydates "
     "feed); loader pending", None),
    ("mesh", None, "pending",
     "baseline complete; annual-release refresh design deferred",
     None),
    ("rxnorm", None, "pending",
     "baseline complete; refresh design deferred (family rxnorm, fixed Dec 9 live)", None),
    ("avail", None, "pending",
     "loader landed Dec 15 2026 (crossref+unpaywall evidence, the "
     "availability attribute's sources); operator-run DOI-budget "
     "baseline fill first, weekly maintenance cron at the next "
     "74-refresh touch", None),
    ("abs", None, "pending",
     "abstracts baseline complete Dec 19 2026 (17,921 works, verbatim "
     "text from the staged pubmed bucket files); refresh design "
     "deferred - rides the staged pubmed buckets at the next refresh "
     "touch (flagged UNKNOWN by the ledger's first live run Dec 19; "
     "this entry is that alarm's honest close)", None),
    ("cites", None, "pending",
     "citation-layer baseline complete Dec 19 2026 (92,376 directed "
     "cites edges from the staged pubmed bucket files, PMID_-work-id "
     "namespace); refresh design deferred - rides the staged pubmed "
     "buckets, the rebuild cadence re-projects cite_edge (flagged "
     "UNKNOWN by the same first live ledger run)", None),
    ("openlibrary", None, "scheduled",
     "monthly staged dump re-run (operator stages storage -> guest; "
     "the loader never downloads; churn-gated); baseline Dec 15 2026 "
     "full pass: 319,679/486,051 keyed monographs enriched; OCLN join "
     "deferred (no marc 035 attribute exists)", MONTH_S),
]

ALARM_VERDICTS = ("MISSING", "STALE", "UNKNOWN")


def _walk_subs(ydb, name, subs):
    """Next-subscript iteration under (name, subs): caret form, the
    YDBNodeEnd advance (13a live-pinned), byte subscripts decoded."""
    res = []
    cur = ""
    while True:
        try:
            nxt = ydb.subscript_next(name, tuple(subs) + (cur,))
        except ydb.YDBNodeEnd:
            return res
        if nxt is None:
            return res
        s = nxt.decode("utf-8") if isinstance(nxt, bytes) else str(nxt)
        if s == cur:
            return res
        res.append(s)
        cur = s


def pubmed_term_evidence(ydb):
    """{term: last_run_ts} off the runs leaves. The term is the
    value's first comma field; the ts subscript is the run start."""
    out = {}
    for ts in _walk_subs(ydb, LOAD_GLOBAL, ("pubmed", "runs")):
        val = engine_access.yget(ydb, LOAD_GLOBAL,
                                 ("pubmed", "runs", ts))
        if not val:
            continue
        term = val.split(",")[0]
        if term and (term not in out or ts > out[term]):
            out[term] = ts
    return out


def family_evidence(ydb, family):
    """(loaded, asof_or_None): loaded = the family carries ANY ^load
    bookkeeping; asof = the family's asof leaf when present."""
    subs = _walk_subs(ydb, LOAD_GLOBAL, (family,))
    if not subs:
        return False, None
    return True, engine_access.yget(ydb, LOAD_GLOBAL, (family, "asof"))


def _age(now, ts):
    """(age_s, ok): ok False when ts is not a unix-epoch int string
    (honest: no freshness verdict on unparseable evidence, printed
    in the detail, never a gate)."""
    try:
        return now - int(ts), True
    except (TypeError, ValueError):
        return None, False


def build_ledger(ydb, now=None):
    """(rows, alarms): rows = (family, term, status, verdict, detail)
    for every schedule entry and every engine-side unknown; alarms =
    the MISSING/STALE/UNKNOWN subset."""
    if now is None:
        now = int(time.time())
    families = _walk_subs(ydb, LOAD_GLOBAL, ())
    terms = (pubmed_term_evidence(ydb)
             if "pubmed" in families else {})
    sched_families = set(f for f, _t, _s, _n, _a in SCHEDULE)
    sched_pairs = set((f, t) for f, t, _s, _n, _a in SCHEDULE)
    rows, alarms = [], []

    def add(fam, term, status, verdict, detail):
        rows.append((fam, term, status, verdict, detail))
        if verdict in ALARM_VERDICTS:
            alarms.append("%s%s: %s (%s)"
                          % (fam, " term=%r" % term if term else "",
                             verdict, detail))

    def freshness(now, ts, max_age, detail):
        """detail + (stale?, ) for a scheduled entry with evidence."""
        age, ok = _age(now, ts)
        if not ok:
            return "OK", "%s asof=%r (non-epoch evidence: no " \
                   "freshness verdict)" % (detail, ts)
        if max_age is not None and age > max_age:
            return "STALE", "%s last run %.1fd ago (budget %.1fd)" \
                   % (detail, age / 86400.0, max_age / 86400.0)
        return "OK", "%s last run %.1fd ago (within budget)" \
               % (detail, age / 86400.0)

    for fam, term, status, note, max_age in SCHEDULE:
        if fam == "pubmed":
            ts = terms.get(term)
            if ts is None:
                verdict = ("MISSING" if status == "scheduled"
                           else "NOT-LOADED")
                add(fam, term, status, verdict,
                    "no runs leaf for this term (%s)" % note)
            elif status == "scheduled":
                verdict, detail = freshness(
                    now, ts, max_age,
                    "scheduled %s;" % note)
                add(fam, term, status, verdict, detail)
            else:
                add(fam, term, status, "PENDING",
                    "loaded, refresh deferred (%s)" % note)
            continue
        loaded, asof = family_evidence(ydb, fam)
        if not loaded:
            verdict = ("MISSING" if status == "scheduled"
                       else "NOT-LOADED")
            add(fam, term, status, verdict,
                "no ^load bookkeeping (%s)" % note)
        elif status == "scheduled":
            verdict, detail = freshness(
                now, asof, max_age, "scheduled %s;" % note)
            add(fam, term, status, verdict, detail)
        else:
            add(fam, term, status, "PENDING",
                "loaded, refresh deferred (%s)" % note)

    for fam in families:
        if fam not in sched_families:
            _loaded, _asof = family_evidence(ydb, fam)
            add(fam, None, "none", "UNKNOWN",
                "loaded family with no schedule entry")
        elif fam == "pubmed":
            for term, ts in sorted(terms.items()):
                if (fam, term) not in sched_pairs:
                    add(fam, term, "none", "UNKNOWN",
                        "loaded term with no schedule entry "
                        "(last run ts=%s)" % ts)
    return rows, alarms


def cmd_check(ydb, out, now=None):
    """Print the ledger; returns 0 whenever the census ran (the
    timer-era ruling Dec 30 2026: alarms are the WARN data block,
    never a nonzero exit - exit 1 would loop Restart=on-failure
    forever; nonzero is reserved for the census-itself-cannot-run
    class)."""
    rows, alarms = build_ledger(ydb, now=now)
    counts = {}
    for _f, _t, _s, verdict, _d in rows:
        counts[verdict] = counts.get(verdict, 0) + 1
    out("coverage ledger: %d entries (%s)"
        % (len(rows),
           " ".join("%s=%d" % kv for kv in sorted(counts.items()))))
    for fam, term, status, verdict, detail in sorted(rows):
        out("  %-9s %-9s %-9s %s"
            % (fam, verdict, status, detail)
            + (" term=%r" % term if term else ""))
    if alarms:
        out("  WARN: %d coverage alarms:" % len(alarms))
        for a in alarms:
            out("    %s" % a)
        return 0  # TIMER-ERA RULING (Dec 30 2026): alarms are the census payload - data, not failure; the exit code feeds systemd supervision now (exit 1 would loop Restart=on-failure forever). Nonzero = the census itself could not run.
    out("coverage ledger clean")
    return 0


def main(argv=None, ydb=None):
    """ydb None means live (the loader rehearsal seam)."""
    ap = argparse.ArgumentParser(
        description="refresh-coverage ledger check (issue 3)")
    ap.parse_args(argv)
    if ydb is None:
        ydb = engine_access.ensure_ydb_env()

    def out(s):
        print(s, flush=True)  # journal-honest (the full-fetch lesson)

    return cmd_check(ydb, out)


if __name__ == "__main__":
    sys.exit(main())
