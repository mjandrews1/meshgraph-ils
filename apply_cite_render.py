#!/usr/bin/env python3
"""apply_cite_render.py - the citation-layer rendering applier (Dec 19
2026).

Three files, one feature: the record view renders outbound citations.

  1. ils/tarantool/schema.lua   - the cite_edge space is born (src,dst
     string PK + dst_src tree, the future cited-by index, created now
     so it never needs a migration later)
  2. ils/sync/rebuild_catalog.py - rebuild_cite_edges(): the two-level
     $ORDER walk over ^citeEdge (the rebuild_mesh_edges idiom),
     wired into main() beside its siblings, counted in the summary
  3. ils/opac/serve.py          - CITE_EDGE_SPACE + CITES_WINDOW + the
     KNOWN_SPACES entry + citation() learning the outbound scan and
     enrichment (title/year/first_author from the citation space;
     titleless-skipped cited works render empty fields, never errors)

APPLY DISCIPLINE (the anchor contract): every anchor below is a
byte-exact line region printed from the live files (sed, Dec 19 2026);
the applier verifies ALL anchors exist EXACTLY ONCE across ALL files
BEFORE writing anything (two-phase: verify-then-apply), asserts the
feature is not already applied, and exits non-zero naming the failed
anchor otherwise. git is the review surface: run me from the repo
root, then git diff.

Idempotent by construction: a second run detects the applied markers
(CITE_EDGE_SPACE in serve.py, rebuild_cite_edges in rebuild_catalog.py,
box.space.cite_edge in schema.lua) and refuses with "already applied"
rather than double-inserting.

Usage (inside the ils guest):
  cd /opt/meshgraph-ils
  python3 /path/to/apply_cite_render.py
  git diff                     # the review
"""
import os
import sys

# ----------------------------------------------------------------- ops
SERVE_CITES_WINDOW = '''# Outbound-citation render bound (citation-layer slice, Dec 19 2026):
# the record card renders at most CITES_WINDOW cited works; the true
# count always rides in citations_total - reviews can cite widely and
# the card is not the place for a 150-row wall.
CITES_WINDOW = 200
'''

SERVE_ANCHOR_WINDOW = "FACET_WINDOW = 20\n"

SERVE_SPACE_LINE = 'CITE_EDGE_SPACE = "cite_edge"\n'
SERVE_ANCHOR_SPACE = 'MESH_EDGE_SPACE = "mesh_edge"\n'

SERVE_ANCHOR_KNOWN = '    "mesh_tree", "issn_form_conflict",\n'
SERVE_KNOWN_NEW = '    "mesh_tree", "issn_form_conflict", "cite_edge",\n'

SERVE_OLD_CITATION = '''def citation(db, work_id):
    """GET /opac/citation/<work_id>: one work's projected record.

    Citation view Phase A+B (Dec 18 2026 PI ruling, Mark): one PK get
    on the citation space + one mesh_edge prefix scan for the work's
    BARE descriptor rows (the Tier 1 chips; qualifier rows never
    surface - the facet's one-row-per-descriptor shape). The byline
    is the FULL verbatim byline (evidence, not identity; the
    linking-records slice owns canonical identities); doi and pmcid
    are the record-carried Tier 1 link fields, "" when absent -
    outbound links are built by the CLIENT from these fields, never
    invented here. Absent work_id is an EMPTY 200, never an error
    (the descriptor-lookup convention: absent = an empty answer).
    """
    rows = _rows(db.select(CITATION_SPACE, (work_id,)))
    if not rows:
        return 200, {"work_id": work_id, "results": []}
    t = rows[0]
    edges = _rows(db.select(MESH_EDGE_SPACE, (work_id,)))
    descriptors = [{"dui": e[1], "version": e[2], "status": e[4]}
                   for e in edges if e[3] == ""]
    return 200, {"work_id": work_id, "results": [{
        "work_id": t[0], "title": t[1], "year": t[2],
        "indexing_status": t[3], "abs_ptr": t[4],
        "first_author": t[5], "byline": t[6], "doi": t[7],
        "pmcid": t[8], "descriptors": descriptors,
    }]}
'''

