"""meshgraph ILS catalog+serving projection rebuild
(citation + mesh_edge + serial/succession/issn_redirect spaces).

Batch twin of ils/sync/rebuild.py (same epoch-pause protocol, same
fail-stopped posture) for the catalog projections of the
citation/mesh_edge projection slice: the `citation` space (one tuple per
^entity("work", id)) and the `mesh_edge` space (one tuple pair per
^meshEdge(node, dui, ver) branch: a descriptor row per bare edge plus
a qualifier row per depth-4 leaf, item 13). Tuple shapes are owned
here together with daemon.py and ils/tarantool/schema.lua
(capacity-model annex):

  citation  (work_id, title, year, indexing_status, abs_ptr,
             first_author)  PK work_id
  mesh_edge (work_id, dui, version, qual, status, verdict, link_id)  PK all seven

The serving slice (item 9) adds three spaces owned by the same
protocol, shapes owned together with ils/opac/serve.py and the
schema hook:

  serial        (key, title)                      PK key
  succession    (pred_key, seq, tag, to_key, title)  PK pred_key+seq
  issn_redirect (source, target)                 PK source
  issn_conflict (key, cid, title)                PK key+cid
  issn_form_conflict (source, cid, title, target)  PK source+cid
  mesh_tree     (tree_no, dui, version, term)    PK tree_no+dui+version

serial is daemon-projected (the ilszce trigger defs already log
serial writes); succession, issn_redirect, issn_conflict and
issn_form_conflict are rebuild-backed ONLY (no trigger defs on
^suc/^issn, and both conflict evidence classes sit at a depth-4
^entity subscript beyond the ilszce defs - the item-6 form evidence
in its own "issn" family, written by
ils/tools/issn_form_conflict_apply.py - re-run this script after any
MARC load or conflict-apply run, per the runbook). mesh_tree (queue item 7) is rebuild-backed for the SAME
class of reason: the tree evidence sits at ^entity("mesh", dui,
"tree", tnum), a depth-4 leaf beyond the daemon's value-only mesh
contract (the adjacency/conflict evidence class), so it converges via
this script after any MeSH load. mesh_tree's version is the release
in force (^load("mesh","release"), read once BEFORE any mutation: no
release = RuntimeError fail-before-mutation, never an invented
version), and term is denormalized from the ^entity("mesh", dui)
value at rebuild time (the succession-carries-title precedent - the
subtree browse answers in one select, no per-row join).

abs_ptr is "" until the abstracts slice (abstracts are never in memtx at
full scale - capacity model). link_id is "" until the linking-records
slice reifies edge provenance; the seven-field PK is already the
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
import argparse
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
# The Author Index Program, Phase A (Jan 1 2027): the work_author
# space, projected here exactly as the daemon projects it (rebuild
# == identity); normkey from the loader's ONE-HOME spec function.
WORK_AUTHOR_SPACE = "work_author"
# The authority layer (Phase B, Jan 2 2027): the batch twins of
# the daemon's _project_author - rebuild == identity.
AUTHORITY_SPACE = "author_authority"
NAMEREF_SPACE = "author_name_ref"
AUTHREF_GLOBAL = "^authRef"
AUTHOR_FAMILY = "author"
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "load"))
from author_normkey import normalize as _normkey
SERIAL_FAMILY = "serial"
SERIAL_SPACE = "serial"
SUC_GLOBAL = "^suc"
SUC_SPACE = "succession"
ISSN_GLOBAL = "^issn"
ISSN_SPACE = "issn_redirect"
ISSN_CONFLICT_SPACE = "issn_conflict"
FORM_CONFLICT_SPACE = "issn_form_conflict"
ISSN_ENTITY_FAMILY = "issn"
MESH_FAMILY = "mesh"
MESH_TREE_SPACE = "mesh_tree"
LOAD_GLOBAL = "^load"
BATCH_SIZE = 1000
HEARTBEAT_EVERY = 500000   # the eye watch (Dec 17 2026 PI ruling):
                           # flush-boundary progress lines on stderr, one
                           # per HEARTBEAT_EVERY rows; --quiet suppresses
                           # them (scripted runs). Must stay >= BATCH_SIZE
                           # so one flush crosses at most one boundary.
_QUIET = False

TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
TNT_USER = os.environ.get("TNT_USER") or None
TNT_PASS = os.environ.get("TNT_PASS") or None
# Post-restart writability gate bound (live facts Dec 2 2026: ping
# answers during snapshot recovery but writes reject with "Snapshot
# recovery does not support write requests"; AND a replayed instance
# can report is_recovery_finished() while box.cfg.read_only is still
# true for a window - the first truncate then dies with "read_only
# is true"). The gate polls recovery-finished AND not-read-only up
# to this many seconds before the first mutation.
RECOVERY_WAIT_SECONDS = int(os.environ.get("ILS_RECOVERY_WAIT", "300"))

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
        self.next_beat = HEARTBEAT_EVERY
        self.beat_t0 = time.monotonic()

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
        if not _QUIET and self.written >= self.next_beat:
            # the eye watch: a watching operator sees progress and rate;
            # a stall shows as silence; --quiet for scripted runs.
            print("heartbeat %s %d rows (%.1fs)"
                  % (self.space, self.written,
                     time.monotonic() - self.beat_t0),
                  file=sys.stderr)
            self.next_beat += HEARTBEAT_EVERY


def _attr(subs):
    v = yottadb.get(ENTITY_GLOBAL, subs)
    return v.decode("utf-8") if v is not None else ""


def rebuild_work_authors(flush):
    """One work_author row per ^entity("work", id, "author", n):
    (id, seq, display_name, normkey, "") - the Author Index Program
    Phase A batch twin of the daemon's _project_work_author (the
    rebuild == identity contract). display_name is the verbatim
    name part before the tilde; normkey is the R0.5 spec function
    (the loader's author_normkey.normalize, ONE HOME) applied now;
    auth_id "" until the authority slice. Non-numeric author
    subscripts abort the rebuild fail-loud (the loader contract is
    numeric; a half-rebuilt author index would silently lie)."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(ENTITY_GLOBAL, (WORK_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        wid = cur.decode("utf-8")
        n = ""
        while True:
            try:
                n = yottadb.subscript_next(
                    ENTITY_GLOBAL, (WORK_FAMILY, wid, "author", n))
            except yottadb.YDBNodeEnd:
                break
            v = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, wid, "author", n))
            if v is None:
                continue
            display = v.decode("utf-8").split("~", 1)[0]
            seq = int(n)   # fail-loud: the loader contract is numeric
            # THE TWIN'S AUTO-LINK (found live Jan 2 2027): the
            # batch twin HARDCODED "" while the daemon fills the
            # exact-key hit - the twins disagreed on identity, a
            # rebuild would have UNLINKED every auth_id the daemon
            # had linked. The twin now performs the SAME guarded
            # read the daemon does (identical semantics, identical
            # GVSUBOFLOW guard - overlong normkeys stay honestly
            # uncontrolled in both paths, never an error, never a
            # divergence).
            nk = _normkey(display)
            try:
                aref = yottadb.get(AUTHREF_GLOBAL, (nk,))
                auth_id = aref.decode("utf-8") if aref is not None else ""
            except yottadb.YDBError:
                auth_id = ""
            flush.add((wid, seq, display, nk, auth_id))
            scanned += 1
        flush.flush()
    return scanned


