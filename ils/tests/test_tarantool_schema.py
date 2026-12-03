"""test_tarantool_schema.py - schema-source contract tests for the
Tarantool projection schema (ils/tarantool/schema.lua).

The Dec 3 2026 item-7 live apply bit on schema-level behavior the
StubDB cannot model: the mesh_tree dui_version secondary index
shipped UNIQUE (tree indexes default unique), and the rebuild tripped
on the second tree number of D000001 - (dui, version) repeats BY
DESIGN, a descriptor carries many tree numbers. StubDB emulates
selects, not uniqueness constraints, so the compensating control is
to assert the invariants on the schema source itself: every
secondary index in this schema is a non-unique query path (the
primary keys are the uniqueness carriers), every create_index call
is idempotent (the app-schema hook re-runs at every instance boot),
and the mesh_tree section carries the drop-guard that heals a
bitten instance (create_index if_not_exists never ALTERS an existing
index), and the guest universe grant is pcall-guarded (re-granting
the same privileges raises on every boot after the first, the second
live bite of Dec 3 2026). The live 30-tarantool.sh apply remains the
final gate for Lua semantics these text asserts cannot reach.
"""
import os
import re

import pytest

pytestmark = pytest.mark.phase1

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
SCHEMA_PATH = os.path.join(ILS_DIR, "tarantool", "schema.lua")


def _read_schema():
    with open(SCHEMA_PATH, "r", encoding="utf-8") as fh:
        return fh.read()


def _index_blocks(text):
    """Yield (index_name, options_block) for every create_index call, in
    file order. The 'primary' name recurs once per space and
    'dui_version' appears in both mesh_edge and mesh_tree, so callers
    that need a specific space scope the section first (see the
    mesh_tree test)."""
    out = []
    for m in re.finditer(r"create_index\('([A-Za-z0-9_]+)'", text):
        name = m.group(1)
        start = text.index("{", m.end())
        depth = 0
        i = start
        while i < len(text):
            c = text[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out.append((name, text[start:i + 1]))
    return out


def test_secondary_indexes_are_declared_non_unique():
    """The item-7 live bite: a unique secondary on a many-valued query
    path (mesh_tree (dui, version) - one descriptor, many tree
    numbers) rejects the second row at insert. Every secondary index
    in this schema is a non-unique query path by doctrine."""
    blocks = _index_blocks(_read_schema())
    assert blocks, "no create_index calls found in schema.lua"
    secondaries = [(n, b) for n, b in blocks if n != "primary"]
    assert secondaries, "no secondary indexes found in schema.lua"
    for name, block in secondaries:
        assert "unique = false" in block, (
            "secondary index %r must declare unique = false "
            "(a unique secondary rejects many-valued query paths; "
            "item-7 live bite Dec 3 2026)" % name
        )
        assert "unique = true" not in block, name


def test_create_index_calls_are_idempotent():
    """The hook re-runs schema.lua at every instance boot
    (30-tarantool.sh restarts the instance on apply); every
    create_index must carry if_not_exists = true or the second boot
    fails."""
    blocks = _index_blocks(_read_schema())
    assert blocks, "no create_index calls found in schema.lua"
    for name, block in blocks:
        assert "if_not_exists = true" in block, (
            "create_index %r must declare if_not_exists = true "
            "(the app-schema hook re-runs at every boot)" % name
        )


def test_mesh_tree_dui_version_non_unique_fields_2_3_with_guard():
    """Structural anchor for the mesh_tree secondary: parts are the dui
    and version fields (2, 3), the index is non-unique, and the s8
    section carries the disposable drop-guard for the unique variant
    the item-7 live apply created (create_index if_not_exists never
    alters an existing index; the guard drops it so the recreate in
    the same section heals the instance)."""
    text = _read_schema()
    m = re.search(r"box\.schema\.space\.create\('mesh_tree'", text)
    assert m, "mesh_tree space creation not found in schema.lua"
    section = text[m.start():]
    blocks = [(n, b) for n, b in _index_blocks(section) if n == "dui_version"]
    assert blocks, "mesh_tree dui_version index not found"
    block = blocks[0][1]
    assert "unique = false" in block, block
    assert "unique = true" not in block, block
    assert "parts = { { 2, 'string' }, { 3, 'string' } }" in block, block
    assert "s8.index.dui_version" in section, (
        "mesh_tree section must probe the existing dui_version index"
    )
    assert "s8i.unique" in section, (
        "mesh_tree section must test the existing index for the unique "
        "drift (the item-7 live bite)"
    )
    assert "s8i:drop()" in section, (
        "mesh_tree section must drop a pre-existing unique dui_version "
        "(create_index if_not_exists never alters an existing index)"
    )


def test_guest_grant_is_idempotent_guarded():
    """The hook re-runs schema.lua at every instance boot, and the bare
    guest grant RAISED live on the second boot (Dec 3 2026: 'User
    guest already has read,write,execute access on universe' surfaced
    as 'meshgraph schema failed' in the instance log, after all spaces
    were already up). Re-granting the same privileges is NOT a no-op;
    the grant must be pcall-guarded so every later boot is clean."""
    text = _read_schema()
    assert "box.schema.user.grant" in text, (
        "guest universe grant not found in schema.lua"
    )
    assert "pcall(box.schema.user.grant" in text, (
        "the guest universe grant must be pcall-guarded: re-granting "
        "the same privileges raises 'already has access' on every boot "
        "after the first (live bite Dec 3 2026)"
    )
    assert "Re-granting is a no-op" not in text, (
        "the stale 're-granting is a no-op' claim must not come back "
        "(it is false: re-granting raises)"
    )
