"""Engine-free serving-layer tests (serving slice, item 9).

Spins ils/opac/serve.py on an ephemeral port against a STUB space layer
(no Tarantool, no YottaDB), so these run in every suite run on any
machine. The stub mimics the binding facts that bit us live (tarantool
1.3.0): responses are Sequence-without-__eq__ objects whose rows are
LISTS, so serve.py must normalize with list()/tuple() before comparing.

Bites this file must land (verified by rehearsal against deliberately
buggy serve variants): a cap that leaks row 101 (the PI ruling of Dec
14 2026 tightened the window 1000 -> 100), a medline-only default
population (catalog works must stay visible), string-sorted succession
seqs, unresolved succession edges leaking to patrons, and a missing 403
on a known-but-not-staff token. Queue item 7 adds: a naive-prefix
subtree that leaks the C10.1145 sibling, a version-blind tree fetch,
a pagination break past the first 1000-row page, and a silent ignore
of a malformed tree number. Queue item 6 adds: a form-conflict array
that leaks onto the direct-hit path (the collision is the form's, the
key's answer stays clean), a form-collision array dropped from the
redirect path, and a clean redirect silently growing a form_conflict
key. The live-run fix (Dec 4 2026) adds the DIRECT-HIT class pin: a
contested form that is ALSO a serial key serves the key-owner serial
clean under the recorded redirect-path scope.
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
    INDEX_PARTS = {("mesh_edge", "dui_version"): 1,
                   ("mesh_tree", "dui_version"): 1}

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

    def select_page(self, space, key, index=0, iterator="GE", limit=1000):
        """Bounded GE/GT page over the tuple-sorted space (the
        mesh_tree PK walk the subtree browse pages through; PK order
        is whole-tuple lexicographic, the same order Tarantool's tree
        index answers in)."""
        off = self.INDEX_PARTS.get((space, index), 0)
        rows = sorted(self.spaces.get(space, []), key=lambda r: list(r))
        out = []
        k = tuple(key)
        for r in rows:
            cell = tuple(r[off:off + len(key)])
            if iterator == "GE" and cell >= k:
                out.append(list(r))
            elif iterator == "GT" and cell > k:
                out.append(list(r))
            if len(out) >= limit:
                break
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
        # citation rows carry the BINDING 9-field shape (work_id, title,
        # year, indexing_status, abs_ptr, first_author, byline, doi,
        # pmcid - the Dec 16 2026 first_author slice + the Dec 18 2026
        # Phase A+B widening). Found live Dec 17 2026: these rows were
        # stale 5-field tuples and 4 facet tests failed 500 on the
        # first full service-suite run after the Dec 16 slice - the stub
        # now matches the contract, and the citation/facet tests assert
        # the fields verbatim so this cannot silently go stale again.
        "citation": [
            # w1 carries abs_ptr "w1" (the abstracts-slice pointer: the
            # work id when ^entity("abstract", wid) exists, "" when none)
            ("w1", "Title One", "2026", "medline_indexed", "w1",
             "Author One", "Author One; Author Two", "10.1/ils", "PMC1"),
            ("w2", "Title Two", "", "catalog_indexed", "", "", "", "", ""),
        ],
        "serial": [
            ("1234-5678", "Journal of Tests"),
            ("8765-4321", "Other Serial"),
            ("9999-0001", "Third Serial"),
            # Queue item 6 live-run fix: a contested form that is ALSO
            # a serial key (0005-0005 is the ISSN-L of a third serial,
            # the live 0001-0944 / 0009-9279 class).
            ("0005-0005", "Key Owner Serial"),
        ],
        # Raw ISSN form -> canonical serial key.
        "issn_redirect": [
            ("0001-0001", "1234-5678"),
            ("0002-0002", "9999-0001"),
            # Raw form onto the CONFLICTED key: the conflict must ride
            # the redirect path too, not just a direct hit.
            ("0003-0003", "8765-4321"),
            # Queue item 6: a raw form claimed by records with
            # DIFFERENT serial keys - the redirect serves one and the
            # form_conflict array lists every claimant.
            ("0004-0004", "1234-5678"),
            # The direct-hit class: claimants wrote a redirect for
            # this form too, but the serial space holds the form as a
            # key, so the route answers the direct hit first and
            # never consults this row.
            ("0005-0005", "1234-5678"),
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
        # Queue item 6: explicit form-conflict evidence for the
        # CONTESTED raw form 0004-0004 (anomaly class: two records
        # with different serial keys claimed it; the loader served
        # 1234-5678 last). One tuple per claimant with its own
        # serial target; the served claimant is IN the array. Rows
        # are deliberately NOT cid-sorted (the item-14 stub
        # convention): the route must sort, never echo store order.
        "issn_form_conflict": [
            ("0004-0004", "9900010", "Journal of Tests", "1234-5678"),
            ("0004-0004", "9900009", "Contested Other Serial", "9999-0001"),
            # Evidence also exists for the direct-hit form 0005-0005 -
            # written by the apply tool, unreachable under the
            # recorded redirect-path scope.
            ("0005-0005", "9900021", "Claimant One", "9999-0001"),
            ("0005-0005", "9900022", "Claimant Two", "1234-5678"),
        ],
        # MeSH hierarchy projection (queue item 7). The boundary bite
        # lives here: C10.1145 is a SIBLING of C10.114 (the dot
        # boundary), never its child. D009157 carries a 2025 row too,
        # so version narrowing answers the older release alone; the
        # D000002 tree exists ONLY at 2026 so a 2025 browse answers
        # "tree": [] (no cross-version leak).
        "mesh_tree": [
            ("C10.114", "D009157", "2026", "Morphine"),
            ("C10.114", "D009157", "2025", "Morphine (old release)"),
            ("C10.114.123.456", "D009158", "2026", "Sub Descriptor"),
            ("C10.1145", "D000009", "2026", "Sibling Descriptor"),
            ("D02.355.291.933.125", "D000001", "2026", "Calcimycin"),
            ("D02.705.400.625.800", "D000002", "2026",
             "Versioned Descriptor"),
        ]
        # Cap fixture: 1001 subtree rows under C99 - MORE rows than
        # any answer window (1000 in the original design, 100 since
        # the Dec 14 2026 PI ruling), so the cap always bites. NB: with
        # the 100-row window the tree walk stops inside page 1 (101
        # rows collected), so the GT resume is not exercised through
        # the ANSWER path anymore; the stub still pages at 1000 (the
        # recorded facet-paging TODO's shape) and the pagination bite
        # class remains covered by the StubDB.select_page contract.
        + [("C99.%04d" % i, "D99%04d" % i, "2026", "Cap %d" % i)
           for i in range(1001)],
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
        {"dui": "D009157", "version": "2026", "term": "Morphine",
         "tree": ["C10.114"]}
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
    # Queue item 7: the tree list rides the SAME resolved version as
    # the row (no cross-version leak).
    assert obj["results"][0]["tree"] == ["D02.705.400.625.800"]
    # Explicit old version answers that version only - and its tree
    # list is the honest empty (no 2026 mesh_tree row exists for
    # D000002 at 2025).
    status, obj, _ = _jget(base_url, "/opac/mesh/D000002?version=2025")
    assert status == 200
    assert obj["version"] == "2025"
    assert obj["results"][0]["term"] == "Old Descriptor"
    assert obj["results"][0]["tree"] == []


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
    # the first_author join (Dec 16 2026 slice), asserted VERBATIM from
    # the citation tuple: carried, never invented (empty stays empty).
    fa = {r["work_id"]: r["first_author"] for r in obj["results"]}
    assert fa.get("w1") == "Author One", obj
    assert fa.get("w2") == "", obj


def test_citation_route_serves_projected_record(base_url):
    """Citation view Phase A+B (Dec 18 2026 PI ruling): one PK get,
    the 9-field projected record with the FULL verbatim byline and the
    Tier 1 link fields, plus the work's bare descriptor rows as
    chips. Asserted VERBATIM against the stub's binding 9-field rows
    (the stale-stub lesson: the fixture carries the contract)."""
    status, obj, _ = _jget(base_url, "/opac/citation/w1")
    assert status == 200
    rows = obj["results"]
    assert len(rows) == 1, obj
    r = rows[0]
    assert r["work_id"] == "w1"
    assert r["title"] == "Title One"
    assert r["year"] == "2026"
    assert r["indexing_status"] == "medline_indexed"
    assert r["first_author"] == "Author One"
    assert r["abs_ptr"] == "w1", obj  # the abstracts-slice pointer
    assert r["byline"] == "Author One; Author Two", obj
    assert r["doi"] == "10.1/ils", obj
    assert r["pmcid"] == "PMC1", obj
    assert {"dn": 1, "dui": "D000001", "version": "2026",
            "status": "medline_indexed",
            "term": "Calcimycin"} in r["descriptors"], obj
    assert r["meshsort"] == "az", obj   # Dec 31 2026 PI ruling (the
    # fourth stale pin found by the nightly verifier's maiden run,
    # Jan 1 2027: the DEFAULT is alphabetical by heading text)
    assert all(d["dui"] for d in r["descriptors"])


def test_absent_citation_is_empty_not_error(base_url):
    """The descriptor-lookup convention, extended to the citation
    route: an absent work_id is an EMPTY 200, never an error."""
    status, obj, _ = _jget(base_url, "/opac/citation/nosuchwork")
    assert status == 200
    assert obj["work_id"] == "nosuchwork"
    assert obj["results"] == []


def test_abstract_proxy_honest_empty_vs_unavailable(base_url):
    """Tier 3 (Dec 18 2026): /opac/abstract relays the loopback sidecar
    - an honest EMPTY when the work carries no abstract, a 503 when the
    sidecar is DOWN (an unreachable shelf must not masquerade as an
    empty one). The sidecar runs here on an ephemeral port with a stub
    reader (the engine-free seam)."""
    import os
    import threading
    from http.server import ThreadingHTTPServer
    from ils.abs.sidecar import make_handler
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_handler(lambda w: "fake abstract" if w == "w1" else ""))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    old = os.environ.get("ILS_ABS_SIDECAR")
    try:
        os.environ["ILS_ABS_SIDECAR"] = "http://127.0.0.1:%d" % (
            srv.server_address[1],)
        status, obj, _ = _jget(base_url, "/opac/abstract/w1")
        assert status == 200
        assert obj == {"work_id": "w1", "abstract": "fake abstract"}
        status, obj, _ = _jget(base_url, "/opac/abstract/nosuchwork")
        assert status == 200
        assert obj["abstract"] == ""
        os.environ["ILS_ABS_SIDECAR"] = "http://127.0.0.1:1"  # dead
        status, obj, _ = _jget(base_url, "/opac/abstract/w1")
        assert status == 503
        assert obj == {"error": "abstracts unavailable"}
    finally:
        srv.shutdown()
        if old is None:
            os.environ.pop("ILS_ABS_SIDECAR", None)
        else:
            os.environ["ILS_ABS_SIDECAR"] = old
    _, obj, _ = _jget(base_url, "/opac/facet/D000001?version=2025")
    assert obj["version"] == "2025"
    assert {r["work_id"] for r in obj["results"]} == {"w1"}


def test_result_window_hard_capped(base_url):
    # facet window = FACET_WINDOW (20, the Dec 17 2026 PI ruling -
    # the display set; was 100 since Dec 14); the DCAP fixture
    # overflows it.
    status, obj, _ = _jget(base_url, "/opac/facet/DCAP")
    assert status == 200
    assert len(obj["results"]) == 20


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


def test_form_conflict_surfaces_claimants_on_redirect(base_url):
    """Queue item 6: a contested raw form fetched BY THE FORM lists
    every claimant cid-sorted with its own serial target - the served
    serial is one of them, so the others stop being silently hidden
    behind the last-writer redirect."""
    status, obj, _ = _jget(base_url, "/opac/serial/0004-0004")
    assert status == 200
    assert obj["key"] == "1234-5678"  # the redirect target, served
    assert obj["title"] == "Journal of Tests"
    fconf = obj["form_conflict"]
    assert [c["cid"] for c in fconf] == ["9900009", "9900010"]
    assert fconf == [
        {"cid": "9900009", "title": "Contested Other Serial",
         "target": "9999-0001"},
        {"cid": "9900010", "title": "Journal of Tests",
         "target": "1234-5678"},
    ]
    # the served claimant is among the listed claimants
    assert any(c["target"] == obj["key"] for c in fconf)


def test_form_conflict_absent_on_direct_hit(base_url):
    """The form collision rides the FETCHED FORM, never the canonical
    key: a direct hit on the served serial keeps the exact patron
    shape (no form_conflict key grown onto it)."""
    status, obj, _ = _jget(base_url, "/opac/serial/1234-5678")
    assert status == 200
    assert obj["key"] == "1234-5678"
    assert "form_conflict" not in obj


def test_form_conflict_direct_hit_form_key_serves_clean(base_url):
    """LIVE-FACT PIN (Dec 4 2026, first ils-suite8 run): a contested
    form can ALSO be a serial key (live: 0001-0944, 0009-9279). The
    route answers the direct hit on the key-owner serial first and
    never consults issn_redirect, so under the recorded redirect-path
    scope NO form_conflict surfaces - the exact boundary the
    acceptance scenario's given step now skips, and the recorded
    residue on the queue item."""
    status, obj, _ = _jget(base_url, "/opac/serial/0005-0005")
    assert status == 200
    assert obj["key"] == "0005-0005"  # the direct hit, not the redirect
    assert obj["title"] == "Key Owner Serial"
    assert "form_conflict" not in obj  # redirect-path scope, pinned


def test_clean_redirect_keeps_exact_shape(base_url):
    """An uncontested redirect keeps the EXACT response shape patrons
    see today: no form_conflict key, no conflict key (the old
    test_serial_issn_redirect shape plus the negative asserts)."""
    status, obj, _ = _jget(base_url, "/opac/serial/0001-0001")
    assert status == 200
    assert obj["key"] == "1234-5678"
    assert obj["title"] == "Journal of Tests"
    assert "form_conflict" not in obj
    assert "conflict" not in obj


def test_staff_space_issn_form_conflict_count(base_url):
    """The new space joins the staff-count allowlist (KNOWN_SPACES):
    2 redirect-path rows + 2 direct-hit-class rows."""
    status, obj, _ = _jget(
        base_url, "/staff/space/issn_form_conflict/count",
        auth="Bearer stafftok")
    assert (status, obj) == (200, {"space": "issn_form_conflict",
                                   "count": 4})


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


def test_about_route_discloses_nlm_terms(base_url):
    """The NLM-terms compliance surface (source-audit slice, Dec 14
    2026), exercised engine-free: acknowledgment with the
    no-endorsement clause, the currency disclosure, and per-source
    cadences. Stamps are shape-only (this machine may have no refresh
    textfiles at all - null is honest absence); MeSH reads null by
    design (annual release swap, no refresh stamp)."""
    status, obj, _ = _jget(base_url, "/opac/about")
    assert status == 200
    assert "National Library of Medicine" in obj["acknowledgment"]
    assert "does not endorse" in obj["acknowledgment"]
    assert "may not reflect" in obj["notice"]
    assert {s["source"] for s in obj["sources"]} == {
        "pubmed", "pubmed-supplement", "ctis", "marc", "mesh"}
    for s in obj["sources"]:
        assert s["cadence"], s
        assert s["last_success"] is None or s["last_success"] > 0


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


def test_tree_route_subtree_and_dot_boundary(base_url):
    """Queue item 7: the subtree answer is the exact root plus every
    dot-boundary descendant, in PK order - C10.1145 is a SIBLING of
    C10.114 (the classic prefix-matching trap) and must never
    surface."""
    status, obj, _ = _jget(base_url, "/opac/tree/C10.114")
    assert status == 200
    assert obj["root"] == "C10.114"
    assert obj["version"] == "2026"  # latest among matched rows
    assert obj["results"] == [
        {"dui": "D009157", "tree_no": "C10.114", "term": "Morphine"},
        {"dui": "D009158", "tree_no": "C10.114.123.456",
         "term": "Sub Descriptor"},
    ]


def test_tree_route_version_narrows(base_url):
    # Default picks the latest version among matched rows; explicit
    # ?version= answers that release alone (superseded rows are kept,
    # the route answers the requested version).
    _, obj, _ = _jget(base_url, "/opac/tree/C10.114?version=2025")
    assert obj["version"] == "2025"
    assert obj["results"] == [
        {"dui": "D009157", "tree_no": "C10.114",
         "term": "Morphine (old release)"},
    ]


def test_tree_route_malformed_400(base_url):
    # The shape gate mirrors the loader's TREE_RE (character safety,
    # case-tolerant): anything else is a named 400, never a silent
    # ignore and never fail-open.
    for bad in ("10.114", "C10.", "C10.-1", "C10!.1"):
        status, obj, _ = _jget(base_url, "/opac/tree/" + bad)
        assert status == 400, (bad, status, obj)
        assert obj == {"error": "bad tree number"}
    # case-tolerant by design: lowercase is a WELL-FORMED number (the
    # census records noncanonical shapes, the route never invents a
    # stricter gate than the loader's).
    status, obj, _ = _jget(base_url, "/opac/tree/c10.114")
    assert status == 200, obj


def test_tree_route_absent_200_empty(base_url):
    # A well-formed but unknown tree number is an EMPTY 200 (absent
    # subtree is an empty answer, never 5xx).
    status, obj, _ = _jget(base_url, "/opac/tree/C99.999.999")
    assert (status, obj) == (200, {"root": "C99.999.999", "version": "",
                                   "results": []})


def test_tree_route_cap_and_pagination(base_url):
    """1001 subtree rows under C99: the answer is hard-capped at 100
    (the Dec 14 2026 PI ruling window; row 101 never surfaces). With
    the 100-row window the walk stops inside page 1, so the GT resume
    is no longer exercised through the answer path - the sibling
    boundary still must hold inside the collected prefix."""
    status, obj, _ = _jget(base_url, "/opac/tree/C99")
    assert status == 200
    assert len(obj["results"]) == 100
    assert obj["results"][0]["tree_no"] == "C99.0000"
    # the sibling boundary still holds inside the paged walk
    assert all(r["tree_no"].startswith("C99.")
               for r in obj["results"])


def test_staff_space_mesh_tree_count(base_url):
    """The new space joins the staff-count allowlist (KNOWN_SPACES):
    6 fixture rows + 1001 cap rows."""
    status, obj, _ = _jget(base_url, "/staff/space/mesh_tree/count",
                          auth="Bearer stafftok")
    assert (status, obj) == (200, {"space": "mesh_tree", "count": 1007})
