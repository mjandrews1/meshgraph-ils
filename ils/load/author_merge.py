"""author_merge.py - the judgments module (Author Index Program
Phase B, slice B1): the ONLY write path for human name-vs-person
decisions. The CLI and the admin UI are both thin shells over
these functions (Mark's Jan 2 2027 B0 ruling: one module, two
surfaces - the register discipline cannot fork).

THE CONTRACT (test_author_authority_spec.py test_03, the spec):
  * RATIONALE REQUIRED on every action - no rationale, no write
    (ValueError; a judgment without a reason is not a judgment).
  * EFFECTS IDEMPOTENT, REGISTER APPEND-ONLY: repeating an action
    is a recorded no-op on the store, a new line in the register.
  * NO REGISTER MUTATORS: this module exposes none; the register
    is the audit trail (the spec asserts the absence).

ENGINE INTERFACE: any object with auth_get/auth_set/ref_get/
ref_set/ref_del/judge_append (the spec's StubEngine in rehearsal;
RealEngine here for the guest CLI - the caret-form globals via
engine_access, whose lessons (caret names, env bootstrap, byte
decode) are inherited, not relearned).
"""
import argparse
import sys
import time

from author_normkey import normalize


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _require_rationale(rationale):
    if not (rationale or "").strip():
        raise ValueError(
            "author_merge: NO RATIONALE, NO WRITE - a judgment "
            "without a reason is not a judgment (R0.5; the "
            "register is the audit trail)")


def _record(eng, operator, action, auth_id, rationale, args=""):
    eng.judge_append("~".join(
        (_now(), operator, action, auth_id, args,
         rationale.strip())))


def create(eng, display, type_, source, operator, rationale):
    """Create an authority record with its own see-from ref.
    Returns the auth_id (the normalized key of the heading)."""
    _require_rationale(rationale)
    auth_id = normalize(display)
    if not auth_id:
        raise ValueError("empty normkey from display %r" % display)
    if eng.auth_get(auth_id) is not None:
        # idempotent: the heading exists; record the intent only
        _record(eng, operator, "create-repeat", auth_id, rationale)
        return auth_id
    eng.auth_set(auth_id, "~".join((display, type_, source, _now())))
    eng.ref_set(auth_id, auth_id)
    _record(eng, operator, "create", auth_id, rationale,
            args="type=%s;source=%s" % (type_, source))
    _record(eng, operator, "selfref", auth_id, rationale)
    return auth_id


def link(eng, variant, auth_id, operator, rationale):
    """Record a SYNONYM (R0.5 s7): variant string -> existing
    heading. The variant is normalized here (the key is the key);
    the heading must EXIST (a variant may not create)."""
    _require_rationale(rationale)
    if eng.auth_get(auth_id) is None:
        raise ValueError(
            "link refuses heading %r: no such authority record - "
            "create() it first (a variant may not create)" % auth_id)
    normkey = normalize(variant)
    _record(eng, operator, "link", auth_id, rationale,
            args="variant=%s" % normkey)
    if eng.ref_get(normkey) == auth_id:
        return auth_id            # idempotent effect, recorded intent
    eng.ref_set(normkey, auth_id)
    return auth_id


def split(eng, variant, operator, rationale):
    """Remove a WRONG variant link (the homonym discovery: the
    string pointed at the wrong heading). The register keeps the
    removal; the store reverts to uncontrolled for that string."""
    _require_rationale(rationale)
    normkey = normalize(variant)
    target = eng.ref_get(normkey)
    _record(eng, operator, "split", target or "", rationale,
            args="variant=%s" % normkey)
    eng.ref_del(normkey)
    return normkey


# ---- the guest engine adapter (caret-form globals) ----