def rebuild_authorities(flush):
    """One author_authority tuple per ^entity("author", id) - the
    Phase B batch twin (rebuild == identity): (auth_id, display,
    type, source, created), parts split on the record's ~ form with
    honest "" for absent tails. Valueless nodes (refs only) still
    carry a record IF the value exists; a branch with no value is
    skipped (the daemon owns the per-id truth contract; identity
    here means: what the globals hold is what the space holds)."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(
                ENTITY_GLOBAL, (AUTHOR_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        aid = cur.decode("utf-8")
        v = yottadb.get(ENTITY_GLOBAL, (AUTHOR_FAMILY, aid))
        if v is None:
            continue
        parts = v.decode("utf-8").split("~", 3)
        parts += [""] * (4 - len(parts))
        flush.add((aid, parts[0], parts[1], parts[2], parts[3]))
        scanned += 1
    flush.flush()
    return scanned


def rebuild_name_refs(flush):
    """One author_name_ref tuple per ^authRef(normkey) - the see-
    from index, the Phase B batch twin (rebuild == identity). The
    forward map IS the projection's truth here; the entity-side
    reverse set exists for the daemon's trigger-fed reconcile."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(AUTHREF_GLOBAL, (cur,))
        except yottadb.YDBNodeEnd:
            break
        nk = cur.decode("utf-8")
        v = yottadb.get(AUTHREF_GLOBAL, (nk,))
        if v is None:
            continue
        flush.add((nk, v.decode("utf-8")))
        scanned += 1
    flush.flush()
    return scanned


