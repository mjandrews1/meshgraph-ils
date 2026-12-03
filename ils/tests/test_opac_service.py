"""Engine-free serving-layer tests (serving slice, item 9).

Spins ils/opac/serve.py on an ephemeral port against a STUB space layer
(no Tarantool, no YottaDB), so these run in every suite run on any
machine. The stub mimics the binding facts that bit us live (tarantool
1.3.0): responses are Sequence-without-__eq__ objects whose rows are
LISTS, so serve.py must normalize with list()/tuple() before comparing.

Bites this file must land (verified by rehearsal against deliberately
buggy serve variants): a cap that leaks row 1001, a medline-only default
population (catalog works must stay visible), string-sorted succession
seqs, unresolved succession edges leaking to patrons, and a missing 403
on a known-but-not-staff token.
"""
import collections.abc
import http.client
import importlib
import json
import os
import sys
import threading

import pytest

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
OPAC_PATH = os.path.join(REPO_ROOT, "ils", "opac")


class Seq(collections.abc.Sequence):
    """Client-response shape: iterable Sequence, NO __eq__, rows as
    plain lists (binding fact: `tnt.select(...) == []` is always
    False, so the service must list()/tuple() normalize)."""

    def __init__(self, rows):
        self._rows = [list(r) for r in rows]

    def __len__(self):
        return len(self._rows)

    def __getitem__(self, i):
        return self._rows[i]

    def __iter__(self):
        return iter(self._rows)


class StubDB:
    """Space layer with the tree-index semantics serve.py relies on:
    EQ with a partial key on a TREE index is a prefix match. The
    dui_version secondary index matches on FIELDS 2-3 of the tuple, so
    the stub models index part offsets, not just leading fields."""

    # (space, index) -> 0-based first part position of that index.
    INDEX_PARTS = {("mesh_edge", "dui_version"): 1}

    def __init__(self, spaces):
        self.spaces = spaces

    def select(self, space, key, index=0):
        rows = self.spaces.get(space, [])
        width = len(key)
        off = self.INDEX_PARTS.get((space, index), 0)
        out = []
        for r in rows:
            if tuple(r[off:off + width]) == tuple(key):
                out.append(list(r))
        return Seq(out)

    def eval(self, text):
        # "return box.space.<name>:count()" only (serve allowlists the
        # space name, so the shape is fixed here too). A scalar eval
        # answers the value itself as the one row (live fact: eval that
        # returns a Lua table prints double-bracketed), so unlike
        # select rows this is not list-wrapped.
        name = text.split("box.space.")[1].split(":count()")[0]
        return [len(self.spaces.get(name, []))]


