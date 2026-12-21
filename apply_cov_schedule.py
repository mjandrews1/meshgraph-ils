#!/usr/bin/env python3
"""apply_cov_schedule.py - the coverage-schedule applier (Dec 19 2026).

ONE file, TWO insertions: ils/tools/coverage_ledger.py learns the two
families the ledger's first live run just flagged UNKNOWN - abs
(abstracts, Dec 19 baseline) and cites (the citation layer, Dec 19
baseline). The alarm was the tool working; this applier is its honest
close: both families are PENDING-with-reason (baseline complete,
refresh deliberately deferred - they ride the staged pubmed bucket
files at the next refresh touch), never a fake schedule entry.

INSERT 1: two rows in the SCHEDULE list, after the avail entry
(both 5-tuples, status pending, max_age None - the pending shape).
INSERT 2: two lines in the module docstring's schedule-side comment,
so the printed contract and the code stay the same document.

APPLY DISCIPLINE (the standing contract): both anchors verified
EXACTLY ONCE and the marker absent BEFORE any write; loud refusal on
drift; git is the review surface. After apply: git diff, commit, then
rerun the wrapper - the expectation is 12 rows, UNKNOWN=0, PENDING=6,
exit=0.

Usage (in the guest, from the repo root):
  cd /opt/meshgraph-ils
  python3 apply_cov_schedule.py
"""
import os
import sys

ANCHOR_SCHED = '''    ("avail", None, "pending",
     "loader landed Dec 15 2026 (crossref+unpaywall evidence, the "
     "availability attribute's sources); operator-run DOI-budget "
     "baseline fill first, weekly maintenance cron at the next "
     "74-refresh touch", None),
'''

ROWS_SCHED = '''    ("abs", None, "pending",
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
'''

ANCHOR_DOC = '''               avail   (corpus-level)                          pending
               openlibrary (corpus-level)                      scheduled 35d
'''

ROWS_DOC = '''               avail   (corpus-level)                          pending
               abs     (corpus-level)                          pending
               cites   (corpus-level)                          pending
               openlibrary (corpus-level)                      scheduled 35d
'''

MARKER = '("abs", None, "pending",'


def main():
    path = os.path.join(os.getcwd(), "ils", "tools", "coverage_ledger.py")
    if not os.path.isfile(path):
        print("APPLY REFUSED: no ils/tools/coverage_ledger.py under %s "
              "(run me from the repo root)" % os.getcwd(),
              file=sys.stderr)
        return 1
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    if MARKER in text:
        print("APPLY REFUSED: already applied (the abs schedule row is "
              "present); nothing written", file=sys.stderr)
        return 1
    for name, anchor in (("SCHEDULE", ANCHOR_SCHED),
                         ("docstring", ANCHOR_DOC)):
        n = text.count(anchor)
        if n != 1:
            print("APPLY REFUSED: %s anchor found %d times (expected "
                  "exactly 1); nothing written - paste the region if "
                  "this is drift" % (name, n), file=sys.stderr)
            return 1

    text = text.replace(ANCHOR_SCHED, ANCHOR_SCHED + ROWS_SCHED, 1)
    text = text.replace(ANCHOR_DOC, ROWS_DOC, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

    print("APPLIED: coverage_ledger.py learns the abs + cites families "
          "(SCHEDULE rows + docstring lines, both PENDING-with-reason).")
    print("REVIEW: git diff, commit, then rerun the wrapper - expect "
          "12 rows, UNKNOWN=0, PENDING=6, exit=0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
