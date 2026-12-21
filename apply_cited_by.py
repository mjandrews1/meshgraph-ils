#!/usr/bin/env python3
"""apply_cited_by.py - the cited-by rendering applier (Dec 20 2026,
the inbound leg's browser half: the record card answers WHO CITES
THIS, mirroring the outbound block exactly).

TWO FILES, THREE EDITS - every anchor printed from the live files
(the doctrine; nothing reconstructed from memory):

FILE 1 ils/opac/serve.py, EDIT 1 (code): the citation build gains
the reverse walk BEFORE its return - db.select(CITE_EDGE_SPACE,
(work_id,), index='dst_src') (the index born with the space in the
Dec 19 slice, so no schema change and NO tarantool restart), each
citing work enriched from the citation space EXACTLY as the outbound
rows are (the DIRECTION: rev rows are (src, dst) - the citing work
is c[0], never c[1] - the rehearsal has a check for precisely this),
the same CITES_WINDOW=200 bound with the true count in
cited_by_total, and the return dict gains cited_by + cited_by_total.

FILE 1 ils/opac/serve.py, EDIT 2 (docstring): the cited-by paragraph
beside the outbound-citations one - the honest notes: the space
carries both 'pubmed' and 'icite' edges (source-agnostic; the tag
lives in the engine), absent = empty-200, window + true count.

FILE 2 ils/tarantool/schema.lua, EDIT 3 (comment): the STALE
provenance note ('pubmed-xml-provenance by construction') is now
wrong - the frontier walk landed 'icite' edges in the same space
with no format swap; the comment gets the honest current state.

DEPLOY (recorded order contract): NO schema change, so NO tarantool
restart - restart ils-opac ONLY after apply + commit.

Usage (in the guest, from the repo root):
  cd /opt/meshgraph-ils
  python3 apply_cited_by.py
"""
import os
import sys

ANCHOR_RETURN = '''    return 200, {"work_id": work_id, "results": [{
        "work_id": t[0], "title": t[1], "year": t[2],
        "indexing_status": t[3], "abs_ptr": t[4],
        "first_author": t[5], "byline": t[6], "doi": t[7],
        "pmcid": t[8], "descriptors": descriptors,
        "citations": citations, "citations_total": len(cite_edges),
    }]}
'''

NEW_RETURN = '''    rev_edges = _rows(db.select(CITE_EDGE_SPACE, (work_id,),
                                index="dst_src"))
    cited_by = []
    for c in rev_edges[:CITES_WINDOW]:
        src = c[0]
        cr = _rows(db.select(CITATION_SPACE, (src,)))
        if cr:
            c2 = cr[0]
            cited_by.append({"work_id": src, "title": c2[1],
                             "year": c2[2], "first_author": c2[5]})
        else:
            cited_by.append({"work_id": src, "title": "",
                             "year": "", "first_author": ""})
    return 200, {"work_id": work_id, "results": [{
        "work_id": t[0], "title": t[1], "year": t[2],
        "indexing_status": t[3], "abs_ptr": t[4],
        "first_author": t[5], "byline": t[6], "doi": t[7],
        "pmcid": t[8], "descriptors": descriptors,
        "citations": citations, "citations_total": len(cite_edges),
        "cited_by": cited_by, "cited_by_total": len(rev_edges),
    }]}
'''

ANCHOR_DOC = '''    Row order is the engine's $ORDER (PMID order), not reading-list
    recency - the record is a bibliographic record, not the facet's
    reading list.
    """
'''

NEW_DOC = '''    Row order is the engine's $ORDER (PMID order), not reading-list
    recency - the record is a bibliographic record, not the facet's
    reading list.

    Cited-by (the inbound leg's rendering, Dec 20 2026): the reverse
    of the outbound block - the dst_src tree index (born with the
    space in the Dec 19 slice, so no schema change ever came due)
    answers the works that cite this one; each citing work is
    enriched from the citation space exactly as the outbound rows
    are (empty fields when no tuple), the same CITES_WINDOW bound
    with the true count in cited_by_total, the same absent =
    empty-200 convention. The space carries both bucket references
    ("pubmed") and iCite inbound sightings ("icite") since the
    frontier walk - source-agnostic here, the tag lives in the
    engine's ^citeEdge value.
    """
'''

ANCHOR_SCHEMA = '''-- (the space is pubmed-xml-provenance by construction, ^citeEdge =
-- "pubmed"); a future multi-source citation layer (COCI doi-edges)
-- gets a format swap here (drop/recreate, the disposable rule).
'''

NEW_SCHEMA = '''-- (the space is source-agnostic by construction; the tag lives in
-- the engine's ^citeEdge value - "pubmed" bucket references and
-- "icite" inbound edges share the space since the frontier walk,
-- Dec 20 2026, KEEP-first so the tags never collide here); a future
-- per-tuple provenance need gets a format swap here (drop/recreate,
-- the disposable rule).
'''

MARKER = '"cited_by": cited_by, "cited_by_total": len(rev_edges)'


def main():
    root = os.getcwd()
    serve = os.path.join(root, "ils", "opac", "serve.py")
    schema = os.path.join(root, "ils", "tarantool", "schema.lua")
    for p in (serve, schema):
        if not os.path.isfile(p):
            print("APPLY REFUSED: no %s under %s (run me from the "
                  "repo root)" % (p, root), file=sys.stderr)
            return 1
    with open(serve, "r", encoding="utf-8") as f:
        sv = f.read()
    with open(schema, "r", encoding="utf-8") as f:
        sc = f.read()

    if MARKER in sv:
        print("APPLY REFUSED: already applied (the cited_by marker is "
              "present); nothing written", file=sys.stderr)
        return 1
    for name, text, anchor in (
            ("serve.py return", sv, ANCHOR_RETURN),
            ("serve.py docstring", sv, ANCHOR_DOC),
            ("schema.lua comment", sc, ANCHOR_SCHEMA)):
        n = text.count(anchor)
        if n != 1:
            print("APPLY REFUSED: %s anchor found %d times (expected "
                  "exactly 1); nothing written - paste the region if "
                  "this is drift" % (name, n), file=sys.stderr)
            return 1

    sv = sv.replace(ANCHOR_RETURN, NEW_RETURN, 1)
    sv = sv.replace(ANCHOR_DOC, NEW_DOC, 1)
    sc = sc.replace(ANCHOR_SCHEMA, NEW_SCHEMA, 1)
    with open(serve, "w", encoding="utf-8") as f:
        f.write(sv)
    with open(schema, "w", encoding="utf-8") as f:
        f.write(sc)

    print("APPLIED: serve.py gains the cited_by walk + docstring; "
          "schema.lua's provenance comment goes honest.")
    print("REVIEW: git diff, commit, then RESTART ILS-OPAC ONLY (no "
          "schema change, no tarantool restart).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