def _stub_data():
    return {
        "mesh_desc": [
            ("D009157", "2026", "Morphine"),
            ("D000001", "2026", "Calcimycin"),
            ("D000002", "2025", "Old Descriptor"),
            ("D000002", "2026", "Versioned Descriptor"),
        ],
        "mesh_edge": [
            # D000001: medline + catalog (the live mixing risk) and a
            # synthetic never_indexed row for the fail-closed gate.
            # Item-13 7-field shape: qual "" is a descriptor row; the
            # Q000000981 rows are qualifier refinements that must NEVER
            # surface as facet results (one row per work per dui).
            ("w1", "D000001", "2026", "", "medline_indexed", "", ""),
            ("w1", "D000001", "2026", "Q000000981",
             "medline_indexed", "major", ""),
            ("w2", "D000001", "2026", "", "catalog_indexed", "", ""),
            ("w3", "D000001", "2026", "", "never_indexed", "", ""),
            # D000001 in an older version: default must pick 2026.
            ("w1", "D000001", "2025", "", "medline_indexed", "", ""),
            # ?qual= (queue item 5): w2 carries methods at the default
            # version 2026; w1 carries methods ONLY at 2025 (the
            # version-scoping bite: a qual leaf must not leak across
            # versions).
            ("w2", "D000001", "2026", "Q000379",
             "catalog_indexed", "minor", ""),
            ("w1", "D000001", "2025", "Q000379",
             "medline_indexed", "minor", ""),
            # Cap: 1001 descriptor rows on DCAP (row 1001 must never
            # surface), plus a qualifier row that must not consume the
            # cap either (the facet filters qual != "" first).
            ("w4", "D000002", "2026", "", "medline_indexed", "", ""),
        ]
        + [("w%04d" % i, "DCAP", "2026", "", "medline_indexed", "", "")
           for i in range(1001)]
        + [("w0001", "DCAP", "2026", "Q000379", "medline_indexed", "minor", "")],
        "citation": [
            ("w1", "Title One", "2026", "medline_indexed", ""),
            ("w2", "Title Two", "", "catalog_indexed", ""),
        ],
        "serial": [
            ("1234-5678", "Journal of Tests"),
            ("8765-4321", "Other Serial"),
            ("9999-0001", "Third Serial"),
        ],
        # Raw ISSN form -> canonical serial key.
        "issn_redirect": [
            ("0001-0001", "1234-5678"),
            ("0002-0002", "9999-0001"),
            # Raw form onto the CONFLICTED key: the conflict must ride
            # the redirect path too, not just a direct hit.
            ("0003-0003", "8765-4321"),
        ],
        "succession": [
            # Numeric order after hiding: 1 (Other), 2 (Third), 10 (Late).
            # String order would be 1, 10, 2 - the bite.
            ("1234-5678", "1", "absorbedby", "8765-4321", "Other Serial"),
            ("1234-5678", "10", "absorbedby", "9999-0001", "Late Serial"),
            ("1234-5678", "2", "mergedinto", "9999-0001", "Third Serial"),
            ("1234-5678", "3", "splitinto", "unresolved", "Never Shown"),
        ],
        # Explicit conflict evidence (anomaly-class shared-ISSN-L):
        # two DISTINCT-title claimants share the 8765-4321 key. The
        # serial route must list BOTH, cid-sorted - never silently
        # serve one behind the last-writer title.
        "issn_conflict": [
            ("8765-4321", "9900002", "Psychological Review"),
            ("8765-4321", "9900001", "Journal of Comparative Psychology"),
        ],
    }


@pytest.fixture
def serve_mod():
    sys.path.insert(0, OPAC_PATH)
    mod = importlib.import_module("serve")
    return mod


@pytest.fixture
def base_url(serve_mod):
    """Ephemeral-port HTTP server around serve.Handler, one fresh stub
    per test (Handler reads serve_mod.DB at request time, so swapping
    the stub per test is the seam)."""
    from http.server import ThreadingHTTPServer

    serve_mod.DB = StubDB(_stub_data())
    serve_mod.STAFF_TOKENS = {
        "stafftok": "staff",
        "rotok": "readonly",
    }
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve_mod.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield "127.0.0.1", port
    httpd.shutdown()
    httpd.server_close()
    serve_mod.DB = None


def _get(base_url, path, auth=None, method="GET"):
    host, port = base_url
    c = http.client.HTTPConnection(host, port, timeout=10)
    headers = {}
    if auth is not None:
        headers["Authorization"] = auth
    c.request(method, path, headers=headers)
    r = c.getresponse()
    body = r.read()
    allow = r.getheader("Allow")
    c.close()
    return r.status, body, allow


def _jget(base_url, path, auth=None, method="GET"):
    status, body, allow = _get(base_url, path, auth, method)
    return status, json.loads(body), allow


def test_browse_descriptor_and_absent_dui(base_url):
    status, obj, _ = _jget(base_url, "/opac/mesh/D009157")
    assert status == 200
    assert obj["version"] == "2026"
    assert obj["results"] == [
        {"dui": "D009157", "version": "2026", "term": "Morphine"}
    ]
    # Absent DUI: empty results, never 5xx.
    status, obj, _ = _jget(base_url, "/opac/mesh/D999999")
    assert status == 200
    assert obj["results"] == []
    assert obj["version"] == ""


def test_browse_version_default_is_latest_loaded(base_url):
    status, obj, _ = _jget(base_url, "/opac/mesh/D000002")
    assert status == 200
    assert obj["version"] == "2026"
    assert obj["results"][0]["term"] == "Versioned Descriptor"
    # Explicit old version answers that version only.
    status, obj, _ = _jget(base_url, "/opac/mesh/D000002?version=2025")
    assert status == 200
    assert obj["version"] == "2025"
    assert obj["results"][0]["term"] == "Old Descriptor"


