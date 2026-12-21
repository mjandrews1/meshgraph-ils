#!/usr/bin/env python3
"""apply_meshsort.py - the MeSH headings display slice (Dec 20 2026, Mark).

Anchor-asserted edit application for ils/opac/serve.py, the house
apply-script pattern (the apply_cite_render.py precedent). Every
anchor must occur exactly once in the target or the script refuses
loudly and changes NOTHING. Backs the target up to <target>.bak-meshsort
before writing, syntax-checks the result with compile() before
declaring success, and refuses if the slice appears already applied.

The slice: GET /opac/citation/<work_id>[?meshsort=dn|az]
  - descriptor chips gain dn (the 1-based position in the mesh_edge
    PK scan order: DUI then version, MeSH's canonical UI ordering;
    the store has no per-citation source order, so this IS the Dn,
    recorded honestly)
  - each chip joins mesh_desc at (dui, version) for its term; an
    absent desc row (dangling DUI) renders term: null, never
    invented
  - ?meshsort=az sorts by casefolded term (nulls last, DUI
    tiebreak) and every row KEEPS its dn (the Dn travels with its
    heading)
  - any other value -> 400 {"error": "bad meshsort"} (the facet's
    bad-qualifier idiom); absent param -> dn order
  - the record echoes meshsort; the empty-200 absent-work convention
    is unchanged

Known scope honesty: the descriptor-level major-topic flag is NOT
stored by the loader (major/minor lives at the qualifier depth
only), so no descriptor asterisk is rendered - a loader-side
extension candidate, recorded not run. Front-end render convention:
"Dn - term" with the em dash as structure; the separator is a style
choice, not a data field.

Usage: python3 apply_meshsort.py [path/to/serve.py]  (default
ils/opac/serve.py, relative to the repo root)
"""
import os
import shutil
import sys

DEFAULT_TARGET = "ils/opac/serve.py"

