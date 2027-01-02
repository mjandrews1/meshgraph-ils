-- meshgraph ils Tarantool schema (projection spaces).
--
-- Loaded by the instance config (ils.lua app-schema hook) at instance boot;
-- infra never requires the app repo: the hook warns and stays up when this
-- file is absent, and the sync daemon retries until the spaces exist.
--
-- Spaces are DISPOSABLE PROJECTIONS: rebuild-from-globals is the identity
-- (design 7.4), so there is no migration debt; drop/recreate is safe.
--
-- Canonical mesh_desc tuple (rebuild slice; owned together with
-- daemon.py + ils/sync/rebuild.py): (dui, version, preferred_term),
-- PK (dui, version); version = the MeSH release in force
-- (^load("mesh","release")). A format change is handled by DROP+RECREATE
-- here, never an in-place migration: after a swap the space is EMPTY until
-- the next sync write, and ils/sync/rebuild.py restores it from globals
-- in one pass (run order on a format swap: re-apply the instance, run the
-- rebuild, then the test suite).
--
-- Multi-release note: the (dui,version) PK is the multi-release shape by
-- construction, but while a single release is in force every tuple carries
-- that one version and the daemon's deletes target (dui, version) - the
-- tuple it maintains. Per-release history/keep semantics belong to the
-- MeSH refresh slice that first loads a second release.
--
-- Phase 1 auth posture (recorded decision): the instance listens on guest
-- loopback only, and the database 'guest' account gets read/write/execute
-- on the universe to match the Phase 1 connection posture of the sync
-- daemon and the test suite (conftest tnt fixture, no-password guest).
-- Revisit when the DMZ and Caddy routes land.

local log = require('log')

-- Drop a foreign-format mesh_desc (the Phase 1 flat shape, or any future
-- drift) so that what exists after this hook is exactly the canonical
-- format below. Spaces are disposable: the rebuild restores the data.
local s = box.space.mesh_desc
if s then
  local fmt = s:format()
  if 3 ~= #fmt or 'dui' ~= fmt[1].name or 'version' ~= fmt[2].name
      or 'preferred_term' ~= fmt[3].name then
    s:drop()
    s = nil
    log.warn('schema: dropped foreign-format mesh_desc (disposable projection; '
      .. 'run ils/sync/rebuild.py to restore it from globals)')
  end
end
s = s or box.schema.space.create('mesh_desc', {
  if_not_exists = true,
  format = {
    { name = 'dui',            type = 'string' },
    { name = 'version',        type = 'string' },
    { name = 'preferred_term', type = 'string' },
  },
})
s:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' } },
  if_not_exists = true,
})
log.info('schema: mesh_desc space ready (dui,version string PK; canonical rebuild-slice shape)')

-- Canonical citation tuple (citation/mesh_edge projection slice; owned
-- together with daemon.py + ils/sync/rebuild_catalog.py): (work_id,
-- title, year, indexing_status, abs_ptr, first_author, byline, doi,
-- pmcid), PK work_id;
-- TREE (indexing_
-- status, work_id) is the population-partition query path (the
-- acceptance route's "only the medline_indexed population is
-- returned"). abs_ptr is "" until the abstracts slice (capacity model:
-- abstracts are never in memtx at full scale). first_author (Dec 16
-- 2026 PI ruling, Mark): the VERBATIM author-1 byline from
-- ^entity("work", id, "author", "1"), name part before the tilde, ""
-- when no authors - evidence, not identity (the linking-records
-- slice owns canonical identities). byline + doi + pmcid (Dec 18
-- 2026 PI ruling, Mark, citation view Phase A+B): the FULL verbatim
-- byline (authors 1..n, name parts before the tilde, "; "-joined,
-- "" when none) and the record-carried doi/pmcid (Tier 1 link
-- fields, "" when absent) - evidence, never identity, never
-- invented. The model annex also
-- lists FULLTEXT(title): Tarantool core has no FULLTEXT index type, so
-- the FTS layer lands as its own slice and indexes this same space (a
-- format change is NOT needed for it; recorded so nobody hunts for a
-- missing index).
local s2 = box.space.citation
if s2 then
  local fmt = s2:format()
  if 9 ~= #fmt or 'work_id' ~= fmt[1].name or 'title' ~= fmt[2].name
      or 'year' ~= fmt[3].name or 'indexing_status' ~= fmt[4].name
      or 'abs_ptr' ~= fmt[5].name or 'first_author' ~= fmt[6].name
      or 'byline' ~= fmt[7].name or 'doi' ~= fmt[8].name
      or 'pmcid' ~= fmt[9].name then
    s2:drop()
    s2 = nil
    log.warn('schema: dropped foreign-format citation (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s2 = s2 or box.schema.space.create('citation', {
  if_not_exists = true,
  format = {
    { name = 'work_id',         type = 'string' },
    { name = 'title',           type = 'string' },
    { name = 'year',            type = 'string' },
    { name = 'indexing_status', type = 'string' },
    { name = 'abs_ptr',         type = 'string' },
    { name = 'first_author',      type = 'string' },
    { name = 'byline',            type = 'string' },
    { name = 'doi',               type = 'string' },
    { name = 'pmcid',             type = 'string' },
  },
})
s2:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' } },
  if_not_exists = true,
})
s2:create_index('status', {
  type = 'tree',
  parts = { { 4, 'string' }, { 1, 'string' } },
  if_not_exists = true,
  unique = false,
})
log.info('schema: citation space ready (work_id PK; status tree; canonical projection-slice shape)')

