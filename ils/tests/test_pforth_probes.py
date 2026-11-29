"""Phase 1: probe-layer tests.

Two contracts:
- watch.4th emits textfile-format lines (key value) with the expected
  probe keys - the Prometheus textfile collector contract.
- the read ABI is read-only BY CONSTRUCTION: no YDB.SET word exists in
  the pForth dictionary. This is the design-level guarantee that lets
  probes run against globals without any discipline required.

All three tests were grounded Nov 29 2026, on their first live run
against the built binary (they had been authored with TODO-verify
placeholders and failed against real pForth behavior):
- pForth prints a version banner unless -q (csrc/pf_core.c: MSG("PForth
  V...")), and NEVER prints a REPL prompt: the outer interpreter reads
  stdin silently. Prompt-waiting (pexpect) can never succeed; drive
  stdin and assert on output.
- pForth has NO -e option (csrc/pf_main.c parses only -i, -q, -d;
  anything else prints "Unrecognized option!" and exits 1), so the old
  `-e 'find'` probe never ran any Forth.
- Dictionary lookup is `bl word <name> find` (the POSTPONE idiom from
  fth/system.fth; compare is case-insensitive via ffCompareTextCaseN).
  find leaves ( xt flag ) when found and ( c-addr 0 ) when not; flag 0
  = absent. So `bl word X find 0= IF <absent> ELSE <present> THEN`.
- Prometheus textfile metric lines are `key value` with NO third token;
  `# HELP`/`# TYPE` comment lines are part of the format.
"""
import os
import re
import subprocess

import pytest

pytestmark = pytest.mark.phase1

WATCH = os.environ.get("WATCH_4TH", "/opt/meshgraph-ils/ils/probes/watch.4th")

# key value - Prometheus textfile exposition format (no unit token).
LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*) (-?\d+(?:\.\d+)?)$")

# The keys watch.4th actually emits (ils/probes/watch.4th, live since
# the watch slice; the draft-era key list in the old test predates it).
EXPECTED_KEYS = (
    "meshgraph_sync_lag",
    "meshgraph_sync_head",
    "meshgraph_sync_checkpoint",
    "meshgraph_sync_probe_success",
)

GVUNDEF = -150372994  # YDB_GVUNDEF, as watch.4th/pforth_custom.c define it


def test_watch_4th_emits_contract_lines(pforth_bin, ydb_env):
    """Probe output is parseable textfile format with the full key set.

    Uses the PRODUCTION invocation (the ils-watch.sh wrapper contract):
    -q (banner suppressed), watch.4th as the source file, stdin at EOF
    so pForth takes the clean EOF exit and returns BYE-CODE (0). The
    fail path stores -1, so returncode is the verdict.
    """
    if not os.path.exists(WATCH):
        pytest.skip(f"watch.4th not present at {WATCH}")
    out = subprocess.run(
        [pforth_bin, "-q", WATCH],
        capture_output=True, text=True, timeout=120,
        stdin=subprocess.DEVNULL, env=ydb_env,
    )
    assert out.returncode == 0, f"probe run failed: {out.stdout!r} {out.stderr!r}"
    lines = [l for l in out.stdout.splitlines() if l.strip()]
    assert lines, "watch.4th produced no output"
    keys = set()
    for l in lines:
        if l.lstrip().startswith("#"):
            continue  # HELP/TYPE comments: part of the textfile format
        m = LINE.match(l)
        assert m, f"non-contract line: {l!r}"
        keys.add(m.group(1))
    for key in EXPECTED_KEYS:
        assert key in keys, f"missing probe key: {key}"


def test_no_write_binding_exists(pforth_bin):
    """Read-only by construction: YDB.SET must NOT resolve in the dictionary.

    Positive control: YDB.GET must resolve (pforth_custom.c compiles it
    at boot). If the extension mechanism ever silently drops words
    (build_pforth.sh's loud-failure contract), the positive control
    fails first and names the real problem.
    """

    def resolves(word):
        # find: ( c-addr -- xt flag | c-addr 0 ). flag 0 = not found.
        script = 'bl word %s find 0= IF drop ." NO" cr ELSE drop ." YES" cr THEN\n' % word
        out = subprocess.run(
            [pforth_bin, "-q"], input=script,
            capture_output=True, text=True, timeout=60,
        )
        if out.returncode != 0:
            raise AssertionError(
                f"dictionary probe crashed for {word}: rc={out.returncode} "
                f"stdout={out.stdout!r} stderr={out.stderr!r}"
            )
        return "YES" in out.stdout

    assert resolves("YDB.GET"), (
        "YDB.GET does not resolve - custom words did not compile in "
        "(build_pforth.sh must fail loudly rather than omit words)"
    )
    assert not resolves("YDB.SET"), (
        "YDB.SET RESOLVES in the probe dictionary - a write binding exists; "
        "read-only-by-construction is violated"
    )


def test_pforth_repl_smoke(pforth_bin, ydb_env):
    """The interactive mode works: absent reads are honest, a real global
    reads back through the result buffer, and EOF exits cleanly.

    tree.4th's whole point is M-programmer-mode iteration; this smoke
    drives stdin directly (pForth never prints a prompt) and asserts on
    OUTPUT, which is the actual contract. An absent global is NOT a
    value: YDB.GET returns status GVUNDEF with an empty result buffer
    (the pforth_custom.c ABI); a real one returns 0 with the value in
    YDB.BUF/YDB.BUFLEN.
    """
    script = (
        # absent global: status is GVUNDEF, never a guessed value
        's" ^ILSTEST-absent" 0 0 YDB.GET dup . cr %d = '
        'IF ." ABSENT-READS-GVUNDEF" cr THEN\n'
        # real global: status 0, value bytes in the result buffer
        's" ^syncState" s" mesh" YDB.GET 0= '
        'IF ." CKPT=" YDB.BUF YDB.BUFLEN type cr THEN\n'
    ) % GVUNDEF
    out = subprocess.run(
        [pforth_bin, "-q"], input=script,
        capture_output=True, text=True, timeout=120, env=ydb_env,
    )
    assert out.returncode == 0, f"repl smoke failed: {out.stdout!r} {out.stderr!r}"
    assert str(GVUNDEF) in out.stdout, f"absent read not GVUNDEF: {out.stdout!r}"
    assert "ABSENT-READS-GVUNDEF" in out.stdout, out.stdout
    m = re.search(r"CKPT=(\d+)", out.stdout)
    assert m, f"real read did not print a value: {out.stdout!r}"
