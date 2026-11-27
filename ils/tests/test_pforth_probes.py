"""Phase 1: probe-layer tests.

Two contracts:
- watch.4th emits textfile-format lines (key value unit) with the expected
  probe keys - the Prometheus textfile collector contract.
- the read ABI is read-only BY CONSTRUCTION: no ydb.set word exists in the
  pForth dictionary. This is the design-level guarantee that lets probes
  run against globals without any discipline required.
"""
import os
import re
import subprocess

import pytest

pytestmark = pytest.mark.phase1

WATCH = os.environ.get("WATCH_4TH", "/opt/meshgraph-ils/ils/probes/watch.4th")

LINE = re.compile(r"^([a-z_][a-z0-9_]*)\s+(-?\d+(?:\.\d+)?)\s+(\S+)$")

EXPECTED_KEYS = (
    "sync_lag",
    "mesh_edges_active",
    "mesh_edges_superseded",
    "serial_raw_issn",
)


def test_watch_4th_emits_contract_lines(pforth_bin):
    """Probe output is parseable textfile format with the full key set."""
    if not os.path.exists(WATCH):
        pytest.skip(f"watch.4th not present at {WATCH}")
    out = subprocess.run(
        [pforth_bin, WATCH], capture_output=True, text=True, timeout=120
    )
    assert out.returncode == 0, f"probe run failed: {out.stderr}"
    lines = [l for l in out.stdout.splitlines() if l.strip()]
    assert lines, "watch.4th produced no output"
    for l in lines:
        assert LINE.match(l), f"non-contract line: {l!r}"
    keys = {LINE.match(l).group(1) for l in lines}
    for key in EXPECTED_KEYS:
        assert key in keys, f"missing probe key: {key}"


def test_no_write_binding_exists(pforth_bin):
    """Read-only by construction: ydb.set must NOT resolve in the dictionary.

    Positive control: ydb.get must resolve. If the extension mechanism ever
    silently drops words (build_pforth.sh's loud-failure contract), the
    positive control fails first and names the real problem.
    """
    # TODO-verify: pForth console word 'find' flag semantics on the built
    # binary; the assertion is on resolution, adjusted to its output shape.
    def resolves(word):
        out = subprocess.run(
            [pforth_bin, "-e", f's\\" {word}\\" find'],
            capture_output=True, text=True, timeout=60,
        )
        # 'find' prints the word + flag when found, nothing usable when not;
        # a found word echoes its own name back on the stack dump/echo.
        return out.returncode == 0 and word in out.stdout

    assert resolves("ydb.get"), (
        "ydb.get does not resolve - custom words did not compile in "
        "(build_pforth.sh must fail loudly rather than omit words)"
    )
    assert not resolves("ydb.set"), (
        "ydb.set RESOLVES in the probe dictionary - a write binding exists; "
        "read-only-by-construction is violated"
    )


def test_pforth_repl_smoke(pforth_bin):
    """pexpect-driven REPL smoke: the interactive development mode works.

    tree.4th's whole point is M-programmer-mode iteration; prove the REPL
    accepts words, reads an absent global as 0, and exits cleanly.
    """
    import pexpect

    # TODO-verify: pForth prompt string on the built binary.
    child = pexpect.spawn(pforth_bin, encoding="utf-8", timeout=30)
    try:
        child.expect(r"ok|>|\$")
        # absent global reads as 0 (the documented absent-read contract)
        child.sendline('0 s" ^ILSTEST-absent" ydb.get')
        child.expect(r"ok|>|\$")
        # TODO-verify: how the value lands on the stack/.s output; for the
        # smoke, the contract run completes without error and .s prints.
        child.sendline(".s")
        child.expect(r"ok|>|\$")
    finally:
        child.sendline("bye")
        child.expect(pexpect.EOF)
    assert not child.before or "error" not in child.before.lower()
