"""meshgraph ILS sync daemon (Phase 1 forward slice).

Reads the ^zchg change-log appended by the ZCHGTRIG M trigger (future slice;
until it is installed, ^zchgSeq is undefined = head 0 = the daemon idles
harmlessly) and batch-applies change records into the Tarantool projection
spaces, checkpointing the applied position in ^syncState("mesh") under the
drafts-7.3 TP fence: checkpoints only ever advance.

Phase 1 change-record contract (^zchg(seq), written by the trigger slice):
    "<family>,<node-id>,<action>,<asof>"
split on at most 3 commas; family and node-id must not contain commas.
e.g. "mesh,ILSTEST,set,66677,43210.5" (asof may itself contain commas).
    family:  entity family; "mesh" is applied in Phase 1
    node-id: node id under ^entity(family, id, ...) (test_zchgtrig contract:
             the record must name the written node, e.g. ILSTEST)
    action:  "set" | "kill" (informational only; truth is always re-read
             from ^entity, so a kill of a leaf that leaves the id branch
             extant still yields an upsert of current truth)
    asof:    write timestamp, informational

Projection: space "mesh_desc", canonical tuple (id, version, value) - the
rebuild-slice shape owned together with schema.lua + ils/sync/rebuild.py -
where version is the MeSH release in force (^load("mesh","release"), read
once per pass; a mesh record with no release in force HOLDS the checkpoint,
fail-loud: no tuple is ever written with an invented version) and value is
str(^entity("mesh", id)) or "" when that node holds children but no value;
the tuple is deleted when data(^entity, ("mesh", id)) == 0 (branch gone;
single-release semantics: the delete targets (id, version), the tuple this
daemon maintains - multi-release history/keep decisions belong to the MeSH
refresh slice that first loads a second release). This matches the count
contract in test_rebuild_identity (one tuple per $O(^entity("mesh",w))
walk while a single release is in force) and keeps every tuple purely
globals-derived (rebuild == identity). Spaces are disposable projections.

Catalog projections (citation/mesh_edge slice; shapes owned together
with schema.lua + ils/sync/rebuild_catalog.py, the batch twin of
rebuild.py): family "work" records project the citation space
(work_id, title, year, indexing_status, abs_ptr, first_author) - title from
^entity("work", id) ("" for valueless nodes), year/indexing_status from
attributes, abs_ptr "" until the abstracts slice, first_author the
verbatim author-1 byline (name before the tilde, "" when none) - and
family "meshEdge"
records (written by the ilszme1-4 trigger defs on ^meshEdge) reconcile
the mesh_edge space (work_id, dui, version, qual, status, verdict,
link_id) per node: truth is ^meshEdge(node, dui, ver) plus the depth-4
qualifier leaves ^meshEdge(node, dui, ver, qui) re-read in full -
descriptor rows (qual "") carry the bare edge's status, qualifier rows
carry the leaf value as their verdict and an ECHO of the parent bare
edge's status (node-invariant; item-13 contract); tuples not in truth
(or carrying a non-empty link_id before the linking slice) are
deleted, the rest replaced - link_id stays "" until the
linking-records slice. An orphan qualifier leaf (parent bare edge
without a value - impossible by loader construction) is skipped +
logged, never invented a status for: fail-closed, same doctrine as
the version gate.
The node id may be a work id OR a serial key (serials carry catalog
headings); both are comma-free by construction, so the change-record
contract (family and node-id must not contain commas) holds. Kill paths:
a killed work node deletes its citation tuple; a killed ^meshEdge node
deletes every mesh_edge tuple with that prefix.

Serial projection (serving slice, item 9; shape owned together with
schema.lua + ils/opac/serve.py): family "serial" records project the
serial space (key, title) - one tuple per ^entity("serial", key),
the same per-id truth contract as mesh; a killed serial node deletes
its tuple. succession/issn_redirect stay rebuild-backed (no trigger
defs on ^suc/^issn): re-run rebuild_catalog after a MARC load.

Epoch pause (rebuild-vs-sync race, design: pause the daemon during a
rebuild at current scale): at pass start, if ^syncCtl("pause") exists the
daemon idles - logs and returns the current checkpoint WITHOUT processing
or advancing - so the rebuild batch (ils/sync/rebuild.py) owns exclusive
write access to the projection during a full truncate+rewrite. Records
appended while paused replay after release (the checkpoint held below
head) and every projection re-reads current truth per id, so the space
converges to globals by construction.

Unknown families (serial/agent today: the serial space belongs to the
serving slice, agent keys may contain commas in headings and are not
projected) are skipped but the checkpoint still advances over their
records (design: cadence-lagged projections later; any late-landing
projection is backfilled by rebuild-from-globals - for the catalog
spaces that backfill is ils/sync/rebuild_catalog.py - not by replay).

Abort-gaps (a seq that never existed: an aborted trigger transaction skips
seq numbers) are harmless: the daemon advances past them.

Malformed records (present but unparseable) or projection failures hold the
checkpoint at the last applied seq and retry on the next poll; the lag is the
pipeline-death metric (watch.4th probe, later slice).

Runtime environment (unit EnvironmentFile=/etc/ils/sync.env):
    ydb_dist, ydb_gbldir, ILS_SYNC_POLL, TNT_HOST, TNT_PORT, TNT_USER,
    TNT_PASS (TNT_* default to guest loopback 127.0.0.1:3301, the Phase 1
    posture recorded with schema.lua: loopback listener, guest account).
"""
import logging
import os
import signal
import sys
import time

