"""Shared fixtures for the meshgraph ils test suite.

Runs INSIDE the ils guest (Phase 1 drills are guest-local: YottaDB, the
trigger, pForth, Tarantool all live there). All runtime imports are lazy so
collection never fails on a machine without the runtimes; each fixture skips
honestly instead.

Route-boundary honesty (design decision, Nov 27 2026): tests reach staff
surfaces FROM the tailnet and public routes VIA Caddy, exactly as real
clients do. Phase 2+ route tests take their base URL from OPAC_URL and
should be pointed accordingly, never at a bypass path.
"""
import os
import subprocess

import pytest

YDB_ENV_SET = "/opt/yottadb/ydb_env_set"


def _bash_with_ydb_env(script, timeout=60):
    """Run a bash snippet with the YottaDB environment sourced."""
    cmd = f"source {YDB_ENV_SET} >/dev/null 2>&1 && {script}"
    return subprocess.run(
        ["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout
    )


@pytest.fixture(scope="session")
def ydb_env():
    """Env with YottaDB variables, sourced from ydb_env_set."""
    if not os.path.exists(YDB_ENV_SET):
        pytest.skip("ydb_env_set not present - not an ils guest")
    return {"YDB_ENV_SET": YDB_ENV_SET}


@pytest.fixture
def mumps(ydb_env):
    """Run M code through mumps -direct; returns a CompletedProcess."""
    def _run(code, timeout=120):
        heredoc = (
            f"source {YDB_ENV_SET} >/dev/null 2>&1 && "
            f"$ydb_dist/mumps -direct <<'MEOF'\n{code}\nMEOF"
        )
        return subprocess.run(
            ["bash", "-c", heredoc], capture_output=True, text=True, timeout=timeout
        )
    return _run


@pytest.fixture(scope="session")
def ydb():
    """YottaDB Python binding (system of record)."""
    try:
        import yottadb  # noqa: F401
    except ImportError:
        pytest.skip("yottadb python binding not installed in this environment")
    import yottadb
    return yottadb


@pytest.fixture(scope="session")
def scratch_ok():
    """Gate for destructive tests (the drafts' own rule: scratch env only).

    The negative-trigger test and the crash drill write, kill and recover.
    Set ILS_TEST_SCRATCH=1 only in a scratch environment copy, never
    against production loci.
    """
    if os.environ.get("ILS_TEST_SCRATCH") != "1":
        pytest.skip(
            "destructive test: set ILS_TEST_SCRATCH=1 in a scratch "
            "environment copy (never against production loci)"
        )
    return True


@pytest.fixture(scope="session")
def tnt():
    """Tarantool connection (projection layer), skip if unreachable."""
    try:
        import tarantool
    except ImportError:
        pytest.skip("tarantool python client not installed")
    host = os.environ.get("TNT_HOST", "127.0.0.1")
    port = int(os.environ.get("TNT_PORT", "3301"))
    user = os.environ.get("TNT_USER") or None
    password = os.environ.get("TNT_PASS") or None
    try:
        conn = tarantool.Connection(host, port, user=user, password=password)
        conn.ping()
    except Exception:
        pytest.skip(f"tarantool not reachable at {host}:{port}")
    return conn


@pytest.fixture(scope="session")
def pforth_bin():
    """Path to the read-ABI pForth binary (build_pforth.sh output)."""
    path = os.environ.get("PFORTH_BIN", "/opt/pforth/build/pforth_standalone")
    if not os.path.exists(path):
        pytest.skip(f"pForth binary not present at {path} (run build_pforth.sh first)")
    return path
