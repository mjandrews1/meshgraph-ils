"""Phase 1: probe-layer tests.

Two contracts:
- watch.4th emits textfile-format lines (key value) with the expected
  probe keys - the Prometheus textfile collector contract.
- the read ABI is read-only BY CONSTRUCTION: no YDB.SET word exists in
  the pForth dictionary. This is the design-level guarantee that lets
  probes run against globals without any discipline required.

Grounded across TWO live runs against the built binary (Nov 29 and
Nov 30 2026; every item observed live and/or pinned against the pForth
tree e5617638):
- pForth prints a version banner unless -q (csrc/pf_core.c: MSG("PForth
  V...")) and never prints a REPL prompt; assert on OUTPUT, never on
  prompt text. It also has NO -e option (csrc/pf_main.c parses only
  -i, -q, -d; anything else prints "Unrecognized option!" and exits 1).
- Dictionary lookup is `bl word <name> find` (find leaves ( xt flag )
  when found and ( c-addr 0 ) when not; flag 0 = absent, compare is
  case-insensitive via ffCompareTextCaseN). So
  `bl word X find 0= IF <absent> ELSE <present> THEN`.
- pForth's `.` prints the number then a TRAILING SPACE (csrc/pf_words.c
  ffDot: MSG(ConvertNumberToText(...)) followed by EMIT(' ')), so every
  watch.4th metric line ends "key value " (observed live Nov 30 as
  'meshgraph_sync_lag 0 '). The textfile format tolerates trailing
  whitespace; these tests must too, so lines are rstripped before the
  strict two-token match.
- STDIN-DRIVEN INTERACTIVE MODE IS NOT SCRIPTABLE (observed live Nov
  30, grounded in csrc/pf_io.c ioAccept + the posix sdTerminalIn):
  ioAccept ECHOES every character it reads (sdTerminalEcho per char,
  plus a SPACE at end of line), so the script text itself lands in
  stdout and any substring assertion over it is VACUOUS; and ioAccept
  has NO EOF case - sdTerminalIn is getchar(), which returns -1 at
  EOF, and the switch's default branch echoes (char)-1 and stuffs the
  TIB with 0xFF until full, after which gotline skips NUL-termination
  (its `len < maxChars` guard), leaving the interpreter to parse an
  unterminated buffer. Observed live: a 0xFF stdout flood ending in
  SIGSEGV (rc -11) or a garbage exit (rc 245); the 0xFF bytes also
  crash Python's UTF-8 decode inside communicate(). Scripts therefore
  run the PRODUCTION way: -q plus a source FILE with stdin at EOF
  (DEVNULL) - the only scriptable invocation, with a clean exit
  contract (clean EOF returns BYE-CODE; test 1's live run proves rc 0).
  Interactive stdin remains for humans at a tty, who type `bye` and
  never send EOF mid-line.
- M NAMES HAVE SYNTAX: the draft's absent-global probe "^ILSTEST-absent"
  contains a hyphen, which is not a legal M identifier - live Nov 30,
  YDB.GET returned -151027762 (name-validation class; decode with
  ZMESSAGE 151027762), not GVUNDEF. Absent-global probes must use a
  legal name (here: ^ILSTESTAbsent).
- Prometheus textfile metric lines are `key value` with NO third token;
  `# HELP`/`# TYPE` comment lines are part of the format.
"""
import os
import re
import subprocess
import tempfile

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


def _run_pforth_file(pforth_bin, script, env=None):
    """Run a Forth script the PRODUCTION way: -q + source FILE, stdin at
    EOF (DEVNULL); returncode must be 0 (clean EOF returns BYE-CODE).

    File mode is the only scriptable invocation: interactive stdin
    echoes the script (vacuous assertions) and has no EOF case (0xFF
    flood, then SIGSEGV or a garbage exit) - see the module header.
    Returns stdout for content assertions; in file mode stdout carries
    only real output, never echoed input.
    """
    with tempfile.NamedTemporaryFile(
        "w", suffix=".4th", prefix="ilstest-", delete=False
    ) as f:
        f.write(script)
        path = f.name
    try:
        out = subprocess.run(
            [pforth_bin, "-q", path],
            capture_output=True, text=True, timeout=120,
            stdin=subprocess.DEVNULL, env=env,
        )
    finally:
        os.unlink(path)
    assert out.returncode == 0, (
        f"pForth file run failed rc={out.returncode}: "
        f"stdout={out.stdout!r} stderr={out.stderr!r}"
    )
    return out.stdout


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
        # rstrip: pForth's `.` emits a trailing space (module header);
        # the exposition format tolerates it, the regex does not.
        m = LINE.match(l.rstrip())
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
        stdout = _run_pforth_file(pforth_bin, script)
        return "YES" in stdout

    assert resolves("YDB.GET"), (
        "YDB.GET does not resolve - custom words did not compile in "
        "(build_pforth.sh must fail loudly rather than omit words)"
    )
    assert not resolves("YDB.SET"), (
        "YDB.SET RESOLVES in the probe dictionary - a write binding exists; "
        "read-only-by-construction is violated"
    )


def test_pforth_repl_smoke(pforth_bin, ydb_env):
    """The read ABI works end to end: absent reads are honest, a real
    global reads back through the result buffer.

    Drives the words via a source file - the production invocation; the
    module header records why stdin-driven mode cannot be scripted. An
    absent global is NOT a value: YDB.GET returns status GVUNDEF with an
    empty result buffer (the pforth_custom.c ABI); a real one returns 0
    with the value bytes in YDB.BUF/YDB.BUFLEN. Absent-global probes
    must use a LEGAL M name: the draft's hyphenated name returned a
    name-validation status, not GVUNDEF (module header).
    """
    script = (
        # absent global: status is GVUNDEF, never a guessed value
        's" ^ILSTESTAbsent" 0 0 YDB.GET dup . cr %d = '
        'IF ." ABSENT-READS-GVUNDEF" cr THEN\n'
        # real global: status 0, value bytes in the result buffer
        's" ^syncState" s" mesh" YDB.GET 0= '
        'IF ." CKPT=" YDB.BUF YDB.BUFLEN type cr THEN\n'
    ) % GVUNDEF
    stdout = _run_pforth_file(pforth_bin, script, env=ydb_env)
    assert str(GVUNDEF) in stdout, f"absent read not GVUNDEF: {stdout!r}"
    assert "ABSENT-READS-GVUNDEF" in stdout, stdout
    m = re.search(r"CKPT=(\d+)", stdout)
    assert m, f"real read did not print a value: {stdout!r}"
