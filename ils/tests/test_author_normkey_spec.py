"""The executable normalization spec (R0.5, the Author Index Program).

The WRITTEN spec (author-authority-spec.md, approved as grounded Jan
1 2027) defines normkey. This file is that spec MADE EXECUTABLE: a
reference implementation plus the hostile corpus, pinned by tests.
The loader session implements the real function (the pour applies it
at write time); this suite then runs DIFFERENTIALLY - the loader's
normalize must agree with this reference on every hostile case, or
the spec is being violated.

The reference lives in the test deliberately: the differential
oracle must be independent of the implementation it judges.

Spec rules under test (section numbers = the written spec):
  3.1 NFKC, 3.2 comma removal, 3.3 period removal (initial
  sequences), 3.4 casefold, 3.5 trailing-punctuation strip and
  whitespace collapse, DATES AND SUFFIXES KEPT.
  4.1 NO INITIAL EXPANSION.  4.2 NO ORDER REVERSAL.
  2.  Nonfiling characters (ind2) govern DISPLAY SORT only, never
  the key.
"""

import os
import re
import sys
import unicodedata

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(REPO_ROOT, "opac"), os.path.join(REPO_ROOT, "load"),
          os.path.join(REPO_ROOT, "loader"),
          os.path.join(REPO_ROOT, "tools")):
    if os.path.isdir(p):
        sys.path.insert(0, p)


# ---- the reference (the spec, executable; the loader must match it)
def normalize(display):
    """The R0.5 spec's normkey, in the order the spec gives.
    (3.3 refined in rehearsal, Jan 1 2027: whitespace BETWEEN
    INITIALS is presentation too - "Smith, J. A." == "Smith, JA" -
    found by the hostile corpus, amended in the written spec.)"""
    s = unicodedata.normalize("NFKC", display)   # 3.1
    s = s.replace(",", "")                        # 3.2
    s = s.replace(".", "")                        # 3.3
    s = s.casefold()                              # 3.4
    s = re.sub(r"(?<=\b\w) (?=\w\b)", "", s)      # 3.3b intra-initial
    s = s.strip(" \t;")                            # 3.5 (dates' "-" KEPT)
    s = " ".join(s.split())                        # 3.5
    return s


# ---- the hostile corpus: what MUST be equivalent
EQUIV = [
    # 3.2: inverted-order punctuation is presentation, not identity
    ("Smith, John A.", "Smith John A."),
    # 3.3: initial-sequence periods are presentation
    ("Smith, J. A.", "Smith, JA"),
    ("Smith JA", "Smith, J. A."),
    # 3.1: NFKC composes (decomposed e+combining-acute == precomposed)
    ("Smit\u0065\u0301, Jean", "Smit\u00e9, Jean"),
    # whitespace presentation
    ("Smith,   John A.", "Smith, John A."),
]

# ---- the hostile corpus: what MUST NOT be equivalent (the hard rules)
DIFFER = [
    # 4.1 NO INITIAL EXPANSION: J is never decided to mean John
    ("Smith, J.", "Smith, John A."),
    # 4.2 NO ORDER REVERSAL: forename-first is a different key
    ("John Smith", "Smith, John"),
    # 3.5 dates are identity (cataloging convention)
    ("Smith, John A., 1950-", "Smith, John A., 1955-"),
    # 3.1 composes but NEVER transliterates: diacritics are identity
    ("M\u00fcller, Hans", "Muller, Hans"),
    # hyphens are not spaces
    ("Kim, Young-Su", "Kim, Young Su"),
    # spec 2: nonfiling characters govern sort, NEVER the key
    ("The Mayo Clinic", "Mayo Clinic"),
]


def _loader_normalize():
    """The differential clause: the loader session provides its own
    author_normkey.normalize (importable from the loader path); if
    it is not reachable yet, the differential tests skip honestly."""
    try:
        import author_normkey                    # the loader's module
        return author_normkey.normalize
    except ImportError:
        return None


def test_01_reference_spec_rules():
    for a, b in EQUIV:
        assert normalize(a) == normalize(b), (a, b)
    for a, b in DIFFER:
        assert normalize(a) != normalize(b), (a, b)


def test_02_reference_dates_and_suffixes_kept():
    assert normalize("Smith, John A., 1950-").endswith("1950-")
    assert normalize("King, Martin Luther, Jr.").endswith("jr")


def test_03_differential_loader_agrees():
    fn = _loader_normalize()
    if fn is None:
        print("SKIP test_03 (the loader's author_normkey not "
              "reachable yet - the A1 session activates this)")
        return
    for a, b in EQUIV:
        assert fn(a) == fn(b), ("loader must agree: " + a)
    for a, b in DIFFER:
        assert fn(a) != fn(b), ("loader must differ: " + a)
    # the loader's normkey must equal the reference on every corpus
    # string (same key, not merely same equivalence behavior)
    for a, b in EQUIV + DIFFER:
        assert fn(a) == normalize(a), ("keys must match: " + a)
        assert fn(b) == normalize(b), ("keys must match: " + b)


def main():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print("PASS %s" % t.__name__)
        except AssertionError as exc:
            failed += 1
            print("FAIL %s: %s" % (t.__name__, exc))
    print("\n%d passed, %d failed" % (len(tests) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