-- Canonical mesh_edge tuple: (work_id, dui, version, qual, status,
-- verdict, link_id), PK all seven (capacity-model annex: the
-- multi-source shape - two records asserting the same
-- (work,dui,version) with different status or link_id coexist);
-- TREE (dui, version) is the facet query path. Item-13 shape: qual ""
-- marks a descriptor row (verdict ""), a QUI marks a qualifier row
-- whose status is an ECHO of the parent bare edge and whose verdict is
-- the ^meshEdge depth-4 leaf value (daemon._project_mesh_edge
-- contract). link_id is "" until the linking-records slice reifies edge
-- provenance. memtx at pilot per the model; the full-scale switch to
-- vinyl is the model's recorded decision (a flat memtx mesh_edge does
-- not fit RAM at 40M-citation scale) and happens with this same
-- drop+recreate (disposable projection; the rebuild restores).
local s3 = box.space.mesh_edge
if s3 then
  local fmt = s3:format()
  if 7 ~= #fmt or 'work_id' ~= fmt[1].name or 'dui' ~= fmt[2].name
      or 'version' ~= fmt[3].name or 'qual' ~= fmt[4].name
      or 'status' ~= fmt[5].name or 'verdict' ~= fmt[6].name
      or 'link_id' ~= fmt[7].name then
    s3:drop()
    s3 = nil
    log.warn('schema: dropped foreign-format mesh_edge (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s3 = s3 or box.schema.space.create('mesh_edge', {
  if_not_exists = true,
  format = {
    { name = 'work_id', type = 'string' },
    { name = 'dui',     type = 'string' },
    { name = 'version', type = 'string' },
    { name = 'qual',    type = 'string' },
    { name = 'status',  type = 'string' },
    { name = 'verdict', type = 'string' },
    { name = 'link_id', type = 'string' },
  },
})
s3:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' }, { 3, 'string' },
            { 4, 'string' }, { 5, 'string' }, { 6, 'string' },
            { 7, 'string' } },
  if_not_exists = true,
})
s3:create_index('dui_version', {
  type = 'tree',
  parts = { { 2, 'string' }, { 3, 'string' } },
  if_not_exists = true,
  unique = false,
})
log.info('schema: mesh_edge space ready (7-field PK, qual/verdict item-13; dui+version tree; memtx at pilot, vinyl at full scale per the capacity model)')

