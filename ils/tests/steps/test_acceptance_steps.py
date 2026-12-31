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
#
# Route-bound twin of the engine succession scenario below: the Given
# finds a real serial through the engine ydb fixture, the When/Then
# fetch it the way a patron does - through the OPAC serial route.

@given("a serial changed title while its ISSN-L stayed stable")
def serial_with_succession(engine_ctx, ydb):
    # Finder mirroring the engine twin, narrowed to patron-fetchable
    # keys: the key must match the ISSN pattern (patrons type an ISSN,
    # never serline:<cid>). Self-succession edges are not title changes
    # (engine-twin lesson). Corpus fact after the serline load: FAIL,
    # not skip, when no such serial exists.
    issn = re.compile(r"^\d{4}-\d{3}[\dXx]$")
    found = None
    for pred in _walk(ydb, "^suc", ()):
        if not issn.match(pred):
            continue
        for seq in _walk(ydb, "^suc", (pred,)):
            val = _get(ydb, "^suc", (pred, seq)) or ""
            parts = val.split("~", 2)
            if len(parts) < 3 or parts[1] in ("", "unresolved"):
                continue
            if parts[1] == pred:
                continue  # self-succession is not a title change
            succ_title = _get(ydb, "^entity", ("serial", parts[1]))
            pred_title = _get(ydb, "^entity", ("serial", pred))
            if succ_title and pred_title:
                found = (pred, parts[1], parts[2], pred_title)
                break
        if found:
            break
    assert found, (
        "no ISSN-keyed serial with a resolved succession edge and a "
        "loaded counterpart title (corpus fact after the serline load)"
    )
    engine_ctx.update(pred=found[0], succ=found[1], edge_title=found[2],
                      pred_title=found[3])


@when("the serial is fetched by ISSN-L")
def serial_fetched_by_issn_l(engine_ctx):
    with _client_or_skip() as client:
        r = _route_or_skip(client, "/opac/serial/" + engine_ctx["pred"])
        assert r.status_code == 200, r.text
        engine_ctx["serial_body"] = r.json()


@then("one serial is returned with both titles in succession order")
def one_serial_both_titles(engine_ctx):
    body = engine_ctx["serial_body"]
    # One serial: fetched by ISSN-L, answered under the canonical key
    # (a direct hit - the fetch key IS the ISSN-L key, so no redirect
    # may rewrite it).
    assert body["key"] == engine_ctx["pred"]
    assert body["title"] == engine_ctx["pred_title"]
    # Both titles: the serial's own and the successor's (the edge's
    # counterpart title is the title change the succession records).
    assert engine_ctx["edge_title"] in body["titles"], (
        f"successor title missing from {body['titles']!r}"
    )
    # Succession order: numeric by seq (string order breaks past 9),
    # own title first.
    seqs = [int(s["seq"]) for s in body["succession"]]
    assert seqs == sorted(seqs), f"succession not in numeric order: {seqs}"
    assert body["titles"][0] == body["title"]


# --- Scenario: Conflicted ISSN-L surfaces every claimant ------------------
#
# The write side is ils/tools/issn_conflict_apply.py (anomaly-class
# shared-ISSN-L keys, diag_shared_l's adjudication): the Given walks
# the live serial keys for the first ^entity("serial", key, "conflict")
# subtree and SKIPS - never fails - while the apply tool has not run
# (the established skip-not-fail pattern; the scenario goes green at
# the conflict slice).

@given("a serial key carries explicit conflict evidence")
def serial_key_carries_conflict(engine_ctx, ydb):
    for key in _walk(ydb, "^entity", ("serial",)):
        if ydb.data("^entity", ("serial", key, "conflict")):
            engine_ctx["conflict_key"] = key
            return
    pytest.skip("no conflict evidence in globals "
                "(ils/tools/issn_conflict_apply.py not run yet)")


@when("the conflicted serial is fetched by its key")
def conflicted_serial_fetched_by_key(engine_ctx):
    if "conflict_key" not in engine_ctx:
        pytest.skip("no conflict key selected in the given step")
    with _client_or_skip() as client:
        r = _route_or_skip(
            client, "/opac/serial/" + engine_ctx["conflict_key"])
        assert r.status_code == 200, r.text
        engine_ctx["conflict_body"] = r.json()


