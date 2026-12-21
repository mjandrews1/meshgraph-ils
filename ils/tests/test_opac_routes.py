"""Phase 2: OPAC route tests (httpx).

Route-boundary honesty: set OPAC_URL the way a real client reaches the
service - from the tailnet for staff surfaces, via Caddy (https, the
bouncer's public path) for the public anonymous route. Never point these
at a bypass path; a harness that skips the DMZ proves nothing about it.

Skips entirely without OPAC_URL so the Phase 1 suite runs standalone.
"""
import os
import statistics
import time

import httpx
import pytest

OPAC_URL = os.environ.get("OPAC_URL")

# Capacity-model band (perf_model.json, opac_browse): pilot typical 1-15ms,
# pilot max 20ms. The <10ms full-scale deadline is the acceptance at scale;
# the gate here is the pilot band, so pilot-scale greens stay honest.
PILOT_MAX_MS = 20.0

# Wire window contract: the mirror of RESULT_CAP in ils/opac/serve.py
# (every results list is hard-capped endpoint-side; enforced by
# test_result_window_is_hard_capped below). PI ruling Dec 14 2026:
# the window was tightened 1000 -> 100.
RESULT_CAP = 100
# Mirror of the facet-only display window in serve.py (Dec 17 2026
# PI ruling: the facet endpoint caps at 20; other endpoints keep
# RESULT_CAP).
FACET_WINDOW = 20

pytestmark = [
    pytest.mark.phase2,
    pytest.mark.skipif(not OPAC_URL, reason="OPAC_URL not set (Phase 2+ route tests)"),
]


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=OPAC_URL, timeout=10) as c:
        yield c


