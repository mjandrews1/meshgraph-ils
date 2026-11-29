"""Shared fixtures for the meshgraph ils test suite.

Runs INSIDE the ils guest (Phase 1 drills are guest-local: YottaDB, the
trigger, pForth, Tarantool all live there). All runtime imports are lazy so
collection never fails on a machine without the runtimes; each fixture skips
honestly instead.

Route-boundary honesty (design decision, Nov 27 2026): tests reach staff
surfaces FROM the tailnet and public routes VIA Caddy, exactly as real
clients do. Phase 2+ route tests take their base URL from OPAC_URL and
should be pointed accordingly, never at a bypass path.

Env resolution (found live Nov 29 2026): the previous fixtures sourced
/opt/yottadb/ydb_env_set, but /opt/yottadb never existed on the guest -
ydbinstall put r2.04 at /usr/local/lib/yottadb/r204 - and ydb_env_set
itself hardcodes /opt/yottadb/current (realpath check), so it cannot be
sourced against the guest tree either. The env is therefore built here
explicitly: installdir resolved by probing known paths (same set as
20-yottadb.sh), and ydb_routines including the installdir, because
TRIGGER WRITERS fail closed with ZLINKFILE FILENOTFND without it
(live-verified: the write aborts and ^zchgSeq does not move).
"""
import glob
import os
import re
import subprocess

import pytest

ILS_GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")


def _ydb_dist():
    """Probe known installdir paths; None when this is not an ils guest."""
    candidates = (
        sorted(glob.glob("/usr/local/lib/yottadb/*"), reverse=True)
        + sorted(glob.glob("/usr/lib/yottadb/*"), reverse=True)
        + ["/opt/yottadb/current"]
    )
    for d in candidates:
        if os.path.isfile(os.path.join(d, "ydb")) and os.path.isfile(
            os.path.join(d, "mumps")
        ):
            return d
    return None


@pytest.fixture(scope="session")
def ydb_env():
    """Env dict with the YottaDB variables set explicitly (see header)."""
    d = _ydb_dist()
    if d is None:
        pytest.skip("ydb installdir not found - not an ils guest")
    if not os.path.exists(ILS_GBLDIR):
        pytest.skip(f"gld not present at {ILS_GBLDIR} - not an ils guest")
    env = dict(os.environ)
    env.update(
        {
            "ydb_dist": d,
            "ydb_gbldir": ILS_GBLDIR,
            "ydb_routines": f"{d} {d}/utf8 .",
        }
    )
    return env


@pytest.fixture
def mumps(ydb_env):
    """Run M code through mumps -direct; returns a CompletedProcess.

    Notes (live-verified Nov 29 2026, first live exercise on the guest):
    - mumps -direct prints a "YDB>" prompt per input line INTO STDOUT
      (even on a pipe); the fixture strips prompt lines so callers parse
      only their own output.
    - mumps -direct CONTINUES at the next line after an in-session error
      and exits 0, so returncode is not evidence of success; assert on
      stdout content instead.
    """
    mumps_bin = os.path.join(ydb_env["ydb_dist"], "mumps")
    prompt = re.compile(r"(?m)^YDB>\s?")

    def _run(code, timeout=120):
        p = subprocess.run(
            [mumps_bin, "-direct"],
            input=code,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=ydb_env,
        )
        return subprocess.CompletedProcess(
            p.args, p.returncode, prompt.sub("", p.stdout), p.stderr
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
