"""Search route + page tests (item 26, cycle 2, slice 3) - the
fake-pytest harness over the REAL serve.py and ui.py, with the
companion retargeted at CALL time via ILS_FTS_DB (the
ILS_ABS_SIDECAR precedent) to a temp companion poured by the real
fts_pour against a stub space layer.

The gate is the star: every 400/503/honest-empty path here is a bite
the fuzz panel's pathological set will take for real.
"""

import os
import sqlite3
import sys
import tempfile

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPAC_PATH = os.path.join(REPO_ROOT, "ils", "opac")
TOOLS_PATH = os.path.join(REPO_ROOT, "ils", "tools")
for p in (OPAC_PATH, TOOLS_PATH):
    if os.path.isdir(p):
        sys.path.insert(0, p)

import fts_pour   # noqa: E402  (the real pour, stubbed space layer)
import ui         # noqa: E402  (binds the real serve, whichever form)

# BINDING-FORM AGNOSTIC (found live on the guest Dec 29): under
# pytest the module resolves as the NAMESPACE form 'ils.opac.serve'
# while a direct `import serve` creates a second object - the dual-
# module identity trap in test form. The live service is immune (the
# serve.py guard + script-form launch); tests must compare by FILE,
# never by identity. Every serve call goes through ui._srv, the
# object ui ACTUALLY bound.
_S = ui._srv
assert _S.__name__ in ("serve", "ils.opac.serve"), _S.__name__
assert _S.__file__.endswith("serve.py"), _S.__file__

from urllib.parse import parse_qs, urlsplit  # noqa: E402

RESULTS = {"pass": 0, "fail": 0}

# ---- the stub space layer + the test corpus

ROWS = [
    ("PMID_1", "Gout and the kidney.", "2026", "medline_indexed",
     "yes", "A. Author", "Author A", "10.1/x", "PMC1"),
    ("PMID_2", "Gout update: from lab to the clinic and back.",
     "2001", "medline_indexed", "", "B. Writer", "Writer B", "", ""),
    ("PMID_3", "Kidney stones in patients.", "2025", "medline_indexed",
     "", "C. Citer", "Citer C", "", ""),
    ("PPR_1", "Urate transport in preprint form.", "2025",
     "preprint_indexed", "", "D. Early", "Early D", "", ""),
]


class StubConn:
    def select(self, space, key, index=0, iterator=None, limit=None):
        if iterator not in ("GE", "GT") or iterator == "GT":
            return []
        return list(ROWS)


_COMPANION = None
_OLD_ENV = None


def _companion():
    global _COMPANION, _OLD_ENV
    if _COMPANION is None:
        _COMPANION = os.path.join(tempfile.mkdtemp(),
                                 "companion.sqlite")
        fts_pour.pour(StubConn(), _COMPANION)
        _OLD_ENV = os.environ.get("ILS_FTS_DB")
        os.environ["ILS_FTS_DB"] = _COMPANION
    return _COMPANION


def _route(path_qs):
    return _S.route(path_qs, "")


def _ui(path_qs):
    u = urlsplit(path_qs)
    segs = [s for s in u.path.split("/") if s]
    return ui.route_ui(segs, parse_qs(u.query), "")


# ---- the gate

def test_01_empty_q_honest_empty():
    _companion()
    st, obj = _route("/opac/search")
    assert st == 200 and obj["total"] == 0 and obj["results"] == []


def test_02_bad_fields_400():
    _companion()
    st, obj = _route("/opac/search?q=gout&fields=nothing")
    assert st == 400 and obj["error"] == "bad fields"


def test_03_overlong_q_400():
    _companion()
    st, obj = _route("/opac/search?q=" + "x" * 300)
    assert st == 400 and "over" in obj.get("detail", "")


def test_04_syntax_error_400_not_500():
    _companion()
    st, obj = _route("/opac/search?q=gout+AND")
    assert st == 400 and "detail" in obj, "the gate bites, never 500"


def test_05_bad_limit_400():
    _companion()
    st, _ = _route("/opac/search?q=gout&limit=abc")
    assert st == 400


def test_06_negative_offset_400():
    _companion()
    st, _ = _route("/opac/search?q=gout&offset=-5")
    assert st == 400


def test_07_absent_companion_503():
    _companion()
    old = os.environ["ILS_FTS_DB"]
    os.environ["ILS_FTS_DB"] = "/nonexistent/fts.sqlite"
    try:
        st, obj = _route("/opac/search?q=gout")
    finally:
        os.environ["ILS_FTS_DB"] = old
    assert st == 503 and obj["error"] == "search unavailable"


# ---- the search itself

def test_08_match_and_shape():
    _companion()
    st, obj = _route("/opac/search?q=gout")
    assert st == 200
    assert obj["total"] == 2
    ids = [r["work_id"] for r in obj["results"]]
    assert set(ids) == {"PMID_1", "PMID_2"}
    r = obj["results"][0]
    for k in ("work_id", "title", "status", "year", "first_author",
              "snippet"):
        assert k in r


def test_09_rank_best_first():
    _companion()
    st, obj = _route("/opac/search?q=gout+kidney")
    assert st == 200
    assert obj["results"][0]["work_id"] == "PMID_1", (
        "the title carrying BOTH terms ranks first")


def test_10_fields_title_filter_holds():
    _companion()
    st, obj = _route("/opac/search?q=urate&fields=title,abstract")
    assert st == 200 and obj["fields"] == "title,abstract"


def test_11_limit_and_offset_page():
    _companion()
    st, obj = _route("/opac/search?q=gout&limit=1&offset=1")
    assert st == 200 and len(obj["results"]) == 1
    st, obj2 = _route("/opac/search?q=gout&limit=1")
    assert obj2["results"][0]["work_id"] != obj["results"][0][
        "work_id"] or obj["total"] == 1


def test_12_snippet_present():
    _companion()
    st, obj = _route("/opac/search?q=kidney")
    assert st == 200
    assert any("kidney" in (r["snippet"] or r["title"]).lower()
               for r in obj["results"])


# ---- the human face

def test_13_search_page_renders():
    _companion()
    st, html = _ui("/ui/search?q=gout")
    assert st == 200
    assert 'aria-live="polite"' in html
    assert "2 works in the display window" in html
    assert "/ui/citation/PMID_1" in html


def test_14_search_page_bad_query_honest_page():
    _companion()
    st, html = _ui("/ui/search?q=gout+AND")
    assert st == 400 and "bad search" in html


def test_15_search_page_field_toggles():
    _companion()
    _, html = _ui("/ui/search?q=gout")
    assert "titles" in html and "titles+abstracts" in html
    assert "all fields" in html


def test_16_home_carries_the_search_box():
    _companion()
    _, html = _ui("/")
    assert "Search titles" in html
    assert "Free-text search is live: titles today" in html


def test_17_ui_and_json_faces_agree():
    _companion()
    _, obj = _route("/opac/search?q=gout")
    _, html = _ui("/ui/search?q=gout")
    for w in obj["results"]:
        assert w["work_id"] in html, (
            "every JSON result is visible on the page")


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                RESULTS["pass"] += 1
                print("PASS %s" % name)
            except AssertionError as exc:
                RESULTS["fail"] += 1
                print("FAIL %s: %s" % (name, exc))
    if _OLD_ENV is None and "ILS_FTS_DB" in os.environ:
        del os.environ["ILS_FTS_DB"]
    print("\n%d passed, %d failed" % (RESULTS["pass"], RESULTS["fail"]))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