def rebuild_citations(flush):
    """One citation tuple per ^entity("work", id): (id, title, year,
    indexing_status, "", first_author, byline, doi, pmcid). Valueless
    nodes (children only)
    get title "" - the same per-id truth contract as the mesh walk.
    first_author (Dec 16 2026 PI ruling, Mark): the VERBATIM author-1
    byline, name part before the tilde, "" when no authors - evidence,
    not identity."""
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
        a1 = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, wid, "author", "1"))
        first_author = a1.decode("utf-8").split("~", 1)[0] if a1 is not None else ""
        # byline + doi + pmcid (Dec 18 2026 PI ruling, Phase A+B): the
        # FULL verbatim byline, authors 1..n name parts before the
        # tilde, "; "-joined, "" when none; doi/pmcid record-carried.
        names = []
        n = ""
        while True:
            try:
                n = yottadb.subscript_next(
                    ENTITY_GLOBAL, (WORK_FAMILY, wid, "author", n))
            except yottadb.YDBNodeEnd:
                break
            v = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, wid, "author", n))
            if v is not None:
                names.append(v.decode("utf-8").split("~", 1)[0])
        byline = "; ".join(names)
        doi = _attr((WORK_FAMILY, wid, "doi"))
        pmcid = _attr((WORK_FAMILY, wid, "pmcid"))
        # abs_ptr (the abstracts slice, Dec 18 2026): the pointer goes
        # live - the work id when ^entity("abstract", wid) exists, ""
        # when none (the text itself is never projected).
        abs_ptr = wid if yottadb.data(
            ENTITY_GLOBAL, ("abstract", wid)) else ""
        flush.add((wid, title, year, status, abs_ptr, first_author,
                  byline, doi, pmcid))
        scanned += 1
    flush.flush()
    return scanned


def rebuild_mesh_edges(flush):
    """One mesh_edge tuple pair per ^meshEdge node/dui/ver branch: the
    four-level $ORDER walk emits a 7-field descriptor row (qual="")
    per bare edge plus a 7-field qualifier row per depth-4 leaf, its
    status an ECHO of the parent bare edge and its verdict the leaf
    value (item-13 shape; daemon._project_mesh_edge contract)."""
    scanned = 0
    orphans = 0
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
                flush.add((n, d, ver.decode("utf-8"), "", status, "", ""))
                scanned += 1
                qui = ""
                while True:
                    try:
                        qui = yottadb.subscript_next(
                            MESHEDGE_GLOBAL, (n, d, ver, qui))
                    except yottadb.YDBNodeEnd:
                        break
                    qv = yottadb.get(MESHEDGE_GLOBAL, (n, d, ver, qui))
                    verdict = qv.decode("utf-8") if qv is not None else ""
                    if status == "":
                        # orphan leaf: no parent bare-edge value in
                        # scope; count + skip, never invent a status
                        orphans += 1
                        continue
                    flush.add((n, d, ver.decode("utf-8"),
                               qui.decode("utf-8"), status, verdict, ""))
                    scanned += 1
    flush.flush()
    if orphans:
        sys.stderr.write(
            "WARNING: %d orphan qualifier leaves skipped (no parent "
            "bare edge; loader construction forbids this, investigate "
            "if seen)\n" % orphans)
    return scanned


