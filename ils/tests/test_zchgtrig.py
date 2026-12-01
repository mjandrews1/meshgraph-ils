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

INSTALL_REAL = "/opt/meshgraph-ils/ils/m/install_zchgtrig.sh"

# Broken-trigger fixture, modern trigger-file syntax (live-verified
# against YottaDB r2.04/r2.06, Nov 29 2026; the old draft's TRIGGER CMD /
# OPTIONS / GLOBALS block predates the named-def format and never loaded).
# Same signature as the real ilszce2 def but a different name: both defs
# fire inside the same implicit transaction, ZCHGTRB divides 1/0 (DIVZERO),
# the transaction rolls back, and the WRITE ITSELF fails (drafts 7.2).
BROKEN_TRG = (
    "+^entity(family=:,id=:) -commands=S,K -name=ilszcbroken "
    '-xecute="do ZCHGTRB^ZCHGTRB"\n'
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


def test_meshedge_trigger_fires(mumps):
    """^meshEdge writes (ilszme1-3, the projection slice) log
    meshEdge-family records naming the node: the record family is the
    global name and the node-id is the FIRST subscript (work id or
    serial key), so the daemon can reconcile the node's whole edge set
    from truth. Requires the updated trigger set - a FAIL here means
    install_zchgtrig.sh has not been re-run, never a skip."""
    before = _seq(mumps)
    p = mumps('set ^meshEdge("ILSTEST","D000001","2026")="medline_indexed"')
    assert p.returncode == 0, p.stderr
    after = _seq(mumps)
    assert after == before + 1, (
        f"^zchgSeq {before} -> {after}: the ^meshEdge set must fire "
        "exactly one record (run install_zchgtrig.sh)"
    )
    rec = mumps(f"write $G(^zchg({after})),!").stdout.strip()
    fam, node, action = rec.split(",", 3)[:3]
    assert (fam, node, action) == ("meshEdge", "ILSTEST", "S"), (
        f"meshEdge record must name family, node and action: {rec!r}"
    )
    mumps('kill ^meshEdge("ILSTEST")')
    fin = _seq(mumps)
    assert fin == after + 1, (
        f"^zchgSeq {after} -> {fin}: the ^meshEdge kill must be logged"
    )
    rec2 = mumps(f"write $G(^zchg({fin})),!").stdout.strip()
    fam, node, action = rec2.split(",", 3)[:3]
    assert (fam, node, action) == ("meshEdge", "ILSTEST", "K"), (
        f"meshEdge kill record must carry action K: {rec2!r}"
    )


@pytest.mark.destructive
def test_trigger_failure_is_atomic_fail_closed(mumps, scratch_ok):
    """Drafts 7.2: a broken trigger must abort the WRITE itself.

    - install ZCHGTRB (broken) alongside the real triggers on ^entity
    - the write must fail; the node must NOT exist; ^zchgSeq unchanged
    - remove the broken trigger by name; reinstall the real trigger
      set; the positive smoke passes again

    Evidence note (live-verified Nov 29 2026): mumps -direct CONTINUES at
    the next line after a trigger error and exits 0, so returncode is NOT
    evidence; $DATA=0 plus an unchanged ^zchgSeq is the fail-closed proof.
    """
    # $T() aborts the whole line when the routine is missing (nothing is
    # printed), so the "len=" tag is the presence check.
    p = mumps('set t=$T(^ZCHGTRB) write "len=",$L(t),!')
    if "len=" not in p.stdout:
        pytest.skip("ZCHGTRB (broken-trigger fixture routine) not installed")

    with open("/tmp/ilstrig-broken.trg", "w") as f:
        f.write(BROKEN_TRG)
    # $ZTRIGGER("file",path) returns 1 on success, but its diagnostics
    # print to STDOUT during argument evaluation; assert on the tagged
    # return-value line instead of whole-output equality (live-verified).
    p = mumps('set r=$ZTRIGGER("file","/tmp/ilstrig-broken.trg") write "rc=",r,!')
    assert "rc=1" in p.stdout, (
        f"broken trigger did not load: stdout={p.stdout!r} stderr={p.stderr!r}"
    )

    before = _seq(mumps)
    mumps('set ^entity("mesh","NEGTEST")="x"')
    data = mumps('write $D(^entity("mesh","NEGTEST")),!').stdout.strip()
    assert data == "0", f"node exists despite aborted transaction: $D={data}"
    assert _seq(mumps) == before, "^zchgSeq moved on an aborted write"

    # Remove the broken def by name, then reinstall the real set and
    # prove the positive path again.
    p = mumps('set r=$ZTRIGGER("item","-ilszcbroken") write "rc=",r,!')
    assert "rc=1" in p.stdout, f"broken trigger did not delete: {p.stdout!r}"
    if not os.path.exists(INSTALL_REAL):
        pytest.fail(
            f"cannot reinstall real trigger: {INSTALL_REAL} missing - "
            "production loci now have the NEGATIVE trigger installed!"
        )
    subprocess.run(["bash", "-c", INSTALL_REAL], check=True, timeout=300)
    test_trigger_fires_on_entity_write(mumps)
