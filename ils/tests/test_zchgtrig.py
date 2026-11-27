"""Phase 1: change-log trigger tests.

Positive smoke (the install_zchgtrig.sh verify block, as a test) and the
drafts' section-7.2 negative test: trigger failure is atomic, fail-closed.
The negative test is DESTRUCTIVE-marked and scratch-gated: it installs a
deliberately broken trigger. Never run against production loci.
"""
import os
import subprocess

import pytest

pytestmark = pytest.mark.phase1

YDB_ENV_SET = "/opt/yottadb/ydb_env_set"
INSTALL_REAL = "/opt/meshgraph-ils/ils/m/install_zchgtrig.sh"

# TODO-verify (carried from install_zchgtrig.sh): trigger-file section syntax
# (command vs command:pri, label and OPTIONS strings) against the YottaDB
# trigger documentation on provisioning day.
BROKEN_TRG = (
    "+#CREATE\n"
    "TRIGGER CMD: ZCHGTRB^ZCHGTRB\n"
    "COMMENTS: deliberately broken trigger - negative test fixture only\n"
    "OPTIONS: \"before\"\n"
    "GLOBALS: ^entity\n"
)


def _seq(mumps):
    p = mumps("write $G(^zchgSeq),!")
    return int(p.stdout.strip() or 0)


def test_trigger_fires_on_entity_write(mumps):
    """A write to a triggered global bumps ^zchgSeq and appends a record."""
    before = _seq(mumps)
    p = mumps('set ^entity("mesh","ILSTEST","smoke")="x"')
    assert p.returncode == 0, p.stderr
    after = _seq(mumps)
    assert after == before + 1, (
        f"^zchgSeq {before} -> {after}: trigger must fire exactly once per write"
    )
    rec = mumps(f"write $G(^zchg({after})),!").stdout.strip()
    assert "ILSTEST" in rec, f"change record does not name the written node: {rec!r}"
    mumps('kill ^entity("mesh","ILSTEST","smoke")')


def test_one_write_one_record_no_double_logging(mumps):
    """Loader discipline: a plain set emits exactly one change record."""
    before = _seq(mumps)
    mumps('set ^mesh("ILSTEST","x")="y"')
    assert _seq(mumps) == before + 1
    mumps('kill ^mesh("ILSTEST","x")')


@pytest.mark.destructive
def test_trigger_failure_is_atomic_fail_closed(mumps, scratch_ok):
    """Drafts 7.2: a hanging/erroring trigger must abort the WRITE itself.

    - install ZCHGTRB (broken) on ^entity
    - the write must fail; the node must NOT exist; ^zchgSeq unchanged
    - reinstall the real trigger; the positive smoke passes again
    """
    if mumps("write $L($T(^ZCHGTRB)),!").stdout.strip() == "0":
        pytest.skip("ZCHGTRB (broken-trigger fixture routine) not installed")

    with open("/tmp/ilstrig-broken.trg", "w") as f:
        f.write(BROKEN_TRG)
    p = subprocess.run(
        ["bash", "-c",
         f"source {YDB_ENV_SET} >/dev/null 2>&1 && "
         "$ydb_dist/mumps -run ZTRIGGER /tmp/ilstrig-broken.trg"],
        capture_output=True, text=True, timeout=120,
    )
    # TODO-verify: ZTRIGGER exit conventions; tolerate nonzero with output
    # only if the trigger is observably installed (checked via behavior).

    before = _seq(mumps)
    p = mumps('set ^entity("mesh","NEGTEST")="x"')
    assert p.returncode != 0, "write with broken trigger unexpectedly succeeded"
    data = mumps('write $D(^entity("mesh","NEGTEST")),!').stdout.strip()
    assert data == "0", f"node exists despite aborted transaction: $D={data}"
    assert _seq(mumps) == before, "^zchgSeq moved on an aborted write"

    # Restore the real trigger, then prove the positive path again.
    if not os.path.exists(INSTALL_REAL):
        pytest.fail(
            f"cannot reinstall real trigger: {INSTALL_REAL} missing - "
            "production loci now have the NEGATIVE trigger installed!"
        )
    subprocess.run(["bash", "-c", INSTALL_REAL], check=True, timeout=300)
    test_trigger_fires_on_entity_write(mumps)
