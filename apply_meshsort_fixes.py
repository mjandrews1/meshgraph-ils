#!/usr/bin/env python3
"""apply_meshsort_fixes.py - the post-regression fixes (Dec 20 2026).

Four fixes, triaged from the Dec 20 full-suite run (7 failed / 328
passed) under the live COCI walk:

  1. test_opac_service.py - the verbatim chip assertion updates to
     the Dec 20 meshsort contract (dn + term join the chips; the
     stub's mesh_desc answers term "Calcimycin" for D000001/2026),
     plus the meshsort echo. The contract-detector doing its job on
     the slice's own change (my scoping miss: the file was never
     read before the slice - the design log carries the correction).
  2. schema.lua - dst_src gains the explicit unique = false the
     doctrine requires (Dec 19 slice residue; the live index is
     non-unique by Tarantool default, the file was not explicit).
  3+4. test_catalog_projection.py - the two stale 5-field citation
     tuple expectations update to the 9-field contract (in force
     since the Dec 18 Phase A+B ruling), and the shapes test's
     dead abs_ptr expectation ("must stay empty until the abstracts
     slice") becomes globals-faithful POINTER semantics: the work id
     when ^entity("abstract", wid) exists, "" when none.

NOT fixed here (race class, not defects): test_rebuild_catalog_is_
identity, test_one_write_one_record_no_double_logging, and the
facet-mixing step fail because the live COCI walk writes the engine
during the suite (the rebuild watched the space grow +1036 rows
mid-run; the zchg counter caught three concurrent writes). They get
re-read on a QUIET engine after the walk's exit census, before any
code changes them.

Anchor-asserted (the house pattern): every anchor must occur exactly
once per file or NOTHING changes for that file; per-file backups;
compile check before writing; idempotence guard.

Usage: python3 apply_meshsort_fixes.py [repo-root]
  (default: . - the script edits <root>/ils/tarantool/schema.lua,
   <root>/ils/tests/test_opac_service.py and
   <root>/ils/tests/test_catalog_projection.py)
"""
import os
import shutil
import sys

FILES = {
    "schema.lua": {
        "anchor": (
            "s_cite:create_index('dst_src', {\n"
            "  type = 'tree',\n"
            "  parts = { { 2, 'string' }, { 1, 'string' } },\n"
            "  if_not_exists = true,\n"
            "})\n"
        ),
        "replacement": (
            "s_cite:create_index('dst_src', {\n"
            "  type = 'tree',\n"
            "  parts = { { 2, 'string' }, { 1, 'string' } },\n"
            "  unique = false,  -- explicit non-unique (the doctrine;\n"
            "                   -- defaults are never trusted silently)\n"
            "  if_not_exists = true,\n"
            "})\n"
        ),
    },
    "test_opac_service.py": {
        "anchor": (
            '    assert {"dui": "D000001", "version": "2026",\n'
            '            "status": "medline_indexed"} in r["descriptors"], obj\n'
        ),
        "replacement": (
            '    assert {"dn": 1, "dui": "D000001", "version": "2026",\n'
            '            "status": "medline_indexed",\n'
            '            "term": "Calcimycin"} in r["descriptors"], obj\n'
            '    assert r["meshsort"] == "dn", obj\n'
        ),
    },
    "test_catalog_projection.py": {
        "anchor": (
            '    wid, title, year, status, abs_ptr = tuple(rows[0])\n'
            '    assert abs_ptr == "", "abs_ptr must stay empty until the abstracts slice"\n'
        ),
        "replacement": (
            '    row = tuple(rows[0])\n'
            '    assert len(row) == 9, "citation tuple must be the 9-field contract"\n'
            '    wid, title, year, status, abs_ptr = row[:5]\n'
            '    # abs_ptr is POINTER semantics (the abstracts slice, Dec 18\n'
            '    # 2026): the work id when ^entity("abstract", wid) exists, ""\n'
            '    # when none - globals-faithful, never a hardcoded empty.\n'
            '    has_abs = ydb.data("^entity", ("abstract", wid))\n'
            '    assert abs_ptr == (wid if has_abs else ""), \\\n'
            '        "abs_ptr diverged from the abstract-pointer truth"\n'
        ),
    },
}

# the same file carries the two reconcile tuple updates
EXTRA_EDITS = {
    "test_catalog_projection.py": [
        (
            "the reconcile WID tuple goes 9-field",
            '        assert tuple(tnt.select(CITATION, (WID,))[0]) == (\n'
            '            WID, "Ilstest Sentinel Title", "2026", "medline_indexed", "")\n',
            '        assert tuple(tnt.select(CITATION, (WID,))[0]) == (\n'
            '            WID, "Ilstest Sentinel Title", "2026", "medline_indexed",\n'
            '            "", "", "", "", "")\n',
        ),
        (
            "the reconcile WID2 tuple goes 9-field",
            '        assert tuple(tnt.select(CITATION, (WID2,))[0]) == (\n'
            '            WID2, "Ilstest Marc Sentinel", "", "catalog_indexed", "")\n',
            '        assert tuple(tnt.select(CITATION, (WID2,))[0]) == (\n'
            '            WID2, "Ilstest Marc Sentinel", "", "catalog_indexed",\n'
            '            "", "", "", "", "")\n',
        ),
    ],
}

PATHS = {
    "schema.lua": "ils/tarantool/schema.lua",
    "test_opac_service.py": "ils/tests/test_opac_service.py",
    "test_catalog_projection.py": "ils/tests/test_catalog_projection.py",
}


def process(root, key):
    cfg = FILES[key]
    path = os.path.join(root, PATHS[key])
    if not os.path.isfile(path):
        print("REFUSED [%s]: not found: %s" % (key, path))
        return False
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    pairs = [(cfg["anchor"], cfg["replacement"], key)]
    for label, old, new in EXTRA_EDITS.get(key, []):
        pairs.append((old, new, label))
    for old, new, label in pairs:
        n = text.count(old)
        if n != 1:
            print("REFUSED [%s]: anchor found %d times (must be exactly 1). "
                  "Nothing changed." % (label, n))
            return False
    new_text = text
    for old, new, _label in pairs:
        new_text = new_text.replace(old, new, 1)
    if new_text.endswith(".py") or path.endswith(".py"):
        try:
            compile(new_text, path, "exec")
        except SyntaxError as exc:
            print("REFUSED [%s]: edited source does not compile: %s. "
                  "Nothing changed." % (key, exc))
            return False
    backup = path + ".bak-meshsort-fixes"
    shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new_text)
    print("APPLIED [%s]: %d edit(s) to %s (backup: %s)"
          % (key, len(pairs), path, backup))
    return True


def main(argv=None):
    args = list(argv if argv is not None else sys.argv[1:])
    root = args[0] if args else "."
    if not os.path.isdir(root):
        print("REFUSED: repo root not found: %s" % root)
        return 2
    ok = True
    for key in FILES:
        ok = process(root, key) and ok
    print("SUMMARY: %s" % ("all files green" if ok else
                           "REFUSALS above - nothing partial was written "
                           "for any refused file"))
    return 0 if ok else 4


if __name__ == "__main__":
    sys.exit(main())
