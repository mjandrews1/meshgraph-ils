"""test_mesh_loader.py - parse-contract tests for the MeSH foundation loader.

The fixture is REAL MeSH XML carved from the live desc2026 release
(D000001 Calcimycin, D000002 Temefos, downloaded from nlmpubs.nlm.nih.gov
Nov 29 2026), not a hand-typed imitation: the parse contract is tested
against the actual NLM byte shape.

The loader is imported lazily by file path (spec_from_file_location) so
test collection is safe on any machine without YottaDB bindings or the
guest env: nothing here touches the engine. Engine behavior (the
^entity writes, the ^load metadata, the skip-unchanged churn gate
against a live global) is exercised where those exist - in the guest.
"""
import importlib.util
import io
import os

import pytest

pytestmark = pytest.mark.phase1

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
LOADER_PATH = os.path.join(ILS_DIR, "load", "mesh_loader.py")
FIXTURE = os.path.join(TESTS_DIR, "fixtures", "desc_sample.xml")


def _loader():
    spec = importlib.util.spec_from_file_location("mesh_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _expect_value_error(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError (trusted source must abort loudly)")


def test_fixture_parses_exact():
    mod = _loader()
    with open(FIXTURE, "rb") as f:
        got = list(mod.iter_descriptors(f))
    assert got == [("D000001", "Calcimycin"), ("D000002", "Temefos")], got


def test_malformed_dui_aborts():
    mod = _loader()
    bad = b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>X12345</DescriptorUI><DescriptorName><String>Bad</String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_nine_digit_dui_accepted():
    # 4,328 descriptors in the 2026 release carry D + 9 digit UIs
    # (the 6-digit pool is exhausted); caught live in rehearsal.
    mod = _loader()
    rec = b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000066388</DescriptorUI><DescriptorName><String>Echinocandins</String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    got = list(mod.iter_descriptors(io.BytesIO(rec)))
    assert got == [("D000066388", "Echinocandins")], got


def test_missing_dui_aborts():
    mod = _loader()
    bad = b"<DescriptorRecordSet><DescriptorRecord><DescriptorName><String>NoUI</String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_empty_label_aborts():
    mod = _loader()
    bad = b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000003</DescriptorUI><DescriptorName><String></String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_needs_write_gate():
    mod = _loader()
    # None = absent node -> must write
    assert mod._needs_write(None, "Calcimycin") is True
    # byte-equal label -> skip (no ^zchg churn on re-runs)
    assert mod._needs_write(b"Calcimycin", "Calcimycin") is False
    # different bytes -> write
    assert mod._needs_write(b"Other", "Calcimycin") is True
