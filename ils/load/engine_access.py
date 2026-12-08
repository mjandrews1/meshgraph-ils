"""engine_access.py - the shared YottaDB engine-access helpers
(queue item 21, authored at the CTIS leg-2 baseline crawler because it
was the next tool that would otherwise copy the pattern again; the
EXISTING loaders keep their own copies until the refactor pin, where
the suite must stay green - this module is the structural home).

THE LESSONS MADE STRUCTURAL (each one earned live):
- CARET-FORM GLOBAL VARNAMES: the yottadb python binding resolves a
  BARE varname process-locally; every call here takes the caret form
  ("^entity", "^load") - the retracted-runs motivating event.
- THE LOADER ENV BOOTSTRAP: ydb_dist/ydb_gbldir/ydb_routines are set
  BEFORE the binding import (the known-paths installdir probe, the
  conftest/deploy contract).
- EXCEPTIONS PRINTED NEVER SWALLOWED: helpers raise; callers print.
- BYTE-SUBSCRIPT DECODE: get() returns utf-8 bytes or None; yget
  decodes for the caller so a b"..." value never reaches comparison
  code.
"""
import glob
import os

GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")


def resolve_ydb_dist():
    """Known-paths installdir probe (same contract as conftest/deploy)."""
    candidates = (
        sorted(glob.glob("/usr/local/lib/yottadb/*"), reverse=True)
        + sorted(glob.glob("/usr/lib/yottadb/*"), reverse=True)
        + ["/opt/yottadb/current"]
    )
    for d in candidates:
        if os.path.isfile(os.path.join(d, "ydb")) and os.path.isfile(
                os.path.join(d, "mumps")):
            return d
    return None


def ensure_ydb_env():
    """Set the full YottaDB env BEFORE the first engine call, then
    import the binding lazily (tests import without the binding)."""
    d = resolve_ydb_dist()
    if d is None:
        raise RuntimeError("cannot resolve ydb installdir (known-paths probe)")
    os.environ["ydb_dist"] = d
    os.environ["ydb_gbldir"] = GBLDIR
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb  # lazy: only after the env is set

    return yottadb


def yget(ydb, global_name, subs):
    """Caret-form read with byte decode: returns str or None."""
    if not global_name.startswith("^"):
        raise ValueError(
            "engine_access contract: global name must be caret-form, "
            "got %r (the bare-varname process-local trap)" % global_name)
    raw = ydb.get(global_name, subs)
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    return raw


def yset(ydb, global_name, subs, value):
    """Caret-form write; values are str (never bytes) - the loader
    write contract."""
    if not global_name.startswith("^"):
        raise ValueError(
            "engine_access contract: global name must be caret-form, "
            "got %r (the bare-varname process-local trap)" % global_name)
    if not isinstance(value, str):
        raise ValueError(
            "engine_access contract: values are str, got %r"
            % type(value))
    ydb.set(global_name, subs, value)