def test_facet_default_population_is_indexed_fail_closed(base_url):
    status, obj, _ = _jget(base_url, "/opac/facet/D000001")
    assert status == 200
    assert obj["version"] == "2026"
    assert obj["status_filter"] == "default-indexed"
    got = {(r["work_id"], r["status"]) for r in obj["results"]}
    # Both indexed populations stay visible; never_indexed never leaks.
    assert got == {("w1", "medline_indexed"), ("w2", "catalog_indexed")}
    # Explicit narrowing and widening.
    _, obj, _ = _jget(base_url, "/opac/facet/D000001?status=medline_indexed")
    assert {r["status"] for r in obj["results"]} == {"medline_indexed"}
    assert obj["status_filter"] == "medline_indexed"
    _, obj, _ = _jget(base_url, "/opac/facet/D000001?status=all")
    # Still 3: the w1 Q000000981 qualifier row must never surface as a
    # facet result (one row per work per dui, descriptor rows only).
    assert len(obj["results"]) == 3
    # Unknown status fails closed (empty, never a silent widen).
    _, obj, _ = _jget(base_url, "/opac/facet/D000001?status=bogus")
    assert obj["results"] == []
    assert obj["status_filter"] == "bogus"


def test_facet_version_default_and_explicit(base_url):
    _, obj, _ = _jget(base_url, "/opac/facet/D000001")
    assert obj["version"] == "2026"  # latest loaded, not 2025
    _, obj, _ = _jget(base_url, "/opac/facet/D000001?version=2025")
    assert obj["version"] == "2025"
    assert {r["work_id"] for r in obj["results"]} == {"w1"}


def test_result_window_hard_capped(base_url):
    status, obj, _ = _jget(base_url, "/opac/facet/DCAP")
    assert status == 200
    assert len(obj["results"]) == 1000


def test_serial_direct_hit(base_url):
    status, obj, _ = _jget(base_url, "/opac/serial/1234-5678")
    assert status == 200
    assert obj["key"] == "1234-5678"
    assert obj["title"] == "Journal of Tests"
    assert [s["seq"] for s in obj["succession"]] == ["1", "2", "10"]
    assert obj["titles"] == [
        "Journal of Tests", "Other Serial", "Third Serial", "Late Serial",
    ]


def test_serial_issn_redirect_resolves_canonical_key(base_url):
    status, obj, _ = _jget(base_url, "/opac/serial/0001-0001")
    assert status == 200
    assert obj["key"] == "1234-5678"  # canonical, not the raw form
    assert obj["title"] == "Journal of Tests"


def test_serial_unknown_404(base_url):
    status, obj, _ = _jget(base_url, "/opac/serial/0000-0000")
    assert status == 404
    assert obj["error"] == "serial not found"


def test_serial_conflict_surfaces_all_claimants(base_url):
    """A conflicted key lists EVERY distinct-title claimant, cid-sorted;
    the served title (the last-writer entity value) stays, and every
    claimant is visible so none is hidden behind it."""
    status, obj, _ = _jget(base_url, "/opac/serial/8765-4321")
    assert status == 200
    assert obj["key"] == "8765-4321"
    assert obj["title"] == "Other Serial"  # the entity value, unchanged
    conflict = obj["conflict"]
    assert [c["cid"] for c in conflict] == ["9900001", "9900002"]
    titles = [c["title"] for c in conflict]
    assert titles == ["Journal of Comparative Psychology",
                      "Psychological Review"]


def test_serial_conflict_via_redirect(base_url):
    """A raw-form fetch resolving to a conflicted key surfaces the
    conflict too: ambiguity rides the canonical key, never the
    resolution path."""
    status, obj, _ = _jget(base_url, "/opac/serial/0003-0003")
    assert status == 200
    assert obj["key"] == "8765-4321"  # resolved through issn_redirect
    assert len(obj["conflict"]) == 2


def test_serial_unconflicted_has_no_conflict_key(base_url):
    """Clean keys keep the EXACT response shape patrons see today:
    the conflict key appears only when evidence exists."""
    status, obj, _ = _jget(base_url, "/opac/serial/1234-5678")
    assert status == 200
    assert "conflict" not in obj


def test_staff_space_issn_conflict_count(base_url):
    """The new space joins the staff-count allowlist (KNOWN_SPACES)."""
    status, obj, _ = _jget(base_url, "/staff/space/issn_conflict/count",
                          auth="Bearer stafftok")
    assert (status, obj) == (200, {"space": "issn_conflict", "count": 2})


