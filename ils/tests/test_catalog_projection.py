"""Phase 2: catalog projection (citation + mesh_edge) tests.

Born-under-test for the citation/mesh_edge projection slice: the two
spaces' canonical shapes, the rebuild-from-globals identity for BOTH
spaces (ils/sync/rebuild_catalog.py, the batch twin of rebuild.py), and
the daemon's per-family reconcile semantics (upsert, status drift,
extra tuple, link-id drift, kill).

Engine-level: real YottaDB + real Tarantool on the guest, no fakes.
Sentinels are ILSTEST-prefixed keys (test-only by construction, no real
PMID_/catline: collision) and every test is net-zero: sentinel globals
killed and sentinel space tuples deleted in teardown. The ^zchg records
the sentinel writes fire (the ydb binding writes through the real
trigger) stay behind BY DESIGN - the same posture as the install smoke -
and the daemon reconciles them to the same net-zero state (it re-reads
truth per id, so a post-cleanup drain deletes what the cleanup deleted
and never resurrects anything).

Convergence note (why daemon interference cannot break these asserts):
every writer here - the test's own projection calls and the daemon's -
derives tuples from the SAME globals truth at write time, so concurrent
daemon drains converge to the exact tuples asserted.
"""
import hashlib
import importlib
import os
import re
import subprocess
import sys

import pytest

pytestmark = pytest.mark.phase2

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
REBUILD_CMD = [
    sys.executable, os.path.join(REPO_ROOT, "ils", "sync", "rebuild_catalog.py")
]

WID = "ILSTESTW"          # PubMed-shaped sentinel
WID2 = "catline:ILSTESTW"  # MARC-shaped sentinel (no year attr)
CITATION = "citation"
MESHEDGE = "mesh_edge"

# Primary-key part counts, the canonical shapes asserted in
# test_catalog_shapes_are_globals_faithful: citation (work_id, ...),
# mesh_edge (node, dui, ver, qual, status, verdict, link_id). Used by
# _space_digest's keyset pagination.
_PK_PARTS = {CITATION: 1, MESHEDGE: 7}
_DIGEST_BATCH = 10000


@pytest.fixture
def daemon_mod():
    """Import the sync daemon from the running checkout (guest = the
    deployed clone). daemon.py connects to Tarantool at import (top
    level, the accepted Phase-1 pattern); the tnt fixture must be live
    anyway."""
    sync_path = os.path.join(REPO_ROOT, "ils", "sync")
    if not os.path.isdir(sync_path):
        pytest.skip(f"sync module not found at {sync_path}")
    sys.path.insert(0, sync_path)
    try:
        return importlib.import_module("daemon")
    except Exception as exc:  # noqa: BLE001 - import-time connects may fail
        pytest.skip(f"daemon module not importable: {exc}")


def _space_digest(tnt, space):
    """Canonical sha256 over every tuple, primary-key order (the same
    value test_rebuild_identity._space_digest computes, so the layers
    cannot drift; same order Connection.select walks, same repr(t)
    hashing).

    LIVE DATA FACT (Dec 3 2026, the catplusbase chunks-234 load): at
    1.17M citation / 4.77M mesh_edge tuples a keyless full-space select
    overflows the client-side msgpack unpacker (BufferFull, the >100MB
    response; the suite proved the identity at 600k tuples and then the
    corpus tripled). Keyset pagination in primary-key order - the wire
    is chunked, the digest is not. The page key is a FULL primary key
    (a prefix would skip tuples sharing the prefix), and the exact-
    multiple edge is handled by the trailing empty-page break.
    """
    from tarantool.const import ITERATOR_GT

    digest = hashlib.sha256()
    count = 0
    key = None
    while True:
        if key is None:
            rows = tnt.select(space, limit=_DIGEST_BATCH)
        else:
            rows = tnt.select(space, key, iterator=ITERATOR_GT,
                              limit=_DIGEST_BATCH)
        if not rows:
            break
        for t in rows:
            digest.update(repr(tuple(t)).encode())
            count += 1
        if len(rows) < _DIGEST_BATCH:
            break
        key = tuple(rows[-1][:_PK_PARTS[space]])
    return count, digest.hexdigest()


def _prefix(tnt, space, node, key_len=5):
    """Every tuple whose first field == node (the daemon's own page
    loop, reimplemented here against the fixture so the test reads the
    same way the daemon does)."""
    from tarantool.const import ITERATOR_GE, ITERATOR_GT

    out = []
    key = (node,)
    iterator = ITERATOR_GE
    while True:
        rows = tnt.select(space, key, iterator=iterator, limit=1000)
        if not rows:
            break
        stop = False
        for t in rows:
            if t[0] != node:
                stop = True
                break
            out.append(tuple(t))  # rows arrive as lists on the real client
        if stop or len(rows) < 1000:
            break
        key = tuple(rows[-1][:key_len])
        iterator = ITERATOR_GT
    return out


