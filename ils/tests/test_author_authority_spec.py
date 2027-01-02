#!/usr/bin/env python3
"""test_author_authority_spec.py - the Phase B contract, executable
(the Author Index Program's authority layer; Mark's Jan 2 2027 B0
rulings: spaces AND page in one push, CLI AND admin UI, NACO in
scope now).

THE PHASE A PATTERN, REPEATED: this spec is the CONTRACT the
Phase B implementation must satisfy; each test gates on ITS OWN
modules (import-or-skip, honest, never silently green) and
reports a truthful status - PASS only when assertions exercised,
SKIP only when the module has not landed. (The harness's first
two drafts lied in two different ways - PASS-after-skip, then
RAN-after-skip - both caught in rehearsal; the spec must not lie
about what exercised.)

ENGINE TRUTH (globals, never derived):
  ^entity("author", auth_id) = display~type~source~created
  ^authRef(normkey) = auth_id        (the see-from/variant index)
  ^authJudge(seq) = ts~operator~action~authid~args~rationale
                    (append-only register; the audit trail)

THE CONTRACTS (author-authority-spec.md sections 5-9):
  1. MARC names CREATE authority records; PubMed names NEVER
     create - refusal is loud, and a refused action writes no
     register row.
  2. Auto-link is EXACT-key only (the conservative blocking rule).
  3. The judgment register: rationale required, effects
     idempotent, register append-only, no mutators exposed; one
     module behind CLI and UI.
  4. The author page: reverse walk, first-class name-vs-person
     disclosure, honest auth status.
  5. The NACO export shape: LC/NAF-compatible (1XX/4XX/670s).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
for p in (os.path.join(REPO_ROOT, "opac"), os.path.join(REPO_ROOT, "load"),
          os.path.join(REPO_ROOT, "tools"), HERE):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

PASS, SKIP = "PASS", "SKIP"


# ---- the stub store (engine-free seams, the Phase A idiom) ----

class StubEngine:
    """The ^entity/^authRef/^authJudge globals, stubbed as dicts;
    the interface shape RealEngine (author_merge) exposes."""

    def __init__(self):
        self.entity = {}      # auth_id -> "display~type~source~created"
        self.authref = {}     # normkey -> auth_id
        self.judge = []       # the append-only register

    def auth_get(self, auth_id):
        return self.entity.get(auth_id)

    def auth_set(self, auth_id, value):
        self.entity[auth_id] = value

    def ref_get(self, normkey):
        return self.authref.get(normkey)

    def ref_set(self, normkey, auth_id):
        self.authref[normkey] = auth_id

    def ref_del(self, normkey):
        self.authref.pop(normkey, None)

    def judge_append(self, record):
        self.judge.append(record)

    def refs_for(self, auth_id):
        return sorted(k for k, v in self.authref.items()
                      if v == auth_id)


def _marc_name():
    return {"display": "Smith, John A., 1950-", "type": "personal",
            "source": "marc:catline"}


def test_01_marc_creates_pubmed_never():
    """CONTRACT 1 (R0.5 s5): MARC creates (+ own see-from ref);
    a pubmed seeding call is REFUSED loudly, and the refusal
    writes no register row."""
    try:
        import author_seed
    except ImportError as exc:
        print("SKIP test_01 (author_seed not reachable: %s)" % exc)
        return SKIP
    eng = StubEngine()
    author_seed.seed(eng, _marc_name())
    k = "smith john a 1950-"
    assert eng.auth_get(k) is not None, "MARC name created the record"
    assert eng.ref_get(k) == k, "the heading's own see-from ref"
    before = len(eng.judge)
    try:
        author_seed.seed(eng, {"display": "Smith JA", "type": "personal",
                               "source": "pubmed"})
        raised = False
    except ValueError:
        raised = True
    assert raised, "pubmed seeding is REFUSED (never creates)"
    assert len(eng.judge) == before, "a refused action writes no register row"
    return PASS


def test_02_autolink_exact_only():
    """CONTRACT 2 (the conservative blocking rule): exact-key join
    only; initial-variants and undated variants do NOT join."""
    try:
        import author_seed
    except ImportError as exc:
        print("SKIP test_02 (author_seed not reachable: %s)" % exc)
        return SKIP
    eng = StubEngine()
    author_seed.seed(eng, _marc_name())
    assert author_seed.autolink(
        eng, "smith john a 1950-") == "smith john a 1950-", "exact hit joins"
    assert author_seed.autolink(eng, "smith j 1950-") == "", (
        "initial-variant does NOT join (no initial expansion)")
    assert author_seed.autolink(eng, "smith john a") == "", (
        "undated variant does NOT join (dates disambiguate)")
    assert author_seed.autolink(eng, "nobody") == "", "absent stays empty"
    return PASS


def test_03_register_immutable_and_idempotent():
    """CONTRACT 3 (the judgment discipline): rationale required
    (no rationale, no write); effects idempotent; register
    append-only with NO mutators; ONE ACTION, ONE RECORD (create
    writes 2 - the creation + the heading's self-ref; link, and
    split write 1 each; the first draft's count of 6 was a spec
    arithmetic slip corrected at B1 time)."""
    try:
        import author_merge
    except ImportError as exc:
        print("SKIP test_03 (author_merge not reachable: %s)" % exc)
        return SKIP
    eng = StubEngine()
    hid = author_merge.create(eng, "Doe, Jane", "personal", "naco",
                              operator="mark",
                              rationale="the catalog's first")
    assert eng.auth_get(hid) is not None, "created"
    author_merge.link(eng, "doe jane dr", hid, operator="mark",
                      rationale="title variant")
    assert eng.ref_get("doe jane dr") == hid, "linked"
    author_merge.link(eng, "doe jane dr", hid, operator="mark",
                     rationale="repeat confirmation")
    assert eng.ref_get("doe jane dr") == hid, "idempotent effect"
    assert len(eng.judge) == 4, "create(2) + link + repeat"
    try:
        author_merge.link(eng, "doe j", hid, operator="mark", rationale="")
        raised = False
    except ValueError:
        raised = True
    assert raised, "NO RATIONALE, NO WRITE"
    assert not hasattr(author_merge, "unjudge") and not hasattr(
        author_merge, "register_delete"), "the register has no mutators"
    author_merge.split(eng, "doe jane dr", operator="mark",
                       rationale="wrong variant")
    assert eng.ref_get("doe jane dr") is None, "split removed the ref"
    assert len(eng.judge) == 5, "create(2)+link+repeat+split(1)"
    return PASS


def test_04_author_page_contract():
    """CONTRACT 4 (the page, in the first push): the author route
    answers the reverse walk, carries a first-class name-vs-person
    disclosure, and reports auth status honestly."""
    try:
        import serve
    except ImportError as exc:
        print("SKIP test_04 (serve not reachable: %s)" % exc)
        return SKIP
    if not hasattr(serve, "author"):
        print("SKIP test_04 (serve.author route not landed - B3)")
        return SKIP
    db = _stub_db()
    st, obj = serve.author(db, "smith john a 1950-")
    assert st == 200
    assert obj["normkey"] == "smith john a 1950-"
    assert obj["auth_id"] in ("", "smith john a 1950-"), "honest status"
    assert obj["works"], "the reverse walk answers"
    assert "name" in obj["disclosure"] and "person" in obj["disclosure"], (
        "the disclosure is a first-class field, never a footnote")
    return PASS


def test_05_naco_export_shape():
    """CONTRACT 5 (the NACO path, in scope): LC/NAF-compatible
    export - 1XX authorized heading, 4XX see-froms, 670 source
    citations - so records can ride whatever institutional path
    opens (Creighton PCC inquiry; the heading key never changes)."""
    try:
        import author_merge, naco_export
    except ImportError as exc:
        print("SKIP test_05 (naco_export not reachable: %s)" % exc)
        return SKIP
    eng = StubEngine()
    hid = author_merge.create(eng, "Doe, Jane", "personal", "naco",
                              operator="mark", rationale="export test")
    author_merge.link(eng, "doe jane dr", hid, operator="mark",
                      rationale="variant for export")
    rec = naco_export.record(eng, hid)
    assert rec["100"] is not None, "the authorized heading (1XX)"
    assert "doe jane dr" in [v for v in rec["400"]], "the see-from (4XX)"
    assert rec["670"], "source citations present"
    return PASS


def _stub_db():
    """The serve-side stub: work_author rows + the authority spaces,
    the same StubConn shape the branch suites use."""
    WORK_AUTHOR = [("PMID_1", 1, "Smith, John A., 1950-",
                    "smith john a 1950-", "")]
    AUTHORITY = [("smith john a 1950-", "Smith, John A., 1950-",
                  "personal", "marc:catline", "2027")]
    NAME_REF = [("smith john a 1950-", "smith john a 1950-")]

    class StubConn:
        def select(self, space, key, index=None):
            if space == "work_author" and index == "normkey":
                return [r for r in WORK_AUTHOR if r[3] == key[0]]
            if space == "author_authority":
                return [r for r in AUTHORITY if r[0] == key[0]]
            if space == "author_name_ref":
                return [r for r in NAME_REF if r[0] == key[0]]
            return []
    return StubConn()


def main():
    ran = skipped = failed = 0
    for t in (test_01_marc_creates_pubmed_never,
              test_02_autolink_exact_only,
              test_03_register_immutable_and_idempotent,
              test_04_author_page_contract,
              test_05_naco_export_shape):
        name = t.__name__.split("_")[1]
        try:
            status = t()
        except Exception as exc:   # noqa: BLE001 - fail loud, no swallow
            print("FAIL test_%s (%s: %s)" % (name, type(exc).__name__, exc))
            failed += 1
            continue
        # the harness reports what the test reported: PASS only
        # when assertions exercised, SKIP only when gated. The
        # status strings are the tests' own words; main trusts
        # them, and the tests print their own SKIP reasons.
        if status is PASS:
            ran += 1
            print("PASS test_%s" % name)
        else:
            skipped += 1
    print("author authority spec: %d passed, %d skipped, %d failed"
          % (ran, skipped, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
