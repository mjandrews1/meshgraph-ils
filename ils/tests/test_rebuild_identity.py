"""Phase 1 acceptance: every space is provably derivable from globals.

Two properties, straight from the design's vertical-slice principles:
- rebuild == identity: re-running the projection rebuild from unchanged
  globals reproduces the space bit-for-bit.
- space counts agree with globals: no silent divergence between truth and
  derivation (the rebuild-checksum probe idea, as a hard test).

Rebuild entry point (rebuild slice, Dec 2026): a root-side Python batch,
ils/sync/rebuild.py, run as a subprocess that inherits THIS process's
environment (the conftest session autouse fixture already put the ydb_*
vars into os.environ; TNT_* default to the guest loopback posture). The
earlier anticipated in-Tarantool Lua module (ils.tarantool.rebuild via
tnt.eval) was superseded: the FFI path is deferred with recorded arming
conditions (see rebuild.py's header); the acceptance contract - rebuild
from globals reproduces the space - is unchanged.
"""
import hashlib
import os
import re
import subprocess
import sys

import pytest

pytestmark = pytest.mark.phase1

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
REBUILD_CMD = [sys.executable, os.path.join(REPO_ROOT, "ils", "sync", "rebuild.py")]


def _space_digest(tnt, space="mesh_desc"):
    """Canonical sha256 over every tuple in the space, primary-key order."""
    digest = hashlib.sha256()
    count = 0
    # Live-verified Nov 29 2026 (the first load's run): Connection.select
    # with no key walks the primary index in order.
    for t in tnt.select(space):
        digest.update(repr(tuple(t)).encode())
        count += 1
    return count, digest.hexdigest()


def test_rebuild_is_identity(tnt):
    """Rebuild-from-globals reproduces the space bit-for-bit."""
    count_before, digest_before = _space_digest(tnt)
    if count_before == 0:
        pytest.skip("mesh_desc empty - run a MeSH load first")
    # The rebuild batch runs with this process's environment (the conftest
    # autouse fixture put the ydb_* vars there; TNT_* default to loopback).
    p = subprocess.run(REBUILD_CMD, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, (
        f"rebuild exited {p.returncode}: stdout={p.stdout!r} stderr={p.stderr!r}"
    )
    count_after, digest_after = _space_digest(tnt)
    assert count_after == count_before, (
        f"rebuild changed tuple count: {count_before} -> {count_after}"
    )
    assert digest_after == digest_before, (
        "rebuild is not identity: same globals produced different tuples"
    )


def test_canonical_tuple_shape(tnt, ydb):
    """The projection carries the canonical (dui, version, term) shape."""
    ver = ydb.get("^load", ("mesh", "release"))
    if ver is None:
        pytest.skip("no MeSH load has recorded a release in force")
    ver = ver.decode("utf-8")
    # Spot-check the live-known first record of desc2026 (D000001 =
    # Calcimycin, cross-checked when the MeSH parse was grounded).
    rows = tnt.select("mesh_desc", ("D000001", ver))
    assert 1 == len(rows), (
        f"expected exactly one tuple for (D000001,{ver}), got {len(rows)}: "
        f"{rows!r}"
    )
    dui, got_ver, term = rows[0]
    assert ("D000001", ver, "Calcimycin") == (dui, got_ver, term), (
        f"canonical tuple drifted: {(dui, got_ver, term)!r}"
    )


def test_space_count_matches_globals(mumps, tnt):
    """No silent divergence: entity globals and mesh_desc agree on count."""
    # Count with the write AFTER the loop (the old one-liner had the
    # write inside the FOR body: with data it printed one number per
    # record and stdout could never parse as a count; with no visible
    # data it printed nothing and read as 0).
    # Single-release note (rebuild slice): one tuple per entity holds
    # while a single MeSH release is in force; the day a second release
    # lands, this count needs the version dimension (refresh slice).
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