def rebuild_serials(flush):
    """One serial tuple per ^entity("serial", key): (key, title). Keys
    are the ISSN-L where the loader found one, else "serline:<cid>"
    (loader fact, marc_loader): comma-free either way."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(ENTITY_GLOBAL, (SERIAL_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        key = cur.decode("utf-8")
        t = yottadb.get(ENTITY_GLOBAL, (SERIAL_FAMILY, key))
        flush.add((key, t.decode("utf-8") if t is not None else ""))
        scanned += 1
    flush.flush()
    return scanned


CITE_EDGE_GLOBAL = "^citeEdge"
CITE_EDGE_SPACE = "cite_edge"


def rebuild_cite_edges(flush):
    """One cite_edge tuple per ^citeEdge src/dst branch: the two-level
    $ORDER walk emits (src_work_id, dst_work_id) per edge
    (citation-layer slice, Dec 19 2026; ref_loader.py writes the
    globals, value "pubmed" provenance, NOT carried per-tuple - the
    space is single-provenance by construction; a future multi-source
    citation layer (COCI doi-edges) gets its own space or a format
    swap in schema.lua, the disposable-projection rule). REBUILD-BACKED
    (the succession/issn_redirect no-trigger pattern): ^citeEdge has
    no ZCHG trigger defs, so new edges appear on the rebuild cadence.
    """
    scanned = 0
    src = ""
    while True:
        try:
            src = yottadb.subscript_next(CITE_EDGE_GLOBAL, (src,))
        except yottadb.YDBNodeEnd:
            break
        s = src.decode("utf-8")
        dst = ""
        while True:
            try:
                dst = yottadb.subscript_next(CITE_EDGE_GLOBAL, (s, dst))
            except yottadb.YDBNodeEnd:
                break
            flush.add((s, dst.decode("utf-8")))
            scanned += 1
    flush.flush()
    return scanned


def rebuild_succession(flush):
    """One succession tuple per ^suc(pred, seq) leaf: (pred, seq, tag,
    to_key, title). The loader value is
    "tag~resolved-key-or-unresolved~counterpart-title"; parts are
    split defensively (a short value pads with ""). Unresolved edges
    are KEPT as-is: unresolved is a staff-visible fact, and it is the
    SERVING layer that hides them from patrons, not the projection."""
    scanned = 0
    pred = ""
    while True:
        try:
            pred = yottadb.subscript_next(SUC_GLOBAL, (pred,))
        except yottadb.YDBNodeEnd:
            break
        p = pred.decode("utf-8")
        seq = ""
        while True:
            try:
                seq = yottadb.subscript_next(SUC_GLOBAL, (p, seq))
            except yottadb.YDBNodeEnd:
                break
            s = seq.decode("utf-8")
            v = yottadb.get(SUC_GLOBAL, (p, s))
            parts = (v.decode("utf-8") if v is not None
                     else "").split("~", 2)
            flush.add((
                p, s,
                parts[0] if len(parts) > 0 else "",
                parts[1] if len(parts) > 1 else "",
                parts[2] if len(parts) > 2 else "",
            ))
            scanned += 1
    flush.flush()
    return scanned


def rebuild_issn_redirects(flush):
    """One issn_redirect tuple per ^issn(raw form) leaf: (source,
    target). The loader maps every raw ISSN variant onto the one
    canonical serial key; the serving layer uses this to resolve a
    patron-supplied form to the serial it names."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(ISSN_GLOBAL, (cur,))
        except yottadb.YDBNodeEnd:
            break
        src_key = cur.decode("utf-8")
        v = yottadb.get(ISSN_GLOBAL, (src_key,))
        flush.add((src_key, v.decode("utf-8") if v is not None else ""))
        scanned += 1
    flush.flush()
    return scanned


