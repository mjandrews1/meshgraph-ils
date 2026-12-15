#!/usr/bin/env python3
r"""avail_loader.py - Crossref + Unpaywall availability evidence (Phase 2,
the source-audit decision A, Mark's ruling Dec 14 2026: the availability
attribute - designed since the full-text ruling - finally gets its two
sources).

WHAT THIS WRITES (the binding strata contracts, pubmed_loader's shapes):

  ^entity("work", "PMID_<pmid>", "crossref")   = <license-url|none|notfound>~<asof>
  ^entity("work", "PMID_<pmid>", "unpaywall")  = <0|1>~<oa_status|notfound>~<asof>
  ^entity("work", "PMID_<pmid>", "availability") = PMC free | open access
                                                      | green-OA | paywalled
                                                      (derived; see below)
  ^record("avail", "PMID_<pmid>") = api~crossref.org+unpaywall.org~<asof>~
  ^load("avail", "asof") = <ts>; ^load("avail", "runs", <ts>) = csv summary

DESIGN CONTRACTS (recorded decisions, not re-derived here):

  * EVIDENCE vs DERIVED stays distinguishable (the retraction-edge
    rule's twin): the crossref/unpaywall attributes are IMPORTED
    EVIDENCE - each source's own determination, value-stamped with the
    fetch date; the availability attribute is DERIVED from evidence by
    the deterministic mapping recorded here and never from inference
    beyond it:
        pmcid present (pubmed_loader's own evidence)    -> "PMC free"
        unpaywall is_oa=1, oa_status in gold/hybrid/bronze -> "open access"
        unpaywall is_oa=1, oa_status=green              -> "green-OA"
        unpaywall is_oa=0                               -> "paywalled"
        unpaywall evidence absent or "notfound"         -> unchanged
        (the pubmed_loader placeholder "unknown" stays honest; a
        crossref license alone never derives availability - that
        would be inference from license text, deliberately not made).
    Embargo-end refinement of green-OA is future evidence work;
    "green-OA" is the honest granular floor today.
  * NO IDENTITY MERGING (the anti-fix clause): the DOI is an
    ATTRIBUTE of our own work record; the join is identifier equality
    onto ^entity("work", ...). No serial joins, no author joins, no
    cross-source record identity is created or merged - crossref and
    unpaywall namespaces never enter ours.
  * CHURN-FREE RE-RUNS (binding): evidence and availability writes go
    through data-part gates - the fetch DATE is excluded from the
    comparison, so re-fetching unchanged evidence writes NOTHING (no
    ^zchg churn, the pubmed_loader skip-if-unchanged contract). A
    changed payload rewrites with a fresh date; an unchanged one
    keeps its original stamp (the stamp records when the DATA was
    last confirmed, which is the honest meaning of the field).
  * STABLE-404 = NEGATIVE EVIDENCE, not a retry loop: a DOI missing
    from a source is stable; "notfound" is WRITTEN so the DOI never
    re-fetches forever. A transient (429/5xx/network) writes NOTHING:
    the DOI stays evidence-absent and the next run retries it - the
    cursor design self-heals.
  * PER-SOURCE FAILURE ISOLATION: crossref and unpaywall fetch
    independently; one being down never blocks the other's evidence
    or the derived attribute (derived from what exists).
  * BUDGET + ORDER: works are walked in subscript order; a work
    needs attention when EITHER evidence is absent (or --recheck
    forces all); --max stops after N attended works (the initial
    fill is an operator-run marathon, not one heroic run;
    maintenance runs are tiny - only works born since last week).
  * POLITE POOLS (data-sources.md, Dec 14 2026): crossref gets
    ?mailto= (polite pool; absent = public pool with a warning);
    unpaywall REQUIRES ?email= - never invented: a PRE-SCAN raises
    fail-before-mutation when unpaywall work is pending and no
    email is in force (nothing written first).
  * Loaders WRITE GLOBALS ONLY; superseded evidence is kept (never
    killed); trusted-source aborts are LOUD.

SOURCES (live API shapes, verified against both docs Dec 14 2026):
  Crossref REST:  GET https://api.crossref.org/works/<doi>?mailto=<m>
                  200 -> message.license[0].URL (license array may be
                  absent = no license assertion); 404 = unknown DOI.
  Unpaywall v2:   GET https://api.unpaywall.org/v2/<doi>?email=<m>
                  200 -> is_oa (bool), oa_status in {gold, hybrid,
                  bronze, green, closed}; 404 = unknown DOI.
"""

import argparse
import json
import os
import sys
import time

try:  # engine_access sits one directory up in the repo layout
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from ils.load.engine_access import ensure_ydb_env, yget, yset
except ImportError:  # pragma: no cover - package-form imports
    from load.engine_access import ensure_ydb_env, yget, yset

