"""naco_export.py - the LC/NAF-compatible authority record shape
(Author Index Program Phase B, slice B4; the spec's test_05
contract): the export form that can ride whatever institutional
contribution path opens (the research, Jan 2 2027: NACO
participation is institutional/funnel-based - Creighton's PCC
membership is the practical vehicle; the heading key never
changes at export time, R0.5 s3).

THE SHAPE (MARC authority semantics, LC/NAF-compatible):
  1XX  the authorized heading (100 personal / 110 corporate) -
       the display form verbatim, never the key re-dressed
  4XX  the see-from variants (400/410) - every linked name string
       EXCEPT the heading's own self-ref (a heading is not its own
       see-from)
  670  source citations - where the record's evidence came from
       (the pour provenance: the controlled source + first-seen
       stamp; the judgment register remains the full audit trail
       and the citations cite it by reference, not by copy)

The dict is the machine shape (the spec pins it); serialize() is
the exchange shape (one 1XX line, 4XX lines, 670 lines - the
subfield coding is deliberately minimal: $a only, the honest v1;
full MARC 1XX/4XX subfield structure belongs to the contribution
slice that first needs it).
"""


def record(eng, auth_id):
    """The authority record for one heading, LC/NAF-shaped."""
    v = eng.auth_get(auth_id)
    if v is None:
        raise ValueError(
            "naco_export: no authority record for %r (never invent "
            "a heading at export time)" % auth_id)
    display, type_, source, created = (v.split("~", 3) + ["", "", "", ""])[:4]
    heading_tag = "110" if type_ == "corporate" else "100"
    see_froms = sorted(k for k in eng.refs_for(auth_id)
                       if k != auth_id)
    return {
        "auth_id": auth_id,
        heading_tag: display,
        "type": type_ or "personal",
        # the self-ref is the heading itself, not a variant: a
        # heading is never its own see-from
        "400" if type_ != "corporate" else "410": see_froms,
        "670": [{
            "source": source,
            "citation": "MeshGraph ILS catalog record; authority "
                        "seeded%s first seen %s" % (
                            "" if created else ",",
                            created or "unknown"),
        }],
    }


def serialize(rec):
    """The exchange form: one record, MARC-flavored lines. $a only
    (the honest v1); the contribution slice that first needs full
    subfield structure extends THIS, never the dict shape."""
    tag = "100" if rec["type"] != "corporate" else "110"
    vtag = "400" if rec["type"] != "corporate" else "410"
    lines = ["%s 0_ $a %s" % (tag, rec[tag])]
    for variant in rec[vtag]:
        lines.append("%s 0_ $a %s" % (vtag, variant))
    for src in rec["670"]:
        lines.append("670 __ $a %s $b %s" % (src["source"],
                                            src["citation"]))
    return "\n".join(lines) + "\n"


def main(argv=None):
    """The export CLI (guest, venv python): one heading or all."""
    import argparse
    import sys
    from author_merge import RealEngine
    ap = argparse.ArgumentParser(
        description="Export authority records, LC/NAF-shaped "
                    "(1XX/4XX/670s).")
    ap.add_argument("--auth-id", help="one heading (its key)")
    ap.add_argument("--out", default="-",
                    help="output file ('-' = stdout)")
    args = ap.parse_args(argv)
    eng = RealEngine()
    out = []
    if args.auth_id:
        out.append(serialize(record(eng, args.auth_id)))
    else:
        for aid in sorted(eng.all_authorities()):
            out.append(serialize(record(eng, aid)))
    text = "".join(out)
    if args.out == "-":
        sys.stdout.write(text)
    else:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("exported %d records to %s" % (len(out), args.out))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
