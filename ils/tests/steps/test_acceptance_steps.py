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


# --- Engine layer (Gherkin promotion slice, Dec 1 2026) -------------------
#
# The scenarios above stay patron-route-bound (they go green at the
# serving slice, where the OPAC routes exist). The engine scenarios
# below verify the SAME properties directly against the live globals
# through the conftest engine fixtures (ydb/tnt/mumps), which is the
# layer the loaders have already landed: rebuild identity, serial
# succession + citation join, version-stamped mesh edges, and the
# indexing-status partition are all live facts now, so the acceptance
# contract has a green engine layer before the routes do.
#
# Reads only, same rule as the route steps above: no engine step writes
# globals; seeding went through the loaders. The walk helpers mirror
# marc_loader's live-proven protocol (""-start $ORDER walk; node-end is
# the dedicated yottadb.YDBNodeEnd class on the r204 wrapper, which is
# NOT a YDBError subclass - the ad2564d lesson - so the class is probed
# lazily and the fallback matches on the canonical code or message).

import hashlib
import re
import subprocess
import sys

# NOTE (live bite, Dec 1 2026): this steps module sits ONE level deeper
# than ils/tests/test_rebuild_identity.py, so the repo root is FOUR
# dirnames up from __file__ (three produced ils/ils/sync/rebuild.py and
# the engine rebuild scenario failed with ENOENT on the live guest).
_REBUILD = [sys.executable, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))),
    "ils", "sync", "rebuild.py")]


def _get(ydb, name, subs):
    v = ydb.get(name, tuple(subs))
    return v.decode("utf-8") if v is not None else None


def _next(ydb, name, subs, cur=""):
    """One $ORDER step at the level after subs; "" signals end-of-level."""
    node_end = getattr(ydb, "YDBNodeEnd", None)
    try:
        nxt = ydb.subscript_next(name, tuple(subs) + (cur,))
    except Exception as exc:  # noqa: BLE001 - node-end ends walks, rest loud
        if node_end is not None and isinstance(exc, node_end):
            return ""
        if getattr(exc, "code", None) == 150156048 or "NODEEND" in str(exc):
            return ""
        raise
    if nxt is None:
        return ""
    return nxt.decode("utf-8") if isinstance(nxt, bytes) else str(nxt)


def _walk(ydb, name, subs):
    cur = ""
    while True:
        cur = _next(ydb, name, subs, cur)
        if cur == "":
            return
        yield cur


@pytest.fixture
def engine_ctx():
    """Per-scenario stash shared by one engine scenario's steps."""
    return {}


def _space_digest(tnt, space="mesh_desc"):
    """Canonical sha256 over every tuple in primary-key order - the same
    digest as test_rebuild_identity, so the two layers cannot drift."""
    digest = hashlib.sha256()
    count = 0
    for t in tnt.select(space):
        digest.update(repr(tuple(t)).encode())
        count += 1
    return count, digest.hexdigest()


# --- Scenario: Engine: rebuild reproduces projections bit-for-bit ---------

@given("the mesh projection space is populated and matches the globals")
def engine_space_populated(engine_ctx, tnt, mumps):
    count, digest = _space_digest(tnt)
    if count == 0:
        pytest.skip("mesh_desc empty - run a MeSH load first")
    out = mumps(
        'set (n,w)=""\n'
        'f  s w=$O(^entity("mesh",w)) q:w=""  s n=n+1\n'
        'write "count=",n,!\n'
    )
    m = re.search(r"count=(\d+)", out.stdout)
    g = int(m.group(1)) if m else 0
    assert count == g, (
        f"space holds {count} tuples but globals hold {g} entities - "
        "projection diverged from truth"
    )
    engine_ctx["count"] = count
    engine_ctx["digest"] = digest


