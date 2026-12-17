"""test_pubmed_loader.py - parse-contract tests for the PubMed citation loader.

The fixture is REAL PubMed XML carved from live E-utilities efetch
responses (Dec 1 2026, eutils.ncbi.nlm.nih.gov), not a hand-typed
imitation: the parse contract is tested against the actual NLM byte
shape. The carving already earned its keep once: the live In-Process
attribute is capital-P ("In-Process"), and the canvas skeleton's
"In-process" mapping was wrong until the real bytes said otherwise.

The loader is imported lazily by file path (spec_from_file_location)
so test collection is safe on any machine without YottaDB bindings or
the guest env: nothing here touches the engine or the network. Engine
behavior (the ^entity/^meshEdge/^record writes, the version-in-force
gate, the skip-unchanged churn gate against a live global) is
exercised where those exist - in the guest, by the live load run.
"""
import gzip
import importlib.util
import io
import os

import pytest

pytestmark = pytest.mark.phase2

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ILS_DIR = os.path.dirname(TESTS_DIR)
LOADER_PATH = os.path.join(ILS_DIR, "load", "pubmed_loader.py")
FIXTURE = os.path.join(TESTS_DIR, "fixtures", "pubmed_sample.xml")

# Fixture expectations, pinned against the real records (see the fixture
# header for provenance): PMID, status, authors, mesh headings, doi, pmcid,
# tagged ISSN, linking ISSN.
EXPECTED = [
    ("43108838", "medline_indexed", 2, 13, "10.1155/jimr/9171646", None,
     "2314-7156", "2314-7156"),
    ("2632002", "medline_indexed", 4, 5, None, None,
     "0008-7335", "0008-7335"),
    ("2619872", "medline_indexed", 0, 3, None, None,
     "0896-8411", "0896-8411"),
    ("31801833", "medline_indexed", 24, 11, "10.1212/WNL.0000000000008688", None,
     "1526-632X", "0028-3878"),
    ("43094283", "in_process", 7, 0, "10.1111/ped.70606", None,
     "1442-200X", "1328-8067"),
    ("43109072", "never_indexed", 4, 0, "10.7759/cureus.118853", "PMC13816556",
     "2168-8184", "2168-8184"),
]


