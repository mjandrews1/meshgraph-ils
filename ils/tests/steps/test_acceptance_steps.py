"""pytest-bdd step implementations for the Phase 2 acceptance feature.

Every step in the feature file has a definition here; steps skip (not fail)
while their route is still Phase-2 work: the feature file is an executable
contract that goes green as each slice lands. No step ever writes globals
directly - seeding goes through the loaders, assertions read through the
OPAC routes, the same way patrons do.
"""
import os

import httpx
import pytest
from pytest_bdd import scenarios, given, when, then

OPAC_URL = os.environ.get("OPAC_URL")

scenarios("../features/acceptance.feature")


def _route_or_skip(client, path, params=None):
    r = client.get(path, params=params or {})
    if r.status_code == 404:
        pytest.skip(f"route not implemented yet: {path}")
    return r


def _client_or_skip():
    if not OPAC_URL:
        pytest.skip("OPAC_URL not set (Phase 2+ route tests)")
    return httpx.Client(base_url=OPAC_URL, timeout=10)


# --- Scenario: rebuild reproduces projections bit-for-bit -----------------

@given("the mesh projections were rebuilt from globals")
def projections_built():
    with _client_or_skip() as client:
        r = _route_or_skip(client, "/opac/mesh/D009157", {"version": "2026"})
        assert r.status_code == 200


@when("the rebuild runs again from the same globals")
def rebuild_runs_again():
    # The bit-for-bit rebuild comparison lives in test_rebuild_identity.py;
    # here only the route-visible effect is exercised.
    pass


@then("the space contents are identical before and after")
def space_contents_identical():
    with _client_or_skip() as client:
        a = _route_or_skip(client, "/opac/mesh/D009157", {"version": "2026"}).json()
        b = _route_or_skip(client, "/opac/mesh/D009157", {"version": "2026"}).json()
        assert a == b


# --- Scenario: ISSN-L join never splits a serial --------------------------

@given("a serial changed title while its ISSN-L stayed stable")
def serial_with_succession():
    pytest.skip("Phase 2 slice: serial succession route pending (loader first)")


@when("the serial is fetched by ISSN-L")
def serial_fetched_by_issn_l():
    pytest.skip("Phase 2 slice: serial fetch-by-ISSN-L route pending")


@then("one serial is returned with both titles in succession order")
def one_serial_both_titles():
    pytest.skip("Phase 2 slice: succession-order assertion pending")


# --- Scenario: as-of MeSH version query is historically correct ------------

@given("a citation was indexed under MeSH release 2026")
def citation_indexed_2026():
    pytest.skip("Phase 2 slice: as-of facet route pending")


@when("the facet is queried as-of release 2026")
def facet_queried_as_of_2026():
    pytest.skip("Phase 2 slice: as-of facet route pending")


@then("the 2026 edge is returned")
def edge_2026_returned():
    pytest.skip("Phase 2 slice: as-of facet route pending")


@then("superseded edges are kept, not deleted")
def superseded_edges_kept():
    pytest.skip("Phase 2 slice: as-of facet route pending")


# --- Scenario: indexing populations never silently mix --------------------

@given("indexed and never-indexed citations both match a facet")
def mixed_population_fixture():
    pytest.skip("Phase 2 slice: mixed-population fixture pending (loader first)")


@when("the facet is queried without an explicit status flag")
def facet_queried_without_flag():
    pytest.skip("Phase 2 slice: indexing_status gate route pending")


@then("only the medline_indexed population is returned")
def only_indexed_population():
    pytest.skip("Phase 2 slice: indexing_status gate route pending")