import tarantool
from tarantool.const import ITERATOR_GE, ITERATOR_GT
import yottadb

CHECKPOINT_GLOBAL = "^syncState"
CHECKPOINT_SUB = "mesh"
CHANGELOG_GLOBAL = "^zchg"
SEQ_GLOBAL = "^zchgSeq"
ENTITY_GLOBAL = "^entity"
FAMILY = "mesh"
SPACE = "mesh_desc"
LOAD_GLOBAL = "^load"
PAUSE_GLOBAL = "^syncCtl"
PAUSE_SUB = "pause"
WORK_FAMILY = "work"
CITATION_SPACE = "citation"
MESHEDGE_GLOBAL = "^meshEdge"
MESHEDGE_FAMILY = "meshEdge"
MESHEDGE_SPACE = "mesh_edge"
SERIAL_FAMILY = "serial"
SERIAL_SPACE = "serial"
# The Author Index Program, Phase A (Jan 1 2027): the work_author
# projection - ^entity("work", id, "author", n) subscripts become
# (work_id, seq, display_name, normkey, auth_id) rows; normkey is
# the R0.5 spec function applied at projection time (ONE HOME: the
# loader's author_normkey.normalize; serve never normalizes).
WORK_AUTHOR_SPACE = "work_author"
# The authority layer (Phase B, Jan 2 2027): ^authRef(normkey) is
# the forward map the auto-link reads; the reverse set lives under
# the trigger-watched entity global as ^entity("author", auth_id,
# "ref", normkey) so author-family zchg records reconcile refs.
AUTHOR_FAMILY = "author"
AUTHORITY_SPACE = "author_authority"
NAMEREF_SPACE = "author_name_ref"
AUTHREF_GLOBAL = "^authRef"
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "load"))
from author_normkey import normalize as _normkey

POLL_SECONDS = float(os.environ.get("ILS_SYNC_POLL", "5"))
TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
TNT_USER = os.environ.get("TNT_USER") or None
TNT_PASS = os.environ.get("TNT_PASS") or None

log = logging.getLogger("ils-sync")

# Top-level Tarantool connection (Phase-1 pattern, accepted by the test
# fixture): fail fast at start, before the first poll.
tnt = tarantool.Connection(TNT_HOST, TNT_PORT, user=TNT_USER, password=TNT_PASS)
tnt.ping()

_run = True


def _stop(signum, frame):
    global _run
    _run = False


def get_checkpoint() -> int:
    """Current applied position; 0 when ^syncState("mesh") is undefined."""
    v = yottadb.get(CHECKPOINT_GLOBAL, (CHECKPOINT_SUB,))
    return int(v) if v is not None else 0