def _cleanup(ydb, tnt):
    """Net-zero: kill sentinel globals and sentinel space tuples."""
    for name, subs in (
        ("^entity", ("work", WID)),
        ("^entity", ("work", WID2)),
        ("^meshEdge", (WID,)),
        ("^meshEdge", (WID2,)),
    ):
        # delete_tree, not delete: the bare C-level delete() defaults to
        # YDB_DEL_NODE (value only); the binding's $KILL is delete_tree.
        ydb.delete_tree(name, subs)
    for w in (WID, WID2):
        tnt.delete(CITATION, (w,))
        for t in _prefix(tnt, MESHEDGE, w):
            tnt.delete(MESHEDGE, tuple(t[:7]))


@pytest.mark.slow
def test_rebuild_catalog_is_identity(tnt, ydb):
    """Rebuild-from-globals reproduces BOTH spaces bit-for-bit."""
    cit_n, cit_d = _space_digest(tnt, CITATION)
    edg_n, edg_d = _space_digest(tnt, MESHEDGE)
    if cit_n == 0 and edg_n == 0:
        pytest.skip("both catalog spaces empty - run a catalog load first")
    p = subprocess.run(REBUILD_CMD, capture_output=True, text=True, timeout=1800)
    assert p.returncode == 0, (
        f"rebuild_catalog exited {p.returncode}: "
        f"stdout={p.stdout!r} stderr={p.stderr!r}"
    )
    # The summary is the operator's evidence line; it must parse.
    assert re.search(r"works=\d+ citations=\d+ edges=\d+", p.stdout), (
        f"rebuild summary missing counts: stdout={p.stdout!r}"
    )
    assert "pause released" in p.stdout, "pause must be released on success"
    assert cit_n == 0 or _space_digest(tnt, CITATION) == (cit_n, cit_d), (
        "rebuild is not identity for the citation space"
    )
    assert edg_n == 0 or _space_digest(tnt, MESHEDGE) == (edg_n, edg_d), (
        "rebuild is not identity for the mesh_edge space"
    )


def test_catalog_shapes_are_globals_faithful(tnt, ydb):
    """Post-rebuild spot check: the first PMID-keyed tuple in each space
    matches its globals truth exactly (rebuild == globals, not just
    rebuild == rebuild)."""
    from tarantool.const import ITERATOR_GE

    rows = tnt.select(CITATION, ("PMID_",), iterator=ITERATOR_GE, limit=1)
    assert rows, "citation space has no PMID_ tuple - run the rebuild"
    row = tuple(rows[0])
    assert len(row) == 9, "citation tuple must be the 9-field contract"
    wid, title, year, status, abs_ptr = row[:5]
    # abs_ptr is POINTER semantics (the abstracts slice, Dec 18
    # 2026): the work id when ^entity("abstract", wid) exists, ""
    # when none - globals-faithful, never a hardcoded empty.
    has_abs = ydb.data("^entity", ("abstract", wid))
    assert abs_ptr == (wid if has_abs else ""), \
        "abs_ptr diverged from the abstract-pointer truth"
    t = ydb.get("^entity", ("work", wid))
    assert title == (t.decode("utf-8") if t is not None else ""), (
        "citation title diverged from ^entity truth"
    )
    for attr, got in (("year", year), ("indexing_status", status)):
        v = ydb.get("^entity", ("work", wid, attr))
        assert got == (v.decode("utf-8") if v is not None else ""), (
            f"citation {attr} diverged from ^entity truth for {wid}"
        )
    rows = tnt.select(MESHEDGE, ("PMID_",), iterator=ITERATOR_GE, limit=1)
    assert rows, "mesh_edge space has no PMID_ tuple - run the rebuild"
    node, dui, ver, qual, st, verdict, link_id = tuple(rows[0])
    # PK order puts the qual="" descriptor row first under any
    # (node, dui, ver), so the first PMID_ row is always a descriptor
    assert qual == "" and verdict == "", (
        "first mesh_edge row must be a descriptor row (qual sorts first)"
    )
    assert link_id == "", "link_id must stay empty until the linking slice"
    v = ydb.get("^meshEdge", (node, dui, ver))
    assert st == (v.decode("utf-8") if v is not None else ""), (
        "mesh_edge status diverged from ^meshEdge truth"
    )


