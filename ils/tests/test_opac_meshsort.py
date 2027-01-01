"""Phase 2+ route tests: MeSH headings display (?meshsort, Dec 20 2026).

Live-service idiom (test_opac_routes.py): httpx against OPAC_URL the
way a real client reaches the service; skips entirely without OPAC_URL.
The work under test is found through the live API itself (facet on the
corpus's canonical descriptor D009157) - no seeded fixtures, every
assertion reads the real corpus through the real path.

Contract under test (AMENDED for the Dec 31 2026 PI ruling, verified
Jan 1 2027: the DEFAULT is alphabetical by heading text):
  - default (absent param): meshsort "az" - descriptors sorted by
    casefolded term (null terms last, DUI tiebreak), every row
    KEEPS its dn (the Dn travels with its heading)
  - dn: the UI order (mesh_edge PK scan, DUI ascending)
  - any other value -> 400 {"error": "bad meshsort"}
  - the absent-work empty-200 convention is unchanged
"""
import os

import httpx
import pytest

OPAC_URL = os.environ.get("OPAC_URL")

pytestmark = [
    pytest.mark.phase2,
    pytest.mark.skipif(not OPAC_URL, reason="OPAC_URL not set (Phase 2+ route tests)"),
]

# The corpus's canonical descriptor (the browse tests' own); the
# facet answers work_ids indexed under it.
CANON_DUI = "D009157"


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=OPAC_URL, timeout=10) as c:
        yield c


@pytest.fixture(scope="module")
def work_with_headings(client):
    """One live work_id with descriptor rows, found via the facet -
    honest module-level skip if none is reachable this run."""
    r = client.get("/opac/facet/" + CANON_DUI)
    assert r.status_code == 200, r.text
    for w in r.json()["results"]:
        c = client.get("/opac/citation/" + w["work_id"])
        assert c.status_code == 200, c.text
        body = c.json()
        if body["results"] and body["results"][0]["descriptors"]:
            return w["work_id"]
    pytest.skip("no work with descriptor rows reachable this run")


def _descriptors(client, work_id, params=None):
    r = client.get("/opac/citation/" + work_id, params=params or {})
    assert r.status_code == 200, r.text
    return r.json()["results"][0]


def test_default_is_alphabetical_by_text(client, work_with_headings):
    """AMENDED for the Dec 31 2026 PI ruling: the absent param
    answers AZ - alphabetical by the casefolded heading TEXT, null
    terms last, DUI tiebreak - and every chip keeps its Dn (the
    numbering travels with the heading; the set stays contiguous,
    the sequence follows the text)."""
    rec = _descriptors(client, work_with_headings)
    assert rec["meshsort"] == "az", "absent param must answer az"
    desc = rec["descriptors"]
    assert desc, "fixture picked a non-empty work; descriptors must not be empty here"
    expected = sorted(desc, key=lambda d: (d["term"] is None,
                                           (d["term"] or "").casefold(),
                                           d["dui"]))
    assert [d["dui"] for d in desc] == [d["dui"] for d in expected], \
        "the default order IS the casefolded-term sort"
    assert sorted(d["dn"] for d in desc) == list(range(1, len(desc) + 1)), \
        "the dn set stays contiguous 1..n (order travels with text)"
    for d in desc:
        assert {"dn", "dui", "version", "status", "term"} <= set(d), \
            "every chip must carry the display contract fields"


def test_az_sorts_by_term_and_keeps_dn(client, work_with_headings):
    base = _descriptors(client, work_with_headings)["descriptors"]
    rec = _descriptors(client, work_with_headings, {"meshsort": "az"})
    assert rec["meshsort"] == "az"
    az = rec["descriptors"]
    assert len(az) == len(base)
    # the Dn travels with its heading: same chip, same dn, wherever
    # it lands in the sorted view
    dn_by_key = {(d["dui"], d["version"]): d["dn"] for d in base}
    for d in az:
        assert d["dn"] == dn_by_key[(d["dui"], d["version"])], \
            "az must reorder rows without renumbering them"
    # the order is the casefolded-term sort, nulls last, DUI tiebreak
    expected = sorted(base, key=lambda d: (d["term"] is None,
                                           (d["term"] or "").casefold(),
                                           d["dui"]))
    assert [d["dui"] for d in az] == [d["dui"] for d in expected]
    if any(d["term"] is None for d in base):
        first_null = next(i for i, d in enumerate(az) if d["term"] is None)
        assert all(d["term"] is None for d in az[first_null:]), \
            "dangling-DUI chips (null term) must sort last"


def test_bad_meshsort_is_a_400(client, work_with_headings):
    r = client.get("/opac/citation/" + work_with_headings,
                   params={"meshsort": "relevance"})
    assert r.status_code == 400, r.text
    assert r.json()["error"] == "bad meshsort"


def test_absent_work_stays_empty_200(client):
    r = client.get("/opac/citation/PMID_00000000")
    assert r.status_code == 200, r.text
    assert r.json() == {"work_id": "PMID_00000000", "results": []}
