"""meshgraph ILS catalog projection rebuild (citation + mesh_edge spaces).

Batch twin of ils/sync/rebuild.py (same epoch-pause protocol, same
fail-stopped posture) for the catalog projections of the
citation/mesh_edge projection slice: the `citation` space (one tuple per
^entity("work", id)) and the `mesh_edge` space (one tuple per
^meshEdge(node, dui, ver) leaf). Tuple shapes are owned here together
with daemon.py and ils/tarantool/schema.lua (capacity-model annex):

  citation  (work_id, title, year, indexing_status, abs_ptr)  PK work_id
  mesh_edge (work_id, dui, version, status, link_id)  PK all five

abs_ptr is "" until the abstracts slice (abstracts are never in memtx at
full scale - capacity model). link_id is "" until the linking-records
slice reifies edge provenance; the five-field PK is already the
multi-source shape, so that slice needs no format change here.

Why a SEPARATE script from rebuild.py: the mesh_desc identity drill
(E1 acceptance + test_rebuild_identity) is live-proven at ~20s and must
stay that fast; the catalog rebuild walks ~382k works and ~1.6M mesh
edges live (full catplus later implies ~5M edges) and is an off-peak
batch by the model's own posture ("FFI full mesh_edge rebuild 20-60min
cold... scheduled off-peak" - this Python form is the rehearseable
stand-in for that batch). Each script owns its own pause epoch; running
both back-to-back is two sequential pause windows.

Why NO release gate (recorded decision, differs from rebuild.py): mesh
tuples carry the release in force (^load("mesh","release")) because the
daemon must never invent a version, but catalog tuples are
globals-faithful per node - every edge NAMES its own version subscript,
and every loader gates on a release in force before writing any edge
(the pubmed/marc fail-before-mutation contracts), so an edge in globals
already has a valid version by construction. Citation tuples carry no
version at all. The only fail-before-mutation gate here is the wire:
Tarantool must answer ping before anything is touched.

Batched writes (live-scale necessity, honest fallback): at ~1.6M edges
a per-record round trip (measured netbox RTT p50 ~139us) would make the
rebuild a ~5-minute wire-bound job. The batch helper below amortizes
the wire (one call per 1000 tuples). If the batch path fails for ANY
reason the script prints ONE warning and falls back to per-record
replaces - identity is unaffected (same tuples either way), only speed;
the warning keeps it honest rather than silently degrading.

Protocol (fail-stopped by construction, identical to rebuild.py):
  1. fail-before-mutation gate: Tarantool must answer ping.
  2. epoch pause: ^syncCtl("pause") = "<utc>,rebuild_catalog" (the
     daemon idles at pass start while this node exists).
  3. truncate + full rewrite of BOTH spaces from globals walks.
  4. release the pause ONLY on success. On failure the pause is LEFT
     SET (sync lag climbs, the alert fires, re-running heals).

Environment: same contract as rebuild.py / the daemon (ydb_dist,
ydb_gbldir, ydb_routines, optional TNT_HOST/TNT_PORT/TNT_USER/TNT_PASS
defaulting to the guest loopback posture).
"""
import os
import sys
import time
import traceback

import tarantool
import yottadb

ENTITY_GLOBAL = "^entity"
WORK_FAMILY = "work"
MESHEDGE_GLOBAL = "^meshEdge"
PAUSE_GLOBAL = "^syncCtl"
PAUSE_SUB = "pause"
CITATION_SPACE = "citation"
MESHEDGE_SPACE = "mesh_edge"
BATCH_SIZE = 1000

TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
TNT_USER = os.environ.get("TNT_USER") or None
TNT_PASS = os.environ.get("TNT_PASS") or None

# One server-side helper, defined once per run: replace a batch of
# tuples in one round trip. Defined via eval (no args to define, so no
# argument-encoding surface); invoked via call(func, space, rows).
BATCH_LUA = (
    "function ils_proj_batch(space, rows)\n"
    "  local s = box.space[space]\n"
    "  for i = 1, #rows do s:replace(rows[i]) end\n"
    "  return #rows\n"
    "end\n"
)