def _fence(seq: int) -> int:
    """TP callback (7.3 fence): write the checkpoint only if seq > current.

    Runs inside ydb_tp_s: a conflicting concurrent advance restarts the
    transaction and re-reads the current value, so a stale writer can never
    regress the checkpoint. Returns YDB_OK to commit; a refusal is the
    commit of a no-op.
    """
    cur = get_checkpoint()
    if seq <= cur:
        return yottadb.YDB_OK
    yottadb.set(CHECKPOINT_GLOBAL, (CHECKPOINT_SUB,), str(seq))
    return yottadb.YDB_OK


def advance_checkpoint(seq: int) -> int:
    """Advance ^syncState("mesh") to seq under the TP fence. Never regresses."""
    return yottadb.tp(_fence, args=(seq,))


def _project_mesh(node_id: str, version: str) -> None:
    """Reconcile one mesh id's tuple against ^entity truth (never the record)."""
    if yottadb.data(ENTITY_GLOBAL, (FAMILY, node_id)) == 0:
        tnt.delete(SPACE, (node_id, version))  # id branch gone: drop the tuple
        return
    v = yottadb.get(ENTITY_GLOBAL, (FAMILY, node_id))
    value = v.decode("utf-8") if v is not None else ""
    tnt.replace(SPACE, (node_id, version, value))


def _select_prefix(space, prefix, key_len):
    """Every tuple whose first field == prefix, via bounded PK pages.

    GE from (prefix,), then GT from the last full key; stops at the
    first tuple past the prefix. Pages are capped (limit 1000) so a
    reconcile never ships the whole space over the wire.
    """
    out = []
    key = (prefix,)
    iterator = ITERATOR_GE
    while True:
        rows = tnt.select(space, key, iterator=iterator, limit=1000)
        if not rows:
            break
        stop = False
        for t in rows:
            if t[0] != prefix:
                stop = True
                break
            out.append(t)
        if stop or len(rows) < 1000:
            break
        key = tuple(rows[-1][:key_len])
        iterator = ITERATOR_GT
    return out


ABS_FAMILY = "abstract"


def _project_citation(work_id):
    """Reconcile one work's citation tuple against ^entity truth."""
    if yottadb.data(ENTITY_GLOBAL, (WORK_FAMILY, work_id)) == 0:
        tnt.delete(CITATION_SPACE, (work_id,))  # work branch gone
        return
    t = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, work_id))
    title = t.decode("utf-8") if t is not None else ""
    year = _work_attr(work_id, "year")
    status = _work_attr(work_id, "indexing_status")
    # first_author (Dec 16 2026 PI ruling, Mark): the VERBATIM author-1
    # byline, ^entity("work", id, "author", "1") name part before the
    # tilde, "" when the record carries no authors - evidence, not
    # identity (the linking-records slice owns canonical identities).
    a1 = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, work_id, "author", "1"))
    first_author = a1.decode("utf-8").split("~", 1)[0] if a1 is not None else ""
    # abs_ptr stays "" until the abstracts slice (capacity model:
    # abstracts are never in memtx at full scale).
    # byline + doi + pmcid (Dec 18 2026 PI ruling, Mark, citation
    # view Phase A+B): the FULL verbatim byline - authors 1..n, name
    # parts before the tilde, "; "-joined, "" when none - plus the
    # record-carried doi/pmcid (Tier 1 link fields). Evidence, never
    # identity, never invented (an absent attribute is "").
    names = []
    n = ""
    while True:
        try:
            n = yottadb.subscript_next(
                ENTITY_GLOBAL, (WORK_FAMILY, work_id, "author", n))
        except yottadb.YDBNodeEnd:
            break
        v = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, work_id, "author", n))
        if v is not None:
            names.append(v.decode("utf-8").split("~", 1)[0])
    byline = "; ".join(names)
    doi = _work_attr(work_id, "doi")
    pmcid = _work_attr(work_id, "pmcid")
    # abs_ptr (the abstracts slice, Dec 18 2026): the POINTER semantics
    # go live - the work id when ^entity("abstract", <wid>) exists (the
    # sidecar's key), "" when none. The TEXT is never projected (the
    # capacity sentence); readers-never-new-truth.
    abs_ptr = work_id if yottadb.data(
        ENTITY_GLOBAL, (ABS_FAMILY, work_id)) else ""
    tnt.replace(CITATION_SPACE, (work_id, title, year, status, abs_ptr,
                                 first_author, byline, doi, pmcid))


