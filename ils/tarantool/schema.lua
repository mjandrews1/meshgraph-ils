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

-- Phase 1 loopback-only auth (see header). Re-granting is a no-op.
box.schema.user.grant('guest', 'read,write,execute', 'universe')
log.info('schema: guest granted read,write,execute on universe (Phase 1 loopback posture)')