@then("every distinct-title claimant of the key is listed in the answer")
def every_claimant_listed(engine_ctx):
    body = engine_ctx["conflict_body"]
    conflict = body.get("conflict", [])
    assert len(conflict) >= 2, (
        f"a conflicted key must list at least two claimants, got "
        f"{len(conflict)}"
    )
    titles = {c["title"] for c in conflict}
    assert len(titles) == len(conflict), (
        "claimant titles must be distinct (the anomaly class)"
    )
    # The served title is the entity value - the LAST claimant's title
    # by the loader's merge order - so it must be among the claimants:
    # the array explains the answer, the answer hides nothing.
    assert body["title"] in titles, (
        f"served title {body['title']!r} is not among the claimants"
    )


# --- Scenario: as-of MeSH version query is historically correct ------------
#
# Route-bound twin of the engine as-of scenario. The facet window is
# hard-capped at 1000, so the finder picks a PMID work whose dui has at
# most 1000 live edges: the edge cannot fall outside the window, so a
# RED here can only mean the route answered wrongly, never that the
# cap hid the truth.

@given("a citation was indexed under MeSH release 2026")
def citation_indexed_2026(engine_ctx, ydb, tnt):
    release = _get(ydb, "^load", ("mesh", "release"))
    if not release:
        pytest.skip("no MeSH release in force (run the MeSH load first)")
    assert release == "2026", (
        f"release in force is {release!r}; the scenario is release-2026 "
        "(amend the feature text when a refresh slice loads a new one)"
    )
    edge = None
    scanned = 0
    for wid in _walk(ydb, "^meshEdge", ()):
        if not wid.startswith("PMID_"):
            continue
        for dui in _walk(ydb, "^meshEdge", (wid,)):
            scanned += 1
            if scanned >= 500:
                break
            for ver in _walk(ydb, "^meshEdge", (wid, dui)):
                if ver != release:
                    continue
                rows = tnt.select("mesh_edge", (dui,), index="dui_version",
                                  limit=1001)
                # item-13: the facet counts descriptor rows only
                # (qual ""); qualifier rows are per-heading refinements
                rows = [t for t in rows if t[3] == ""]
                if len(rows) > 1000:
                    continue  # cap could hide the edge: not a facet proof
                edge = (wid, dui, ver)
                break
            if edge or scanned >= 500:
                break
        if edge or scanned >= 500:
            break
    assert edge, (
        "no PubMed mesh edge on a dui with at most 1000 live rows "
        "(corpus fact after the PubMed load)"
    )
    wid, dui, ver = edge
    engine_ctx.update(edge_wid=wid, edge_dui=dui, edge_ver=ver,
                      edge_status=_get(ydb, "^meshEdge", (wid, dui, ver)))


@when("the facet is queried as-of release 2026")
def facet_queried_as_of_2026(engine_ctx):
    with _client_or_skip() as client:
        r = _route_or_skip(client, "/opac/facet/" + engine_ctx["edge_dui"],
                           {"version": "2026"})
        assert r.status_code == 200, r.text
        engine_ctx["facet_body"] = r.json()


@then("the 2026 edge is returned")
def edge_2026_returned(engine_ctx):
    body = engine_ctx["facet_body"]
    assert body["version"] == "2026"
    hits = [r for r in body["results"]
            if r["work_id"] == engine_ctx["edge_wid"]]
    assert hits, (
        f"the 2026 edge of {engine_ctx['edge_wid']} is missing from the "
        f"facet answer for {engine_ctx['edge_dui']}"
    )
    assert hits[0]["status"] == engine_ctx["edge_status"], (
        "the returned edge does not carry the indexing status it was "
        "written with"
    )