def _loader():
    spec = importlib.util.spec_from_file_location("pubmed_loader", LOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixture_records(mod):
    with open(FIXTURE, "rb") as f:
        return list(mod.iter_citations(f))


def _expect_value_error(fn, needle=""):
    try:
        fn()
    except ValueError as exc:
        if needle and needle not in str(exc):
            raise AssertionError("wrong ValueError: %r" % exc)
        return
    raise AssertionError("expected ValueError (trusted source must abort loudly)")


def test_fixture_parses_exact():
    mod = _loader()
    got = _fixture_records(mod)
    assert len(got) == len(EXPECTED)
    for rec, (pmid, status, n_auth, n_mesh, doi, pmcid, issn, issn_l) in zip(got, EXPECTED):
        assert rec["pmid"] == pmid, rec
        assert rec["status"] == status, rec
        assert len(rec["authors"]) == n_auth, rec["pmid"]
        assert len(rec["mesh"]) == n_mesh, rec["pmid"]
        assert rec["doi"] == doi, rec["pmid"]
        assert rec["pmcid"] == pmcid, rec["pmid"]
        assert rec["issn"] == issn, rec["pmid"]
        assert rec["issn_linking"] == issn_l, rec["pmid"]


def test_issn_linking_is_attribute_evidence_not_a_key():
    # The join-evidence contract (decision Dec 1 2026): ISSNLinking is
    # the ISSN-L directly, extracted from MedlineJournalInfo (NOT from
    # under Journal - live-grounded against the real bytes) and stored
    # as an ATTRIBUTE alongside the tagged raw_issn, never a serial
    # key. Two fixture records carry the divergent shape that makes it
    # worth storing: the tagged variant is the electronic ISSN while
    # the linking ISSN is the print ISSN-L.
    mod = _loader()
    got = _fixture_records(mod)
    by_pmid = {r["pmid"]: r for r in got}
    assert by_pmid["31801833"]["issn"] == "1526-632X"
    assert by_pmid["31801833"]["issn_linking"] == "0028-3878"
    assert by_pmid["43094283"]["issn"] == "1442-200X"
    assert by_pmid["43094283"]["issn_linking"] == "1328-8067"
    # shape contract: the key exists on every parsed record (empty
    # string when the source carries no linking ISSN - never None,
    # never absent)
    for r in got:
        assert isinstance(r["issn_linking"], str)


def test_status_mapping_real_bytes():
    # The three populations of binding rule 1, all from REAL records:
    # MEDLINE, In-Process (capital P - the live attribute shape),
    # PubMed-not-MEDLINE.
    got = _fixture_records(_loader())
    assert [r["status"] for r in got] == [e[1] for e in EXPECTED]


def test_publisher_status_maps_in_process():
    # Live-verified Dec 17 2026 (the n1334 capacity probe): the newest PMID
    # range carries Status="Publisher" records - publisher-supplied, no MeSH
    # headings, awaiting NLM review. They map to the in_process population
    # (binding rule 1); the trusted-source abort remains the gate for every
    # still-unknown status (OLDMEDLINE deliberately unmapped).
    mod = _loader()
    rec = (b'<PubmedArticleSet><PubmedArticle>'
           b'<MedlineCitation Status="Publisher">'
           b'<PMID>41605286</PMID>'
           b'<Article><ArticleTitle>T</ArticleTitle></Article>'
           b'</MedlineCitation></PubmedArticle></PubmedArticleSet>')
    got = list(mod.iter_citations(io.BytesIO(rec)))
    assert len(got) == 1
    assert got[0]["status"] == "in_process", got[0]


def test_title_markup_preserved():
    # ArticleTitle carries inline markup in the real record; the stored
    # title is the FULL flattened text (itertext), not just the leading
    # text node (live shape: "CD4+ and CD8+ T Cells").
    mod = _loader()
    rec = _fixture_records(mod)[0]
    assert rec["title"] == ("Altered miRNAs and Regulators of CD4+ and CD8+ "
                            "T Cells in Myasthenia Gravis."), rec["title"]


def test_author_kinds_and_flags():
    mod = _loader()
    got = _fixture_records(mod)
    # corporate author is its own kind (binding rule), real record
    collective = [a for r in got for a in r["authors"] if a[2] == "corporate"]
    assert collective == [(24, "German Myasthenic Crisis Study Group", "corporate", "")]
    # pre-1988 shape: ForeName IS the initials; evidence flagged, never scored
    old = got[1]
    assert all(a[3] == "init_only" for a in old["authors"]), old["authors"]
    # modern full ForeNames are NOT flagged
    assert all(a[3] == "" for a in got[0]["authors"]), got[0]["authors"]
    # authorless records are legal (zero writes, not an abort)
    assert got[2]["authors"] == []


def test_mesh_ui_gate():
    mod = _loader()
    # the real MEDLINE records carry D009157 (Myasthenia Gravis) edges
    got = _fixture_records(mod)
    assert "D009157" in [d for d, _ in got[0]["mesh"]]
    # a malformed DescriptorName UI aborts (same D\d{6,9} pool as mesh_loader);
    # real nesting: MeshHeadingList is a DIRECT child of MedlineCitation
    bad = (b"<PubmedArticleSet><PubmedArticle><MedlineCitation Status=\"MEDLINE\">"
           b"<PMID>123</PMID><Article><ArticleTitle>T</ArticleTitle></Article>"
           b"<MeshHeadingList><MeshHeading><DescriptorName UI=\"X123\">"
           b"Bad</DescriptorName></MeshHeading></MeshHeadingList>"
           b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(bad))), "malformed DescriptorName UI")


