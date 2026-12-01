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
-- title, year, indexing_status, abs_ptr), PK work_id; TREE (indexing_
-- status, work_id) is the population-partition query path (the
-- acceptance route's "only the medline_indexed population is
-- returned"). abs_ptr is "" until the abstracts slice (capacity model:
-- abstracts are never in memtx at full scale). The model annex also
-- lists FULLTEXT(title): Tarantool core has no FULLTEXT index type, so
-- the FTS layer lands as its own slice and indexes this same space (a
-- format change is NOT needed for it; recorded so nobody hunts for a
-- missing index).
local s2 = box.space.citation
if s2 then
  local fmt = s2:format()
  if 5 ~= #fmt or 'work_id' ~= fmt[1].name or 'title' ~= fmt[2].name
      or 'year' ~= fmt[3].name or 'indexing_status' ~= fmt[4].name
      or 'abs_ptr' ~= fmt[5].name then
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

-- Canonical mesh_edge tuple: (work_id, dui, version, status, link_id),
-- PK all five (capacity-model annex: the multi-source shape - two
-- records asserting the same (work,dui,version) with different status
-- or link_id coexist); TREE (dui, version) is the facet query path.
-- link_id is "" until the linking-records slice reifies edge
-- provenance. memtx at pilot per the model; the full-scale switch to
-- vinyl is the model's recorded decision (a flat memtx mesh_edge does
-- not fit RAM at 40M-citation scale) and happens with this same
-- drop+recreate (disposable projection; the rebuild restores).
local s3 = box.space.mesh_edge
if s3 then
  local fmt = s3:format()
  if 5 ~= #fmt or 'work_id' ~= fmt[1].name or 'dui' ~= fmt[2].name
      or 'version' ~= fmt[3].name or 'status' ~= fmt[4].name
      or 'link_id' ~= fmt[5].name then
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
    { name = 'status',  type = 'string' },
    { name = 'link_id', type = 'string' },
  },
})
s3:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' }, { 2, 'string' }, { 3, 'string' },
            { 4, 'string' }, { 5, 'string' } },
  if_not_exists = true,
})
s3:create_index('dui_version', {
  type = 'tree',
  parts = { { 2, 'string' }, { 3, 'string' } },
  if_not_exists = true,
  unique = false,
})
log.info('schema: mesh_edge space ready (5-field PK; dui+version tree; memtx at pilot, vinyl at full scale per the capacity model)')

-- Phase 1 loopback-only auth (see header). Re-granting is a no-op.
box.schema.user.grant('guest', 'read,write,execute', 'universe')
log.info('schema: guest granted read,write,execute on universe (Phase 1 loopback posture)')