def _work_attr(work_id, name):
    v = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, work_id, name))
    return v.decode("utf-8") if v is not None else ""


def _project_work_author(work_id):
    """Reconcile one work's work_author rows against ^entity truth
    (the Author Index Program, Phase A; the reconcile idiom): truth
    is the author subscripts ^entity("work", id, "author", n) with
    n numeric by loader construction; each row is (work_id, seq,
    display_name, normkey, auth_id) where display_name is the
    VERBATIM name part before the tilde (evidence, never identity;
    the ~kind~init_only tail is the loader's, not projected here -
    it is the Phase B corporate-type source), normkey is the spec
    function applied now, auth_id "" until the authority slice.
    Rows not in truth are deleted; the rest replaced. A killed work
    branch deletes all its rows."""
    if yottadb.data(ENTITY_GLOBAL, (WORK_FAMILY, work_id)) == 0:
        for tup in _select_prefix(WORK_AUTHOR_SPACE, work_id, 2):
            tnt.delete(WORK_AUTHOR_SPACE, (work_id, tup[1]))
        return
    truth = {}
    n = ""
    while True:
        try:
            n = yottadb.subscript_next(
                ENTITY_GLOBAL, (WORK_FAMILY, work_id, "author", n))
        except yottadb.YDBNodeEnd:
            break
        v = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, work_id, "author", n))
        if v is None:
            continue
        display = v.decode("utf-8").split("~", 1)[0]
        try:
            seq = int(n)
        except (ValueError, TypeError):
            log.error("work_author: non-numeric author subscript %r "
                      "on %s skipped (loader contract is numeric)",
                      n, work_id)
            continue
        normkey = _normkey(display)
        # THE AUTO-LINK (Phase B; R0.5 s5, the conservative blocking
        # rule): the row's auth_id fills on EXACT ^authRef hit -
        # "" otherwise. No initial expansion, no order reversal,
        # no invention; near-misses stay uncontrolled here and
        # surface on the author page for human judgment.
        # GVSUBOFLOW GUARD (found live Jan 2 2027, the daemon
        # crash-loop): an overlong normkey (the AHA councils
        # collective, ~260 chars) can never EXIST in ^authRef -
        # the engine's subscript ceiling refused the write at seed
        # time - so the READ is guaranteed error too. Guard it:
        # the name stays honestly uncontrolled (""); the ceiling
        # is the engine's fact, the crash loop is not its cost.
        try:
            aref = yottadb.get(AUTHREF_GLOBAL, (normkey,))
            auth_id = aref.decode("utf-8") if aref is not None else ""
        except yottadb.YDBError:
            auth_id = ""
        truth[seq] = (work_id, seq, display, normkey, auth_id)
    for tup in _select_prefix(WORK_AUTHOR_SPACE, work_id, 2):
        if tup[1] not in truth:
            tnt.delete(WORK_AUTHOR_SPACE, (work_id, tup[1]))
    for seq, row in sorted(truth.items()):
        tnt.replace(WORK_AUTHOR_SPACE, row)