# Each edit: (label, exact old text, exact new text). Every old text
# is a verbatim fragment of the measured source (Dec 20 2026
# session reads); the anchors are asserted to occur exactly once.
EDITS = [
    (
        "module docstring: the route contract line",
        "  GET /opac/citation/<work_id>\n",
        "  GET /opac/citation/<work_id>[?meshsort=dn|az]\n",
    ),
    (
        "module docstring: the descriptors chip contract",
        '"descriptors": [{"dui","version","status"}] }]}',
        '"descriptors": [{"dn","dui","version","status","term"}],\n'
        '           "meshsort": "dn"|"az" }]}',
    ),
    (
        "citation(): signature gains the param",
        "def citation(db, work_id):",
        'def citation(db, work_id, meshsort=""):',
    ),
    (
        "citation(): docstring gains the display-slice paragraph",
        '    ("pubmed") and iCite inbound sightings ("icite") since the\n'
        '    frontier walk - source-agnostic here, the tag lives in the\n'
        "    engine's ^citeEdge value.\n"
        '    """\n',
        '    ("pubmed") and iCite inbound sightings ("icite") since the\n'
        '    frontier walk - source-agnostic here, the tag lives in the\n'
        "    engine's ^citeEdge value.\n"
        "\n"
        "    MeSH headings display (Dec 20 2026, Mark): the descriptor\n"
        "    chips carry dn + term. dn is the 1-based position in the\n"
        "    mesh_edge PK scan order (DUI then version - MeSH's canonical\n"
        "    UI order; the store has no per-citation source order, so\n"
        "    this IS the Dn, recorded honestly). Each chip joins\n"
        "    mesh_desc at (dui, version) for its term; an absent desc\n"
        "    row (dangling DUI) renders term: null, never invented.\n"
        "    ?meshsort=dn (default) answers UI order; ?meshsort=az sorts\n"
        "    by the casefolded term (nulls last, DUI tiebreak) with every\n"
        "    row keeping its dn; any other value is a 400 (the facet's\n"
        "    bad-qualifier idiom). The record echoes meshsort. The\n"
        "    descriptor-level major-topic flag is NOT stored by the\n"
        "    loader (major/minor lives at the qualifier depth only), so\n"
        "    no descriptor asterisk is rendered - a loader-side\n"
        "    extension candidate, recorded not run. Front-end render\n"
        '    convention: "Dn - term" with the em dash as structure (the\n'
        "    separator is a style choice, not a data field).\n"
        '    """\n',
    ),
    (
        "citation(): validation + the dn/term/az descriptor build",
        '    rows = _rows(db.select(CITATION_SPACE, (work_id,)))\n'
        '    if not rows:\n'
        '        return 200, {"work_id": work_id, "results": []}\n'
        "    t = rows[0]\n"
        '    edges = _rows(db.select(MESH_EDGE_SPACE, (work_id,)))\n'
        '    descriptors = [{"dui": e[1], "version": e[2], "status": e[4]}\n'
        '                   for e in edges if e[3] == ""]\n',
        '    if meshsort and meshsort not in ("dn", "az"):\n'
        '        return 400, {"error": "bad meshsort"}\n'
        '    rows = _rows(db.select(CITATION_SPACE, (work_id,)))\n'
        '    if not rows:\n'
        '        return 200, {"work_id": work_id, "results": []}\n'
        "    t = rows[0]\n"
        '    edges = _rows(db.select(MESH_EDGE_SPACE, (work_id,)))\n'
        "    # MeSH headings display (Dec 20 2026, Mark): the bare\n"
        "    # descriptor rows enumerated in scan order (the mesh_edge\n"
        "    # PK: dui, then version - MeSH's canonical UI ordering; the\n"
        "    # store has no per-citation source order, so this IS the\n"
        "    # Dn, recorded honestly). Each chip joins mesh_desc at\n"
        "    # (dui, version) for its term; an absent desc row (dangling\n"
        "    # DUI) renders term: null, never invented.\n"
        "    descriptors = []\n"
        '    for i, e in enumerate((e for e in edges if e[3] == ""), 1):\n'
        "        trow = _rows(db.select(MESH_DESC_SPACE, (e[1], e[2])))\n"
        "        descriptors.append({\n"
        '            "dn": i, "dui": e[1], "version": e[2], "status": e[4],\n'
        '            "term": trow[0][2] if trow else None,\n'
        "        })\n"
        '    if meshsort == "az":\n'
        "        # Alphabetical by heading text (casefolded); null terms\n"
        "        # sort last (no text to alphabetize), DUI breaks ties.\n"
        "        # Every row KEEPS its dn: the original UI-order position\n"
        "        # stays visible in the sorted view (Mark's spec: the Dn\n"
        "        # travels with its heading).\n"
        "        descriptors = sorted(\n"
        "            descriptors,\n"
        '            key=lambda d: (d["term"] is None,\n'
        '                           (d["term"] or "").casefold(), d["dui"]))\n',
    ),
    (
        "citation(): the return dict gains the meshsort echo",
        '        "pmcid": t[8], "descriptors": descriptors,\n',
        '        "pmcid": t[8], "descriptors": descriptors,\n'
        '        "meshsort": meshsort or "dn",\n',
    ),
    (
        "route(): the citation arm passes the param",
        "        return citation(db, segs[2])\n",
        '        return citation(db, segs[2], _one(qs, "meshsort"))\n',
    ),
]


def main(argv=None):
    ap_target = (argv if argv is not None else sys.argv[1:])
    target = ap_target[0] if ap_target else DEFAULT_TARGET
    if not os.path.isfile(target):
        print("REFUSED: target not found: %s" % target)
        return 2
    with open(target, "r", encoding="utf-8") as fh:
        text = fh.read()
    if "bad meshsort" in text:
        print("REFUSED: the meshsort slice appears already applied "
              "('bad meshsort' present). Nothing changed.")
        return 3
    for label, old, new in EDITS:
        n = text.count(old)
        if n != 1:
            print("REFUSED: anchor for [%s] found %d times (must be "
                  "exactly 1). Nothing changed." % (label, n))
            return 4
    new_text = text
    for label, old, new in EDITS:
        new_text = new_text.replace(old, new, 1)
    try:
        compile(new_text, target, "exec")
    except SyntaxError as exc:
        print("REFUSED: edited source does not compile: %s. Nothing "
              "changed." % exc)
        return 5
    backup = target + ".bak-meshsort"
    shutil.copy2(target, backup)
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(new_text)
    print("APPLIED %d edits to %s (backup: %s; compile check passed)"
          % (len(EDITS), target, backup))
    for label, _old, _new in EDITS:
        print("  - %s" % label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