def test_qualifier_parse_real_bytes():
    # Item 13: qualifiers ride per heading as (qui, MajorTopicYN)
    # tuples, pinned from the real fixture records. The verdict
    # vocabulary itself (VERDICT) is pinned separately below.
    got = _fixture_records(_loader())
    by_pmid = {r["pmid"]: {d: q for d, q in r["mesh"]} for r in got}
    assert by_pmid["43108838"]["D009157"] == (
        ("Q000276", "N"), ("Q000235", "N"), ("Q000175", "N"))
    assert by_pmid["2632002"]["D009157"] == (("Q000628", "Y"),)
    assert by_pmid["31801833"]["D009157"] == (
        ("Q000401", "N"), ("Q000628", "Y"))
    assert by_pmid["31801833"]["D012121"] == (("Q000401", "Y"),)
    # shape contract: every heading is a (dui, tuple) pair - qualifiers
    # absent is the EMPTY tuple, never None, never absent
    for r in got:
        for dui, quals in r["mesh"]:
            assert isinstance(quals, tuple)


def test_qualifier_ui_gate():
    # Same Q\d{6,9} pool as mesh_loader (the 2026 release's one
    # 9-digit UI, Q000000981, is in that pool).
    mod = _loader()
    bad = (b"<PubmedArticleSet><PubmedArticle><MedlineCitation Status=\"MEDLINE\">"
           b"<PMID>123</PMID><Article><ArticleTitle>T</ArticleTitle></Article>"
           b"<MeshHeadingList><MeshHeading><DescriptorName UI=\"D009157\">"
           b"MG</DescriptorName><QualifierName UI=\"X123\">bogus</QualifierName>"
           b"</MeshHeading></MeshHeadingList>"
           b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(bad))),
                        "malformed QualifierName UI")


def test_majortopic_yn_gate():
    # MajorTopicYN is Y|N, nothing else; anything else is a
    # trusted-source abort (the verdict is never guessed).
    mod = _loader()
    bad = (b"<PubmedArticleSet><PubmedArticle><MedlineCitation Status=\"MEDLINE\">"
           b"<PMID>123</PMID><Article><ArticleTitle>T</ArticleTitle></Article>"
           b"<MeshHeadingList><MeshHeading><DescriptorName UI=\"D009157\">"
           b"MG</DescriptorName><QualifierName UI=\"Q000628\" MajorTopicYN=\"maybe\">"
           b"therapy</QualifierName></MeshHeading></MeshHeadingList>"
           b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(bad))),
                        "malformed MajorTopicYN")


def test_verdict_vocabulary():
    # The depth-4 leaf value vocabulary (item 13 decision: MajorTopicYN
    # encoded in the edge value). Deliberately NOT an indexing status:
    # "major"/"minor" can never collide with the population-gate
    # allowlist (medline_indexed/catalog_indexed/...), and a leaf value
    # is never parsed as a status by anything downstream.
    mod = _loader()
    assert mod.VERDICT == {"Y": "major", "N": "minor"}
    # both verdicts are live in the real fixture bytes
    yns = {yn for r in _fixture_records(mod) for _d, quals in r["mesh"]
           for _q, yn in quals}
    assert yns == {"Y", "N"}, yns


def test_malformed_pmid_aborts():
    mod = _loader()
    bad = (b"<PubmedArticleSet><PubmedArticle><MedlineCitation Status=\"MEDLINE\">"
           b"<PMID>12a45</PMID><Article><ArticleTitle>T</ArticleTitle></Article>"
           b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(bad))), "malformed PMID")


def test_missing_pmid_aborts():
    mod = _loader()
    bad = (b"<PubmedArticleSet><PubmedArticle><MedlineCitation Status=\"MEDLINE\">"
           b"<Article><ArticleTitle>T</ArticleTitle></Article>"
           b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(bad))), "malformed PMID")


def test_unknown_status_aborts():
    mod = _loader()
    bad = (b"<PubmedArticleSet><PubmedArticle><MedlineCitation Status=\"Weird\">"
           b"<PMID>123</PMID><Article><ArticleTitle>T</ArticleTitle></Article>"
           b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(bad))), "unknown MedlineCitation Status")