class _Flush:
    """Accumulate tuples and write them to a space in batches."""

    def __init__(self, tnt, space):
        self.tnt = tnt
        self.space = space
        self.rows = []
        self.written = 0
        self.warned = False

    def add(self, tup):
        self.rows.append(tup)
        if len(self.rows) >= BATCH_SIZE:
            self.flush()

    def flush(self):
        if not self.rows:
            return
        rows, self.rows = self.rows, []
        try:
            self.tnt.call("ils_proj_batch", self.space, rows)
        except Exception as exc:  # noqa: BLE001 - honest degradation
            if not self.warned:
                print(
                    "WARN: batch path failed (%r); falling back to "
                    "per-record replaces for the rest of this run "
                    "(identity unaffected, only speed)" % exc,
                    file=sys.stderr,
                )
                self.warned = True
            for r in rows:
                self.tnt.replace(self.space, r)
        self.written += len(rows)


def _attr(subs):
    v = yottadb.get(ENTITY_GLOBAL, subs)
    return v.decode("utf-8") if v is not None else ""


def rebuild_citations(flush):
    """One citation tuple per ^entity("work", id): (id, title, year,
    indexing_status, ""). Valueless nodes (children only) get title "" -
    the same per-id truth contract as the mesh walk."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(ENTITY_GLOBAL, (WORK_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        wid = cur.decode("utf-8")
        t = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, wid))
        title = t.decode("utf-8") if t is not None else ""
        year = _attr((WORK_FAMILY, wid, "year"))
        status = _attr((WORK_FAMILY, wid, "indexing_status"))
        flush.add((wid, title, year, status, ""))
        scanned += 1
    flush.flush()
    return scanned


def rebuild_mesh_edges(flush):
    """One mesh_edge tuple per ^meshEdge(node, dui, ver) leaf, the
    three-level $ORDER walk: (node, dui, ver, value, "")."""
    scanned = 0
    node = ""
    while True:
        try:
            node = yottadb.subscript_next(MESHEDGE_GLOBAL, (node,))
        except yottadb.YDBNodeEnd:
            break
        n = node.decode("utf-8")
        dui = ""
        while True:
            try:
                dui = yottadb.subscript_next(MESHEDGE_GLOBAL, (n, dui))
            except yottadb.YDBNodeEnd:
                break
            d = dui.decode("utf-8")
            ver = ""
            while True:
                try:
                    ver = yottadb.subscript_next(
                        MESHEDGE_GLOBAL, (n, d, ver))
                except yottadb.YDBNodeEnd:
                    break
                v = yottadb.get(MESHEDGE_GLOBAL, (n, d, ver))
                status = v.decode("utf-8") if v is not None else ""
                flush.add((n, d, ver.decode("utf-8"), status, ""))
                scanned += 1
    flush.flush()
    return scanned


def main() -> int:
    started = time.time()
    # Fail-before-mutation gate: the wire must answer. (No release gate
    # here - see module docstring for the recorded decision.)
    tnt = tarantool.Connection(TNT_HOST, TNT_PORT, user=TNT_USER, password=TNT_PASS)
    tnt.ping()

    # Epoch pause: the daemon holds its checkpoint while this exists.
    yottadb.set(
        PAUSE_GLOBAL,
        (PAUSE_SUB,),
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + ",rebuild_catalog",
    )

    try:
        tnt.eval(BATCH_LUA)
        tnt.eval("box.space.%s:truncate()" % CITATION_SPACE)
        works = rebuild_citations(_Flush(tnt, CITATION_SPACE))
        tnt.eval("box.space.%s:truncate()" % MESHEDGE_SPACE)
        edges = rebuild_mesh_edges(_Flush(tnt, MESHEDGE_SPACE))
    except Exception:
        # Fail-stopped: the pause is LEFT SET on purpose.
        traceback.print_exc()
        print(
            "ABORT: catalog rebuild failed with the epoch pause LEFT SET "
            '(^syncCtl("pause")); the sync daemon is holding. Re-run this '
            "script to heal, or delete the pause node to resume sync with "
            "whatever citation/mesh_edge currently hold.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Release the pause only on success.
    yottadb.delete(PAUSE_GLOBAL, (PAUSE_SUB,))
    print(
        "rebuild citation+mesh_edge: works=%d citations=%d edges=%d "
        "truncated+rewritten in %.1fs, pause released"
        % (works, works, edges, time.time() - started)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