def _project_author(auth_id):
    """Reconcile one authority record and its see-from refs (the
    Author Index Program Phase B; the reconcile idiom). Truth:
    ^entity("author", auth_id) = display~type~source~created (the
    record; branch gone deletes the tuple) and
    ^entity("author", auth_id, "ref", normkey) (the reverse set,
    the trigger-watched home; ^authRef is the forward map, written
    by the same one write path). Refs not in truth are deleted;
    the rest replaced. THE RIPPLE: every ref (re)moved can change
    the auth_id of poured work_author rows - each affected normkey
    re-projects the works carrying it, so a human judgment
    materializes in the catalog incrementally, the same night it
    is made."""
    if yottadb.data(ENTITY_GLOBAL, (AUTHOR_FAMILY, auth_id)) == 0:
        tnt.delete(AUTHORITY_SPACE, (auth_id,))
    else:
        v = yottadb.get(ENTITY_GLOBAL, (AUTHOR_FAMILY, auth_id))
        parts = v.decode("utf-8").split("~", 3)
        parts += [""] * (4 - len(parts))   # honest "" for absent tails
        tnt.replace(AUTHORITY_SPACE,
                    (auth_id, parts[0], parts[1], parts[2], parts[3]))
    truth_refs = {}
    n = ""
    while True:
        try:
            n = yottadb.subscript_next(
                ENTITY_GLOBAL, (AUTHOR_FAMILY, auth_id, "ref", n))
        except yottadb.YDBNodeEnd:
            break
        truth_refs[n.decode("utf-8")] = True
    # refs by auth_id secondary: bounded pages over the tree index
    key = (auth_id,)
    iterator = ITERATOR_GE
    stale = []
    live = []
    while True:
        rows = tnt.select(NAMEREF_SPACE, key, index="auth_id",
                          iterator=iterator, limit=1000)
        if not rows:
            break
        stop = False
        for t in rows:
            if t[1] != auth_id:
                stop = True
                break
            (live if t[0] in truth_refs else stale).append(t)
        if stop or len(rows) < 1000:
            break
        key = (auth_id, rows[-1][0])
        iterator = ITERATOR_GT
    for t in stale:
        tnt.delete(NAMEREF_SPACE, (t[0],))
    for t in live:
        truth_refs.pop(t[0], None)
    for normkey in sorted(truth_refs):
        tnt.replace(NAMEREF_SPACE, (normkey, auth_id))
    # THE RIPPLE: re-project works carrying any of this auth's keys
    # (stale removed, live confirmed, new added) - one bounded walk
    # per normkey, the same path the pour rides.
    for normkey in sorted(set([t[0] for t in stale] +
                              [t[0] for t in live] + list(truth_refs))):
        key2 = (normkey,)
        iterator2 = ITERATOR_GE
        while True:
            rows = tnt.select(WORK_AUTHOR_SPACE, key2, index="normkey",
                              iterator=iterator2, limit=1000)
            if not rows:
                break
            stop = False
            for t in rows:
                if t[3] != normkey:
                    stop = True
                    break
                _project_work_author(t[0])
            if stop or len(rows) < 1000:
                break
            key2 = (normkey, rows[-1][0], rows[-1][1])
            iterator2 = ITERATOR_GT


def _mesh_edge_truth(node_id):
    """{(dui, ver): status} + {(dui, ver, qui): verdict} - the full
    ^meshEdge(node_id, ...) truth at both leaf depths (item 13: the
    depth-4 qualifier leaf carries the VERDICT in its value, never a
    status; the status echo for a qualifier tuple comes from the parent
    bare edge)."""
    truth = {}
    dui = ""
    while True:
        try:
            dui = yottadb.subscript_next(MESHEDGE_GLOBAL, (node_id, dui))
        except yottadb.YDBNodeEnd:
            break
        ver = ""
        while True:
            try:
                ver = yottadb.subscript_next(
                    MESHEDGE_GLOBAL, (node_id, dui, ver))
            except yottadb.YDBNodeEnd:
                break
            v = yottadb.get(MESHEDGE_GLOBAL, (node_id, dui, ver))
            truth[(dui.decode("utf-8"), ver.decode("utf-8"))] = (
                v.decode("utf-8") if v is not None else "")
            qui = ""
            while True:
                try:
                    qui = yottadb.subscript_next(
                        MESHEDGE_GLOBAL, (node_id, dui, ver, qui))
                except yottadb.YDBNodeEnd:
                    break
                qv = yottadb.get(MESHEDGE_GLOBAL, (node_id, dui, ver, qui))
                truth[(dui.decode("utf-8"), ver.decode("utf-8"),
                       qui.decode("utf-8"))] = (
                    qv.decode("utf-8") if qv is not None else "")
    return truth