@then("superseded edges are kept, not deleted")
def superseded_edges_kept(engine_ctx):
    # Single-release caveat (mirrors the engine twin): no superseded
    # release exists yet, so the keep property is proven through the
    # structure that will hold it - the version-keyed PK. A query
    # as-of a version that was never loaded answers an empty window
    # cleanly (200, results []): not a 5xx, and not a dump of the
    # current release's edges.
    with _client_or_skip() as client:
        r = _route_or_skip(client, "/opac/facet/" + engine_ctx["edge_dui"],
                           {"version": "1999"})
        assert r.status_code == 200, r.text
        assert r.json()["results"] == [], (
            "a never-loaded version answered edges: the as-of gate is "
            "not version-keyed"
        )


# --- Scenario: indexing populations never silently mix --------------------
#
# Decision (serving slice, Dec 1 2026): the facet default is the
# INDEXED allowlist (medline_indexed + catalog_indexed), fail-closed.
# With catalog works live, a medline-only default would hide
# catalog_indexed; never-mix is the property, visible statuses keep it
# honest - which is why the feature's Then was amended from
# "medline_indexed population" to "the indexed population" plus the
# status-visibility line. The never-indexed side of the Given holds by
# construction: never_indexed works carry NO mesh edges (E4 live fact,
# proven corpus-wide by the engine population scenario below), so no
# facet can ever match them - the mixing risk the route gate must
# actually police is medline vs catalog, and the finder picks a dui
# whose live edges span both, inside the 1000-row window.
#
# Dec 31 2026 amendment (PI ruling, the window-drift finding): the
# BOTH-populations assertion lives at the ?status= population level,
# never the 20-work display window - the window is the ruled display
# set and legitimately drifts with the corpus; the population queries
# are the stable view.

@given("indexed and never-indexed citations both match a facet")
def mixed_population_fixture(engine_ctx, ydb, tnt):
    release = _get(ydb, "^load", ("mesh", "release"))
    if not release:
        pytest.skip("no MeSH release in force (run the MeSH load first)")
    found = None
    scanned = 0
    for wid in _walk(ydb, "^meshEdge", ()):
        # Serial-keyed nodes (ISSN digits) sort BEFORE PMID_ nodes in
        # $ORDER: skip them, never break - only a find stops the walk.
        if not wid.startswith("PMID_"):
            continue
        for dui in _walk(ydb, "^meshEdge", (wid,)):
            scanned += 1
            if scanned >= 500:
                break
            rows = tnt.select("mesh_edge", (dui,), index="dui_version",
                              limit=1001)
            # item-13: descriptor rows only (qual ""); status is index 4
            rows = [t for t in rows if t[3] == ""]
            if len(rows) > 1000:
                continue
            statuses = {t[4] for t in rows}
            if {"medline_indexed", "catalog_indexed"} <= statuses:
                found = dui
                break
        if found or scanned >= 500:
            break
    assert found, (
        "no dui with both medline_indexed and catalog_indexed edges "
        "inside the 1000-row window (corpus fact after the MARC load)"
    )
    engine_ctx["mix_dui"] = found


@when("the facet is queried without an explicit status flag")
def facet_queried_without_flag(engine_ctx):
    with _client_or_skip() as client:
        r = _route_or_skip(client, "/opac/facet/" + engine_ctx["mix_dui"])
        assert r.status_code == 200, r.text
        engine_ctx["mix_body"] = r.json()


@then("only the indexed population is returned")
def only_indexed_population(engine_ctx):
    body = engine_ctx["mix_body"]
    assert body["status_filter"] == "default-indexed"
    # No-leak on the display window: every visible status stays inside
    # the INDEXED allowlist (a silently mixed default would leak a
    # non-indexed status here).
    statuses = {r["status"] for r in body["results"]}
    assert statuses <= {"medline_indexed", "catalog_indexed"}, (
        f"facet default returned {sorted(statuses)!r}; a non-indexed "
        "status leaked through the default gate"
    )
    # BOTH-POPULATIONS property (PI RULING Dec 31 2026): assert on
    # the ?status= POPULATIONS, never the display window. The window
    # is the ruled 20-work year_desc DISPLAY set, and the corpus
    # legitimately moves catalog works out of a given facet's
    # newest-20 (found live Dec 31 2026: the finder's facet had both
    # populations live set-wide, but its window had drifted to
    # medline-only - set-level liveness, not window visibility, is
    # what the default must not silently drop). The explicit status
    # queries are the population view: each must answer its own
    # population, nonempty, and only it.
    with _client_or_skip() as client:
        for cls in ("medline_indexed", "catalog_indexed"):
            r = _route_or_skip(
                client, "/opac/facet/" + engine_ctx["mix_dui"],
                {"status": cls})
            assert r.status_code == 200, r.text
            got = {x["status"] for x in r.json()["results"]}
            assert r.json()["results"] and got == {cls}, (
                f"status={cls} answered {sorted(got)!r} "
                f"(n={len(r.json()['results'])}); the indexed "
                "population is not what the gate returned"
            )