-- Canonical work_author tuple (the Author Index Program, Phase A,
-- Jan 1 2027): (work_id, seq, display_name, normkey, auth_id) - the
-- projection of ^entity("work", id, "author", n) author subscripts
-- into the searchable author index. seq is UNSIGNED (numeric sort:
-- the recorded string-sort trap - "10" < "2" as strings); the PK
-- (work_id, seq) is one row per author per work in recorded
-- sequence; the TREE (normkey) index carries the reverse walk and
-- the postings count (daemon._project_work_author contract).
-- normkey is the R0.5 spec function applied AT POUR TIME (the
-- loader's author_normkey.normalize); the display form is never
-- mutated by normalization. auth_id "" until the Phase B authority
-- slice; memtx at pilot, vinyl at full scale, same doctrine as
-- mesh_edge (disposable projection; rebuild_catalog restores).
local s3a = box.space.work_author
if s3a then
  local fmt = s3a:format()
  if 5 ~= #fmt or 'work_id' ~= fmt[1].name or 'seq' ~= fmt[2].name
      or 'display_name' ~= fmt[3].name or 'normkey' ~= fmt[4].name
      or 'auth_id' ~= fmt[5].name then
    s3a:drop()
    s3a = nil
    log.warn('schema: dropped foreign-format work_author (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s3a = s3a or box.schema.space.create('work_author', {
  if_not_exists = true,
  format = {
    { name = 'work_id',      type = 'string' },
    { name = 'seq',         type = 'unsigned' },
    { name = 'display_name', type = 'string' },
    { name = 'normkey',     type = 'string' },
    { name = 'auth_id',     type = 'string' },
  },
})
s3a:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'unsigned' } },
  if_not_exists = true,
})
s3a:create_index('normkey', {
  type = 'tree',
  parts = { { 4, 'string' } },
  if_not_exists = true,
  unique = false,
})
log.info('schema: work_author space ready (5-field PK work_id+seq; normkey tree; memtx at pilot, vinyl at full scale per the capacity model)')

-- Canonical author_authority tuple (the Author Index Program Phase
-- B, Jan 2 2027): (auth_id, display, type, source, created) - the
-- projection of ^entity("author", auth_id) =
-- display~type~source~created. auth_id IS the normalized key of
-- the authorized heading (R0.5: no surrogate keys). memtx at
-- pilot, disposable projection, rebuild_catalog restores.
local s3b = box.space.author_authority
if s3b then
  local fmt = s3b:format()
  if 5 ~= #fmt or 'auth_id' ~= fmt[1].name or 'display' ~= fmt[2].name
      or 'type' ~= fmt[3].name or 'source' ~= fmt[4].name
      or 'created' ~= fmt[5].name then
    s3b:drop()
    s3b = nil
    log.warn('schema: dropped foreign-format author_authority (disposable projection; rebuild restores)')
  end
end
s3b = s3b or box.schema.space.create('author_authority', {
  if_not_exists = true,
  format = {
    { name = 'auth_id', type = 'string' },
    { name = 'display', type = 'string' },
    { name = 'type',   type = 'string' },
    { name = 'source', type = 'string' },
    { name = 'created', type = 'string' },
  },
})
s3b:create_index('primary', {
  type = 'tree', parts = { { 1, 'string' } }, if_not_exists = true,
})

-- Canonical author_name_ref tuple: (normkey, auth_id) - the
-- see-from/variant index, projection of ^authRef(normkey) =
-- auth_id (the forward map, written together with the reverse set
-- ^entity("author", auth_id, "ref", normkey) by the ONE write path
-- in author_merge/author_seed RealEngine.ref_set; the daemon
-- reconciles by auth_id from the entity side). TREE (auth_id)
-- secondary for the reverse walk and the NACO see-from export.
local s3c = box.space.author_name_ref
if s3c then
  local fmt = s3c:format()
  if 2 ~= #fmt or 'normkey' ~= fmt[1].name or 'auth_id' ~= fmt[2].name then
    s3c:drop()
    s3c = nil
    log.warn('schema: dropped foreign-format author_name_ref (disposable projection; rebuild restores)')
  end
end
s3c = s3c or box.schema.space.create('author_name_ref', {
  if_not_exists = true,
  format = {
    { name = 'normkey', type = 'string' },
    { name = 'auth_id', type = 'string' },
  },
})
s3c:create_index('primary', {
  type = 'tree', parts = { { 1, 'string' } }, if_not_exists = true,
})
s3c:create_index('auth_id', {
  type = 'tree', parts = { { 2, 'string' } }, if_not_exists = true,
  unique = false,
})
log.info('schema: author authority spaces ready (author_authority 5-field; author_name_ref normkey PK + auth_id tree)')