def test_staff_auth_ladder(base_url):
    # 401: no token, then an unknown token.
    status, obj, _ = _jget(base_url, "/staff/space/citation/count")
    assert (status, obj) == (401, {"error": "unauthorized"})
    status, _, _ = _jget(base_url, "/staff/space/citation/count",
                         auth="Bearer nosuchtoken")
    assert status == 401
    # 403: known token of a non-staff class.
    status, obj, _ = _jget(base_url, "/staff/space/citation/count",
                          auth="Bearer rotok")
    assert (status, obj) == (403, {"error": "forbidden"})
    # 200: staff token.
    status, obj, _ = _jget(base_url, "/staff/space/citation/count",
                           auth="Bearer stafftok")
    assert (status, obj) == (200, {"space": "citation", "count": 2})
    # 404: unknown space name, even with a staff token.
    status, obj, _ = _jget(base_url, "/staff/space/nope/count",
                           auth="Bearer stafftok")
    assert (status, obj) == (404, {"error": "unknown space"})


def test_unknown_path_404_and_non_get_405(base_url):
    status, obj, _ = _jget(base_url, "/opac/nope/D000001")
    assert (status, obj) == (404, {"error": "not found"})
    status, obj, _ = _jget(base_url, "/staff/space/citation")
    assert status == 404
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        status, _, allow = _jget(base_url, "/opac/mesh/D009157",
                                 method=method)
        assert status == 405, method
        assert allow == "GET"


def test_facet_qual_filter_narrows_to_refinement_works(base_url):
    """Queue item 5: ?qual=<QUI> keeps the one-row-per-work facet shape
    but narrows it to works carrying that depth-4 leaf at the SAME
    resolved version. The descriptor row still surfaces (its own
    status), the qualifier row's own status never does, and a leaf
    from another version never leaks."""
    # w1 carries Q000000981 at 2026; w2 does not -> only w1, with the
    # descriptor row's status.
    status, obj, _ = _jget(base_url, "/opac/facet/D000001?qual=Q000000981")
    assert status == 200
    assert obj["qual_filter"] == "Q000000981"
    assert obj["version"] == "2026"
    assert {(r["work_id"], r["status"]) for r in obj["results"]} == \
        {("w1", "medline_indexed")}
    # w2 carries Q000379 at 2026; w1's Q000379 leaf is at 2025 and must
    # not leak across versions (the version-scoping bite).
    _, obj, _ = _jget(base_url, "/opac/facet/D000001?qual=Q000379")
    assert {(r["work_id"], r["status"]) for r in obj["results"]} == \
        {("w2", "catalog_indexed")}
    # composes with status: medline-only narrows w2 away entirely.
    _, obj, _ = _jget(
        base_url, "/opac/facet/D000001?qual=Q000379&status=medline_indexed")
    assert obj["results"] == []
    assert obj["status_filter"] == "medline_indexed"
    assert obj["qual_filter"] == "Q000379"
    # status=all composes the other way: w2 surfaces, never w1.
    _, obj, _ = _jget(
        base_url, "/opac/facet/D000001?qual=Q000379&status=all")
    assert {r["work_id"] for r in obj["results"]} == {"w2"}
    # the found work at its own version: w1's 2025 leaf answers at 2025.
    _, obj, _ = _jget(
        base_url, "/opac/facet/D000001?version=2025&qual=Q000379")
    assert {(r["work_id"], r["status"]) for r in obj["results"]} == \
        {("w1", "medline_indexed")}


def test_facet_qual_rejects_malformed_shapes(base_url):
    """A ?qual= that is not a QUI (Q + 6-9 digits) is a 400 with a named
    error - never silently ignored, never fail-open. An EMPTY qual
    behaves as absent (the pre-filter population, qual_filter "")."""
    for bad in ("methods", "Q99", "Q000379x", "q000379", "Q-000379"):
        status, obj, _ = _jget(base_url, "/opac/facet/D000001?qual=" + bad)
        assert status == 400, (bad, status, obj)
        assert obj == {"error": "bad qualifier"}
    # empty value = absent: full default population, filter echoed "".
    status, obj, _ = _jget(base_url, "/opac/facet/D000001?qual=")
    assert status == 200
    assert obj["qual_filter"] == ""
    assert {(r["work_id"], r["status"]) for r in obj["results"]} == \
        {("w1", "medline_indexed"), ("w2", "catalog_indexed")}
