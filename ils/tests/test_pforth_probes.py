"""Phase 1: probe-layer tests.

Two contracts:
- watch.4th emits textfile-format lines (key value) with the expected
  probe keys - the Prometheus textfile collector contract.
- the read ABI is read-only BY CONSTRUCTION: no YDB.SET word exists in
  the pForth dictionary. This is the design-level guarantee that lets
  probes run against globals without any discipline required.

Grounded across THREE live rounds against the built binary (Nov 29 and
Nov 30 2026; every item observed live and/or pinned against the pForth
tree e5617638):
- pForth prints a version banner unless -q (csrc/pf_core.c: MSG("PForth
  V...")) and never prints a REPL prompt; assert on OUTPUT, never on
  prompt text. It also has NO -e option (csrc/pf_main.c parses only
  -i, -q, -d; anything else prints "Unrecognized option!" and exits 1).
- pForth's `.` prints the number then a TRAILING SPACE (csrc/pf_words.c
  ffDot: MSG(ConvertNumberToText(...)) + EMIT(' ')), so every watch.4th
  metric line ends "key value " (observed live Nov 30 as
  'meshgraph_sync_lag 0 '). The textfile format tolerates trailing
  whitespace; these tests rstrip before the strict two-token match.
- STDIN-DRIVEN INTERACTIVE MODE IS NOT SCRIPTABLE (observed live Nov
  30, grounded in csrc/pf_io.c ioAccept + the posix sdTerminalIn):
  ioAccept echoes every char it reads (sdTerminalEcho per char, plus a
  SPACE at end of line), so the script text lands in stdout and any
  substring assertion over it is VACUOUS; and it has NO EOF case -
  sdTerminalIn is getchar(), which returns -1 at EOF, and the switch's
  default branch echoes (char)-1 and stuffs the TIB with 0xFF until
  full, after which gotline skips NUL-termination (its len < maxChars
  guard), so the interpreter parses an unterminated buffer: observed
  live as a 0xFF stdout flood ending in SIGSEGV (rc -11) or a garbage
  exit (rc 245). Scripts therefore run the PRODUCTION way: -q plus a
  source FILE with stdin at EOF (DEVNULL) - clean EOF returns BYE-CODE
  (rc 0, proven live by the watch test). Interactive stdin remains for
  humans at a tty, who type `bye` and never send EOF mid-line.
- pForth CONTROL-FLOW WORDS ARE COMPILE-ONLY (fth/system.fth: ?COMP
  guards IF/ELSE/THEN at :250-266: `state @ 0= err_executing ?error`).
  Raw interpret-mode control flow is NOT a reliable programming
  surface: the first live run of an interpret-mode IF/ELSE dictionary
  probe reported YES for YDB.SET even though no such word exists
  (pforth_custom.c has no YDB.SET; CreateGlueToC list is the seven
  read words), while rc stayed 0 - the exact mechanism of that false
  YES is an open interpret-mode question recorded in the design log.
  The tests therefore depend on interpret-mode control flow NOWHERE:
  the dictionary probe prints find's raw flag as a number (no IF at
  all), and the smoke wraps its body in a colon definition (the
  watch.4th production pattern) where IF/THEN compile for real.
- S" IN INTERPRET MODE IS PAD-BACKED (fth/system.fth:670:
  `... ELSE [char] " parse pad place pad count THEN`): CONSECUTIVE S"
  CALLS ALIAS EACH OTHER AT PAD. The smoke's interpret-mode line
  `s" ^syncState" s" mesh" YDB.GET` handed YDB.GET a name built from
  the overlapped pad bytes, so the read errored and the line printed
  nothing (observed live Nov 30; also why the second assert saw no
  CKPT at all). Inside a colon definition S" compiles (S") plus a
  DICTIONARY string (system.fth:672), so the two strings coexist -
  which is exactly why watch.4th's identical pattern works live.
  Probes that need two strings at once must be definition-wrapped.
- M NAMES HAVE SYNTAX: an earlier draft's absent-global probe
  "^ILSTEST-absent" contains a hyphen, which is not a legal M
  identifier - live Nov 30, YDB.GET returned -151027762, and ZMESSAGE
  decoded it: %YDB-E-INVVARNAME, Invalid local/global/ISV variable name
  supplied to API call (not GVUNDEF). Absent-global probes use legal
  names (here: ^ILSTESTAbsent).
- Prometheus textfile metric lines are `key value` with NO third token;
  `# HELP`/`# TYPE` comment lines are part of the format.
- find leaves ( xt flag ) when found (flag -1 normal, 1 immediate) and
  ( c-addr 0 ) when absent (csrc/pf_inner.c ID_FIND + ffFindNFA exact
  case-insensitive compare); `bl word X find .` prints that flag raw.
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


def _find_flag(pforth_bin, word):
    """find's raw flag for WORD, as a printed integer.

    `bl word X find . cr`: NO control flow, NO pad (gScratch is parsed
    and consumed on the same line), no interpret-mode ambiguity - the
    only things this can get wrong are find itself or the word list.
    flag: -1 found (normal), 1 found (immediate), 0 absent.
    """
    script = "bl word %s find . cr\n" % word
    stdout = _run_pforth_file(pforth_bin, script)
    lines = [l.strip() for l in stdout.splitlines() if l.strip()]
    assert len(lines) == 1, f"expected one flag line for {word}: {stdout!r}"
    try:
        return int(lines[0])
    except ValueError:
        raise AssertionError(f"find flag for {word} not an integer: {stdout!r}")


def test_no_write_binding_exists(pforth_bin):
    """Read-only by construction: YDB.SET must NOT resolve in the dictionary.

    Honesty control FIRST: a KNOWN-absent word must print flag 0, or
    this probe itself is broken and must not be trusted (it names the
    real problem instead of lying). Positive control: YDB.GET must
    resolve (pforth_custom.c compiles it at boot; if the extension
    mechanism ever silently drops words, build_pforth.sh must fail
    loudly rather than omit them).
    """
    assert _find_flag(pforth_bin, "ZZZNOPE") == 0, (
        "find reports KNOWN-ABSENT word ZZZNOPE as present - the "
        "dictionary probe is lying; fix the probe before trusting it"
    )
    assert _find_flag(pforth_bin, "YDB.GET") != 0, (
        "YDB.GET does not resolve - custom words did not compile in "
        "(build_pforth.sh must fail loudly rather than omit words)"
    )
    assert _find_flag(pforth_bin, "YDB.SET") == 0, (
        "YDB.SET RESOLVES in the probe dictionary - a write binding exists; "
        "read-only-by-construction is violated"
    )


def test_pforth_repl_smoke(pforth_bin, ydb_env):
    """The read ABI works end to end: absent reads are honest, a real
    global reads back through the result buffer.

    The body is wrapped in a colon definition - the watch.4th
    production pattern - for two grounded reasons (module header):
    interpret-mode S" strings alias at PAD (two simultaneous strings
    are impossible unwrapped), and interpret-mode IF/THEN is not a
    reliable surface. Inside the definition both strings live in the
    dictionary and the conditionals compile for real. An absent global
    is NOT a value: YDB.GET returns status GVUNDEF with an empty result
    buffer (the pforth_custom.c ABI); a real one returns 0 with the
    value bytes in YDB.BUF/YDB.BUFLEN. Absent-global probes must use a
    LEGAL M name (hyphens are not legal; INVVARNAME, module header).
    """
    script = (
        ": ilssmoke\n"
        # absent global: status is GVUNDEF, never a guessed value
        '    s" ^ILSTESTAbsent" 0 0 YDB.GET dup . cr %d = '
        'IF ." ABSENT-READS-GVUNDEF" cr THEN\n'
        # real global: status 0, value bytes in the result buffer
        '    s" ^syncState" s" mesh" YDB.GET 0= '
        'IF ." CKPT=" YDB.BUF YDB.BUFLEN type cr THEN\n'
        ";\n"
        "ilssmoke\n"
    ) % GVUNDEF
    stdout = _run_pforth_file(pforth_bin, script, env=ydb_env)
    assert str(GVUNDEF) in stdout, f"absent read not GVUNDEF: {stdout!r}"
    assert "ABSENT-READS-GVUNDEF" in stdout, stdout
    m = re.search(r"CKPT=(\d+)", stdout)
    assert m, f"real read did not print a value: {stdout!r}"
