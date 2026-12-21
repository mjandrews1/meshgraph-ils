#!/usr/bin/env python3
"""apply_cite_test.py - the citations-contract route test applier
(Dec 19 2026).

ONE file, ONE insertion: ils/tests/test_opac_routes.py gains one test
pinning the citation layer's wire contract - every citation record
carries citations (a list, honestly possibly empty) + citations_total
(the true count, always >= the rendered window), and non-empty rows
carry exactly the enriched shape {work_id, title, year, first_author},
the titleless-skipped class rendering empty strings, never errors.

SELF-ANCHORED like its sibling (the Dec 18 PI ruling's idiom): the
facet's first row names a real work; the test asks that work's record
and asserts the contract regardless of whether the work cites widely,
narrowly, or not at all - honest empty included.

APPLY DISCIPLINE: anchor = the sibling test's def line (unique);
marker refusal; drift = named refusal, zero writes. After apply: git
diff, commit, run the suite - expect 18 passed (17 + this).

Usage (in the guest, from the repo root):
  cd /opt/meshgraph-ils
  python3 apply_cite_test.py
"""
import os
import sys

ANCHOR = '''def test_citation_route_answers_live_work(client):
'''

NEW_TEST = '''def test_citation_route_carries_citations_fields(client):
    """Citation-layer slice (Dec 19 2026): every citation record must
    carry the citations contract - a list (honestly possibly empty)
    plus citations_total (the true count, always >= the rendered
    window); non-empty rows carry exactly the enriched shape
    {work_id, title, year, first_author}, the titleless-skipped class
    rendering empty strings, never errors."""
    r = client.get("/opac/facet/D009157")
    assert r.status_code == 200, r.text
    rows = r.json()["results"]
    assert rows, "the live MG facet answered empty - corpus state?"
    c = client.get("/opac/citation/" + rows[0]["work_id"])
    assert c.status_code == 200, c.text
    rec = c.json()["results"][0]
    assert "citations" in rec, "citations field missing from record"
    assert "citations_total" in rec, "citations_total missing"
    assert isinstance(rec["citations"], list)
    assert isinstance(rec["citations_total"], int)
    assert rec["citations_total"] >= len(rec["citations"]), \\
        "true count below the rendered window - impossible shape"
    for ct in rec["citations"]:
        assert set(ct) == {"work_id", "title", "year", "first_author"}
        assert isinstance(ct["work_id"], str) and ct["work_id"]


'''

MARKER = "def test_citation_route_carries_citations_fields(client):"


def main():
    path = os.path.join(os.getcwd(), "ils", "tests", "test_opac_routes.py")
    if not os.path.isfile(path):
        print("APPLY REFUSED: no ils/tests/test_opac_routes.py under %s "
              "(run me from the repo root)" % os.getcwd(),
              file=sys.stderr)
        return 1
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    if MARKER in text:
        print("APPLY REFUSED: already applied (the test is present); "
              "nothing written", file=sys.stderr)
        return 1
    n = text.count(ANCHOR)
    if n != 1:
        print("APPLY REFUSED: anchor found %d times (expected exactly "
              "1); nothing written - paste the test region if this is "
              "drift" % n, file=sys.stderr)
        return 1

    text = text.replace(ANCHOR, NEW_TEST + ANCHOR, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

    print("APPLIED: the citations-contract test, inserted above the "
          "self-anchored live-work test.")
    print("REVIEW: git diff, commit, then the suite - expect 18 "
          "passed (17 + this).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