def _project_mesh_edge(node_id):
    """Reconcile one node's whole mesh_edge set against ^meshEdge truth.

    The node id may be a work id or a serial key (serials carry catalog
    headings too). Tuples absent from truth, or carrying a non-empty
    link_id (no producer exists until the linking-records slice), are
    deleted; truth tuples are replaced with link_id "". Item-13 shape:
    mesh_edge rows are 7-field (work_id, dui, version, qual, status,
    verdict, link_id); a descriptor row carries qual="" + the bare
    edge's status; a qualifier row carries the QUI, the verdict (leaf
    value) and a STATUS ECHO of the parent bare edge (node-invariant by
    construction). An orphan qualifier leaf (parent bare edge absent -
    impossible by loader construction) is skipped + logged, never
    invented a status for: fail-closed, same doctrine as the version
    gate.
    """
    if yottadb.data(MESHEDGE_GLOBAL, (node_id,)) == 0:
        for t in _select_prefix(MESHEDGE_SPACE, node_id, 7):
            tnt.delete(MESHEDGE_SPACE, tuple(t[:7]))
        return
    truth = _mesh_edge_truth(node_id)
    for t in _select_prefix(MESHEDGE_SPACE, node_id, 7):
        if len(t) != 7:
            # foreign-format row (pre-item-13 5-field shape; the
            # schema.lua format guard drops the whole space first,
            # but the daemon deletes any straggler rather than crash)
            tnt.delete(MESHEDGE_SPACE, tuple(t))
            continue
        if t[3] == "":
            # descriptor row: truth key is (dui, ver); verdict must be ""
            if truth.get((t[1], t[2])) != t[4] or t[5] != "" or t[6] != "":
                tnt.delete(MESHEDGE_SPACE, tuple(t[:7]))
        else:
            # qualifier row: truth key is (dui, ver, qual); status must
            # echo the parent bare edge; verdict is the leaf value
            if (truth.get((t[1], t[2], t[3])) != t[5]
                    or truth.get((t[1], t[2])) != t[4] or t[6] != ""):
                tnt.delete(MESHEDGE_SPACE, tuple(t[:7]))
    for key, value in truth.items():
        if len(key) == 2:
            dui, ver = key
            tnt.replace(MESHEDGE_SPACE, (node_id, dui, ver, "", value, "", ""))
        else:
            dui, ver, qui = key
            status = truth.get((dui, ver))
            if not status:
                # orphan leaf: the parent bare edge carries no value
                # (impossible by loader construction) - skip + log,
                # never invent a status; the rebuild walk does the
                # same (cross-layer identity, item 13)
                log.warning("orphan qualifier leaf %s/%s/%s/%s: no parent "
                            "bare edge, skipped (fail-closed)",
                            node_id, dui, ver, qui)
                continue
            tnt.replace(MESHEDGE_SPACE,
                        (node_id, dui, ver, qui, status, value, ""))


def _project_serial(key):
    """Reconcile one serial's tuple against ^entity truth (the same
    per-id contract as _project_mesh; serial keys are ISSN-L or
    serline:<cid>, comma-free by construction)."""
    if yottadb.data(ENTITY_GLOBAL, (SERIAL_FAMILY, key)) == 0:
        tnt.delete(SERIAL_SPACE, (key,))  # serial branch gone
        return
    v = yottadb.get(ENTITY_GLOBAL, (SERIAL_FAMILY, key))
    title = v.decode("utf-8") if v is not None else ""
    tnt.replace(SERIAL_SPACE, (key, title))


