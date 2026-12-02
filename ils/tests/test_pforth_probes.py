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
  ffDot: MSG(ConvertNumberToText(...)) + EMIT(' ')), so a watch.4th
  metric line written with `.` ends "key value " (observed live Nov 30
  as 'meshgraph_sync_lag 0 '). CORRECTION (found live Dec 2 2026): the
  Prometheus textfile format does NOT tolerate that trailing space -
  the empty third token parses as a timestamp, node_exporter drops the
  WHOLE file, and the phase-1 sync panels had been blind since the
  Nov 29 watch slice. watch.4th now prints numbers via ilnum (pictured
  output <# #s #> with SIGN, no trailing space) and these tests assert
  no-trailing-whitespace on every metric line.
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
- THE OUTER INTERPRETER AND `word` SHARE ONE SCRATCH BUFFER, SO
  INTERPRET-MODE `bl word X find` NEVER MEASURES X (observed live Nov
  30 round-3, grounded in the pinned tree): ffWord/ffLWord parse into
  the single global gScratch (csrc/pf_words.c Word(), writes at
  pf_words.c:228-240), and the outer interpreter ffInterpret
  tokenizes EVERY subsequent word through the SAME buffer
  (csrc/pfcompil.c:838 `theWord = ffLWord( BLANK )`). By the time find
  runs, gScratch holds the literal token "find", so find resolves
  "find" ITSELF: observed live as `bl word ZZZNOPE find . cr` printing
  -1 with rc 0, and this is also why the round-2 dictionary probe
  reported YDB.SET as resolving - its find measured "find", never
  YDB.SET, so the round-2 YES was an ELSE branch behind an
  already-invalid lookup. A pad-based counted string was the second
  attempt and ALSO failed on the binary (next bullet) - the dictionary
  probe now uses ' (tick), which parses and finds atomically inside
  one C primitive (see _word_resolves).
- THE BUILT BINARY'S FORTH-LEVEL WORDS DIFFER FROM THE PINNED TREE
  e5617638 (TWO live proofs, Nov 30 round-4): (1) the ifprobe ran the
  old interpret-mode idiom verbatim and IF GATED - output
  PROBE-START/YES/DONE with rc 0 - while the tree's system.fth IF is
  ?COMP-guarded for interpret mode (:250-266 `state @ 0=
  err_executing ?error`, ERR_EXECUTING -14, ID_ERRORQ_P throws on
  flag) and a throw aborts the line in ffInterpret, so YES could never
  print; (2) `s" YDB.GET" drop find . cr` printed 0 (absent) for a
  word the smoke test had just proved COMPILED IN during the same
  session, so the string find saw was not "YDB.GET" - most consistent
  with the binary's interpret-mode S" handing out an address into the
  input line (its count byte would be the space after the closing
  quote), not the pad counted string the tree's system.fth:670 builds.
  The C level MATCHES the tree (the gScratch clobber reproduced
  exactly), so the discrepancy is in the FORTH-level dictionary the
  build froze, not the C sources; no checked-in pfdicdat exists at
  e5617638 to blame, so the build's source provenance is a queued
  record probe (rev-parse the guest's build tree). CONSEQUENCE: this
  suite's interpret-mode surface is ONLY the C-primitive tick; every
  FORTH-level pattern is definition-wrapped (the watch.4th production
  pattern), which is live-proven and immune to all of the above.
- CONSECUTIVE INTERPRET-MODE S" STRINGS ALIAS EACH OTHER (observed
  live Nov 30: the smoke's two-s" line handed YDB.GET a name built
  from overlapped string storage and printed nothing; the tree-level
  "pad" attribution is unverified on this binary per the previous
  bullet - the aliasing observation stands regardless). Inside a colon
  definition S" compiles (S") plus a DICTIONARY string
  (system.fth:672 per the tree), so the two strings coexist - exactly
  why watch.4th's and the smoke's identical patterns work live.
  Probes that need two strings at once must be definition-wrapped.
- pForth CONTROL-FLOW WORDS COMPILE FOR REAL inside colon definitions
  (the watch.4th production pattern; smoke test below), where IF/THEN
  and S" both compile - live-proven by the passing smoke.
- M NAMES HAVE SYNTAX: an earlier draft's absent-global probe
  "^ILSTEST-absent" contains a hyphen, which is not a legal M
  identifier - live Nov 30, YDB.GET returned -151027762, and ZMESSAGE
  decoded it: %YDB-E-INVVARNAME, Invalid local/global/ISV variable name
  supplied to API call (not GVUNDEF). Absent-global probes use legal
  names (here: ^ILSTESTAbsent).
- Prometheus textfile metric lines are `key value` with NO third token;
  `# HELP`/`# TYPE` comment lines are part of the format.
- find leaves ( xt flag ) when found (flag -1 normal, 1 immediate) and
  ( c-addr 0 ) when absent, per the pinned tree (csrc/pf_inner.c
  ID_FIND + pfcompil.c ffFind/ffFindNFA, case-insensitive
  ffCompareTextCaseN) - but note the only flag ever OBSERVED live is
  the -1 of the clobbered "find" lookup; the dictionary probe no
  longer reads find's flag, it uses tick's found/absent behavior.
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