SERVE_NEW_CITATION = '''def citation(db, work_id):
    """GET /opac/citation/<work_id>: one work's projected record.

    Citation view Phase A+B (Dec 18 2026 PI ruling, Mark): one PK get
    on the citation space + one mesh_edge prefix scan for the work's
    BARE descriptor rows (the Tier 1 chips; qualifier rows never
    surface - the facet's one-row-per-descriptor shape). The byline
    is the FULL verbatim byline (evidence, not identity; the
    linking-records slice owns canonical identities); doi and pmcid
    are the record-carried Tier 1 link fields, "" when absent -
    outbound links are built by the CLIENT from these fields, never
    invented here. Absent work_id is an EMPTY 200, never an error
    (the descriptor-lookup convention: absent = an empty answer).

    Outbound citations (citation-layer slice, Dec 19 2026): the
    work's cite_edge rows - in-subset PMID->PMID edges written by
    ils/load/ref_loader.py from the staged PubMed reference lists,
    REBUILD-BACKED (the succession/issn_redirect no-trigger pattern;
    ^citeEdge carries no ZCHG trigger defs, so new edges appear on
    the rebuild cadence - recorded honestly, never hidden). Each
    cited work is enriched with title/year/first_author from the
    citation space (PK gets, memtx-trivial at the per-record scale);
    an in-subset cited work with no citation tuple (the titleless-
    skipped class) renders empty fields, never an error. CITES_WINDOW
    bounds the rendered list; citations_total carries the true count.
    Row order is the engine's $ORDER (PMID order), not reading-list
    recency - the record is a bibliographic record, not the facet's
    reading list.
    """
    rows = _rows(db.select(CITATION_SPACE, (work_id,)))
    if not rows:
        return 200, {"work_id": work_id, "results": []}
    t = rows[0]
    edges = _rows(db.select(MESH_EDGE_SPACE, (work_id,)))
    descriptors = [{"dui": e[1], "version": e[2], "status": e[4]}
                   for e in edges if e[3] == ""]
    cite_edges = _rows(db.select(CITE_EDGE_SPACE, (work_id,)))
    citations = []
    for c in cite_edges[:CITES_WINDOW]:
        dst = c[1]
        cr = _rows(db.select(CITATION_SPACE, (dst,)))
        if cr:
            c2 = cr[0]
            citations.append({"work_id": dst, "title": c2[1],
                              "year": c2[2], "first_author": c2[5]})
        else:
            citations.append({"work_id": dst, "title": "",
                              "year": "", "first_author": ""})
    return 200, {"work_id": work_id, "results": [{
        "work_id": t[0], "title": t[1], "year": t[2],
        "indexing_status": t[3], "abs_ptr": t[4],
        "first_author": t[5], "byline": t[6], "doi": t[7],
        "pmcid": t[8], "descriptors": descriptors,
        "citations": citations, "citations_total": len(cite_edges),
    }]}
'''

REBUILD_NEW_FUNCTION = '''CITE_EDGE_GLOBAL = "^citeEdge"
CITE_EDGE_SPACE = "cite_edge"


def rebuild_cite_edges(flush):
    """One cite_edge tuple per ^citeEdge src/dst branch: the two-level
    $ORDER walk emits (src_work_id, dst_work_id) per edge
    (citation-layer slice, Dec 19 2026; ref_loader.py writes the
    globals, value "pubmed" provenance, NOT carried per-tuple - the
    space is single-provenance by construction; a future multi-source
    citation layer (COCI doi-edges) gets its own space or a format
    swap in schema.lua, the disposable-projection rule). REBUILD-BACKED
    (the succession/issn_redirect no-trigger pattern): ^citeEdge has
    no ZCHG trigger defs, so new edges appear on the rebuild cadence.
    """
    scanned = 0
    src = ""
    while True:
        try:
            src = yottadb.subscript_next(CITE_EDGE_GLOBAL, (src,))
        except yottadb.YDBNodeEnd:
            break
        s = src.decode("utf-8")
        dst = ""
        while True:
            try:
                dst = yottadb.subscript_next(CITE_EDGE_GLOBAL, (s, dst))
            except yottadb.YDBNodeEnd:
                break
            flush.add((s, dst.decode("utf-8")))
            scanned += 1
    flush.flush()
    return scanned


def rebuild_succession(flush):
'''

