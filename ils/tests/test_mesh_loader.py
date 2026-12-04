"""test_mesh_loader.py - parse-contract tests for the MeSH foundation loader.

The fixtures are REAL MeSH XML carved from the live release files
(desc_sample.xml: D000001 Calcimycin, D000002 Temefos from desc2026;
qual_sample.xml: Q000002, Q000008 and the lone 9-digit Q000000981
"diagnostic imaging" from qual2026; downloaded from nlmpubs.nlm.nih.gov
Nov 29 / Dec 2 2026), not hand-typed imitations: the parse contract is
tested against the actual NLM byte shape. THE ONE EXCEPTION is
supp_sample.xml (queue item 14): it is DTD-DERIVED SYNTHETIC, because
the sandbox cannot reach the ~100MB supp authority - its element shape
is grounded from NLM's published
nlmsupplementalrecordset_20270101.dtd (fetched Dec 4 2026) and the
real-byte gate is the live mesh_loader run (see the fixture header).
The fixture's C000005 record encodes the first LIVE-corpus discovery
(the leading-asterisk mapped UIs that aborted the first live run,
Dec 4 2026); every other shape in it is DTD-derived.

The loader is imported lazily by file path (spec_from_file_location) so
test collection is safe on any machine without YottaDB bindings or the
guest env: nothing here touches the engine. Engine behavior (the
^entity writes, the ^load metadata, the skip-unchanged churn gate
against a live global) is exercised where those exist - in the guest,
plus the engine-free main() end-to-ends here over a FakeYDB seam (the
marc-loader precedent): main() is driven through its real print
contract with the parse writing into a dict-backed fake, which is
stronger than parse-only for the write shapes (mapped_to leaf values,
dedupe, cross-check WARNs, ^load bookkeeping, idempotent re-runs).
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
SUPP_FIXTURE = os.path.join(TESTS_DIR, "fixtures", "supp_sample.xml")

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


# --- SCR parse contract (queue item 14) ---

def test_supp_fixture_parses_exact():
    """The DTD-derived bite-garden fixture (see its header): file order
    preserved, mappings flattened across HeadingMappedToList blocks,
    and the C000002 duplicate pair yielded RAW (iter_supplementals
    never dedupes - dedupe is main()'s job, pinned by the e2e below).
    The C000005 leading-asterisk legs yield PLAIN UIs (the star is a
    parse-layer census fact; stats-less callers see no difference)."""
    mod = _loader()
    with open(SUPP_FIXTURE, "rb") as f:
        got = list(mod.iter_supplementals(f))
    assert got == [
        ("C000001", "Synthetic SCR One",
         (("D000001", "Calcimycin", "", ""),
          ("D000001", "Calcimycin", "Q000008", "administration & dosage"))),
        ("C000000001", "Synthetic SCR Nine",
         (("D000002", "Temefos", "", ""),
          ("D000002", "Temefos", "Q000008", "administration & dosage"))),
        ("C000002", "Synthetic SCR Two",
         (("D000002", "Temefos", "Q000008", "administration & dosage"),
          ("D000002", "Temefos", "Q000008", "administration & dosage"))),
        ("C000003", "Synthetic SCR Three",
         (("D000099", "Unloaded Descriptor", "", ""),
          ("D000001", "Calcimycin Mismatch", "", ""),
          ("D000001", "Calcimycin", "Q000008", "wrong qualifier name"))),
        ("C000005", "Synthetic SCR Five",
         (("D000001", "Calcimycin", "", ""),
          ("D000002", "Temefos", "Q000008", "administration & dosage"))),
    ], got


def test_malformed_scr_cui_aborts():
    mod = _loader()
    bad = b"<SupplementalRecordSet><SupplementalRecord><SupplementalRecordUI>X123456</SupplementalRecordUI><SupplementalRecordName><String>Bad</String></SupplementalRecordName></SupplementalRecord></SupplementalRecordSet>"
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_nine_digit_cui_accepted():
    # same pool-exhaustion pattern as descriptors/qualifiers; the
    # fixture's C000000001 pins the file-shape leg, this is the
    # inline gate leg.
    mod = _loader()
    rec = b"<SupplementalRecordSet><SupplementalRecord><SupplementalRecordUI>C000000001</SupplementalRecordUI><SupplementalRecordName><String>Nine</String></SupplementalRecordName><HeadingMappedToList><HeadingMappedTo><DescriptorReferredTo><DescriptorUI>D000001</DescriptorUI><DescriptorName><String>Calcimycin</String></DescriptorName></DescriptorReferredTo></HeadingMappedTo></HeadingMappedToList></SupplementalRecord></SupplementalRecordSet>"
    got = list(mod.iter_supplementals(io.BytesIO(rec)))
    assert got == [("C000000001", "Nine",
                    (("D000001", "Calcimycin", "", ""),))], got


def test_missing_scr_cui_aborts():
    mod = _loader()
    bad = b"<SupplementalRecordSet><SupplementalRecord><SupplementalRecordName><String>NoUI</String></SupplementalRecordName></SupplementalRecord></SupplementalRecordSet>"
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_empty_scr_name_aborts():
    mod = _loader()
    bad = b"<SupplementalRecordSet><SupplementalRecord><SupplementalRecordUI>C000003</SupplementalRecordUI><SupplementalRecordName><String></String></SupplementalRecordName></SupplementalRecord></SupplementalRecordSet>"
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_scr_record_without_mapped_to_yields_empty():
    # A record with no HeadingMappedToList is () mappings - counted +
    # WARNed in main, never an abort (the DTD requires the list, but a
    # hard gate would bet the load on NLM's DTD discipline).
    mod = _loader()
    rec = b"<SupplementalRecordSet><SupplementalRecord><SupplementalRecordUI>C000004</SupplementalRecordUI><SupplementalRecordName><String>Empty Mapping</String></SupplementalRecordName></SupplementalRecord></SupplementalRecordSet>"
    got = list(mod.iter_supplementals(io.BytesIO(rec)))
    assert got == [("C000004", "Empty Mapping", ())], got


def test_malformed_mapped_dui_aborts():
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000005</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>X123</DescriptorUI>"
           b"<DescriptorName><String>bogus</String></DescriptorName>"
           b"</DescriptorReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_empty_mapped_name_aborts():
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000006</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>D000001</DescriptorUI>"
           b"<DescriptorName><String></String></DescriptorName>"
           b"</DescriptorReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_malformed_mapped_qual_ui_aborts():
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000007</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>D000001</DescriptorUI>"
           b"<DescriptorName><String>Calcimycin</String></DescriptorName></DescriptorReferredTo>"
           b"<QualifierReferredTo><QualifierUI>X123</QualifierUI>"
           b"<QualifierName><String>bogus</String></QualifierName>"
           b"</QualifierReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_empty_mapped_qual_ui_aborts():
    # A QualifierReferredTo PRESENT with an empty UI is a trusted-source
    # abort: an empty element is not the same as an absent one - fail
    # loud, never silently treated as "no qualifier".
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000008</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>D000001</DescriptorUI>"
           b"<DescriptorName><String>Calcimycin</String></DescriptorName></DescriptorReferredTo>"
           b"<QualifierReferredTo><QualifierUI></QualifierUI>"
           b"<QualifierName><String>administration &amp; dosage</String></QualifierName>"
           b"</QualifierReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_empty_mapped_qual_name_aborts():
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000009</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>D000001</DescriptorUI>"
           b"<DescriptorName><String>Calcimycin</String></DescriptorName></DescriptorReferredTo>"
           b"<QualifierReferredTo><QualifierUI>Q000008</QualifierUI>"
           b"<QualifierName><String></String></QualifierName>"
           b"</QualifierReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_star_prefixed_uis_stripped_and_censused():
    """LIVE CORPUS FACT (first live abort, Dec 4 2026): NLM ships a
    single leading asterisk on mapped UIs - "*D001561" on C000002 in
    supp2026, an in-band notation the published DTD does not promise
    and the data-elements pages do not document. Contract: strip one
    star at parse (all three UI positions), count per position into
    the caller's optional stats dict, yield the PLAIN UIs so node and
    leaf keys join with mesh_desc; the star is a census fact, never a
    written value."""
    mod = _loader()
    rec = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>*C000006</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>Starred</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>*D000001</DescriptorUI>"
           b"<DescriptorName><String>Calcimycin</String></DescriptorName>"
           b"</DescriptorReferredTo>"
           b"<QualifierReferredTo><QualifierUI>*Q000008</QualifierUI>"
           b"<QualifierName><String>administration &amp; dosage</String></QualifierName>"
           b"</QualifierReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    stats = {}
    got = list(mod.iter_supplementals(io.BytesIO(rec), stats))
    assert got == [("C000006", "Starred",
                    (("D000001", "Calcimycin", "Q000008",
                      "administration & dosage"),))], got
    assert stats == {"star_cui": 1, "star_dui": 1, "star_qui": 1}, stats
    # stats is OPTIONAL: the no-stats call path (every pre-star test)
    # is unchanged
    got2 = list(mod.iter_supplementals(io.BytesIO(rec)))
    assert got2 == got, got2


def test_double_star_mapped_dui_still_aborts():
    # the strip is ONE asterisk only: what remains faces the same
    # character-safety gates, so "**D..." aborts (fail loud)
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000007</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>**D000001</DescriptorUI>"
           b"<DescriptorName><String>Calcimycin</String></DescriptorName>"
           b"</DescriptorReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


def test_star_then_malformed_mapped_dui_still_aborts():
    # "*X123": the star strips, the remainder fails the D-gate -> the
    # same trusted-source abort as ever (one annotation, one doctrine)
    mod = _loader()
    bad = (b"<SupplementalRecordSet><SupplementalRecord>"
           b"<SupplementalRecordUI>C000008</SupplementalRecordUI>"
           b"<SupplementalRecordName><String>BadMap</String></SupplementalRecordName>"
           b"<HeadingMappedToList><HeadingMappedTo>"
           b"<DescriptorReferredTo><DescriptorUI>*X123</DescriptorUI>"
           b"<DescriptorName><String>bogus</String></DescriptorName>"
           b"</DescriptorReferredTo></HeadingMappedTo></HeadingMappedToList>"
           b"</SupplementalRecord></SupplementalRecordSet>")
    _expect_value_error(lambda: list(mod.iter_supplementals(io.BytesIO(bad))))


# --- SCR main() end-to-end (FakeYDB seam, the marc-loader precedent) ---

class _FakeYDB:
    """Dict-backed engine fake: get returns bytes, set enforces the
    loader's str-value contract and stores utf-8 bytes (the
    _needs_write gate compares against label.encode)."""

    def __init__(self):
        self.tree = {}
        self.sets = 0

    def get(self, gl, subs):
        return self.tree.get((gl, subs))

    def set(self, gl, subs, val):
        assert isinstance(val, str), "loader must write str, got %r" % type(val)
        self.tree[(gl, subs)] = val.encode("utf-8")
        self.sets += 1


def _plant_data_dir(tmp_path):
    """Plant all three release files (desc gz, qual plain, supp gz) so
    main()'s download-reuse contract returns early and no network is
    touched; the supp file is planted as REAL GZIP because the default
    dest path is the .gz form (the live path is exercised exactly)."""
    import gzip as gz
    dd = tmp_path / "data"
    dd.mkdir(exist_ok=True)
    with open(FIXTURE, "rb") as f:
        (dd / "desc2026.gz").write_bytes(gz.compress(f.read()))
    with open(QUAL_FIXTURE, "rb") as f:
        (dd / "qual2026.xml").write_bytes(f.read())
    with open(SUPP_FIXTURE, "rb") as f:
        (dd / "supp2026.gz").write_bytes(gz.compress(f.read()))
    return str(dd)


def test_main_end_to_end_scr(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    monkeypatch.setattr(mod, "ensure_ydb_env", lambda: fake)
    dd = _plant_data_dir(tmp_path)
    rc = mod.main(["--data-dir", dd])
    out = capsys.readouterr().out
    assert rc == 0
    # descriptor/qualifier passes intact alongside the new SCR pass
    assert "descriptors: seen=2 written=2 unchanged=0 (full)" in out
    assert "qualifiers: seen=3 written=3 unchanged=0" in out
    assert fake.tree[("^entity", ("mesh", "D000001"))] == b"Calcimycin"
    # SCR pass: 5 nodes, 10 distinct mapped_to leaves (the C000002 pair
    # duplicate collapses to one leaf and is counted; the C000005 star
    # legs strip to plain UI keys), all cross-check WARNs fire, the
    # census prints the C+6/C+9 mix and the star census
    assert "supplemental records: seen=5 written=5 unchanged=0 (full)" in out
    assert "mapped-to: pairs=10 written=10 unchanged=0 dupes=1" in out
    assert ("scr census: c6=4 c9=1 no-mapping=0 nonascii=0 "
            "star-cui=0 star-dui=2 star-qui=1") in out
    assert "WARNING: 1 mapped-to DUIs name descriptors not loaded" in out
    assert "D000099" in out
    assert "WARNING: 1 mapped-to descriptor names disagree" in out
    assert "WARNING: 1 mapped-to qualifier names disagree" in out
    # node + leaf shapes: the tilde join when a mapping carries a
    # QualifierReferredTo, the bare DUI when it does not
    assert fake.tree[("^entity", ("mesh", "C000001"))] == b"Synthetic SCR One"
    assert fake.tree[("^entity", ("mesh", "C000001", "mapped_to", "1"))] == b"D000001"
    assert fake.tree[("^entity", ("mesh", "C000001", "mapped_to", "2"))] == b"D000001~Q000008"
    assert fake.tree[("^entity", ("mesh", "C000000001", "mapped_to", "2"))] == b"D000002~Q000008"
    # the duplicate pair: one leaf, no second index
    assert fake.tree[("^entity", ("mesh", "C000002", "mapped_to", "1"))] == b"D000002~Q000008"
    assert ("^entity", ("mesh", "C000002", "mapped_to", "2")) not in fake.tree
    # the missing-dui mapping is KEPT as evidence, never dropped
    assert fake.tree[("^entity", ("mesh", "C000003", "mapped_to", "1"))] == b"D000099"
    # the star-prefixed legs (live corpus notation, first live abort
    # Dec 4 2026): stripped to PLAIN UI keys, the tilde join intact
    assert fake.tree[("^entity", ("mesh", "C000005", "mapped_to", "1"))] == b"D000001"
    assert fake.tree[("^entity", ("mesh", "C000005", "mapped_to", "2"))] == b"D000002~Q000008"
    # ^load bookkeeping: supp_source + the scrs runs tuple
    assert ("^load", ("mesh", "supp_source")) in fake.tree
    assert any(k[0] == "^load" and k[1][:2] == ("mesh", "scrs")
               for k in fake.tree)


def test_main_scr_idempotent_re_run(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    monkeypatch.setattr(mod, "ensure_ydb_env", lambda: fake)
    dd = _plant_data_dir(tmp_path)
    mod.main(["--data-dir", dd])
    capsys.readouterr()
    sets_before = fake.sets
    rc = mod.main(["--data-dir", dd])
    out = capsys.readouterr().out
    assert rc == 0
    # every label and leaf is value-identical: zero data writes; the
    # only sets left are the nine unconditional ^load bookkeeping nodes
    # (release/source/qual_source/supp_source same-key, asof + four
    # ts-keyed runs tuples)
    assert fake.sets - sets_before == 9
    assert "supplemental records: seen=5 written=0 unchanged=5 (full)" in out
    assert "mapped-to: pairs=10 written=0 unchanged=10 dupes=1" in out
    assert "descriptors: seen=2 written=0 unchanged=2 (full)" in out


def test_main_scr_max_smoke_partial(tmp_path, monkeypatch, capsys):
    mod = _loader()
    fake = _FakeYDB()
    monkeypatch.setattr(mod, "ensure_ydb_env", lambda: fake)
    dd = _plant_data_dir(tmp_path)
    rc = mod.main(["--data-dir", dd, "--max", "1"])
    out = capsys.readouterr().out
    assert rc == 0
    # --max gates BOTH passes (a smoke run must not load 240k SCRs
    # under the descriptor smoke), and the flag is partial everywhere
    assert "descriptors: seen=1 written=1 unchanged=0 (partial)" in out
    assert "supplemental records: seen=1 written=1 unchanged=0 (partial)" in out
    assert fake.tree[("^entity", ("mesh", "C000001"))] == b"Synthetic SCR One"
    assert ("^entity", ("mesh", "C000002")) not in fake.tree