def _run_pforth_file_rc(pforth_bin, script, env=None):
    """File-mode run WITHOUT the rc==0 verdict; returns (rc, stdout, stderr).

    Only the tick probes use this: an ABSENT word makes ' throw
    (ERR "' could not find" + M_THROW(-13), csrc/pf_inner.c ID_TICK),
    and an aborted include's exit rc is not part of any observed
    contract. Everything else keeps the rc==0 BYE-CODE verdict via
    _run_pforth_file.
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
    return out.returncode, out.stdout, out.stderr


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
        # NO trailing whitespace, no rstrip tolerance: the Prometheus
        # text format parses the empty third token as a timestamp and
        # node_exporter drops the WHOLE file (found live Dec 2 2026;
        # the old comment claimed the format tolerated pForth's
        # trailing-space `.` - it does not, and the sync panels had
        # been blind since the Nov 29 watch slice because of it).
        assert l == l.rstrip(), f"trailing whitespace breaks textfile parse: {l!r}"
        m = LINE.match(l)
        assert m, f"non-contract line: {l!r}"
        keys.add(m.group(1))
    for key in EXPECTED_KEYS:
        assert key in keys, f"missing probe key: {key}"


def _word_resolves(pforth_bin, word):
    """Does WORD resolve in the dictionary? Probed with ' (tick).

    `' WORD . cr`. Tick is C-LEVEL and ATOMIC: ID_TICK
    (csrc/pf_inner.c:1852) parses the next token into gScratch and
    calls ffFind in the SAME primitive, so the outer interpreter never
    tokenizes in between - immune to both probe hazards observed live
    Nov 30 (module header): the gScratch clobber of `bl word X find`,
    and the binary's interpret-mode S", which does not hand find the
    expected counted string (`s" YDB.GET" drop find` printed 0 for a
    word the smoke had just proved compiled in). Found: tick leaves
    the xt and `.` prints it - exactly one integer line. Absent: ERR
    "' could not find" + M_THROW(-13) aborts the line; "could not
    find" appears in the output. Anything else is a NAMED probe
    failure with full output in the message, never a silent verdict.
    """
    script = "' %s . cr\n" % word
    rc, stdout, stderr = _run_pforth_file_rc(pforth_bin, script)
    text = stdout + "\n" + stderr
    lines = [l.strip() for l in stdout.splitlines() if l.strip()]
    intlines = [l for l in lines if re.fullmatch(r"-?\d+", l)]
    if "could not find" in text:
        assert not intlines, (
            f"tick probe for {word} both printed a number and reported "
            f"not-found: rc={rc} stdout={stdout!r} stderr={stderr!r}"
        )
        return False
    assert len(intlines) == 1, (
        f"tick probe for {word} did not print exactly one integer: "
        f"rc={rc} stdout={stdout!r} stderr={stderr!r}"
    )
    return True


def test_no_write_binding_exists(pforth_bin):
    """Read-only by construction: YDB.SET must NOT resolve in the dictionary.

    Honesty control FIRST: a KNOWN-absent word must NOT resolve, or
    this probe itself is broken and must not be trusted (it names the
    real problem instead of lying). Note the SYMMETRIC trap: a probe
    that never finds ANYTHING passes the honesty control vacuously -
    which is exactly why the positive control exists; live Nov 30 the
    pad-string probe printed 0 for YDB.GET (proven in-dictionary by the
    smoke in the same session) and the positive control caught it
    before any verdict was trusted.
    Positive control: YDB.GET must resolve (pforth_custom.c compiles
    it at boot; if the extension mechanism ever silently drops words,
    build_pforth.sh must fail loudly rather than omit them).
    """
    assert not _word_resolves(pforth_bin, "ZZZNOPE"), (
        "tick reports KNOWN-ABSENT word ZZZNOPE as present - the "
        "dictionary probe is lying; fix the probe before trusting it"
    )
    assert _word_resolves(pforth_bin, "YDB.GET"), (
        "YDB.GET does not resolve - custom words did not compile in "
        "(build_pforth.sh must fail loudly rather than omit words)"
    )
    assert not _word_resolves(pforth_bin, "YDB.SET"), (
        "YDB.SET RESOLVES in the probe dictionary - a write binding exists; "
        "read-only-by-construction is violated"
    )


def test_pforth_repl_smoke(pforth_bin, ydb_env):
    """The read ABI works end to end: absent reads are honest, a real
    global reads back through the result buffer.

    The body is wrapped in a colon definition - the watch.4th
    production pattern - for two grounded reasons (module header):
    interpret-mode S" strings alias (two simultaneous strings are
    impossible unwrapped), and interpret-mode control flow is not a
    reliable surface on this binary. Inside the definition both
    strings live in the dictionary and the conditionals compile for
    real. An absent global is NOT a value: YDB.GET returns status
    GVUNDEF with an empty result buffer (the pforth_custom.c ABI); a
    real one returns 0 with the value bytes in YDB.BUF/YDB.BUFLEN.
    Absent-global probes must use a LEGAL M name (hyphens are not
    legal; INVVARNAME, module header).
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
