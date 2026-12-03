"""test_mesh_loader.py - parse-contract tests for the MeSH foundation loader.

The fixtures are REAL MeSH XML carved from the live release files
(desc_sample.xml: D000001 Calcimycin, D000002 Temefos from desc2026;
qual_sample.xml: Q000002, Q000008 and the lone 9-digit Q000000981
"diagnostic imaging" from qual2026; downloaded from nlmpubs.nlm.nih.gov
Nov 29 / Dec 2 2026), not hand-typed imitations: the parse contract is
tested against the actual NLM byte shape.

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
QUAL_FIXTURE = os.path.join(TESTS_DIR, "fixtures", "qual_sample.xml")

_D000001_QUALS = (
    ("Q000008", "administration & dosage"), ("Q000009", "adverse effects"),
    ("Q000031", "analogs & derivatives"), ("Q000032", "analysis"),
    ("Q000037", "antagonists & inhibitors"), ("Q000096", "biosynthesis"),
    ("Q000097", "blood"), ("Q000134", "cerebrospinal fluid"),
    ("Q000138", "chemical synthesis"), ("Q000145", "classification"),
    ("Q000191", "economics"), ("Q000266", "history"),
    ("Q000276", "immunology"), ("Q000302", "isolation & purification"),
    ("Q000378", "metabolism"), ("Q000493", "pharmacokinetics"),
    ("Q000494", "pharmacology"), ("Q000506", "poisoning"),
    ("Q000528", "radiation effects"), ("Q000592", "standards"),
    ("Q000600", "supply & distribution"), ("Q000627", "therapeutic use"),
    ("Q000633", "toxicity"), ("Q000652", "urine"),
    ("Q000737", "chemistry"), ("Q000819", "agonists"),
)

_D000002_QUALS = (
    ("Q000008", "administration & dosage"), ("Q000009", "adverse effects"),
    ("Q000031", "analogs & derivatives"), ("Q000032", "analysis"),
    ("Q000037", "antagonists & inhibitors"), ("Q000097", "blood"),
    ("Q000134", "cerebrospinal fluid"), ("Q000138", "chemical synthesis"),
    ("Q000145", "classification"), ("Q000191", "economics"),
    ("Q000266", "history"), ("Q000276", "immunology"),
    ("Q000302", "isolation & purification"), ("Q000378", "metabolism"),
    ("Q000493", "pharmacokinetics"), ("Q000494", "pharmacology"),
    ("Q000528", "radiation effects"), ("Q000592", "standards"),
    ("Q000600", "supply & distribution"), ("Q000627", "therapeutic use"),
    ("Q000633", "toxicity"), ("Q000652", "urine"),
    ("Q000737", "chemistry"), ("Q000819", "agonists"),
)

# Tree numbers carved from the same real desc2026 bytes (queue item 7):
# D000001 Calcimycin carries five, D000002 Temefos three - multi-number
# descriptors are the NORMAL MeSH shape (a descriptor can sit in
# several tree spots), pinned here from the actual NLM file.
_D000001_TREES = (
    "D02.355.291.933.125", "D02.540.576.625.125", "D03.633.100.221.173",
    "D04.345.241.654.125", "D04.345.674.625.125",
)
_D000002_TREES = (
    "D02.705.400.625.800", "D02.705.539.345.800", "D02.886.300.692.800",
)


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
    # 4-tuple shape (queue item 7 adds trees): (dui, label, adjacency,
    # tree numbers), real NLM bytes, 26 + 24 qual pairs and 5 + 3 tree
    # numbers.
    mod = _loader()
    with open(FIXTURE, "rb") as f:
        got = list(mod.iter_descriptors(f))
    assert got == [
        ("D000001", "Calcimycin", _D000001_QUALS, _D000001_TREES),
        ("D000002", "Temefos", _D000002_QUALS, _D000002_TREES),
    ], got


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
    assert got == [("D000066388", "Echinocandins", (), ())], got


def test_missing_dui_aborts():
    mod = _loader()
    bad = b"<DescriptorRecordSet><DescriptorRecord><DescriptorName><String>NoUI</String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_empty_label_aborts():
    mod = _loader()
    bad = b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000003</DescriptorUI><DescriptorName><String></String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_missing_allowable_list_yields_empty_adjacency():
    # A record with no AllowableQualifiersList is legitimate NLM shape
    # (not every descriptor allows qualifiers): adjacency is (), never
    # an abort and never a fabricated pair.
    mod = _loader()
    rec = b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000004</DescriptorUI><DescriptorName><String>Alpha</String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    got = list(mod.iter_descriptors(io.BytesIO(rec)))
    assert got == [("D000004", "Alpha", (), ())], got


def test_malformed_adjacency_qui_aborts():
    # An AllowableQualifiersList entry with a bad QualifierUI is a
    # trusted-source abort, same gate as the descriptor DUI.
    mod = _loader()
    bad = (b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000005</DescriptorUI>"
           b"<DescriptorName><String>Beta</String></DescriptorName>"
           b"<AllowableQualifiersList><AllowableQualifier>"
           b"<QualifierReferredTo><QualifierUI>X123</QualifierUI>"
           b"<QualifierName><String>bogus</String></QualifierName>"
           b"</QualifierReferredTo></AllowableQualifier>"
           b"</AllowableQualifiersList></DescriptorRecord></DescriptorRecordSet>")
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_empty_adjacency_name_aborts():
    mod = _loader()
    bad = (b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000006</DescriptorUI>"
           b"<DescriptorName><String>Gamma</String></DescriptorName>"
           b"<AllowableQualifiersList><AllowableQualifier>"
           b"<QualifierReferredTo><QualifierUI>Q000008</QualifierUI>"
           b"<QualifierName><String></String></QualifierName>"
           b"</QualifierReferredTo></AllowableQualifier>"
           b"</AllowableQualifiersList></DescriptorRecord></DescriptorRecordSet>")
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(bad))))


def test_qual_fixture_parses_exact():
    # Carved from the real qual2026.xml (Dec 2 2026): two 6-digit UIs
    # plus the ONE 9-digit UI in the 2026 release (Q000000981
    # "diagnostic imaging"), so the gate's 9-digit leg is pinned from
    # real bytes, not imitation.
    mod = _loader()
    with open(QUAL_FIXTURE, "rb") as f:
        got = list(mod.iter_qualifiers(f))
    assert got == [("Q000002", "abnormalities"),
                   ("Q000008", "administration & dosage"),
                   ("Q000000981", "diagnostic imaging")], got


def test_malformed_qui_aborts():
    mod = _loader()
    bad = b"<QualifierRecordSet><QualifierRecord><QualifierUI>Q123</QualifierUI><QualifierName><String>Bad</String></QualifierName></QualifierRecord></QualifierRecordSet>"
    _expect_value_error(lambda: list(mod.iter_qualifiers(io.BytesIO(bad))))


def test_empty_qual_term_aborts():
    mod = _loader()
    bad = b"<QualifierRecordSet><QualifierRecord><QualifierUI>Q000002</QualifierUI><QualifierName><String></String></QualifierName></QualifierRecord></QualifierRecordSet>"
    _expect_value_error(lambda: list(mod.iter_qualifiers(io.BytesIO(bad))))


def test_tree_numbers_parse_exact_and_order_preserved():
    """A record with several tree numbers yields them in FILE order
    (the projection and the browse answers keep the authority's own
    ordering; a sorted() by the serving layer is for display, the
    parse never reorders)."""
    mod = _loader()
    rec = (b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000003</DescriptorUI>"
           b"<DescriptorName><String>Beta</String></DescriptorName>"
           b"<TreeNumberList><TreeNumber>C10.114</TreeNumber>"
           b"<TreeNumber>C10.114.123</TreeNumber>"
           b"<TreeNumber>A01.234</TreeNumber></TreeNumberList>"
           b"</DescriptorRecord></DescriptorRecordSet>")
    got = list(mod.iter_descriptors(io.BytesIO(rec)))
    assert got == [("D000003", "Beta", (),
                    ("C10.114", "C10.114.123", "A01.234"))], got


def test_malformed_tree_number_aborts():
    # Character-safety gate (case-tolerant by design - the loader
    # PRINTS the live census instead of assuming case); anything off
    # the alnum-token shape is a trusted-source abort.
    mod = _loader()
    for bad in (b"C10 114", b"C10.-1", b"C10.", b"", b"10.114", b"C10!.1"):
        rec = (b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000003</DescriptorUI>"
               b"<DescriptorName><String>Beta</String></DescriptorName>"
               b"<TreeNumberList><TreeNumber>" + bad +
               b"</TreeNumber></TreeNumberList>"
               b"</DescriptorRecord></DescriptorRecordSet>")
        _expect_value_error(lambda r=rec: list(mod.iter_descriptors(io.BytesIO(r))))


def test_duplicate_tree_within_record_aborts():
    mod = _loader()
    rec = (b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000003</DescriptorUI>"
           b"<DescriptorName><String>Beta</String></DescriptorName>"
           b"<TreeNumberList><TreeNumber>C10.114</TreeNumber>"
           b"<TreeNumber>C10.114</TreeNumber></TreeNumberList>"
           b"</DescriptorRecord></DescriptorRecordSet>")
    _expect_value_error(lambda: list(mod.iter_descriptors(io.BytesIO(rec))))


def test_missing_tree_list_yields_empty_trees():
    # A record with no TreeNumberList is legitimate authority shape:
    # trees is (), never an abort and never a fabricated number.
    mod = _loader()
    rec = b"<DescriptorRecordSet><DescriptorRecord><DescriptorUI>D000004</DescriptorUI><DescriptorName><String>Alpha</String></DescriptorName></DescriptorRecord></DescriptorRecordSet>"
    got = list(mod.iter_descriptors(io.BytesIO(rec)))
    assert got == [("D000004", "Alpha", (), ())], got


def test_needs_write_gate():
    mod = _loader()
    # None = absent node -> must write
    assert mod._needs_write(None, "Calcimycin") is True
    # byte-equal label -> skip (no ^zchg churn on re-runs)
    assert mod._needs_write(b"Calcimycin", "Calcimycin") is False
    # different bytes -> write
    assert mod._needs_write(b"Other", "Calcimycin") is True