-- Serving-slice spaces (the serial space was assigned to the serving
-- slice by the daemon design; shapes owned together with
-- ils/sync/rebuild_catalog.py + ils/opac/serve.py): the OPAC routes read
-- these projections, never globals. serial carries one tuple per
-- ^entity("serial", key) (ISSN-L or serline:<cid> key, title from the
-- node value) and is daemon-projected (the ilszce trigger defs already
-- log serial writes). succession and issn_redirect are rebuild-backed
-- (loader-time only, no trigger defs on ^suc/^issn: re-run
-- ils/sync/rebuild_catalog.py after any MARC load).
local s4 = box.space.serial
if s4 then
  local fmt = s4:format()
  if 2 ~= #fmt or 'key' ~= fmt[1].name or 'title' ~= fmt[2].name then
    s4:drop()
    s4 = nil
    log.warn('schema: dropped foreign-format serial (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s4 = s4 or box.schema.space.create('serial', {
  if_not_exists = true,
  format = {
    { name = 'key',   type = 'string' },
    { name = 'title', type = 'string' },
  },
})
s4:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' } },
  if_not_exists = true,
})
log.info('schema: serial space ready (key PK; daemon-projected serving slice)')

-- succession: ^suc(pred_key, seq) = tag~to-key-or-unresolved~title.
-- seq is the loader's string subscript, so PK order is string order; the
-- serving layer sorts numerically per node (a pred never has enough
-- succession edges for that to be a wire problem).
local s5 = box.space.succession
if s5 then
  local fmt = s5:format()
  if 5 ~= #fmt or 'pred_key' ~= fmt[1].name or 'seq' ~= fmt[2].name
      or 'tag' ~= fmt[3].name or 'to_key' ~= fmt[4].name
      or 'title' ~= fmt[5].name then
    s5:drop()
    s5 = nil
    log.warn('schema: dropped foreign-format succession (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s5 = s5 or box.schema.space.create('succession', {
  if_not_exists = true,
  format = {
    { name = 'pred_key', type = 'string' },
    { name = 'seq',     type = 'string' },
    { name = 'tag',     type = 'string' },
    { name = 'to_key',  type = 'string' },
    { name = 'title',   type = 'string' },
  },
})
s5:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' } },
  if_not_exists = true,
})
log.info('schema: succession space ready (pred+seq PK; rebuild-backed serving slice)')

-- issn_redirect: ^issn(raw form) = canonical serial key, so a patron
-- fetching by any raw ISSN variant resolves to the one serial.
local s6 = box.space.issn_redirect
if s6 then
  local fmt = s6:format()
  if 2 ~= #fmt or 'source' ~= fmt[1].name or 'target' ~= fmt[2].name then
    s6:drop()
    s6 = nil
    log.warn('schema: dropped foreign-format issn_redirect (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s6 = s6 or box.schema.space.create('issn_redirect', {
  if_not_exists = true,
  format = {
    { name = 'source', type = 'string' },
    { name = 'target', type = 'string' },
  },
})
s6:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' } },
  if_not_exists = true,
})
log.info('schema: issn_redirect space ready (source PK; rebuild-backed serving slice)')

-- issn_conflict: ^entity("serial", key, "conflict", cid) = title, the
-- explicit conflict evidence for shared-ISSN-L keys whose claimants
-- adjudicate anomaly-class (ils/tools/diag_shared_l.py; written by
-- ils/tools/issn_conflict_apply.py). One tuple per claimant; the
-- serving layer surfaces every distinct-title claimant of a key
-- instead of silently serving one. Rebuild-backed ONLY (no trigger
-- defs on the evidence depth): re-run ils/sync/rebuild_catalog.py
-- after the apply tool.
local s7 = box.space.issn_conflict
if s7 then
  local fmt = s7:format()
  if 3 ~= #fmt or 'key' ~= fmt[1].name or 'cid' ~= fmt[2].name
    or 'title' ~= fmt[3].name then
    s7:drop()
    s7 = nil
    log.warn('schema: dropped foreign-format issn_conflict (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s7 = s7 or box.schema.space.create('issn_conflict', {
  if_not_exists = true,
  format = {
    { name = 'key', type = 'string' },
    { name = 'cid', type = 'string' },
    { name = 'title', type = 'string' },
  },
})
s7:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' } },
  if_not_exists = true,
})
log.info('schema: issn_conflict space ready (key+cid PK; rebuild-backed serving slice)')