def sync_pass() -> int:
    """Apply pending change records; returns the (possibly new) checkpoint.

    Never raises for per-record problems: parse failures and projection
    errors hold the checkpoint and are retried on the next poll. Only a
    YottaDB-level failure mid-walk can raise, and the main loop catches it.
    """
    head_v = yottadb.get(SEQ_GLOBAL, ())
    head = int(head_v) if head_v is not None else 0
    applied = cur = get_checkpoint()
    # Epoch pause: the rebuild batch owns the projection while this exists.
    if yottadb.get(PAUSE_GLOBAL, (PAUSE_SUB,)) is not None:
        log.info("sync paused (^syncCtl(\"pause\") set); holding checkpoint at %d", cur)
        return cur
    # Version in force for the canonical tuple (never invent one).
    ver_b = yottadb.get(LOAD_GLOBAL, (FAMILY, "release"))
    if ver_b is None:
        log.error("no ^load(\"mesh\",\"release\") in force; holding checkpoint "
                  "at %d until a MeSH load records it", cur)
        return cur
    version = ver_b.decode("utf-8")
    for seq in range(cur + 1, head + 1):
        rec = yottadb.get(CHANGELOG_GLOBAL, (str(seq),))
        if rec is None:
            continue  # abort-gap: seq skipped by an aborted transaction
        try:
            parts = rec.decode("utf-8").split(",", 3)
            if len(parts) != 4:
                raise ValueError("expected 4 fields, got %d" % len(parts))
            family, node_id, _action, _asof = parts
        except (ValueError, UnicodeDecodeError) as exc:
            log.error("seq %d unparseable (%s: %r); holding checkpoint at %d",
                      seq, exc, rec, applied)
            break
        if family == FAMILY:
            try:
                _project_mesh(node_id, version)
            except Exception:
                log.exception("projection failed at seq %d (id %s); "
                              "holding checkpoint at %d", seq, node_id, applied)
                break
        elif family == WORK_FAMILY:
            try:
                _project_citation(node_id)
                # work-family writes re-project BOTH the citation
                # tuple AND the work_author rows (the Author Index
                # Program: an author write IS a work-family change;
                # the reconcile re-reads truth, so citation-only
                # changes simply re-derive the same author rows).
                _project_work_author(node_id)
            except Exception:
                log.exception("citation projection failed at seq %d "
                              "(id %s); holding checkpoint at %d",
                              seq, node_id, applied)
                break
        elif family == MESHEDGE_FAMILY:
            try:
                _project_mesh_edge(node_id)
            except Exception:
                log.exception("mesh-edge projection failed at seq %d "
                              "(id %s); holding checkpoint at %d",
                              seq, node_id, applied)
                break
        elif family == SERIAL_FAMILY:
            try:
                _project_serial(node_id)
            except Exception:
                log.exception("serial projection failed at seq %d "
                              "(id %s); holding checkpoint at %d",
                              seq, node_id, applied)
                break
        elif family == AUTHOR_FAMILY:
            # the authority layer (Phase B, Jan 2 2027): an
            # author-family write reconciles the authority record,
            # its see-from refs, AND ripples the affected works'
            # author rows (the auto-link fill) - one judgment,
            # one change record, the catalog follows.
            try:
                _project_author(node_id)
            except Exception:
                log.exception("author projection failed at seq %d "
                              "(id %s); holding checkpoint at %d",
                              seq, node_id, applied)
                break
        elif family == ABS_FAMILY:
            # the abstracts slice (Dec 18 2026): an abstract write
            # re-projects that work's citation (the abs_ptr fill); the
            # text itself is never projected - the sidecar reads it.
            try:
                _project_citation(node_id)
            except Exception:
                log.exception("abstract-family citation projection "
                              "failed at seq %d (id %s); holding "
                              "checkpoint at %d", seq, node_id, applied)
                break
        # Unknown families: skipped by design (late projections backfill
        # via rebuild-from-globals, not replay).
        applied = seq
    if applied != cur:
        advance_checkpoint(applied)
    return applied


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("ils-sync start: checkpoint=%d poll=%.1fs",
             get_checkpoint(), POLL_SECONDS)
    while _run:
        try:
            checkpoint = sync_pass()
            head_v = yottadb.get(SEQ_GLOBAL, ())
            head = int(head_v) if head_v is not None else 0
            log.info("sync: checkpoint=%d head=%d lag=%d",
                     checkpoint, head, head - checkpoint)
        except Exception:
            log.exception("sync pass failed; will retry")
        # Interruptible sleep so SIGTERM stops the daemon promptly.
        for _ in range(max(1, int(POLL_SECONDS * 10))):
            if not _run:
                break
            time.sleep(0.1)
    log.info("ils-sync stop at checkpoint %d", get_checkpoint())
    return 0


if __name__ == "__main__":
    sys.exit(main())