CROSSREF_API = "https://api.crossref.org/works/"
UNPAYWALL_API = "https://api.unpaywall.org/v2/"
ENTITY_GLOBAL = "^entity"
WORK_FAMILY = "work"
REC_GLOBAL = "^record"
REC_FAMILY = "avail"
LOAD_GLOBAL = "^load"
LOAD_FAMILY = "avail"
HTTP_TIMEOUT_S = 30.0
OA_OPEN = frozenset({"gold", "hybrid", "bronze"})


def http_json(url):
    """One GET returning (status, parsed-json-or-None). Module-level
    seam: tests monkeypatch this; production uses stdlib urllib."""
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_S) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, json.loads(body) if body else None
        except ValueError:
            return exc.code, None
    except (urllib.error.URLError, ValueError):
        return None, None  # network-level transient: no evidence, retried


def _data_part(value):
    """Evidence value without the trailing as-of date field (the churn
    gate compares DATA, never the stamp)."""
    if value is None:
        return None
    return value.rsplit("~", 1)[0]


def fetch_crossref(doi, mailto):
    """(payload, error): payload None = transient (retry next run);
    'notfound~<date>' = stable negative evidence."""
    url = CROSSREF_API + doi + ("?mailto=" + mailto if mailto else "")
    status, doc = http_json(url)
    asof = time.strftime("%Y-%m-%d", time.gmtime())
    if status == 404:
        return "notfound~" + asof, None
    if status != 200 or not isinstance(doc, dict):
        return None, "crossref status=%s" % status
    try:
        lic = doc["message"].get("license") or []
        lic_url = lic[0].get("URL", "") if lic else ""
    except (KeyError, TypeError, IndexError):
        return None, "crossref shape"
    return (lic_url or "none") + "~" + asof, None


def fetch_unpaywall(doi, email):
    """Same contract as fetch_crossref."""
    url = UNPAYWALL_API + doi + "?email=" + email
    status, doc = http_json(url)
    asof = time.strftime("%Y-%m-%d", time.gmtime())
    if status == 404:
        return "notfound~" + asof, None
    if status != 200 or not isinstance(doc, dict):
        return None, "unpaywall status=%s" % status
    is_oa = doc.get("is_oa")
    oa_status = doc.get("oa_status")
    if not isinstance(is_oa, bool) or not isinstance(oa_status, str):
        return None, "unpaywall shape"
    return "%d~%s~%s" % (1 if is_oa else 0, oa_status, asof), None


def derive_availability(pmcid, unpaywall_evidence):
    """The recorded deterministic mapping (docstring contract); None =
    no determination (leave the placeholder honest)."""
    if pmcid:
        return "PMC free"
    if not unpaywall_evidence:
        return None
    data = unpaywall_evidence.rsplit("~", 1)[0]
    if data == "notfound":
        return None  # unpaywall does not know the DOI
    parts = data.split("~")
    if len(parts) < 2:
        return None
    is_oa, oa_status = parts[0], parts[1]
    if is_oa == "1":
        return "open access" if oa_status in OA_OPEN else "green-OA"
    return "paywalled"


def iter_works(ydb):
    """Walk ^entity("work") first-level subscripts in subscript order
    (the caret-form subscript_next + YDBNodeEnd advance idiom, the
    coverage-ledger walk; the cursor rides the LAST position)."""
    cur = ""
    while True:
        try:
            nxt = ydb.subscript_next(ENTITY_GLOBAL, [WORK_FAMILY, cur])
        except ydb.YDBNodeEnd:
            return
        cur = nxt.decode("utf-8") if isinstance(nxt, bytes) else nxt
        yield cur


def needs_attention(ydb, wid, recheck):
    """A work needs attending when either evidence is absent (or
    --recheck). Works without a DOI never do (pubmed_loader already
    wrote "paywalled" for them)."""
    if yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "doi")) is None:
        return False
    if recheck:
        return True
    if yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "crossref")) is None:
        return True
    if yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "unpaywall")) is None:
        return True
    return False


def attend_work(ydb, wid, email, mailto, sleep_s, recheck=False):
    """Process one work; returns a counters dict. Reads/writes through
    engine_access (caret-form, str values). With recheck, existing
    evidence is re-fetched but only REWRITTEN when its data part
    changed (the churn-free contract; unchanged evidence keeps its
    original stamp - no ^zchg churn on re-runs)."""
    c = dict.fromkeys(
        ("writes", "skips", "errors", "fetched_cr", "fetched_up"), 0)
    doi = yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "doi"))

    cr_cur = yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "crossref"))
    if cr_cur is None or recheck:
        payload, err = fetch_crossref(doi, mailto)
        c["fetched_cr"] = 1
        if err:
            c["errors"] += 1
        elif payload is not None:
            if cr_cur is None or _data_part(cr_cur) != _data_part(payload):
                yset(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "crossref"), payload)
                c["writes"] += 1
            else:
                c["skips"] += 1  # data unchanged: keep the original stamp
        if sleep_s:
            time.sleep(sleep_s)
    else:
        c["skips"] += 1

    up_cur = yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "unpaywall"))
    if up_cur is None or recheck:
        payload, err = fetch_unpaywall(doi, email)
        c["fetched_up"] = 1
        if err:
            c["errors"] += 1
        elif payload is not None:
            if up_cur is None or _data_part(up_cur) != _data_part(payload):
                yset(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "unpaywall"), payload)
                c["writes"] += 1
            else:
                c["skips"] += 1  # data unchanged: keep the original stamp
            up_cur = payload  # derive from CURRENT truth, never stale
        if sleep_s:
            time.sleep(sleep_s)
    else:
        c["skips"] += 1

    pmcid = yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "pmcid")) or ""
    avail = derive_availability(pmcid, up_cur)
    cur_avail = yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "availability"))
    if avail is None or cur_avail == avail:
        c["skips"] += 1
        return c
    yset(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "availability"), avail)
    c["writes"] += 1
    yset(ydb, REC_GLOBAL, (REC_FAMILY, wid),
         "api~crossref.org+unpaywall.org~%s~"
         % time.strftime("%Y-%m-%d", time.gmtime()))
    return c