@then("every result carries its indexing status")
def every_result_carries_status(engine_ctx):
    body = engine_ctx["mix_body"]
    for r in body["results"]:
        assert r["status"] in ("medline_indexed", "catalog_indexed"), (
            f"result {r!r} carries no honest indexing status"
        )
    # Explicit narrowing holds on the same facet the other way too:
    # medline-only answers medline only (and never_indexed can never
    # surface - it has no edges to answer with).
    with _client_or_skip() as client:
        r = _route_or_skip(client, "/opac/facet/" + engine_ctx["mix_dui"],
                           {"status": "medline_indexed"})
        assert r.status_code == 200, r.text
        got = {x["status"] for x in r.json()["results"]}
        assert got == {"medline_indexed"} and r.json()["results"], (
            f"status=medline_indexed answered {sorted(got)!r}; the "
            "populations mixed under an explicit flag"
        )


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
    # LIVE FINDING (Dec 1 2026, full-corpus diagnostic ils/tools/
    # diag_join_split.py): 3,884 of 32,444 ^issn redirect sources are
    # ALSO loaded serial keys - that is legitimate succession shape
    # (a successor record carries the predecessor's ISSN as an 022
    # variant while the predecessor's own record stays keyed by it,
    # e.g. 0032-5821 "Le Poumon et le coeur." -> 0761-8417), so a form
    # CAN carry two identities in global state and the join resolved
    # colliding forms file-order-dependently (issn_map first-writer vs
    # persistent ^issn last-writer; 156 joins are not recoverable from
    # today's globals). The resolution policy LANDED at the linking
    # slice (Dec 2 2026): direct key > redirect, globals-only - the
    # re-derivation assert below is the strengthening that policy
    # made possible. The honest never-split property, provable from
    # the join decisions themselves: ONE EVIDENCE FORM NEVER PRODUCED
    # TWO JOIN DECISIONS - all works sharing an issn_linking form
    # joined to the same serial, and all linking-less works sharing a
    # raw form joined to the same serial.
    joined = engine_ctx["joined"]
    by_linking = {}
    by_raw = {}
    conflicts = []
    for wid, serial in joined.items():
        linking = _get(ydb, "^entity", ("work", wid, "issn_linking"))
        raw = _get(ydb, "^entity", ("work", wid, "raw_issn"))
        if linking:
            if by_linking.setdefault(linking, serial) != serial:
                conflicts.append(("linking", linking, by_linking[linking], serial))
        elif raw:
            for form in raw.split(","):
                if by_raw.setdefault(form.strip(), serial) != serial:
                    conflicts.append(("raw", form, by_raw[form.strip()], serial))
    assert not conflicts, (
        f"{len(conflicts)} ISSN evidence forms joined citations to two "
        f"different serials (the join split them): {conflicts[:5]!r}"
    )


_ISSN_RE = re.compile(r"^\d{4}-?\d{3}[\dX]$")  # the loader's norm shape


def _resolve_policy(ydb, form):
    """THE ISSN-form resolution policy (linking slice, Dec 2 2026):
    direct serial-key existence first, then the ^issn redirect -
    the same priority marc_loader.resolve_issn_form applies and the
    OPAC serial route serves. Norm first (PubMed raw_issn evidence
    can be non-canonical)."""
    v = (form or "").strip().upper()
    if not v or not _ISSN_RE.match(v):
        return None
    if _get(ydb, "^entity", ("serial", v)) is not None:
        return v
    return _get(ydb, "^issn", (v,))


