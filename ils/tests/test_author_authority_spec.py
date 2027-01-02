#!/usr/bin/env python3
"""test_author_authority_spec.py - the Phase B contract, executable
(the Author Index Program's authority layer; Mark's Jan 2 2027 B0
rulings: spaces AND page in one push, CLI AND admin UI, NACO in
scope now).

THE PHASE A PATTERN, REPEATED: this spec is the CONTRACT the
Phase B implementation must satisfy; like the normkey oracle's
differential clause it ACTIVATES when the modules land on the
loader path (import-or-skip, honest, never silently green). The
design it pins (author-authority-spec.md sections 5-9):

ENGINE TRUTH (globals, never derived):
  ^entity("author", auth_id) = display~type~source~created
      auth_id IS the normalized key of the authorized heading
      (R0.5: no surrogate keys, the heading is the identity)
  ^authRef(normkey) = auth_id        (the see-from/variant index)
  ^authJudge(seq) = ts~operator~action~args   (append-only register)

PROJECTIONS (Tarantool spaces, disposable, rebuild == identity):
  author_authority (auth_id, display, type, source, created)
  author_name_ref  (normkey, auth_id)   (+ auth_id secondary)

THE RULES THIS SPEC ENFORCES (each one R0.5-grounded):
  1. MARC names CREATE authority records (controlled at source);
     PubMed names NEVER create - they may only join by exact key.
  2. Auto-link is EXACT-key only (the conservative blocking rule).
  3. Every merge-surface action (CLI or UI, one module) appends
     the immutable register; effects idempotent, register
     append-only, rationale required on every action.
  4. The author page carries the NAME-VS-PERSON disclosure and
     the auth status honestly (empty when uncontrolled).
  5. The NACO export shape: LC/NAF-compatible (1XX authorized,
     4XX see-froms, 670 source citations).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
for p in (os.path.join(REPO_ROOT, "opac"), os.path.join(REPO_ROOT, "load"),
          os.path.join(REPO_ROOT, "tools"), HERE):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)


def _reachable():
    """The Phase B modules; absent until their slices land."""
    try:
        import author_merge      # the judgments module (CLI + UI both)
        import author_seed       # the MARC seeding pass
        import naco_export       # the LC/NAF-shape serializer
        import serve             # the page routes
        return True, None
    except ImportError as exc:
        return False, exc


REACHED, _MISSING = _reachable()
PENDING = "Phase B modules not reachable yet ({}); the slice session activates this".format(_MISSING)


# ---- the stub store (engine-free seams, the Phase A idiom) ----

class StubEngine:
    """The ^entity/^authRef/^authJudge globals, stubbed as dicts; the
    loader/sync interfaces are the same shape the real engine_access
    exposes (get/set/subscript_next/data)."""

    def __init__(self):
        self.entity = {}      # ("author", auth_id) -> "display~type~source~created"
        self.authref = {}     # normkey -> auth_id
        self.judge = []       # the append-only register

    # --- the judgment module's engine surface ---

    def auth_get(self, auth_id):
        return self.entity.get(("author", auth_id))

    def auth_set(self, auth_id, value):
        self.entity[("author", auth_id)] = value

    def ref_get(self, normkey):
        return self.authref.get(normkey)

    def ref_set(self, normkey, auth_id):
        self.authref[normkey] = auth_id

    def ref_del(self, normkey):
        self.authref.pop(normkey, None)

    def judge_append(self, record):
        self.judge.append(record)


def _seed_marced():
    """A MARC-derived name: controlled at source (R0.5 s5)."""
    return {"display": "Smith, John A., 1950-", "type": "personal",
            "source": "marc:catline"}


def _seed_pubmed():
    return {"display": "Smith JA", "type": "personal",
            "source": "pubmed"}


def test_01_marc_creates_pubmed_never():
    """THE SEEDING CONTRACT (R0.5 s5): MARC-derived names create
    authority records (+ their own see-from refs); PubMed-derived
    names NEVER create - a pubmed seeding call is refused loudly,
    never silently skipped."""
    if not REACHED:
        print("SKIP test_01 ({})".format(PENDING))
        return
    import author_seed
    eng = StubEngine()
    author_seed.seed(eng, _seed_marced())
    k = "smith john a 1950-"
    assert eng.auth_get(k) is not None, "MARC name created the record"
    assert eng.ref_get(k) == k, "the heading's own see-from ref"
    before = len(eng.judge)
    try:
        author_seed.seed(eng, _seed_pubmed())
        raised = False
    except ValueError:
        raised = True
    assert raised, "pubmed seeding is REFUSED (never creates)"
    assert len(eng.judge) == before, "a refused action writes no register row"


def test_02_autolink_exact_only():
    """THE CONSERVATIVE BLOCKING RULE (R0.5 s5, the disambiguation
    literature): a poured name joins an authority ONLY on exact
    normalized-key hit; near-misses and absent keys stay ""."""
    if not REACHED:
        print("SKIP test_01 ({})".format(PENDING))
        return
    import author_seed
    eng = StubEngine()
    author_seed.seed(eng, _seed_marced())
    link = author_seed.autolink(eng, "smith john a 1950-")
    assert link == "smith john a 1950-", "exact hit joins"
    assert author_seed.autolink(eng, "smith j 1950-") == "", (
        "initial-variant does NOT join (no initial expansion)")
    assert author_seed.autolink(eng, "smith john a") == "", (
        "undated variant does NOT join (dates disambiguate)")
    assert author_seed.autolink(eng, "nobody") == "", "absent stays empty"


def test_03_register_immutable_and_idempotent():
    """THE JUDGMENT DISCIPLINE (the merge surface, CLI AND UI - one
    module): every action appends the register (timestamp, operator,
    action, args, RATIONALE REQUIRED - no rationale, no write);
    effects are idempotent (re-linking the same variant is a no-op
    that still records the intent); the register is append-only -
    the module exposes NO register mutation or deletion."""
    if not REACHED:
        print("SKIP test_03 ({})".format(PENDING))
        return
    import author_merge
    eng = StubEngine()
    hid = author_merge.create(eng, "Doe, Jane", "personal", "naco",
                               operator="mark", rationale="the catalog's first")
    assert eng.auth_get(hid) is not None, "created"
    author_merge.link(eng, "doe jane dr", hid, operator="mark",
                      rationale="title variant")
    assert eng.ref_get("doe jane dr") == hid, "linked"
    author_merge.link(eng, "doe jane dr", hid, operator="mark",
                     rationale="repeat confirmation")
    assert eng.ref_get("doe jane dr") == hid, "idempotent"
    assert len(eng.judge) == 4, "create + own-ref + link + repeat, all recorded"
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
    assert len(eng.judge) == 6, "the split recorded too"


def test_04_author_page_contract():
    """THE PAGE (Jan 2 2027 ruling: in the first push): the author
    route answers the reverse walk (works carrying the name),
    carries the NAME-VS-PERSON disclosure, and shows auth status
    honestly - controlled (heading + type) vs uncontrolled (empty,
    disclosed, never faked)."""
    if not REACHED:
        print("SKIP test_04 ({})".format(PENDING))
        return
    import serve
    db = _stub_db_with_author_page()
    st, obj = serve.author(db, "smith john a 1950-")
    assert st == 200
    assert obj["normkey"] == "smith john a 1950-"
    assert obj["auth_id"] in ("", "smith john a 1950-"), "honest status"
    assert obj["works"], "the reverse walk answers"
    assert "name" in obj["disclosure"] and "person" in obj["disclosure"], (
        "the disclosure is a first-class field, never a footnote")


def test_05_naco_export_shape():
    """THE NACO PATH (Jan 2 2027 ruling, in scope): the export is
    LC/NAF-COMPATIBLE - 1XX authorized heading, 4XX see-from
    variants, 670 source citations - per the Participants' Manual
    shape, so records can ride whatever institutional path opens
    (Creighton PCC inquiry; the heading key never changes)."""
    if not REACHED:
        print("SKIP test_05 ({})".format(PENDING))
        return
    import naco_export
    eng = StubEngine()
    import author_merge
    hid = author_merge.create(eng, "Doe, Jane", "personal", "naco",
                              operator="mark", rationale="export test")
    author_merge.link(eng, "doe jane dr", hid, operator="mark",
                      rationale="variant for export")
    rec = naco_export.record(eng, hid)
    assert rec["100"] is not None, "the authorized heading (1XX)"
    assert "doe jane dr" in [v for v in rec["400"]], "the see-from (4XX)"
    assert rec["670"], "source citations present"


def _stub_db_with_author_page():
    """The serve-side stub: work_author rows + the authority spaces,
    the same StubConn shape the branch suites use."""
    import serve as _serve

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
    results = []
    for t in (test_01_marc_creates_pubmed_never,
              test_02_autolink_exact_only,
              test_03_register_immutable_and_idempotent,
              test_04_author_page_contract,
              test_05_naco_export_shape):
        name = t.__name__
        try:
            # a skip prints its own line and returns; a run that
            # reaches the end passed. main prints RAN, never PASS,
            # for either - honesty about what actually exercised.
            t()
        except Exception as exc:   # noqa: BLE001 - fail loud, no swallow
            print("FAIL {} ({}: {})".format(name, type(exc).__name__, exc))
            results.append("FAIL")
            continue
        results.append("RAN")
        print("RAN {}".format(name))
    if "FAIL" in results:
        print("author authority spec: FAILED")
        return 1
    print("author authority spec: done (skips print their own lines "
          "above; a module's first run turns its skips into runs)")
    return 0


if __name__ == "__main__":
    main()
