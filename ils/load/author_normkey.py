"""author_normkey.py - the R0.5 normalization function, Author Index
Program Phase A (the loader slice; Mark's approved-as-grounded spec,
Jan 1 2027).

ONE FUNCTION, ONE HOME: the pour and the sync daemon apply THIS
normalize() at write time; serve never normalizes (the work_author
tuple carries the precomputed normkey column; the display form is
never mutated).

THE ORACLE: ils/tests/test_author_normkey_spec.py holds the spec's
executable reference plus the hostile corpus, and runs
DIFFERENTIALLY against this module (test_03) - this function must
match the reference KEY-FOR-KEY on every corpus string. The hard
rules (NO INITIAL EXPANSION, NO ORDER REVERSAL) are the literature's
own warnings, followed literally.
"""
import re
import unicodedata


def normalize(display):
    """The R0.5 spec's normkey, in the order the spec gives.

    3.1 NFKC, 3.2 comma removal, 3.3 period removal + intra-initial
    whitespace collapse (the rehearsal refinement: "Smith, J. A." ==
    "Smith, JA"), 3.4 casefold, 3.5 trailing-punctuation strip and
    whitespace collapse, DATES AND SUFFIXES KEPT (they are identity,
    by cataloging convention). Diacritics compose but never
    transliterate; nonfiling characters never enter the key (they
    govern display sort only).
    """
    s = unicodedata.normalize("NFKC", display)   # 3.1
    s = s.replace(",", "")                        # 3.2
    s = s.replace(".", "")                        # 3.3
    s = s.casefold()                              # 3.4
    s = re.sub(r"(?<=\b\w) (?=\w\b)", "", s)      # 3.3b intra-initial
    s = s.strip(" \t;")                            # 3.5 (dates' "-" KEPT)
    s = " ".join(s.split())                        # 3.5
    return s
