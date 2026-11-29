"""Phase 1 acceptance: every space is provably derivable from globals.

Two properties, straight from the design's vertical-slice principles:
- rebuild == identity: re-running the projection rebuild from unchanged
  globals reproduces the space bit-for-bit.
- space counts agree with globals: no silent divergence between truth and
  derivation (the rebuild-checksum probe idea, as a hard test).
"""
import hashlib
import os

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
    # TODO-verify: eval return shape on the installed client.
    if not tnt.eval(
        "return select(1, pcall(require, 'ils.tarantool.rebuild'))"
    ):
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
    g = int(mumps(
        'set (n,w)="" f s w=$O(^entity("mesh",w)) q:w="" s n=n+1 write n,!'
    ).stdout.strip() or 0)
    count, _ = _space_digest(tnt)
    if g == 0 and count == 0:
        pytest.skip("no data loaded yet")
    assert count == g, (
        f"space holds {count} tuples but globals hold {g} entities - "
        "projection diverged from truth"
    )
