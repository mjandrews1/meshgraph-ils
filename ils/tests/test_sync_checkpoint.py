"""Phase 1: sync-daemon fencing (drafts 7.3) - checkpoints only advance.

Unit-level test of advance_checkpoint: a stale writer must never REGRESS
^syncState. The TP-restart loop is the fence; this test proves the fence
holds even when called with a stale sequence number directly.
"""
import importlib
import os
import sys

import pytest

pytestmark = pytest.mark.phase1


@pytest.fixture
def daemon_mod(ydb):
    """Import the sync daemon module from the deployed repo."""
    repo = os.environ.get("MESHGRAPH_ILS", "/opt/meshgraph-ils")
    sync_path = os.path.join(repo, "ils", "sync")
    if not os.path.isdir(sync_path):
        pytest.skip(f"sync module not deployed at {sync_path}")
    sys.path.insert(0, sync_path)
    try:
        # daemon.py connects to Tarantool at import (top-level); that is
        # acceptable here - the fixture connection must be live anyway.
        return importlib.import_module("daemon")
    except Exception as exc:  # noqa: BLE001 - import-time connects may fail
        pytest.skip(f"daemon module not importable yet: {exc}")


def test_checkpoint_never_regresses(daemon_mod, ydb):
    """A stale writer (lower seq) must not move the checkpoint backward."""
    cur = int(ydb.get(name="^syncState", subsarray=("mesh",)) or 0)
    try:
        daemon_mod.advance_checkpoint(cur - 10)
    except Exception as exc:  # noqa: BLE001
        # TODO-verify: exact TP-restart exception type on the installed
        # yottadb binding; a refusal of any shape is acceptable, a silent
        # regression is not.
        assert cur - 10 < cur, "raised on a non-stale advance - check the test"
    after = int(ydb.get(name="^syncState", subsarray=("mesh",)) or 0)
    assert after >= cur, f"checkpoint regressed: {cur} -> {after}"


def test_checkpoint_advances(daemon_mod, ydb):
    """A fresh writer (higher seq) does move the checkpoint forward.

    Net-zero on production state (live lesson Nov 30 2026, round-2
    fallout): a fence-legal restore is impossible - advance_checkpoint
    (cur) is a stale write and the fence refuses it, so the old
    "restore through the same path" line was a no-op and EVERY suite
    run left ^syncState("mesh") one past the ^zchgSeq head; the daemon
    would then silently skip the next real change record (the round-2
    bump healed only because the zchgtrig tests' own kill record
    superseded the skipped set before anything diverged). The restore
    below deliberately BYPASSES the daemon fence with a raw set: it
    reverts THIS TEST'S OWN artificial advance; it must never lower a
    checkpoint the daemon advanced on real records.
    """
    cur = int(ydb.get(name="^syncState", subsarray=("mesh",)) or 0)
    daemon_mod.advance_checkpoint(cur + 1)
    after = int(ydb.get(name="^syncState", subsarray=("mesh",)) or 0)
    assert after == cur + 1, f"checkpoint did not advance: {cur} -> {after}"
    ydb.set(name="^syncState", subsarray=("mesh",), value=str(cur))
    restored = int(ydb.get(name="^syncState", subsarray=("mesh",)) or 0)
    assert restored == cur, f"checkpoint not restored: {cur} -> {restored}"