REBUILD_ANCHOR_FUNCTION = '''def rebuild_succession(flush):
'''

REBUILD_WIRING_NEW = '''        tnt.eval("box.space.%s:truncate()" % CITE_EDGE_SPACE)
        cites = rebuild_cite_edges(_Flush(tnt, CITE_EDGE_SPACE))
'''

REBUILD_ANCHOR_WIRING = '''        tnt.eval("box.space.%s:truncate()" % MESH_TREE_SPACE)
        trees = rebuild_mesh_trees(_Flush(tnt, MESH_TREE_SPACE), version)
'''

REBUILD_OLD_PRINT = '''    print(
        "rebuild catalog+serving: works=%d citations=%d edges=%d "
        "serials=%d succession=%d issn_redirects=%d conflicts=%d "
        "form_conflicts=%d trees=%d truncated+rewritten in %.1fs, "
        "pause released"
        % (works, works, edges, serials, sucs, redirects, conflicts,
           form_conflicts, trees, time.time() - started)
    )
'''

REBUILD_NEW_PRINT = '''    print(
        "rebuild catalog+serving: works=%d citations=%d edges=%d "
        "serials=%d succession=%d issn_redirects=%d conflicts=%d "
        "form_conflicts=%d trees=%d cites=%d truncated+rewritten in "
        "%.1fs, pause released"
        % (works, works, edges, serials, sucs, redirects, conflicts,
           form_conflicts, trees, cites, time.time() - started)
    )
'''

SCHEMA_BLOCK = '''

-- Canonical cite_edge tuple (citation-layer slice, Dec 19 2026; owned
-- together with ils/sync/rebuild_catalog.py + ils/opac/serve.py):
-- (src_work_id, dst_work_id), PK (src, dst); TREE (dst, src) is the
-- reverse query path (the future cited-by rendering; born now so it
-- never needs a migration later). Per-tuple provenance is NOT carried
-- (the space is pubmed-xml-provenance by construction, ^citeEdge =
-- "pubmed"); a future multi-source citation layer (COCI doi-edges)
-- gets a format swap here (drop/recreate, the disposable rule).
local s_cite = box.space.cite_edge
if s_cite then
  local fmt = s_cite:format()
  if 2 ~= #fmt or 'src_work_id' ~= fmt[1].name
      or 'dst_work_id' ~= fmt[2].name then
    s_cite:drop()
    s_cite = nil
    log.warn('schema: dropped foreign-format cite_edge (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s_cite = s_cite or box.schema.space.create('cite_edge', {
  if_not_exists = true,
  format = {
    { name = 'src_work_id', type = 'string' },
    { name = 'dst_work_id', type = 'string' },
  },
})
s_cite:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' } },
  if_not_exists = true,
})
s_cite:create_index('dst_src', {
  type = 'tree',
  parts = { { 2, 'string' }, { 1, 'string' } },
  if_not_exists = true,
})
log.info('schema: cite_edge space ready (src,dst string PK + dst_src '
  .. 'tree; citation-layer shape)')
'''