@when("the rebuild pass runs again over the live globals")
def engine_rebuild_again(engine_ctx):
    p = subprocess.run(_REBUILD, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, (
        f"rebuild exited {p.returncode}: stdout={p.stdout!r} stderr={p.stderr!r}"
    )


@then("the projection space is unchanged by the second rebuild")
def engine_space_unchanged(engine_ctx, tnt):
    count, digest = _space_digest(tnt)
    assert count == engine_ctx["count"], (
        f"rebuild changed tuple count: {engine_ctx['count']} -> {count}"
    )
    assert digest == engine_ctx["digest"], (
        "rebuild is not identity: same globals produced different tuples"
    )


# --- Scenario: Engine: ISSN-L join never splits a serial -----------------

def _resolve_issn_form(ydb, form):
    """The engine resolution of one ISSN form: a loaded serial key
    resolves to itself (ISSN-L semantics), any other form through the
    ^issn redirect map; None when neither. Unambiguous only because the
    no-redirect-source-is-a-key property (asserted by this scenario)
    keeps the two cases disjoint."""
    if _get(ydb, "^entity", ("serial", form)) is not None:
        return form
    return _get(ydb, "^issn", (form,))


@given("a loaded serial has a resolved succession edge to a successor")
def engine_serial_with_succession(engine_ctx, ydb):
    # One ^issn pass: the raw variant forms gathered per serial key.
    variants = {}
    for raw in _walk(ydb, "^issn", ()):
        key = _get(ydb, "^issn", (raw,))
        if key:
            variants.setdefault(key, []).append(raw)
    found = None
    for pred in _walk(ydb, "^suc", ()):
        for seq in _walk(ydb, "^suc", (pred,)):
            val = _get(ydb, "^suc", (pred, seq)) or ""
            parts = val.split("~", 2)
            if len(parts) < 3 or parts[1] in ("", "unresolved"):
                continue
            succ = parts[1]
            # A resolved edge must name a DIFFERENT serial: live data
            # carries self-succession edges (a record's 785 $x resolving
            # to its own key, e.g. 0000-0671, live Dec 1 2026), which are
            # not title changes; the scenario needs a real succession.
            if succ == pred:
                continue
            succ_title = _get(ydb, "^entity", ("serial", succ))
            pred_title = _get(ydb, "^entity", ("serial", pred))
            if succ_title and pred_title and variants.get(pred):
                found = (pred, seq, succ, succ_title, parts[2], pred_title)
                break
        if found:
            break
    if not found:
        pytest.skip(
            "no resolved succession edge with a loaded successor and raw "
            "ISSN variants (run the serline load first)"
        )
    pred, seq, succ, succ_title, edge_title, pred_title = found
    engine_ctx.update(
        pred=pred, seq=seq, succ=succ, succ_title=succ_title,
        edge_title=edge_title, variants=variants[pred],
        pred_title=pred_title,
    )


@given("the serial's raw ISSN variants redirect to its own key")
def engine_variants_redirect(engine_ctx, ydb):
    pred = engine_ctx["pred"]
    variants = engine_ctx["variants"]
    assert variants, f"serial {pred} has no raw ISSN redirect variants"
    for raw in variants:
        assert _get(ydb, "^issn", (raw,)) == pred, (
            f"raw ISSN variant {raw} does not redirect to its own key {pred}"
        )


@when("a joined PubMed citation is resolved through the redirect map")
def engine_citation_join_walk(engine_ctx, ydb):
    # Only PubMed works carry the join attribute. Full block walk, no
    # sample: the never-split property is corpus-wide. "PMID_" sorts
    # before "catline:" in the work family, so the walk ends cleanly.
    joined = {}
    wid = ""
    while True:
        wid = _next(ydb, "^entity", ("work",), wid)
        if wid == "" or not wid.startswith("PMID_"):
            break
        serial = _get(ydb, "^entity", ("work", wid, "serial"))
        if serial:
            joined[wid] = serial
    if not joined:
        pytest.skip("no joined PubMed citations (run the citation-join pass)")
    engine_ctx["joined"] = joined


@then("every ISSN evidence form of the citation resolves to the one serial key")
def engine_evidence_resolves(engine_ctx, ydb):
    joined = engine_ctx["joined"]
    dangling = split_evidence = 0
    for wid, serial in joined.items():
        if _get(ydb, "^entity", ("serial", serial)) is None:
            dangling += 1
            continue
        linking = _get(ydb, "^entity", ("work", wid, "issn_linking"))
        raw = _get(ydb, "^entity", ("work", wid, "raw_issn"))
        # Re-derive the join decision exactly as the join pass made it:
        # linking ISSN first (it IS an ISSN-L), then the raw variants.
        key = None
        if linking:
            key = _resolve_issn_form(ydb, linking)
        if key is None and raw:
            for form in raw.split(","):
                key = _resolve_issn_form(ydb, form.strip())
                if key is not None:
                    break
        if key != serial:
            split_evidence += 1
        # Secondary evidence may legitimately name the other end of a
        # title change (a different loaded serial), but never a
        # dangling identity.
        if linking and raw:
            for form in raw.split(","):
                got = _resolve_issn_form(ydb, form.strip())
                if got is not None and _get(
                        ydb, "^entity", ("serial", got)) is None:
                    dangling += 1
    assert dangling == 0, (
        f"{dangling} joined citations point at unloaded serial identities"
    )
    assert split_evidence == 0, (
        f"{split_evidence} joined citations' ISSN evidence no longer "
        "resolves to the serial they were joined to (the join split them)"
    )


@then("no redirect source is itself a serial key")
def engine_no_redirect_is_a_key(engine_ctx, ydb):
    # The unambiguity linchpin (rehearsal bite B2): a raw ISSN form that
    # is BOTH a redirect source and a loaded serial key carries two
    # identities - exactly the split this scenario forbids. If this
    # fires on live data it is a real finding; the linking slice owns
    # the resolution policy.
    collisions = []
    for raw in _walk(ydb, "^issn", ()):
        if _get(ydb, "^entity", ("serial", raw)) is not None:
            collisions.append(raw)
        if len(collisions) >= 5:
            break
    assert not collisions, (
        "^issn redirect sources that are ALSO serial keys (one form, two "
        f"identities): {collisions!r}"
    )


@then("the successor title is loaded in succession order")
def engine_successor_loaded(engine_ctx, ydb):
    pred_title = engine_ctx["pred_title"]
    succ_title = engine_ctx["succ_title"]
    assert pred_title, f"predecessor {engine_ctx['pred']} has no loaded title"
    assert succ_title, f"successor {engine_ctx['succ']} has no loaded title"
    assert pred_title != succ_title, (
        f"succession edge {engine_ctx['pred']} -> {engine_ctx['succ']} "
        "carries no title change"
    )


# --- Scenario: Engine: as-of MeSH version query --------------------------

@given("a citation was indexed under the release in force")
def engine_citation_under_release(engine_ctx, ydb):
    release = _get(ydb, "^load", ("mesh", "release"))
    if not release:
        pytest.skip("no MeSH release in force (run the MeSH load first)")
    edge = None
    for wid in _walk(ydb, "^meshEdge", ()):
        if not wid.startswith("PMID_"):
            continue
        for dui in _walk(ydb, "^meshEdge", (wid,)):
            for ver in _walk(ydb, "^meshEdge", (wid, dui)):
                edge = (wid, dui, ver)
                break
            if edge:
                break
        if edge:
            break
    if edge is None:
        pytest.skip("no PubMed mesh edge in the corpus (run the citation load)")
    wid, dui, ver = edge
    assert ver == release, (
        f"edge version {ver!r} != release in force {release!r}: "
        "version stamping broke"
    )
    engine_ctx.update(edge_wid=wid, edge_dui=dui, edge_ver=ver)


@when("its mesh edge is read as-of that release")
def engine_edge_read_asof(engine_ctx, ydb):
    val = _get(ydb, "^meshEdge",
               (engine_ctx["edge_wid"], engine_ctx["edge_dui"],
                engine_ctx["edge_ver"]))
    engine_ctx["edge_val"] = val
    assert val, (
        "the version-keyed read returned nothing for an edge indexed "
        "under that release"
    )


@then("the edge is returned with the indexing status it was written with")
def engine_edge_status_rides(engine_ctx, ydb):
    wid = engine_ctx["edge_wid"]
    status = _get(ydb, "^entity", ("work", wid, "indexing_status"))
    assert status == engine_ctx["edge_val"], (
        f"edge value {engine_ctx['edge_val']!r} != the citation's indexing "
        f"status {status!r}: the status must ride the edge (the as-of gate "
        "reads it there)"
    )


@then("edges from every indexing source coexist under the same version")
def engine_sources_coexist(engine_ctx, ydb):
    # Single-release live caveat: coexistence of the pubmed, serial and
    # catline edges under ONE version proves the version-keyed keep
    # shape (nothing was killed when another source loaded); the day a
    # superseded release lands, this is the property that keeps both.
    release = engine_ctx["edge_ver"]

    def kind(key):
        if key.startswith("PMID_"):
            return "pubmed"
        if key.startswith("catline:"):
            return "catline"
        return "serial"    # ISSN-L keys and serline:<cid> local keys

    seen = {}
    for key in _walk(ydb, "^meshEdge", ()):
        k = kind(key)
        if k in seen:
            continue
        for dui in _walk(ydb, "^meshEdge", (key,)):
            found = False
            for ver in _walk(ydb, "^meshEdge", (key, dui)):
                if ver == release:
                    seen[k] = (key, dui)
                    found = True
                    break
            if found:
                break
        if len(seen) == 3:
            break
    missing = {"serial", "pubmed", "catline"} - set(seen)
    assert not missing, (
        f"indexing sources missing under release {release}: "
        f"{sorted(missing)} (found {seen!r}) - a source's history was not "
        "kept under its version"
    )


# --- Scenario: Engine: indexing populations never silently mix -----------

def _has_mesh_edge(ydb, wid):
    for _dui in _walk(ydb, "^meshEdge", (wid,)):
        return True
    return False


@given("indexed and never-indexed citation populations both exist in the corpus")
def engine_populations_exist(engine_ctx, ydb):
    indexed = never = None
    wid = ""
    scanned = 0
    while indexed is None or never is None:
        wid = _next(ydb, "^entity", ("work",), wid)
        if wid == "" or not wid.startswith("PMID_"):
            break
        scanned += 1
        if scanned > 2000:
            break
        status = _get(ydb, "^entity", ("work", wid, "indexing_status"))
        if status == "medline_indexed" and indexed is None and _has_mesh_edge(
                ydb, wid):
            indexed = wid
        elif status == "never_indexed" and never is None:
            never = wid
    if indexed is None or never is None:
        pytest.skip(
            "corpus lacks an indexed+never-indexed citation pair "
            "(run the MG load and the widen pass)"
        )
    engine_ctx.update(indexed=indexed, never=never)


@when("works are partitioned by mesh-edge presence and indexing status")
def engine_partition(engine_ctx, ydb):
    wid = engine_ctx["indexed"]
    status = _get(ydb, "^entity", ("work", wid, "indexing_status"))
    assert status == "medline_indexed", (
        f"the edge-bearing exemplar {wid} carries status {status!r}, not "
        "medline_indexed - the partition has no indexed population"
    )
    engine_ctx["indexed_status"] = status


@then("every edge-bearing citation's status value rides its edges")
def engine_status_rides_edges(engine_ctx, ydb):
    wid = engine_ctx["indexed"]
    status = engine_ctx["indexed_status"]
    mismatches = []
    for dui in _walk(ydb, "^meshEdge", (wid,)):
        for ver in _walk(ydb, "^meshEdge", (wid, dui)):
            if _get(ydb, "^meshEdge", (wid, dui, ver)) != status:
                mismatches.append((dui, ver))
    assert not mismatches, (
        f"{len(mismatches)} edges of {wid} do not carry the citation's "
        f"indexing status {status!r}: the gate cannot read the population "
        "off the edge"
    )


@then("never-indexed citations carry no mesh edges")
def engine_never_indexed_no_edges(engine_ctx, ydb):
    # Corpus-wide over the whole PubMed population, not a sample: a
    # never_indexed work with a mesh edge is the silent mix this
    # scenario forbids.
    checked = violators = 0
    wid = ""
    while True:
        wid = _next(ydb, "^entity", ("work",), wid)
        if wid == "" or not wid.startswith("PMID_"):
            break
        if _get(ydb, "^entity", ("work", wid, "indexing_status")
                ) != "never_indexed":
            continue
        checked += 1
        if _has_mesh_edge(ydb, wid):
            violators += 1
    assert checked > 0, "no never_indexed population found"
    assert violators == 0, (
        f"{violators} of {checked} never_indexed citations carry mesh "
        "edges: indexing populations mixed"
    )
