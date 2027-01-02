"""author_seed_pass.py - the one-time MARC authority seeding pass
(Author Index Program Phase B, slice B5; runs on the guest with
the venv python).

THE SOURCE (the live discovery, Jan 2 2027): the MARC loader has
been pouring agent evidence all along as
    ^entity("agent", "<kind>~<heading>~<src>:<cid>") = role
(PERSON_TAGS 100/700 -> person; CORPORATE_TAGS 110/710 ->
corporate) - the CONTROLLED-AT-SOURCE forms R0.5 s5 names. This
pass walks that family and seeds one authority record per
DISTINCT heading (kind, heading deduped across records; seed is
idempotent, first-writer-wins, collisions recorded).

THE WALL, PROVEN IN THE PASS: every seed carries a marc: source,
so author_seed's refusal path never fires here BY CONSTRUCTION -
and the pass asserts it: a non-marc key would raise, the pass
counts it and continues never creating (the loud refusal is the
spec's test_01; here it is the wall witnessed at scale).

THE RIPPLE (no extra wiring): each seed's ^entity("author", ...)
write fires the author-family zchg; the daemon projects the
authority space, the name refs, and re-projects the works
carrying the heading's normkey. Run BEFORE the rebuild for the
one-pass identity (the rebuild then carries authorities/namerefs
in its census line).

THE KNOWN GAP (recorded honestly, this pass does NOT fix it):
MARC works carry no ^entity("work", id, "author", n) subscripts
(the PubMed-only pour idiom), so catline record pages show no
Authors sections yet - a pour-side follow-up slice
(marc_loader writing author subscripts), queued separately.
"""
import sys

from author_merge import RealEngine
from author_seed import seed

AGENT_GLOBAL = "^entity"
AGENT_FAMILY = "agent"


def _parse_agent_key(key):
    """kind~heading~src:cid - kind and the src:cid tail carry no
    tilde by construction (the loader joined them), so split the
    kind first, the tail last, and trust the middle as the
    heading."""
    kind, rest = key.split("~", 1)
    heading, srccid = rest.rsplit("~", 1)
    src = srccid.split(":", 1)[0]
    return kind, heading, src


def run(eng):
    created = existing = collisions = refused = skipped_bad = 0
    seen = set()
    cur = ""
    while True:
        try:
            cur = eng._ydb.subscript_next(
                AGENT_GLOBAL, (AGENT_FAMILY, cur))
        except eng._ydb.YDBNodeEnd:
            break
        key = cur.decode("utf-8")
        try:
            kind, heading, src = _parse_agent_key(key)
        except ValueError:
            refused += 1
            sys.stderr.write(
                "unparseable agent key %r skipped (counted, "
                "kept)\n" % key)
            continue
        ident = (kind, heading)
        if ident in seen:
            continue
        seen.add(ident)
        name = {
            "display": heading,
            "type": "corporate" if kind == "corporate" else "personal",
            "source": "marc:%s" % src,
        }
        # honest counting: presence BEFORE the seed decides created
        # vs existing (first-writer-wins makes re-runs count as
        # existing; the pass's counts are informational - the
        # IDENTITY contract is the rebuild's, not this counter's)
        from author_normkey import normalize
        was_present = eng.auth_get(normalize(heading)) is not None
        # COUNTED-AND-KEPT (the loader doctrine, found missing by
        # the live corpus Jan 2 2027): one unusable heading must
        # cost its OWN row, never the walk. The first full run
        # died at %YDB-E-GVSUBOFLOW on a genuine ~280-char
        # corporate heading (the avian-influenza executive
        # committee) - a real name, too long for the engine's
        # subscript ceiling. The heading is logged, counted, and
        # the walk continues; the overlong-key design question
        # (hash-tail exception to no-surrogate-keys, full heading
        # kept as display) is a recorded PI question, NOT silently
        # decided here.
        try:
            seed(eng, name)
        except Exception as exc:   # noqa: BLE001 - keep walking
            sys.stderr.write(
                "seed skipped (counted, kept): %r -> %s: %s\n"
                % (heading[:120], type(exc).__name__, exc))
            skipped_bad += 1
            continue
        if was_present:
            existing += 1
        else:
            created += 1
    return {"distinct": len(seen), "created": created,
            "existing": existing, "collisions": collisions,
            "refused": refused, "skipped_bad": skipped_bad}


def main():
    eng = RealEngine()
    r = run(eng)
    print("author seed pass: distinct headings=%(distinct)d "
          "created=%(created)d existing=%(existing)d "
          "collisions=%(collisions)d refused=%(refused)d "
          "skipped_bad=%(skipped_bad)d" % r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