def test_daemon_catalog_reconcile(tnt, ydb, daemon_mod):
    """Per-family reconcile semantics, sentinel-driven, net-zero.

    Covers: citation upsert (PubMed-shaped AND MARC-shaped works),
    mesh_edge upsert, status drift, extra-tuple drift, link-id drift,
    and both kill paths.
    """
    try:
        # Sentinel truth: a PubMed-shaped work with attrs and edges, and
        # a MARC-shaped work with no year attr (the ""-attr path).
        ydb.set("^entity", ("work", WID), "Ilstest Sentinel Title")
        ydb.set("^entity", ("work", WID, "year"), "2026")
        ydb.set("^entity", ("work", WID, "indexing_status"), "medline_indexed")
        ydb.set("^meshEdge", (WID, "D000001", "2026"), "medline_indexed")
        ydb.set("^meshEdge", (WID, "D009158", "2026"), "medline_indexed")
        # item 13: a qualifier leaf under the D000001 bare edge - the
        # depth-4 value is the VERDICT, never a status
        ydb.set("^meshEdge", (WID, "D000001", "2026", "Q000000981"), "major")
        ydb.set("^entity", ("work", WID2), "Ilstest Marc Sentinel")
        ydb.set("^entity", ("work", WID2, "indexing_status"), "catalog_indexed")
        ydb.set("^meshEdge", (WID2, "D000002", "2026"), "catalog_indexed")

        # Upserts project the canonical shapes.
        daemon_mod._project_citation(WID)
        daemon_mod._project_citation(WID2)
        daemon_mod._project_mesh_edge(WID)
        daemon_mod._project_mesh_edge(WID2)
        assert tuple(tnt.select(CITATION, (WID,))[0]) == (
            WID, "Ilstest Sentinel Title", "2026", "medline_indexed",
            "", "", "", "", "")
        assert tuple(tnt.select(CITATION, (WID2,))[0]) == (
            WID2, "Ilstest Marc Sentinel", "", "catalog_indexed",
            "", "", "", "", "")
        assert sorted(tuple(t) for t in _prefix(tnt, MESHEDGE, WID)) == [
            (WID, "D000001", "2026", "", "medline_indexed", "", ""),
            (WID, "D000001", "2026", "Q000000981",
             "medline_indexed", "major", ""),
            (WID, "D009158", "2026", "", "medline_indexed", "", ""),
        ]
        assert _prefix(tnt, MESHEDGE, WID2) == [
            (WID2, "D000002", "2026", "", "catalog_indexed", "", "")
        ]

        # Drift bites: status, extra tuple, link_id, and the two
        # qualifier drifts (verdict and status echo) - reconcile must
        # delete every tuple not in truth (or with a foreign link_id).
        tnt.replace(MESHEDGE, (WID, "D000001", "2026", "", "WRONG", "", ""))
        tnt.replace(MESHEDGE, (WID, "D999999", "2026", "", "medline_indexed", "", ""))
        tnt.replace(
            MESHEDGE, (WID, "D009158", "2026", "", "medline_indexed", "", "L1"))
        tnt.replace(  # qualifier row with a foreign verdict value
            MESHEDGE, (WID, "D000001", "2026", "Q000000981",
                       "medline_indexed", "minor", ""))
        daemon_mod._project_mesh_edge(WID)
        assert sorted(tuple(t) for t in _prefix(tnt, MESHEDGE, WID)) == [
            (WID, "D000001", "2026", "", "medline_indexed", "", ""),
            (WID, "D000001", "2026", "Q000000981",
             "medline_indexed", "major", ""),
            (WID, "D009158", "2026", "", "medline_indexed", "", ""),
        ], "reconcile must delete drifted, extra and link-id tuples"
        tnt.replace(  # qualifier row whose status echo drifted
            MESHEDGE, (WID, "D000001", "2026", "Q000000981",
                       "catalog_indexed", "major", ""))
        daemon_mod._project_mesh_edge(WID)
        assert sorted(tuple(t) for t in _prefix(tnt, MESHEDGE, WID)) == [
            (WID, "D000001", "2026", "", "medline_indexed", "", ""),
            (WID, "D000001", "2026", "Q000000981",
             "medline_indexed", "major", ""),
            (WID, "D009158", "2026", "", "medline_indexed", "", ""),
        ], "reconcile must delete drifted, extra, link-id and qualifier drift"

        # Kill paths: a killed ^meshEdge node empties the node's whole
        # prefix; a killed work node deletes its citation tuple. Kill
        # here must be $KILL semantics (delete_tree); the bare delete()
        # is value-only (YDB_DEL_NODE default in the C binding).
        ydb.delete_tree("^meshEdge", (WID,))
        daemon_mod._project_mesh_edge(WID)
        assert _prefix(tnt, MESHEDGE, WID) == [], "kill must empty the prefix"
        ydb.delete_tree("^entity", ("work", WID))
        daemon_mod._project_citation(WID)
        # list(): the client Response is a Sequence, not a list, and
        # Sequence defines no __eq__, so `Response == []` is always
        # False even when empty.
        assert list(tnt.select(CITATION, (WID,))) == [], (
            "killed work must not keep a citation tuple"
        )
        # Idempotence after the kills (a second reconcile is a no-op).
        daemon_mod._project_mesh_edge(WID)
        daemon_mod._project_citation(WID)
        assert _prefix(tnt, MESHEDGE, WID) == []
        assert list(tnt.select(CITATION, (WID,))) == []
    finally:
        _cleanup(ydb, tnt)