class RealEngine:
    """^entity("author", auth_id) / ^authRef(normkey) /
    ^authJudge(seq) over the live YottaDB engine. Uses
    engine_access (the structural home for the caret-form lessons);
    import is lazy so rehearsal (no binding) stays possible."""

    def __init__(self):
        import engine_access
        self._ea = engine_access
        self._ydb = engine_access.ensure_ydb_env()

    def auth_get(self, auth_id):
        v = self._ydb.get("^entity", ("author", auth_id))
        return v.decode("utf-8") if v is not None else None

    def auth_set(self, auth_id, value):
        self._ydb.set("^entity", ("author", auth_id), value)

    def ref_get(self, normkey):
        v = self._ydb.get("^authRef", (normkey,))
        return v.decode("utf-8") if v is not None else None

    def ref_set(self, normkey, auth_id):
        """ONE ACTION, TWO INDEXES OF ONE FACT (the B2 design
        fact): ^authRef(normkey)=auth_id is the forward map the
        pour-time auto-link reads; ^entity("author", auth_id,
        "ref", normkey)=1 is the reverse set under the
        trigger-watched global, so the daemon's author-family
        reconcile learns of the change and ripples the affected
        works. Both written together here, reconciled together by
        the same projections; neither exists without the other."""
        self._ydb.set("^authRef", (normkey,), auth_id)
        self._ydb.set("^entity", ("author", auth_id, "ref", normkey), "1")

    def ref_del(self, normkey):
        """The split path: remove the forward map and the reverse
        set entry together (the reverse set is walked by normkey
        under the heading - the caller's split knows only the
        normkey, so the reverse entry is found by reading the
        forward map first: one honest read, then two deletes)."""
        target = self.ref_get(normkey)
        self._ydb.delete("^authRef", (normkey,))
        if target is not None:
            self._ydb.delete("^entity", ("author", target, "ref", normkey))

    def judge_append(self, line):
        """Append one register record under ^authJudge(<zero-padded
        seq>). THE NULL-SUBSCRIPT TRAP (found live by the first seed
        pass, Jan 2 2027, %YDB-E-NULSUBSC): a single-level global
        cannot take the empty-string subscript the daemon's walks
        use legally (there the '' rides LAST among several
        subscripts); here the walk on an EMPTY global ends with seq
        still '' and the set is refused. So: walk to the last
        record with the same '' -last idiom (legal on ^authJudge
        because the walk never SETS it), then number from 1,
        zero-padded to 8 - string $ORDER walks the register in
        true chronological order (unpadded strings would sort
        '10' before '2')."""
        last = ""
        while True:
            try:
                nxt = self._ydb.subscript_next("^authJudge", (last,))
            except self._ydb.YDBNodeEnd:
                break
            last = nxt
        n = (int(last) + 1) if last else 1
        self._ydb.set("^authJudge", ("%08d" % n,), line)
        return n

    def refs_for(self, auth_id):
        """The reverse set for one heading (the B2 dual-write's
        entity side): ^entity("author", auth_id, "ref", normkey).
        naco_export's see-froms and the daemon's reconcile both
        read this shape."""
        out = []
        n = ""
        while True:
            try:
                n = self._ydb.subscript_next(
                    "^entity", ("author", auth_id, "ref", n))
            except self._ydb.YDBNodeEnd:
                break
            out.append(n.decode("utf-8"))
        return out

    def all_authorities(self):
        """Every heading key (the export-all walk)."""
        out = []
        cur = ""
        while True:
            try:
                cur = self._ydb.subscript_next(
                    "^entity", ("author", cur))
            except self._ydb.YDBNodeEnd:
                break
            out.append(cur.decode("utf-8"))
        return out


def main(argv=None):
    """The CLI surface (B0 ruling: CLI AND UI). Runs on the guest
    with the venv python (the loader env). Every action demands
    --operator and --rationale; the register records both."""
    ap = argparse.ArgumentParser(
        description="The author judgments CLI (one module, two "
                    "surfaces; the admin UI calls the same "
                    "functions).")
    sub = ap.add_subparsers(dest="action", required=True)
    for name in ("create", "link", "split"):
        s = sub.add_parser(name)
        s.add_argument("--operator", required=True,
                       help="who is judging (recorded)")
        s.add_argument("--rationale", required=True,
                       help="why (recorded; no rationale, no write)")
        if name == "create":
            s.add_argument("display")
            s.add_argument("--type", default="personal",
                           choices=("personal", "corporate"))
            s.add_argument("--source", default="naco",
                           help="provenance of the heading")
        else:
            s.add_argument("variant")
            if name == "link":
                s.add_argument("auth_id")
    args = ap.parse_args(argv)
    eng = RealEngine()
    if args.action == "create":
        aid = create(eng, args.display, args.type, args.source,
                     operator=args.operator, rationale=args.rationale)
    elif args.action == "link":
        aid = link(eng, args.variant, args.auth_id,
                   operator=args.operator, rationale=args.rationale)
    else:
        aid = split(eng, args.variant,
                    operator=args.operator, rationale=args.rationale)
    print("auth_id: %s" % aid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
