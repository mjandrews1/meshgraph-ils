"""Engine-free abstracts-loader tests (parse + walk contracts; the
engine writes are live-path business, the bookkeeping mirrors avail)."""
import io

import pytest

from ils.load.abstract_loader import iter_abstracts

pytestmark = pytest.mark.phase1

PLAIN = b"""<PubmedArticle><MedlineCitation><PMID>123</PMID>
<Article><Abstract><AbstractText>The one and only summary.</AbstractText></Abstract></Article>
</MedlineCitation></PubmedArticle>"""

STRUCTURED = b"""<PubmedArticle><MedlineCitation><PMID>124</PMID>
<Article><Abstract>
<AbstractText Label="BACKGROUND">Why we did it.</AbstractText>
<AbstractText Label="METHODS">How we did it.</AbstractText>
</Abstract></Article></MedlineCitation></PubmedArticle>"""

NOABSTRACT = b"""<PubmedArticle><MedlineCitation><PMID>125</PMID>
<Article><Abstract/></Article></MedlineCitation></PubmedArticle>"""

DUPED = PLAIN + PLAIN


def test_unstructured_extracted_verbatim():
    recs = list(iter_abstracts(io.BytesIO(PLAIN)))
    assert recs == [("123", "The one and only summary.")]


def test_structured_labels_preserved_flat():
    pmid, text = list(iter_abstracts(io.BytesIO(STRUCTURED)))[0]
    assert pmid == "124"
    assert text == "BACKGROUND: Why we did it.\n\nMETHODS: How we did it."


def test_no_abstract_is_the_counted_skip_class():
    recs = list(iter_abstracts(io.BytesIO(NOABSTRACT)))
    assert recs == [("125", None)]


def test_duplicate_pmid_aborts_loud():
    with pytest.raises(ValueError):
        list(iter_abstracts(io.BytesIO(DUPED)))