def test_browse_subtree_returns_versioned_results(client):
    r = client.get("/opac/mesh/D009157", params={"version": "2026"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "version" in body, "browse must answer as-of a version"
    assert "results" in body
    assert len(body["results"]) >= 1


def test_absent_tree_returns_empty_not_error(client):
    r = client.get("/opac/mesh/ZZZZZZ", params={"version": "2026"})
    assert r.status_code == 200, "absent subtree is an empty answer, not a 5xx"
    assert r.json()["results"] == []


def test_tree_route_answers_live_descriptor(client):
    """Queue item 7: /opac/tree/<tree number> on the live hierarchy.
    D009157 Myasthenia Gravis sits at C10.114.656 among six tree
    numbers. ANCHOR CORRECTED BY THE LIVE LOAD (Dec 3 2026): the
    pilot-plan's recorded bare C10.114 was wrong - C10.114 is the
    parent category (Neuromuscular Junction Diseases), MG's own
    number is C10.114.656; the first live run of these tests caught
    it. The parent's subtree answer must contain the descriptor at
    its own tree number, as-of the release in force."""
    r = client.get("/opac/tree/C10.114", params={"version": "2026"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["root"] == "C10.114"
    hits = [x for x in body["results"] if x["dui"] == "D009157"]
    assert hits, ("the live MG descriptor (D009157, tree C10.114.656) "
                  "is missing from its parent-category subtree answer")
    assert any(x["tree_no"] == "C10.114.656" for x in hits), hits
    assert all(x["term"] == "Myasthenia Gravis" for x in hits), hits
    own = client.get("/opac/tree/C10.114.656", params={"version": "2026"})
    assert own.status_code == 200, own.text
    obody = own.json()
    assert obody["root"] == "C10.114.656"
    assert any(x["dui"] == "D009157" and x["tree_no"] == "C10.114.656"
               for x in obody["results"]), obody["results"]


def test_tree_route_malformed_is_rejected(client):
    r = client.get("/opac/tree/10.114")
    assert r.status_code == 400, r.text
    assert r.json() == {"error": "bad tree number"}


def test_browse_carries_tree_numbers(client):
    """The descriptor browse row carries its tree numbers at the same
    resolved version (the LBD pilot needs the dui->tree direction
    too, not just tree->dui)."""
    r = client.get("/opac/mesh/D009157", params={"version": "2026"})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert results, "absent D009157 descriptor row"
    assert "tree" in results[0]
    assert "C10.114.656" in results[0]["tree"], results[0]["tree"]


def test_facet_window_is_newest_first(client):
    """PI ruling (Dec 16 2026): the facet window is the MOST RECENT
    works - publication year DESC, unknown years LAST, ties by first
    author then work_id (Dec 16 2026 tiebreak amendment, Mark).
    Window size 20 per the Dec 17 2026 PI ruling (the display set;
    was 100 since Dec 14, 1000 before that).
    Asserted on the census-proven overflowing D003695 all-window: the
    served sort key is year_desc, the window fills to the cap, every row
    carries its year, the known years are non-increasing across the
    window, and any unknown-year rows sit strictly after them. (The
    catalog-added tiebreak is the recorded TODO: no ingest stamp
    exists in the projections yet.)"""
    r = client.get("/opac/facet/D003695", params={"status": "all"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sort"] == "year_desc", body.get("sort")
    results = body["results"]
    assert len(results) == FACET_WINDOW, len(results)
    assert all("first_author" in x for x in results)
    assert all("title" in x for x in results)
    years = [x["year"] for x in results]
    known = [int(y) for y in years if y.isdigit()]
    assert all(known[i] >= known[i + 1]
               for i in range(len(known) - 1)), known
    if not all(y.isdigit() for y in years):
        first_unknown = next(i for i, y in enumerate(years)
                             if not y.isdigit())
        assert first_unknown == len(known), "unknown-year rows must sort last"


def test_facet_qual_malformed_is_rejected(client):
    """Queue item 5: a ?qual= that is not a QUI shape is a 400 with a
    named error - through the real route, never a silent ignore."""
    r = client.get("/opac/facet/D009157", params={"qual": "methods"})
    assert r.status_code == 400, r.text
    assert r.json() == {"error": "bad qualifier"}


def test_facet_qual_narrows_never_widens(client):
    """Queue item 5 narrowing property on live data, through the wire
    window. D003695 + Q000379 is census-proven live (951 methods
    pairs, catline, Dec 3 2026), so the filtered facet must answer
    NON-EMPTY and strictly narrower than the unfiltered one.

    Window honesty (found live Dec 3 2026, first suite3 run): the
    facet response is hard-capped at FACET_WINDOW endpoint-side, and
    D003695's unfiltered status=all population OVERFLOWS the
    20-row window (PI ruling Dec 17 2026; was 100 since Dec 14,
    1000 before that), so the
    unfiltered response is a truncated head
    - a full-set subset assert through the wire is vacuously
    falsifiable (the filtered 951 legitimately carry works beyond
    window position 20 in select order; the endpoint kept its
    recorded window contract, paging is the recorded full-scale
    TODO). Cardinality narrowing min(CAP,F) <= min(CAP,U) holds
    through the window for any subset filter; the set-subset form is
    asserted only when the base window is NOT capped. The
    every-result-carries-the-leaf guarantee stays with the
    engine-visible acceptance scenario."""
    base = client.get("/opac/facet/D003695", params={"status": "all"})
    assert base.status_code == 200, base.text
    r = client.get("/opac/facet/D003695",
                   params={"status": "all", "qual": "Q000379"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["qual_filter"] == "Q000379"
    got = {(x["work_id"], x["status"]) for x in body["results"]}
    base_got = {(x["work_id"], x["status"])
                for x in base.json()["results"]}
    assert got, ("census-proven live leaf (951 methods pairs on "
                 "D003695) answered empty")
    assert got != base_got, (
        "qual= had no effect through the route (silent ignore)")
    assert len(got) <= len(base_got), (
        "qual filter must narrow, never widen (window cardinality)")
    if len(base_got) < FACET_WINDOW:
        # Base window carries the full population: the strict subset
        # form is checkable through the wire.
        assert got <= base_got, "qual filter must narrow, never widen"


def test_citation_route_carries_citations_fields(client):
    """Citation-layer slice (Dec 19 2026): every citation record must
    carry the citations contract - a list (honestly possibly empty)
    plus citations_total (the true count, always >= the rendered
    window); non-empty rows carry exactly the enriched shape
    {work_id, title, year, first_author}, the titleless-skipped class
    rendering empty strings, never errors."""
    r = client.get("/opac/facet/D009157")
    assert r.status_code == 200, r.text
    rows = r.json()["results"]
    assert rows, "the live MG facet answered empty - corpus state?"
    c = client.get("/opac/citation/" + rows[0]["work_id"])
    assert c.status_code == 200, c.text
    rec = c.json()["results"][0]
    assert "citations" in rec, "citations field missing from record"
    assert "citations_total" in rec, "citations_total missing"
    assert isinstance(rec["citations"], list)
    assert isinstance(rec["citations_total"], int)
    assert rec["citations_total"] >= len(rec["citations"]), \
        "true count below the rendered window - impossible shape"
    for ct in rec["citations"]:
        assert set(ct) == {"work_id", "title", "year", "first_author"}
        assert isinstance(ct["work_id"], str) and ct["work_id"]


def test_citation_route_answers_live_work(client):
    """Citation view Phase A+B (Dec 18 2026 PI ruling): SELF-ANCHORED
    live test - the facet's first row names a real work; the citation
    route must answer that work with a record whose headline fields
    match the facet's own projection of the same work."""
    r = client.get("/opac/facet/D009157")
    assert r.status_code == 200, r.text
    rows = r.json()["results"]
    assert rows, "the live MG facet answered empty - corpus state?"
    wid = rows[0]["work_id"]
    c = client.get("/opac/citation/" + wid)
    assert c.status_code == 200, c.text
    body = c.json()
    assert body["work_id"] == wid
    assert len(body["results"]) == 1, body
    rec = body["results"][0]
    assert rec["work_id"] == wid
    assert rec["title"] == rows[0]["title"]
    assert rec["first_author"] == rows[0]["first_author"]
    assert rec["year"] == rows[0]["year"]
    # Phase B fields present (possibly empty - absent is honest "")
    for f in ("byline", "doi", "pmcid"):
        assert f in rec, f
    assert isinstance(rec["descriptors"], list)


def test_absent_citation_is_empty_not_error(client):
    r = client.get("/opac/citation/NO_SUCH_WORK_ILSTEST")
    assert r.status_code == 200, "absent work is an empty answer, never 5xx"
    assert r.json()["results"] == []


def test_abstract_route_answers_shape(client):
    """Tier 3 wire shape (Dec 18 2026): the abstract relay answers 200
    with the work_id echoed; the text may honestly be EMPTY until the
    abstracts load runs (shape first, content after the load)."""
    r0 = client.get("/opac/facet/D009157")
    assert r0.status_code == 200, r0.text
    rows = r0.json()["results"]
    assert rows, "the live MG facet answered empty - corpus state?"
    wid = rows[0]["work_id"]
    r = client.get("/opac/abstract/" + wid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["work_id"] == wid
    assert isinstance(body["abstract"], str)
    r = client.get("/opac/abstract/NO_SUCH_WORK_ILSTEST")
    assert r.status_code == 200, "absent = an empty answer, never 5xx"
    assert r.json()["abstract"] == ""


def test_result_window_is_hard_capped(client):
    """The runaway-search gate: no response may exceed the 100-row
    window (PI ruling Dec 14 2026; was 1000)."""
    r = client.get("/opac/mesh/D009157", params={"version": "2026"})
    assert len(r.json().get("results", [])) <= RESULT_CAP


def test_about_route_discloses_nlm_terms(client):
    """The public OPAC's NLM-terms compliance surface (source-audit
    slice, Dec 14 2026): conspicuous acknowledgment (including the
    no-endorsement clause), a may-not-reflect-current-data disclosure,
    and a per-source cadence line. last_success is asserted for SHAPE
    only (stamp or null): an unscheduled refresh is honest absence,
    never a lying zero."""
    r = client.get("/opac/about")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "National Library of Medicine" in body["acknowledgment"]
    assert "does not endorse" in body["acknowledgment"]
    assert "may not reflect" in body["notice"]
    assert {s["source"] for s in body["sources"]} == {
        "pubmed", "pubmed-supplement", "ctis", "marc", "mesh"}
    for s in body["sources"]:
        assert s["cadence"], s
        assert s["last_success"] is None or s["last_success"] > 0


@pytest.mark.perf
def test_browse_pilot_band(client):
    """Browse latency sits inside the pilot band (typ 1-15ms, max 20ms)."""
    lat = []
    for _ in range(50):
        t0 = time.perf_counter()
        client.get("/opac/mesh/D009157", params={"version": "2026"})
        lat.append((time.perf_counter() - t0) * 1000)
    p50 = statistics.median(lat)
    assert p50 < PILOT_MAX_MS, (
        f"browse p50 {p50:.1f}ms beyond pilot max {PILOT_MAX_MS}ms - "
        "see perf bands; a RED here is the signal, not a flake"
    )


def _staff_token_from_env():
    """/etc/ils/opac.env (deploy-written, root:600): the staff token is
    generated fresh each deploy, so read it back rather than bake it.
    Returns None when the file is unreadable or holds no staff-class
    token (the caller skips honestly - never a silent bypass)."""
    try:
        with open("/etc/ils/opac.env", encoding="utf-8") as f:
            for line in f:
                if line.startswith("ILS_STAFF_TOKENS="):
                    for pair in line[len("ILS_STAFF_TOKENS="):].split(","):
                        token, sep, cls = pair.strip().partition(":")
                        if sep and cls.strip() == "staff":
                            return token.strip()
    except OSError:
        return None
    return None


def test_staff_route_401_without_token(client):
    """Missing token: a real 401 line (also what feeds the bouncer's
    fail2ban jail once Caddy fronts the staff probe path)."""
    r = client.get("/staff/space/citation/count")
    assert r.status_code == 401, r.text


def test_staff_route_403_readonly_token(client):
    """Known token of a non-staff class: 403, not 401 (the class
    distinction is the auth ladder, exercised with the deploy-baked
    readonly token)."""
    r = client.get("/staff/space/citation/count",
                   headers={"Authorization": "Bearer ils-test-token"})
    assert r.status_code == 403, r.text


def test_staff_route_200_with_staff_token(client):
    """Staff token from the guest env file answers 200 with the live
    citation count (381,817 at the serving slice; assert > 0 so the
    test never depends on the exact corpus size)."""
    token = _staff_token_from_env()
    if token is None:
        pytest.skip("no staff token in /etc/ils/opac.env (deploy not run?)")
    r = client.get("/staff/space/citation/count",
                   headers={"Authorization": "Bearer " + token})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["space"] == "citation"
    assert body["count"] > 0