-- mesh_tree (queue item 7): the MeSH hierarchy projection. One tuple
-- per ^entity("mesh", dui, "tree", tnum) evidence leaf:
-- (tree_no, dui, version, term). The version is the release in force
-- at rebuild time (^load("mesh","release")); rows ACCUMULATE across
-- annual releases (superseded kept - the mesh_desc doctrine). term
-- is DENORMALIZED from ^entity("mesh", dui) at rebuild time (the
-- succession-carries-title precedent: one select answers the whole
-- subtree, no per-row join). PK (tree_no, dui, version) answers the
-- subtree browse by tree_no prefix; the dui_version secondary index
-- (fields 2-3) answers the descriptor browse's per-dui tree list.
-- The secondary is NON-UNIQUE: a descriptor carries many tree
-- numbers (D000001 has five), so (dui, version) repeats BY DESIGN.
-- The item-7 live apply first shipped it unique (tree indexes
-- default unique) and the rebuild tripped on D000001's second tree
-- number (Dec 3 2026) - the one schema-level fact the StubDB test
-- fake cannot model; tests/test_tarantool_schema.py asserts it on
-- this source, and the guard below heals an existing instance.
-- Rebuild-backed ONLY (tree leaves sit beyond the daemon's
-- value-only mesh contract, the adjacency/conflict evidence class):
-- re-run ils/sync/rebuild_catalog.py after any MeSH load.
local s8 = box.space.mesh_tree
if s8 then
  local fmt = s8:format()
  if 4 ~= #fmt or 'tree_no' ~= fmt[1].name or 'dui' ~= fmt[2].name
    or 'version' ~= fmt[3].name or 'term' ~= fmt[4].name then
    s8:drop()
    s8 = nil
    log.warn('schema: dropped foreign-format mesh_tree (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s8 = s8 or box.schema.space.create('mesh_tree', {
  if_not_exists = true,
  format = {
    { name = 'tree_no', type = 'string' },
    { name = 'dui',     type = 'string' },
    { name = 'version', type = 'string' },
    { name = 'term',    type = 'string' },
  },
})
s8:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' }, { 3, 'string' } },
  if_not_exists = true,
})
-- Guard: the item-7 live apply first created dui_version UNIQUE
-- (tree indexes default unique); if_not_exists alone never ALTERS an
-- existing index, so when this hook re-runs on a bitten instance the
-- guard drops the unique variant and the recreate below heals it
-- (disposable-projection doctrine: the rebuild restores the rows).
local s8i = s8.index.dui_version
if s8i and s8i.unique then
  s8i:drop()
  log.warn('schema: dropped unique dui_version on mesh_tree (a descriptor '
    .. 'carries many tree numbers, (dui,version) repeats by design; '
    .. 'disposable projection - run ils/sync/rebuild_catalog.py to '
    .. 'restore the rows)')
end
s8:create_index('dui_version', {
  type = 'tree',
  parts = { { 2, 'string' }, { 3, 'string' } },
  if_not_exists = true,
  unique = false,
})
log.info('schema: mesh_tree space ready (tree_no+dui+version PK; dui+version tree; rebuild-backed serving slice)')