def main(argv=None, ydb=None):
    ap = argparse.ArgumentParser(
        description="Crossref + Unpaywall availability evidence load "
                    "(the availability attribute's two sources)")
    ap.add_argument("--max", type=int, default=0,
                    help="stop after N attended works (the initial fill "
                         "is a marathon; 0 = all)")
    ap.add_argument("--recheck", action="store_true",
                    help="re-fetch even works carrying evidence "
                         "(data-part churn gates still apply)")
    ap.add_argument("--sleep", type=float, default=0.5,
                    help="polite-pool pause between API calls (seconds)")
    ap.add_argument("--email", default=os.environ.get("UNPAYWALL_EMAIL", ""),
                    help="Unpaywall REQUIRES a contact email (env "
                         "UNPAYWALL_EMAIL accepted)")
    ap.add_argument("--mailto", default=os.environ.get("CROSSREF_MAILTO", ""),
                    help="crossref polite pool (env CROSSREF_MAILTO accepted)")
    args = ap.parse_args(argv)
    if ydb is None:
        ydb = ensure_ydb_env()

    email = args.email.strip()
    mailto = args.mailto.strip()
    if not mailto:
        print("  WARNING: no crossref mailto: riding the public pool "
              "(polite pool needs CROSSREF_MAILTO or --mailto)")

    # PRE-SCAN, fail-before-mutation: if ANY work needs unpaywall
    # evidence and no email is in force, raise before anything is
    # written (the email is required by the source's terms and never
    # invented).
    if not email:
        for wid in iter_works(ydb):
            if yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "doi")) is not None \
                    and yget(ydb, ENTITY_GLOBAL,
                             (WORK_FAMILY, wid, "unpaywall")) is None:
                raise RuntimeError(
                    "unpaywall evidence pending and no --email/"
                    "UNPAYWALL_EMAIL in force: an email is REQUIRED by "
                    "the source's terms and never invented - pass "
                    "--email and re-run (fail-before-mutation; "
                    "nothing written)")
        # nothing pending: an all-evidence re-check (crossref-only or
        # availability re-derivation) may proceed without unpaywall

    attended = works = no_doi = writes = skips = errors = 0
    fetched_cr = fetched_up = 0
    t0 = time.perf_counter()
    ts = int(time.time())
    asof = time.strftime("%Y-%m-%d", time.gmtime())

    for wid in iter_works(ydb):
        works += 1
        if not needs_attention(ydb, wid, args.recheck):
            if yget(ydb, ENTITY_GLOBAL, (WORK_FAMILY, wid, "doi")) is None:
                no_doi += 1
            continue
        if args.max and attended >= args.max:
            break
        c = attend_work(ydb, wid, email, mailto, args.sleep if args.sleep else 0,
                        recheck=args.recheck)
        attended += 1
        writes += c["writes"]
        skips += c["skips"]
        errors += c["errors"]
        fetched_cr += c["fetched_cr"]
        fetched_up += c["fetched_up"]

    elapsed = time.perf_counter() - t0
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "asof"), str(ts))
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "works"), str(works))
    yset(ydb, LOAD_GLOBAL, (LOAD_FAMILY, "runs", str(ts)),
         "%s,%d,%d,%d,%d,%d,%d,%d,%.1f/s,%s"
         % (asof, works, attended, writes, skips, errors, fetched_cr,
            fetched_up, attended / elapsed if elapsed > 0 else 0.0,
            "partial" if (args.max and attended >= args.max) else "full"))

    print("avail load: works=%d attended=%d no-doi=%d" % (works, attended, no_doi))
    print("  evidence: fetched=%d (cr=%d up=%d) writes=%d skipped=%d errors=%d"
          % (fetched_cr + fetched_up, fetched_cr, fetched_up, writes,
             skips, errors))
    print("  rate: %.1f attended/s over %.1fs"
          % (attended / elapsed if elapsed > 0 else 0.0, elapsed))
    if attended and errors and not writes and errors >= 2 * attended:
        print("  FAIL: every fetch errored - loud exit (partial evidence "
              "is honest, total failure is not)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