# ------------------------------------------------------------ machinery
def fail(msg):
    print("APPLY REFUSED: %s" % msg, file=sys.stderr)
    sys.exit(1)


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    root = os.getcwd()
    p_serve = os.path.join(root, "ils/opac/serve.py")
    p_rebuild = os.path.join(root, "ils/sync/rebuild_catalog.py")
    p_schema = os.path.join(root, "ils/tarantool/schema.lua")
    for p in (p_serve, p_rebuild, p_schema):
        if not os.path.isfile(p):
            fail("not the repo root or file missing: %s" % p)

    serve = read(p_serve)
    rebuild = read(p_rebuild)
    schema = read(p_schema)

    # already-applied markers (idempotence, fail-closed)
    if 'CITE_EDGE_SPACE = "cite_edge"' in serve:
        fail("already applied (serve.py carries CITE_EDGE_SPACE); "
             "nothing written")
    if "def rebuild_cite_edges" in rebuild:
        fail("already applied (rebuild_catalog.py carries "
             "rebuild_cite_edges); nothing written")
    if "box.space.cite_edge" in schema:
        fail("already applied (schema.lua references "
             "box.space.cite_edge); nothing written")

    # ---- phase 1: verify EVERY anchor, exactly once, before writing
    ops = [
        ("serve.py: FACET_WINDOW anchor", serve, SERVE_ANCHOR_WINDOW),
        ("serve.py: MESH_EDGE_SPACE anchor", serve, SERVE_ANCHOR_SPACE),
        ("serve.py: KNOWN_SPACES anchor", serve, SERVE_ANCHOR_KNOWN),
        ("serve.py: citation() body", serve, SERVE_OLD_CITATION),
        ("rebuild_catalog.py: rebuild_succession anchor",
         rebuild, REBUILD_ANCHOR_FUNCTION),
        ("rebuild_catalog.py: mesh_tree wiring anchor",
         rebuild, REBUILD_ANCHOR_WIRING),
        ("rebuild_catalog.py: summary print block",
         rebuild, REBUILD_OLD_PRINT),
    ]
    for name, text, anchor in ops:
        n = text.count(anchor)
        if n != 1:
            fail("anchor %s found %d times (expected exactly 1); "
                 "nothing written - paste the file region if this "
                 "is drift" % (name, n))

    # ---- phase 2: apply (all anchors verified; writes are safe)
    serve = serve.replace(SERVE_ANCHOR_WINDOW,
                          SERVE_ANCHOR_WINDOW + SERVE_CITES_WINDOW, 1)
    serve = serve.replace(SERVE_ANCHOR_SPACE,
                          SERVE_ANCHOR_SPACE + SERVE_SPACE_LINE, 1)
    serve = serve.replace(SERVE_ANCHOR_KNOWN, SERVE_KNOWN_NEW, 1)
    serve = serve.replace(SERVE_OLD_CITATION, SERVE_NEW_CITATION, 1)

    rebuild = rebuild.replace(
        REBUILD_ANCHOR_FUNCTION, REBUILD_NEW_FUNCTION, 1)
    rebuild = rebuild.replace(
        REBUILD_ANCHOR_WIRING,
        REBUILD_ANCHOR_WIRING + REBUILD_WIRING_NEW, 1)
    rebuild = rebuild.replace(REBUILD_OLD_PRINT, REBUILD_NEW_PRINT, 1)

    if not schema.endswith("\n"):
        schema += "\n"
    schema = schema + SCHEMA_BLOCK

    write(p_serve, serve)
    write(p_rebuild, rebuild)
    write(p_schema, schema)

    print("APPLIED: citation-layer rendering, three files:")
    print("  ils/opac/serve.py         "
          "(CITES_WINDOW, CITE_EDGE_SPACE, KNOWN_SPACES, citation())")
    print("  ils/sync/rebuild_catalog.py "
          "(rebuild_cite_edges + wiring + summary count)")
    print("  ils/tarantool/schema.lua   (cite_edge space + dst_src)")
    print("REVIEW: git diff, then the deploy sequence "
          "(tarantool restart -> rebuild -> ils-opac restart).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
