"""Phase 1 acceptance: every space is provably derivable from globals.

Two properties, straight from the design's vertical-slice principles:
- rebuild == identity: re-running the projection rebuild from unchanged
  globals reproduces the space bit-for-bit.
- space counts agree with globals: no silent divergence between truth and
  derivation (the rebuild-checksum probe idea, as a hard test).
"""
import hashlib
import os
import re

import pytest

pytestmark = pytest.mark.phase1

# TODO-verify: the exact eval form the rebuild entry point takes in the
# Tarantool instance (module path + argument shape) is a Phase-1 wire-up
# decision; keep the contract, adjust the string once.
REBUILD_EVAL = os.environ.get(
    "REBUILD_EVAL",
    "return require('ils.tarantool.rebuild').rebuild_mesh_desc('2026')",
)


def _space_digest(tnt, space="mesh_desc"):
    """Canonical sha256 over every tuple in the space, primary-key order."""
    digest = hashlib.sha256()
    count = 0
    # TODO-verify: tarantool python client select-by-name over the full
    # range; adjust iterator form to the installed client version.
    for t in tnt.select(space):
        digest.update(repr(tuple(t)).encode())
        count += 1
    return count, digest.hexdigest()


def test_rebuild_is_identity(tnt):
    """Rebuild-from-globals reproduces the space bit-for-bit."""
    count_before, digest_before = _space_digest(tnt)
    if count_before == 0:
        pytest.skip("mesh_desc empty - run a MeSH load first")
    # The rebuild module lands with the rebuild slice; pcall keeps this a
    # skip rather than a hard failure after the first MeSH load.
    # Return shape live-verified Nov 29 2026 (the first load's run):
    # eval ALWAYS gives the Python client a LIST of the Lua returns, so
    # a bare `if not tnt.eval(...)` is always false-negative (a list
    # holding False is truthy) - and select(1, ...) returns ALL pcall
    # results, not the first. Take [0] of the list explicitly.
    loaded = tnt.eval(
        "local ok = pcall(require, 'ils.tarantool.rebuild'); return ok"
    )
    if not (loaded and loaded[0]):
        pytest.skip(
            "ils.tarantool.rebuild not loaded (lands with the rebuild slice)"
        )

    tnt.eval(REBUILD_EVAL)

    count_after, digest_after = _space_digest(tnt)
    assert count_after == count_before, (
        f"rebuild changed tuple count: {count_before} -> {count_after}"
    )
    assert digest_after == digest_before, (
        "rebuild is not identity: same globals produced different tuples"
    )


def test_space_count_matches_globals(mumps, tnt):
    """No silent divergence: entity globals and mesh_desc agree on count."""
    # Count with the write AFTER the loop (the old one-liner had the
    # write inside the FOR body: with data it printed one number per
    # record and stdout could never parse as a count; with no visible
    # data it printed nothing and read as 0).
    out = mumps(
        'set (n,w)=""\n'
        'f  s w=$O(^entity("mesh",w)) q:w=""  s n=n+1\n'
        'write "count=",n,!\n'
    )
    m = re.search(r"count=(\d+)", out.stdout)
    g = int(m.group(1)) if m else 0
    count, _ = _space_digest(tnt)
    if g == 0 and count == 0:
        pytest.skip("no data loaded yet")
    assert count == g, (
        f"space holds {count} tuples but globals hold {g} entities - "
        "projection diverged from truth"
        f" (mumps stdout={out.stdout!r} stderr={out.stderr!r})"
    )
