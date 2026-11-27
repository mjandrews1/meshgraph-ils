# Test suite (Phase 1 harness, Phase 2/3 contracts)

Bespoke Python tests, per the Nov 27 recorded decision (design notes):
pytest + pexpect at Phase 1, pytest-bdd + httpx at Phase 2, pytest-playwright
deferred to Phase 3's thin htmx UI. No Tcl/expect — pexpect is expect in the
Python role; auxiliary tooling stays inside existing project languages.

The suite is designed to run **before the first MeSH load**, so the load is
born under test (the Phase-1 acceptance criteria become executable the
moment the data exists).

## Where it runs

Phase 1 tests run **inside the ils guest** (YottaDB, the trigger, pForth and
Tarantool are guest-local). Standard invocation:

    pip install -r requirements-tests.txt
    pytest -v                       # default: everything except destructive
    pytest -v -m destructive        # scratch environment copy ONLY (see below)

Phase 2 route tests need \`OPAC_URL\`, pointed the way a real client reaches
the service — tailnet for staff surfaces, the Caddy https path for the
public anonymous route. Never a bypass path: a harness that skips the DMZ
proves nothing about the DMZ.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| \`ILS_TEST_SCRATCH\` | unset | \`1\` = allow destructive tests (scratch env copy only) |
| \`OPAC_URL\` | unset | base URL for Phase 2+ route tests |
| \`PFORTH_BIN\` | \`/opt/pforth/build/pforth_standalone\` | read-ABI pForth binary |
| \`WATCH_4TH\` | \`/opt/meshgraph-ils/ils/probes/watch.4th\` | probe source |
| \`MESHGRAPH_ILS\` | \`/opt/meshgraph-ils\` | repo root (sync daemon import) |
| \`REBUILD_EVAL\` | see \`test_rebuild_identity.py\` | Tarantool eval form of the rebuild entry point |
| \`TNT_HOST\` / \`TNT_PORT\` / \`TNT_USER\` / \`TNT_PASS\` | \`127.0.0.1\` / \`3301\` | Tarantool connection |

## What is fully written vs what waits

**Fully written (Phase 1, interfaces per the code drafts):**
- \`test_zchgtrig.py\` — trigger positive smoke (one write = one change record)
  and the section-7.2 fail-closed negative test, scratch-gated, with the
  broken-trigger fixture routine \`ZCHGTRB\` and automatic reinstall of the
  real trigger afterward.
- \`test_crash_recovery.py\` — the section-7.1 drill: kill -9 mid-write,
  journal recovery, coherence assertions.
- \`test_rebuild_identity.py\` — the Phase-1 acceptance: rebuild == identity
  (bit-for-bit digest), space count == globals count.
- \`test_sync_checkpoint.py\` — section-7.3 fencing: checkpoints never regress.
- \`test_pforth_probes.py\` — textfile contract lines, the no-\`ydb.set\`
  construction guarantee (with \`ydb.get\` positive control), pexpect REPL smoke.

**Executable contracts that skip until their slice lands (Phase 2+):**
- \`test_opac_routes.py\` — browse, absent-tree, runaway-window cap, pilot
  latency band.
- \`features/acceptance.feature\` + \`steps/\` — the four acceptance criteria as
  Gherkin; steps skip (not fail) while routes are pending.

## Safety design

- Default runs exclude \`destructive\` (pytest.ini \`addopts\`).
- Destructive tests additionally refuse without \`ILS_TEST_SCRATCH=1\`.
- The negative trigger test fails loudly if it cannot reinstall the real
  trigger — it never leaves the broken trigger behind silently.
- Tests never write globals except through documented scratch globals
  (\`^DRILL\`, \`^ILSTEST\` nodes), which they clean up.

## Carried TODO-verifies (from the code drafts; adjust at Phase 1)

- Trigger-file syntax for \`ZTRIGGER\` (command vs command:pri, OPTIONS strings).
- \`mupip journal -recover -backward\` flags and region wildcard form.
- pForth console semantics (\`find\` flag output, prompt string).
- Tarantool python client select-by-name/iterator forms.
- The \`REBUILD_EVAL\` module path/argument shape once the Tarantool instance
  wiring is real.
- yottadb-python TP exception type for the fencing test.

## Playwright (Phase 3, not yet)

\`pytest-playwright\` enters only with the thin htmx web UI, and only for
what is DOM- or browser-real (partial-page updates, the public-route smoke
through Caddy). Everything else stays at the HTTP layer where it is
DOM-agnostic and cheap.