def rebuild_issn_conflicts(flush):
    """One issn_conflict tuple per ^entity("serial", key, "conflict",
    cid) leaf: (key, cid, title). The evidence is written by
    ils/tools/issn_conflict_apply.py (anomaly-class shared-ISSN-L keys
    only); the data() probe keeps the walk cheap on the vast majority
    of keys with no conflict subtree (a plain int call, no exception
    per key)."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(ENTITY_GLOBAL, (SERIAL_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        key = cur.decode("utf-8")
        if yottadb.data(ENTITY_GLOBAL, (SERIAL_FAMILY, key, "conflict")) == 0:
            continue
        cid = ""
        while True:
            try:
                cid = yottadb.subscript_next(
                    ENTITY_GLOBAL, (SERIAL_FAMILY, key, "conflict", cid))
            except yottadb.YDBNodeEnd:
                break
            c = cid.decode("utf-8")
            v = yottadb.get(ENTITY_GLOBAL, (SERIAL_FAMILY, key, "conflict", c))
            flush.add((
                key, c,
                v.decode("utf-8") if v is not None else "",
            ))
            scanned += 1
    flush.flush()
    return scanned


def rebuild_issn_form_conflicts(flush):
    """One issn_form_conflict tuple per ^entity("issn", form,
    "conflict", cid) leaf: (form, cid, title, target). The evidence is
    written by ils/tools/issn_form_conflict_apply.py (anomaly-class
    contested raw forms only, the item-6 twin of the item-14 apply);
    the "issn" family is a dedicated evidence family, deliberately not
    ^issn itself and not "serial". The node value is
    "title~target"; the unpack is rpartition so a tilde inside a title
    can never corrupt the target (a value with no tilde is title-only,
    target ""). The data() probe keeps the walk cheap on forms with no
    conflict subtree (the issn_conflict pattern)."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(
                ENTITY_GLOBAL, (ISSN_ENTITY_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        form = cur.decode("utf-8")
        if yottadb.data(
                ENTITY_GLOBAL,
                (ISSN_ENTITY_FAMILY, form, "conflict")) == 0:
            continue
        cid = ""
        while True:
            try:
                cid = yottadb.subscript_next(
                    ENTITY_GLOBAL,
                    (ISSN_ENTITY_FAMILY, form, "conflict", cid))
            except yottadb.YDBNodeEnd:
                break
            c = cid.decode("utf-8")
            v = yottadb.get(
                ENTITY_GLOBAL, (ISSN_ENTITY_FAMILY, form, "conflict", c))
            packed = v.decode("utf-8") if v is not None else ""
            title, sep, target = packed.rpartition("~")
            if not sep:
                title, target = packed, ""
            flush.add((form, c, title, target))
            scanned += 1
    flush.flush()
    return scanned


def rebuild_mesh_trees(flush, version):
    """One mesh_tree tuple per ^entity("mesh", id, "tree", tnum) leaf:
    (tnum, id, version, term). Walks every id in the mesh family (DUIs
    and QUIs - qualifiers carry no tree subtrees, so the data() probe
    skips them cheaply, the issn_conflict pattern). term is the
    ^entity("mesh", id) value (the descriptor's preferred term,
    denormalized per the succession precedent); version is the release
    in force, supplied by the caller (read fail-before-mutation)."""
    scanned = 0
    cur = ""
    while True:
        try:
            cur = yottadb.subscript_next(ENTITY_GLOBAL, (MESH_FAMILY, cur))
        except yottadb.YDBNodeEnd:
            break
        dui = cur.decode("utf-8")
        if yottadb.data(ENTITY_GLOBAL, (MESH_FAMILY, dui, "tree")) == 0:
            continue
        t = yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, dui))
        term = t.decode("utf-8") if t is not None else ""
        tnum = ""
        while True:
            try:
                tnum = yottadb.subscript_next(
                    ENTITY_GLOBAL, (MESH_FAMILY, dui, "tree", tnum))
            except yottadb.YDBNodeEnd:
                break
            flush.add((tnum.decode("utf-8"), dui, version, term))
            scanned += 1
    flush.flush()
    return scanned


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Rebuild the catalog+serving projections from "
        "globals (fail-stopped, epoch pause).")
    ap.add_argument("--quiet", action="store_true",
                    help="suppress heartbeat progress lines "
                         "(scripted runs)")
    args = ap.parse_args()
    global _QUIET
    _QUIET = args.quiet
    started = time.time()
    # Fail-before-mutation gate: the wire must answer. (No release gate
    # here - see module docstring for the recorded decision.)
    tnt = tarantool.Connection(TNT_HOST, TNT_PORT, user=TNT_USER, password=TNT_PASS)
    tnt.ping()

    # Post-restart writability gate (fail-before-mutation, BEFORE the
    # pause epoch so a trip leaves no pause node behind): ping alone
    # does not prove writability, and neither does the recovery flag
    # alone - a just-restarted instance answers ping, may report
    # recovery finished, and STILL holds box.cfg.read_only true for a
    # window after replay (live fact, Dec 2 2026 item-14 run: the
    # first truncate then dies with "read_only is true" and the pause
    # is left set). Poll recovery-finished AND not-read-only, bounded.
    # The sync daemon needs no such gate: its poll loop holds the
    # checkpoint on error and re-projects next pass (fail-soft).
    deadline = time.monotonic() + RECOVERY_WAIT_SECONDS
    while not tnt.eval(
            "return box.ctl.is_recovery_finished()"
            " and not box.cfg.read_only")[0]:
        if time.monotonic() > deadline:
            raise RuntimeError(
                "Tarantool still not writable after %ds "
                "(is_recovery_finished() and not box.cfg.read_only); "
                "refusing to touch the projections - re-run this "
                "script once the instance finishes recovery and "
                "flips read_only off" % RECOVERY_WAIT_SECONDS)
        time.sleep(1.0)

    # mesh_tree's version gate (fail-before-mutation, BEFORE the pause
    # epoch so a trip leaves no pause node behind): tree leaves carry
    # no version subscript of their own - the release in force is the
    # version - so no release means the tree projection cannot be
    # stamped honestly. The catalog spaces deliberately carry NO
    # release gate (their tuples name their own versions; module
    # docstring); mesh_tree is the one exception because its version
    # is a whole-space fact, exactly like mesh_desc's.
    rel = yottadb.get(LOAD_GLOBAL, ("mesh", "release"))
    if rel is None:
        raise RuntimeError(
            'no MeSH release in force (^load("mesh","release") is '
            "undefined); refusing to rebuild mesh_tree with an "
            "invented version - run the MeSH load first")
    version = rel.decode("utf-8")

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
        tnt.eval("box.space.%s:truncate()" % WORK_AUTHOR_SPACE)
        authors = rebuild_work_authors(_Flush(tnt, WORK_AUTHOR_SPACE))
        tnt.eval("box.space.%s:truncate()" % AUTHORITY_SPACE)
        authorities = rebuild_authorities(_Flush(tnt, AUTHORITY_SPACE))
        tnt.eval("box.space.%s:truncate()" % NAMEREF_SPACE)
        namerefs = rebuild_name_refs(_Flush(tnt, NAMEREF_SPACE))
        tnt.eval("box.space.%s:truncate()" % SERIAL_SPACE)
        serials = rebuild_serials(_Flush(tnt, SERIAL_SPACE))
        tnt.eval("box.space.%s:truncate()" % SUC_SPACE)
        sucs = rebuild_succession(_Flush(tnt, SUC_SPACE))
        tnt.eval("box.space.%s:truncate()" % ISSN_SPACE)
        redirects = rebuild_issn_redirects(_Flush(tnt, ISSN_SPACE))
        tnt.eval("box.space.%s:truncate()" % ISSN_CONFLICT_SPACE)
        conflicts = rebuild_issn_conflicts(_Flush(tnt, ISSN_CONFLICT_SPACE))
        tnt.eval("box.space.%s:truncate()" % FORM_CONFLICT_SPACE)
        form_conflicts = rebuild_issn_form_conflicts(
            _Flush(tnt, FORM_CONFLICT_SPACE))
        tnt.eval("box.space.%s:truncate()" % MESH_TREE_SPACE)
        trees = rebuild_mesh_trees(_Flush(tnt, MESH_TREE_SPACE), version)
        tnt.eval("box.space.%s:truncate()" % CITE_EDGE_SPACE)
        cites = rebuild_cite_edges(_Flush(tnt, CITE_EDGE_SPACE))
    except Exception:
        # Fail-stopped: the pause is LEFT SET on purpose.
        traceback.print_exc()
        print(
            "ABORT: catalog rebuild failed with the epoch pause LEFT SET "
            '(^syncCtl("pause")); the sync daemon is holding. Re-run this '
            "script to heal, or delete the pause node to resume sync with "
            "whatever the projections currently hold.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Release the pause only on success.
    yottadb.delete(PAUSE_GLOBAL, (PAUSE_SUB,))
    print(
        "rebuild catalog+serving: works=%d citations=%d edges=%d "
        "authors=%d authorities=%d namerefs=%d "
        "serials=%d succession=%d issn_redirects=%d conflicts=%d "
        "form_conflicts=%d trees=%d cites=%d truncated+rewritten in "
        "%.1fs, pause released"
        % (works, works, edges, authors, authorities, namerefs,
           serials, sucs, redirects,
           conflicts, form_conflicts, trees, cites, time.time() - started)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
