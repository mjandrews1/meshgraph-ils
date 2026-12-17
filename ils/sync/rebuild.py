"""meshgraph ILS mesh_desc rebuild (rebuild slice, Dec 2026).

Rebuilds the mesh_desc projection from ^entity globals truth under the
epoch-pause protocol (design: "rebuild-vs-sync race: epoch lock - pause
daemon during rebuild - at current scale").

ARCHITECTURE DECISION (recorded with this slice): the rebuild ships as a
ROOT-SIDE PYTHON BATCH, not the design's long-term in-Tarantool LuaJIT-FFI
path. Reasons, house method (trust boundary + failure mode + rehearsal
honesty):
- The FFI path's arming conditions do not hold yet: the instance runs as
  the 'ils' user while the YottaDB region files are root-owned (the
  dedicated-YottaDB-user question is a recorded open TODO from Phase 1),
  the C API opens regions O_RDWR even for reads, and ydb_init()'s posture
  inside Tarantool's cooperative event loop is unrehearsable in the
  authoring sandbox (no tarantool/lua there). Shipping it would stack
  unrehearsable TODO-verifies.
- This form reuses the LIVE-PROVEN YDBPython contracts, verified again
  from the 2.0.1 C source for this slice: subscript_next raises the
  dedicated exported YDBNodeEnd exception at walk end; get returns None
  on undef; delete defaults to YDB_DEL_NODE. It runs out-of-process, so
  Tarantool's event loop is never blocked at all - the strictest form of
  the design's own "rebuild jobs chunk+yield" discipline.
- FFI deferral arming conditions (revisit when ALL hold): multiple MeSH
  releases exist in globals (the as-of-version path becomes real), the
  YottaDB user/permission question is settled for the instance process,
  and off-peak scheduling lands. Until then this batch IS the
  rebuild-from-globals identity.

Canonical tuple (owned here together with daemon.py and schema.lua):
(dui, version, preferred_term), PK (dui, version). version is read from
^load("mesh","release") - the version in force is a first-class fact the
MeSH loader records; it is never hardcoded or guessed here.

Protocol (fail-stopped by construction):
  1. fail-before-mutation gates: a release must be in force and Tarantool
     must answer ping; nothing is written before both hold.
  2. epoch pause: ^syncCtl("pause") = "<utc>,rebuild" (the daemon idles
     at pass start while this node exists, holding its checkpoint).
  3. truncate + full rewrite from the $O(^entity("mesh",w)) walk, one
     tuple per node, value = str(^entity node) or "" for a node that
     only holds children - exactly the daemon's per-id truth contract.
  4. release the pause ONLY on success. On failure the pause is LEFT SET:
     the pipeline halts (sync lag climbs, the alert fires) rather than
     checkpoints over a broken projection. Re-running this script is the
     remedy; deleting ^syncCtl("pause") by hand resumes sync with
     whatever the space holds (rebuild == identity re-heals later).

A loader writing DURING the rebuild is safe: the daemon replays the
change records it missed (its checkpoint held below head) after release,
and every projection re-reads current truth per id, so the space
converges to globals by construction.

Environment: same contract as the daemon (ydb_dist, ydb_gbldir,
ydb_routines, optional TNT_HOST/TNT_PORT/TNT_USER/TNT_PASS defaulting to
the guest loopback posture; see /etc/ils/sync.env and tests/conftest.py).
"""
import argparse
import os
import sys
import time
import traceback

import tarantool
import yottadb

ENTITY_GLOBAL = "^entity"
FAMILY = "mesh"
LOAD_GLOBAL = "^load"
PAUSE_GLOBAL = "^syncCtl"
PAUSE_SUB = "pause"
SPACE = "mesh_desc"
HEARTBEAT_EVERY = 100000   # the eye watch (Dec 17 2026 PI ruling): one
                           # stderr line per HEARTBEAT_EVERY rows;
                           # --quiet suppresses them (scripted runs).
_QUIET = False

TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
TNT_USER = os.environ.get("TNT_USER") or None
TNT_PASS = os.environ.get("TNT_PASS") or None


def release_in_force() -> str:
    """The MeSH release in force; exit 2 (before any mutation) when absent."""
    v = yottadb.get(LOAD_GLOBAL, (FAMILY, "release"))
    if v is None:
        print(
            'ABORT: ^load("mesh","release") undefined - no MeSH load has '
            "recorded a version in force; refusing to touch the projection",
            file=sys.stderr,
        )
        sys.exit(2)
    return v.decode("utf-8")


def _beat(scanned, started, label=SPACE):
    """The eye watch (Dec 17 2026 PI ruling): one stderr line per
    HEARTBEAT_EVERY rows when not quiet; the caller invokes it per row
    and it decides. A watching operator sees progress and rate; a stall
    shows as silence; --quiet for scripted runs."""
    if _QUIET or scanned % HEARTBEAT_EVERY:
        return False
    print("heartbeat %s %d rows (%.1fs)"
          % (label, scanned, time.time() - started), file=sys.stderr)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Rebuild the mesh_desc projection from globals "
        "(fail-stopped, epoch pause).")
    ap.add_argument("--quiet", action="store_true",
                    help="suppress heartbeat progress lines "
                         "(scripted runs)")
    args = ap.parse_args()
    global _QUIET
    _QUIET = args.quiet
    started = time.time()
    # Fail-before-mutation gates: version first, then the wire.
    version = release_in_force()
    tnt = tarantool.Connection(TNT_HOST, TNT_PORT, user=TNT_USER, password=TNT_PASS)
    tnt.ping()

    # Epoch pause: the daemon holds its checkpoint while this node exists.
    yottadb.set(
        PAUSE_GLOBAL,
        (PAUSE_SUB,),
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + ",rebuild",
    )

    scanned = 0
    try:
        tnt.eval("box.space.%s:truncate()" % SPACE)
        cur = ""
        while True:
            try:
                cur = yottadb.subscript_next(ENTITY_GLOBAL, (FAMILY, cur))
            except yottadb.YDBNodeEnd:
                break
            dui = cur.decode("utf-8")
            v = yottadb.get(ENTITY_GLOBAL, (FAMILY, dui))
            value = v.decode("utf-8") if v is not None else ""
            tnt.replace(SPACE, (dui, version, value))
            scanned += 1
            _beat(scanned, started)
    except Exception:
        # Fail-stopped: the pause is LEFT SET on purpose.
        traceback.print_exc()
        print(
            "ABORT: rebuild failed with the epoch pause LEFT SET "
            '(^syncCtl("pause")); the sync daemon is holding. Re-run this '
            "script to heal, or delete the pause node to resume sync with "
            "whatever mesh_desc currently holds.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Release the pause only on success.
    yottadb.delete(PAUSE_GLOBAL, (PAUSE_SUB,))
    print(
        "rebuild mesh_desc: version=%s scanned=%d written=%d "
        "truncated+rewritten in %.1fs, pause released"
        % (version, scanned, scanned, time.time() - started)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
