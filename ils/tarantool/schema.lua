-- meshgraph ils Tarantool schema (Phase 1 projection spaces).
--
-- Loaded by the instance config (ils.lua app-schema hook) at instance boot;
-- infra never requires the app repo: the hook warns and stays up when this
-- file is absent, and the sync daemon retries until the spaces exist.
--
-- Spaces are DISPOSABLE PROJECTIONS: rebuild-from-globals is the identity
-- (design 7.4), so there is no migration debt; drop/recreate is safe.
--
-- Phase 1 auth posture (recorded decision): the instance listens on guest
-- loopback only, and the database 'guest' account gets read/write/execute
-- on the universe to match the Phase 1 connection posture of the sync
-- daemon and the test suite (conftest tnt fixture, no-password guest).
-- Revisit at Phase 2 when the DMZ and Caddy routes land.

local log = require('log')

-- mesh_desc: one tuple per mesh entity id (dui), value = the ^entity node.
-- Phase 1 shape: flat (dui, value); the version-structured mesh_desc from
-- the design (dui+version PK) arrives with the rebuild slice, which owns
-- the canonical tuple shape together with daemon.py.
local s = box.schema.space.create('mesh_desc', {
  if_not_exists = true,
  format = {
    { name = 'dui',   type = 'string' },
    { name = 'value', type = 'string' },
  },
})
s:create_index('primary', {
  type = 'tree',
  parts = { { 1, 'string' } },
  if_not_exists = true,
})
log.info('schema: mesh_desc space ready (dui string PK)')

-- Phase 1 loopback-only auth (see header). Re-granting is a no-op.
box.schema.user.grant('guest', 'read,write,execute', 'universe')
log.info('schema: guest granted read,write,execute on universe (Phase 1 loopback posture)')