@then("every joined citation's serial is re-derivable from the persistent globals")
def engine_join_reproducible(engine_ctx, ydb):
    # The linking-slice strengthening (Dec 2 2026): the join pass reads
    # the persistent globals alone under ONE policy, so every stored
    # serial attribute must re-derive from today's globals - direct
    # serial key first, then the ^issn redirect. The file-order
    # dependence of the first join (1,252 direct-first-only / 1,565
    # join-order-only / 156 unrecoverable classes over 21,019 joined
    # works, ils/tools/diag_join_split.py) is closed by this assert.
    # Full corpus, never a sample.
    mismatches = []
    for wid, serial in engine_ctx["joined"].items():
        linking = _get(ydb, "^entity", ("work", wid, "issn_linking"))
        raw = _get(ydb, "^entity", ("work", wid, "raw_issn"))
        key = None
        if linking:
            key = _resolve_policy(ydb, linking)
        if key is None and raw:
            for form in raw.split(","):
                key = _resolve_policy(ydb, form)
                if key is not None:
                    break
        if key != serial:
            mismatches.append((wid, serial, key))
            if len(mismatches) >= 5:
                break
    assert not mismatches, (
        f"{len(mismatches)} joined citations whose stored serial is "
        f"not re-derivable from the globals under the policy (direct "
        f"key > redirect): {mismatches!r}"
    )


