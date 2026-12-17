"""Rebuild heartbeat tests (Dec 17 2026 PI ruling: the eye watch).

Two joints, two shapes: rebuild_catalog hooks the batch _Flush
(flush-boundary counts), rebuild.py beats inline per row. Both honor
--quiet. Pure-unit: a fake connection, no engine, no Tarantool, no YDB.
"""
import importlib.util
import os
import time

CATALOG_PATH = os.path.join(os.path.dirname(__file__), "..", "sync",
                            "rebuild_catalog.py")
REBUILD_PATH = os.path.join(os.path.dirname(__file__), "..", "sync",
                            "rebuild.py")


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeTnt:
    def call(self, _proc, _space, _rows):
        pass

    def replace(self, _space, _row):
        pass


def test_shipped_heartbeat_interval_covers_batch():
    mod = _load(CATALOG_PATH, "rebuild_catalog_hb")
    # the invariant the flush heartbeat relies on (one flush crosses at
    # most one boundary).
    assert mod.HEARTBEAT_EVERY >= mod.BATCH_SIZE


def test_flush_heartbeat_lines(capsys):
    mod = _load(CATALOG_PATH, "rebuild_catalog_hb2")
    mod.HEARTBEAT_EVERY = 5
    mod._QUIET = False
    flush = mod._Flush(_FakeTnt(), "citation")
    for i in range(7):
        flush.add((str(i),))
    flush.flush()          # written=7 crosses boundary 5 -> one line
    for i in range(7, 12):
        flush.add((str(i),))
    flush.flush()          # written=12 crosses boundary 10 -> one line
    err = capsys.readouterr().err
    assert err.count("heartbeat citation") == 2, err
    assert "rows (" in err


def test_flush_heartbeat_quiet(capsys):
    mod = _load(CATALOG_PATH, "rebuild_catalog_hb3")
    mod.HEARTBEAT_EVERY = 5
    mod._QUIET = True
    flush = mod._Flush(_FakeTnt(), "mesh_edge")
    for i in range(12):
        flush.add((str(i),))
    flush.flush()
    err = capsys.readouterr().err
    assert "heartbeat" not in err


def test_beat_lines_and_quiet(capsys):
    mod = _load(REBUILD_PATH, "rebuild_hb")
    mod.HEARTBEAT_EVERY = 5
    mod._QUIET = False
    t0 = time.time()
    assert mod._beat(5, t0) is True
    assert mod._beat(6, t0) is False
    assert mod._beat(10, t0) is True
    err = capsys.readouterr().err
    assert err.count("heartbeat mesh_desc") == 2, err
    mod._QUIET = True
    assert mod._beat(15, t0) is False
    err = capsys.readouterr().err
    assert "heartbeat" not in err