-- issn_form_conflict (queue item 6): the form-side twin of the
-- item-14 issn_conflict evidence. The serline load writes one ^issn
-- redirect per raw 022 form, last-gated_set-wins, so a form claimed
-- by records with DIFFERENT serial keys serves one claimant with
-- zero hint of the other. This space holds the explicit evidence
-- written by ils/tools/issn_form_conflict_apply.py for the
-- ANOMALY-class contested forms (ils/tools/diag_issn_forms.py
-- adjudicates; same-title and lineage-linked forms stay
-- last-writer-served by the doctrine). One tuple per claimant:
-- ^entity("issn", form, "conflict", cid) = title~target, unpacked
-- with rpartition("~") so a tilde inside a title can never corrupt
-- the target. The NEW "issn" ^entity family is deliberately not
-- ^issn itself (subscripting the redirect global would pollute the
-- ^issn walks) and not the serial family (rebuild_serials would
-- misread forms as serial keys). Rebuild-backed ONLY (the evidence
-- depth carries no trigger defs): re-run
-- ils/sync/rebuild_catalog.py after the apply tool.
local s9 = box.space.issn_form_conflict
if s9 then
  local fmt = s9:format()
  if 4 ~= #fmt or 'source' ~= fmt[1].name or 'cid' ~= fmt[2].name
    or 'title' ~= fmt[3].name or 'target' ~= fmt[4].name then
    s9:drop()
    s9 = nil
    log.warn('schema: dropped foreign-format issn_form_conflict (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s9 = s9 or box.schema.space.create('issn_form_conflict', {
  if_not_exists = true,
  format = {
    { name = 'source', type = 'string' },
    { name = 'cid',    type = 'string' },
    { name = 'title',  type = 'string' },
    { name = 'target', type = 'string' },
  },
})
s9:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' } },
  if_not_exists = true,
})
log.info('schema: issn_form_conflict space ready (source+cid PK; rebuild-backed form-collision evidence)')

-- Phase 1 loopback-only auth (see header). Re-granting the same
-- universe privileges RAISES, it is not a no-op (found live Dec 3
-- 2026: the FIRST boot's grant stuck, and every later boot errored
-- 'meshgraph schema failed: User guest already has read,write,
-- execute access on universe' from the hook's pcall - after all
-- spaces were already up, so the damage stayed cosmetic, but a
-- failing last statement would mask any real failure after it and
-- poisons the log with a false failure on every restart). The hook
-- re-runs at every instance boot, so the grant is pcall-guarded the
-- same way every create_index carries if_not_exists.
local ok, gerr = pcall(box.schema.user.grant, 'guest',
  'read,write,execute', 'universe')
if ok then
  log.info('schema: guest granted read,write,execute on universe (Phase 1 loopback posture)')
else
  log.info('schema: guest universe grant already in force (' .. tostring(gerr) .. ')')
end


-- Canonical cite_edge tuple (citation-layer slice, Dec 19 2026; owned
-- together with ils/sync/rebuild_catalog.py + ils/opac/serve.py):
-- (src_work_id, dst_work_id), PK (src, dst); TREE (dst, src) is the
-- reverse query path (the future cited-by rendering; born now so it
-- never needs a migration later). Per-tuple provenance is NOT carried
-- (the space is source-agnostic by construction; the tag lives in
-- the engine's ^citeEdge value - "pubmed" bucket references and
-- "icite" inbound edges share the space since the frontier walk,
-- Dec 20 2026, KEEP-first so the tags never collide here); a future
-- per-tuple provenance need gets a format swap here (drop/recreate,
-- the disposable rule).
local s_cite = box.space.cite_edge
if s_cite then
  local fmt = s_cite:format()
  if 2 ~= #fmt or 'src_work_id' ~= fmt[1].name
      or 'dst_work_id' ~= fmt[2].name then
    s_cite:drop()
    s_cite = nil
    log.warn('schema: dropped foreign-format cite_edge (disposable '
      .. 'projection; run ils/sync/rebuild_catalog.py to restore it '
      .. 'from globals)')
  end
end
s_cite = s_cite or box.schema.space.create('cite_edge', {
  if_not_exists = true,
  format = {
    { name = 'src_work_id', type = 'string' },
    { name = 'dst_work_id', type = 'string' },
  },
})
s_cite:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' } },
  if_not_exists = true,
})
s_cite:create_index('dst_src', {
  type = 'tree',
  parts = { { 2, 'string' }, { 1, 'string' } },
  unique = false,  -- explicit non-unique (the doctrine;
                   -- defaults are never trusted silently)
  if_not_exists = true,
})
log.info('schema: cite_edge space ready (src,dst string PK + dst_src '
  .. 'tree; citation-layer shape)')
