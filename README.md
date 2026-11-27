# meshgraph-ils

Application layer for the meshgraph ils node: source-facing loaders into
YottaDB globals, Tarantool projections and serving, the resolver rules,
probes, and the circulation/auth M routines.

Founded Nov 27, 2026, tests-first: the Phase 1 test harness lands before the
application code migrates here from the code-drafts canvas (artifact
lineage: docs/artifact-lineage.md in mjandrews1/ils-infra). A load born
under test is a design requirement, not a convenience.

Language roles (recorded decision, Nov 2026): M inside YottaDB
transactions; Python source-facing loaders + sync daemon; Lua inside
Tarantool; Prolog the resolver rules core (Dafny the deferred verified
core, gated by promotion criteria); pForth the read-only probe layer.
Auxiliary tooling stays inside these languages: pytest + pexpect, no Tcl.

Layout:

    pytest.ini, requirements-tests.txt   test runner config
    ils/tests/                           the suite (README there)
    docs/                                NLM bulk data access points reference
    (application code migrates under ils/ as phases land)

Upstream NLM data sources, download cadences, and license terms:
see docs/nlm-data-sources.md.

Running tests: see ils/tests/README.md. Phase 1 runs inside the ils guest;
Phase 2+ route tests need OPAC_URL pointed the way a real client reaches
the service (tailnet for staff surfaces, Caddy https for the public route).

Secrets never live in this repo (restic passwords, UMLS credentials, sync
passwords are pre-staged root-only files on the machines).