@then("every joined citation names a loaded serial")
def engine_joined_names_loaded(engine_ctx, ydb):
    # Every join target must be a real serial in the catalog (live
    # verified: dangling = 0 over all 21,019 joined works; local-key
    # targets like serline:<cid> count, they are loaded serials).
    joined = engine_ctx["joined"]
    dangling = []
    for wid, serial in joined.items():
        if _get(ydb, "^entity", ("serial", serial)) is None:
            dangling.append((wid, serial))
        if len(dangling) >= 5:
            break
    assert not dangling, (
        f"joined citations pointing at unloaded serial identities: {dangling!r}"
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


# --- Scenario: Qualifier facet narrows to the works carrying the refinement
#
# Queue item 5 (Dec 3 2026): the ?qual=<QUI> filter on the facet route.
# The Given mirrors the as-of finder one level deeper - a depth-4 qual
# leaf on a dui whose descriptor rows fit the result window (the cap
# could otherwise hide the truth, the as-of scenario's lesson) - and
# the Then verifies EVERY returned work carries the leaf in the
# engine, so the scenario proves narrowing, never widening.

@given("a work carries a qualifier refinement under MeSH release 2026")
def work_with_qual_refinement(engine_ctx, ydb, tnt):
    release = _get(ydb, "^load", ("mesh", "release"))
    if not release:
        pytest.skip("no MeSH release in force (run the MeSH load first)")
    edge = None
    scanned = 0
    for wid in _walk(ydb, "^meshEdge", ()):
        for dui in _walk(ydb, "^meshEdge", (wid,)):
            scanned += 1
            if scanned >= 500:
                break
            for ver in _walk(ydb, "^meshEdge", (wid, dui)):
                if ver != release:
                    continue
                for qui in _walk(ydb, "^meshEdge", (wid, dui, ver)):
                    rows = tnt.select("mesh_edge", (dui,), index="dui_version",
                                      limit=1001)
                    # item-13: the facet counts descriptor rows only
                    rows = [t for t in rows if t[3] == ""]
                    if len(rows) > 1000:
                        continue  # cap could hide the edge
                    edge = (wid, dui, ver, qui)
                    break
                if edge:
                    break
            if edge or scanned >= 500:
                break
        if edge or scanned >= 500:
            break
    if not edge:
        pytest.skip(
            "no qualifier leaf on a dui within the result window "
            "(run the MARC/PubMed loads first)"
        )
    wid, dui, ver, qui = edge
    engine_ctx.update(qual_wid=wid, qual_dui=dui, qual_ver=ver, qual_qui=qui)


@when("the facet is queried with that qualifier filter")
def facet_queried_with_qual(engine_ctx):
    with _client_or_skip() as client:
        r = _route_or_skip(
            client, "/opac/facet/" + engine_ctx["qual_dui"],
            {"version": engine_ctx["qual_ver"],
             "qual": engine_ctx["qual_qui"], "status": "all"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["qual_filter"] == engine_ctx["qual_qui"], (
            "the facet answer must echo the qualifier filter it applied"
        )
        engine_ctx["qual_body"] = body


@then("only works carrying the refinement at that version are returned")
def qual_results_all_carry_leaf(engine_ctx, ydb):
    body = engine_ctx["qual_body"]
    # the finder guaranteed the dui fits the window, so the filtered
    # answer is uncapped: EVERY result must carry the leaf in the
    # engine - the filter narrows, never widens, never fabricates
    for r_ in body["results"]:
        leaf = _get(ydb, "^meshEdge",
                    (r_["work_id"], engine_ctx["qual_dui"],
                     engine_ctx["qual_ver"], engine_ctx["qual_qui"]))
        assert leaf is not None, (
            f"work {r_['work_id']} surfaced without the "
            f"{engine_ctx['qual_qui']} leaf - the filter widened"
        )
    hits = [r_ for r_ in body["results"]
            if r_["work_id"] == engine_ctx["qual_wid"]]
    assert hits, (
        f"the found work {engine_ctx['qual_wid']} is missing from the "
        f"filtered facet answer for {engine_ctx['qual_dui']}"
    )


@when("the facet is queried with a malformed qualifier")
def facet_queried_malformed_qual(engine_ctx):
    with _client_or_skip() as client:
        r = _route_or_skip(
            client, "/opac/facet/" + engine_ctx["qual_dui"],
            {"qual": "methods"})
        assert r.status_code == 400, (
            f"a malformed qualifier must be a 400, got {r.status_code}: "
            f"{r.text!r}"
        )
        assert r.json() == {"error": "bad qualifier"}, (
            "the 400 must name the bad qualifier, never a generic error"
        )


@then("the request is rejected as a bad qualifier")
def malformed_qual_rejected(engine_ctx):
    # the When already asserted the 400 + the named error (the route
    # rejects before any engine work); this step exists so the scenario
    # reads as the contract: malformed qualifier never returns rows
    assert engine_ctx.get("qual_body") is None


# --- Scenario: tree browse answers the hierarchy as-of a version -------
#
# Queue item 7, the conflict-scenario pattern: the Given walks the LIVE
# globals for the first descriptor carrying tree evidence (skip, never
# fail, until the tree slice's loader run has happened), the When and
# Then read the answer the way a patron does - through the route.

@given("a loaded descriptor carries a tree number under the release in force")
def descriptor_carries_tree(engine_ctx, ydb):
    release = _get(ydb, "^load", ("mesh", "release"))
    if not release:
        pytest.skip("no MeSH release in force (run the MeSH load first)")
    for dui in _walk(ydb, "^entity", ("mesh",)):
        if not ydb.data("^entity", ("mesh", dui, "tree")):
            continue
        for tnum in _walk(ydb, "^entity", ("mesh", dui, "tree")):
            engine_ctx.update(tree_dui=dui, tree_tnum=tnum,
                              tree_ver=release)
            return
    pytest.skip("no tree evidence in globals (the tree slice load "
                "has not run)")


@when("the tree is browsed at that tree number")
def tree_browsed_at_tnum(engine_ctx):
    if "tree_tnum" not in engine_ctx:
        pytest.skip("no tree number selected in the given step")
    with _client_or_skip() as client:
        r = _route_or_skip(
            client, "/opac/tree/" + engine_ctx["tree_tnum"],
            {"version": engine_ctx["tree_ver"]})
        assert r.status_code == 200, r.text
        engine_ctx["tree_body"] = r.json()


@then("the descriptor is in the subtree answer at that version")
def descriptor_in_subtree_answer(engine_ctx):
    body = engine_ctx["tree_body"]
    assert body["root"] == engine_ctx["tree_tnum"]
    assert body["version"] == engine_ctx["tree_ver"], (
        "the subtree answer must be as-of the requested version, "
        f"got {body['version']!r}"
    )
    hits = [r_ for r_ in body["results"]
            if r_["dui"] == engine_ctx["tree_dui"]]
    assert hits, (
        f"descriptor {engine_ctx['tree_dui']} missing from its own "
        f"subtree answer at {engine_ctx['tree_tnum']}"
    )
    # every surfaced row is the root or a dot-boundary descendant,
    # as-of the requested version only
    for r_ in body["results"]:
        assert r_["tree_no"] == engine_ctx["tree_tnum"] or \
            r_["tree_no"].startswith(engine_ctx["tree_tnum"] + "."), (
                f"row {r_!r} is outside the subtree "
                f"{engine_ctx['tree_tnum']!r}"
            )


# --- Scenario: contested raw form lists both claimants on the redirect ---
#
# Queue item 6, the conflict-scenario pattern: the Given walks the LIVE
# globals for the first raw form carrying form-conflict evidence in the
# NEW "issn" evidence family (skip, never fail, until the apply tool has
# run), the When fetches BY THE FORM (the redirect path - the collision
# is the form's, so a direct-key fetch would never see it), the Then
# asserts the answer lists every claimant with the served serial among
# them.

@given("a raw ISSN form carries explicit form-conflict evidence")
def raw_form_carries_form_conflict(engine_ctx, ydb):
    for form in _walk(ydb, "^entity", ("issn",)):
        if not ydb.data("^entity", ("issn", form, "conflict")):
            continue
        # LIVE FACT (Dec 4 2026, first ils-suite8 run): a contested
        # form can ALSO be a serial key (the first evidence form,
        # 0001-0944, is the ISSN-L of a third serial): the route
        # answers the DIRECT hit on the key-owner serial first and
        # never consults ^issn, so redirect-path evidence never
        # surfaces for that class. The recorded scope is the
        # REDIRECT path (the scenario's own title), so the walk
        # skips the direct-hit class; the census names it and it is
        # the recorded residue on the queue item.
        if ydb.data("^entity", ("serial", form)):
            continue
        engine_ctx["form_conflict_form"] = form
        return
    pytest.skip("no redirect-path form-conflict evidence in globals "
                "(ils/tools/issn_form_conflict_apply.py not run yet)")


@when("the serial is fetched by that raw form")
def serial_fetched_by_form(engine_ctx):
    if "form_conflict_form" not in engine_ctx:
        pytest.skip("no form selected in the given step")
    with _client_or_skip() as client:
        r = _route_or_skip(
            client, "/opac/serial/" + engine_ctx["form_conflict_form"])
        assert r.status_code == 200, r.text
        body = r.json()
        # the scenario is the REDIRECT-path property: prove the fetch
        # actually resolved through ^issn (a key equal to the form
        # would mean a direct hit, excluded by the given step)
        assert body["key"] != engine_ctx["form_conflict_form"], (
            "the fetch resolved as a direct hit (the form is a serial "
            "key); the scenario is the redirect-path property"
        )
        engine_ctx["form_conflict_body"] = body


@then("every claimant of the form is listed in the answer")
def every_form_claimant_listed(engine_ctx):
    body = engine_ctx["form_conflict_body"]
    fconf = body.get("form_conflict", [])
    assert len(fconf) >= 2, (
        f"a contested form must list at least two claimants, got "
        f"{len(fconf)}"
    )
    targets = {c["target"] for c in fconf}
    assert len(targets) == len(fconf), (
        "the anomaly class means distinct serial targets, one per "
        "claimant"
    )


@then("the served serial is among the listed claimants")
def served_serial_among_claimants(engine_ctx):
    body = engine_ctx["form_conflict_body"]
    targets = {c["target"] for c in body.get("form_conflict", [])}
    assert body["key"] in targets, (
        f"served key {body['key']!r} is not among the listed claimants "
        f"{sorted(targets)!r} - the array must explain the answer"
    )