def test_titleless_records_skip_counted():
    # Live-verified Dec 17 2026 (the n1334 capacity probe): in-flight
    # publisher records can carry <ArticleTitle/> empty (14 of 4,989 in
    # n1334, all Publisher-status). They are a counted-and-warned SKIP
    # class (the dangling-descriptor precedent): never loaded (a title is
    # the work node's core value), never a silent drop - stats carry the
    # count and the first PMIDs for the run summary warning.
    mod = _loader()
    rec = (b"<PubmedArticleSet>"
           b"<PubmedArticle><MedlineCitation Status=\"MEDLINE\">"
           b"<PMID>111</PMID><Article><ArticleTitle>Real</ArticleTitle></Article>"
           b"</MedlineCitation></PubmedArticle>"
           b"<PubmedArticle><MedlineCitation Status=\"Publisher\">"
           b"<PMID>41605783</PMID><Article><ArticleTitle/></Article>"
           b"</MedlineCitation></PubmedArticle>"
           b"</PubmedArticleSet>")
    stats = {"titleless": 0, "titleless_pmids": []}
    got = list(mod.iter_citations(io.BytesIO(rec), stats))
    assert len(got) == 1
    assert got[0]["pmid"] == "111"
    assert stats["titleless"] == 1
    assert stats["titleless_pmids"] == ["41605783"]


def test_duplicate_pmid_within_stream_aborts():
    # Cross-bucket duplicates are expected (multi-date records); a
    # duplicate WITHIN one stream is a trusted-source abort.
    mod = _loader()
    with open(FIXTURE, "rb") as f:
        one = f.read()
    prefix = one[:one.index(b"<PubmedArticle>")]
    records = one[one.index(b"<PubmedArticle>"):one.rindex(b"</PubmedArticleSet>")]
    doubled = prefix + records + records + b"</PubmedArticleSet>\n"
    _expect_value_error(lambda: list(mod.iter_citations(io.BytesIO(doubled))),
                        "duplicate PMID")


def test_gzip_stream_accepted():
    # Baseline files are .xml.gz; the stream opens transparently.
    mod = _loader()
    with open(FIXTURE, "rb") as f:
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
            gz.write(f.read())
    buf.seek(0)
    got = list(mod.iter_citations(gzip.GzipFile(fileobj=buf)))
    assert [r["pmid"] for r in got] == [e[0] for e in EXPECTED]


def test_needs_write_gate():
    mod = _loader()
    # None = absent node -> must write
    assert mod._needs_write(None, "T") is True
    # byte-equal value -> skip (no ^zchg churn on re-runs)
    assert mod._needs_write(b"T", "T") is False
    # different bytes -> write
    assert mod._needs_write(b"Other", "T") is True


def test_bucket_split_under_cap():
    # Pure splitter: below the cap stays one bucket; zero drops out.
    mod = _loader()
    counts = {(1800, 2100): 9000}
    assert mod.split_buckets("t", lambda lo, hi: counts.get((lo, hi), 0)) == [(1800, 2100, 9000)]
    assert mod.split_buckets("t", lambda lo, hi: 0) == []


def test_bucket_split_recurses():
    # Over the cap: halve until each bucket fits (the live MG shape:
    # 1800:1999 held 9,560, over the 9,000 threshold, and split cleanly).
    mod = _loader()
    counts = {(1800, 2100): 12000, (1800, 1950): 5000, (1951, 2100): 7000}
    got = mod.split_buckets("t", lambda lo, hi: counts.get((lo, hi), 0))
    assert got == [(1800, 1950, 5000), (1951, 2100, 7000)], got


def test_bucket_split_single_year_overflow_raises():
    # A range that stays over the cap all the way down to a single year
    # fails LOUD with guidance; silent truncation is not an option
    # (retstart > 9998 is a server error).
    mod = _loader()

    def counts(lo, hi):
        if hi <= 1950:
            return 5000
        return 99999  # dense everywhere in 1951..2100

    with pytest.raises(RuntimeError, match="narrower --term"):
        mod.split_buckets("t", counts)
