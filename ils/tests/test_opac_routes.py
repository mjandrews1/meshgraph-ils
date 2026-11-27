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


def test_result_window_is_hard_capped(client):
    """The runaway-search gate: no response may exceed the 1000-row window."""
    r = client.get("/opac/mesh/D009157", params={"version": "2026"})
    assert len(r.json().get("results", [])) <= 1000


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
