"""author_seed.py - the MARC authority seeding + the exact-key
auto-link (Author Index Program Phase B, slice B1; the executable
spec test_author_authority_spec.py is the contract).

R0.5 SECTION 5, ENFORCED HERE (not re-derived):
  * MARC-derived names (100/700/110/710 - controlled at source)
    CREATE authority records: ^entity("author", auth_id) =
    display~type~source~created, plus the heading's own see-from ref
    ^authRef(auth_id) = auth_id. auth_id IS the normalized key of
    the authorized heading - no surrogate keys (the heading is the
    identity).
  * PubMed-derived names NEVER create. seed() REFUSES a pubmed
    source LOUDLY (ValueError) - never silently skipped, and a
    refused action writes NO register row (the spec pins this).
  * Auto-link is EXACT-KEY ONLY: autolink() returns the ^authRef
    hit or "". "Smith JA" does not join "Smith, John A., 1950-";
    initial expansion and order reversal are recorded human
    decisions (author_merge), never rules.

ENGINE INTERFACE (deliberately adapter-free): the module works
over ANY object exposing auth_get/auth_set/ref_get/ref_set/
judge_append - the spec's StubEngine in rehearsal, RealEngine
(author_merge.RealEngine on the guest) in production. The created
stamp is UTC ISO, information-bearing (the register carries the
authoritative ts; this one identifies the record's origin).
"""
import time

from author_normkey import normalize


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def seed(eng, name):
    """Create the authority record for one MARC-derived name.

    name: {"display": str, "type": "personal"|"corporate",
           "source": str}.  The source MUST be a controlled (MARC)
    source; anything else - pubmed in particular - is refused.
    Idempotent: re-seeding an existing heading re-derives the same
    record and writes NOTHING new (no register growth on re-pour,
    the pour-twice discipline).
    """
    source = name.get("source", "")
    if not source.startswith("marc"):
        raise ValueError(
            "author_seed refuses a non-MARC source %r (R0.5 s5: "
            "PubMed names never create authority records; they may "
            "only join existing ones by exact key match)" % source)
    display = name["display"]
    auth_id = normalize(display)
    if not auth_id:
        raise ValueError("empty normkey from display %r" % display)
    existing = eng.auth_get(auth_id)
    record = "~".join((display, name.get("type", "personal"),
                       source, _now()))
    if existing is None:
        eng.auth_set(auth_id, record)
        eng.ref_set(auth_id, auth_id)     # the heading's own ref
        eng.judge_append(_register_line(
            "seed", auth_id, source=source))
    elif existing.split("~", 3)[:3] != record.split("~", 3)[:3]:
        # same key, different display/type/source: the later pour
        # does NOT overwrite (first-writer-wins, evidence never
        # mutated); the collision is recorded for review.
        eng.judge_append(_register_line(
            "seed-collision", auth_id, source=source))
    return auth_id


def autolink(eng, normkey):
    """The conservative blocking function: exact ^authRef hit or "".
    This is the ONLY way a poured name acquires an auth_id without
    a human judgment (R0.5 s5; the disambiguation literature's
    blocking discipline, at authority level)."""
    hit = eng.ref_get(normkey)
    return hit if hit else ""


def _register_line(action, auth_id, **args):
    """One register record: ts~operator~action~auth_id~args. The
    operator for seeding is the SOURCE SYSTEM (a pour is not a
    human judgment; the register still records it - provenance of
    authority creation is part of the audit trail)."""
    extra = ";".join("%s=%s" % kv for kv in sorted(args.items()))
    return "~".join((_now(), "pour:" + action, action, auth_id, extra))
