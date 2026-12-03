#!/usr/bin/env python3
r"""marc_loader.py - NLM CatLine/SerLine MARCXML load (Phase 2 catalog slice).

Loads NLM catalog records (CatfilePlus monographs, Serfile serials; the
two CatLine/SerLine products) into the Phase 2 catalog strata globals.
Files come from the NLM lease products (ftp.nlm.nih.gov/projects/
catpluslease/, /projects/serfilelease/) as MARCXML, plain or gzip;
this loader parses local files (--file, repeatable), it never downloads.

Design contracts honored (recorded decisions, not re-derived here):
  * Binding ER schema is the authority (ils-design.md):
      ^entity("serial", <key>)                  = title
      ^entity("serial", <key>, <attr>[, <n>])  = attribute
      ^entity("work", "catline:<c_id>")        = title
      ^entity("agent", "kind~heading~src:c_id")= role
      ^issn(<norm raw ISSN>)                    = serial key (redirect)
      ^suc(<serial key>, <seq>)                 = tag~key-or-unresolved~title
      ^meshEdge(<work|serial key>, <dui>, <ver>) = catalog_indexed
      ^meshEdge(<work|serial key>, <dui>, <ver>, <qui>) = unrated
      ^record("marc", <c_id>)                  = marcxml~<src>~<asof>~<c_id>
  * LEADER-SOURCE OWNERSHIP: leader pos7 's' is serial processing and is
    ONLY applied from --source serline; any other pos7 is monograph
    processing and is ONLY applied from --source catline. A mismatch is
    skip+WARN-counted, never an abort (the mixed monthlies are 72%
    monographs by live census). By construction the 27,544-record
    Serfile/CatfilePlus 001 overlap (live-census, includes 0402304,
    first record of BOTH base files) can never double-apply: each line
    owns exactly what its leader says.
  * Serial identity: the ISSN-L (022$l) is the ONLY ISSN that may key a
    serial (binding rule). A serial without $l gets a LOCAL key
    "serline:<c_id>" - record-attached, never merged. RAW 022 forms
    ($a correct, $y incorrect, $z canceled; $2 is dirty, live-census,
    ignored) are ^issn REDIRECTS to the serial's key, never keys
    themselves. A raw-ISSN-keyed serial must never exist (anti-fix).
  * Works: keyed "catline:<c_id>" ALWAYS; the 010 LCCN is an ATTRIBUTE
    (live: catplus is 23.2% LCCN'd; the same LCCN even repeats across
    109 chunk-1 record pairs - it is not a work key). 999$a is stored
    as "collection" (AUTH/NOC/WDN/HSTAR/KIE/... partner discriminator).
  * IDXDEL SEMANTICS (refresh slice, Dec 2 2026, Mark's confirmed
    decision: tombstone ledger). A monthly delete notification writes
    a FIRST-SIGHTING deletion ledger entry ^load("idxdel", <c_id>) =
    <asof> - the deletion date is bounded by the first file that
    carried it (the 753-entry lists repeat identically in every
    monthly regardless of product). Entities and edges are NEVER
    touched (the superseded-kept doctrine); the OPAC reads none of
    this today. Tombstones only records this graph holds; an IDXDEL
    for a record never loaded is a DEFERRED deletion, counted + WARNed
    (the not-yet-loaded catplus chunks 2-4 case). A later live record
    with the same c_id revives the record node normally and clears
    the ledger entry (revival counted).
  * SHARED-022$l MERGES ARE COUNTED, NEVER SPLIT: when two serial
    records in one run claim the same ISSN-L key, the second merges
    onto the existing key by construction (ISSN-L uniqueness; live
    census 158 keys / 174 merged records at the base load) and the
    run counts + WARNs the merge; the lineage adjudication is
    ils/tools/diag_shared_l.py (record-only staff tool).
  * Agents are typed, record-scoped evidence, NOT identities: the
    composite key kind~heading~src:c_id IS the no-identity rule. No
    ^link, no ^linkIdx, no matching, no cross-source identity (the
    offline linking job owns all of that). Headings: person = $a (+$c
    +$d), corporate = $a (+every $b); the skeleton's lc=ind2 flag is
    dropped (live-dead: author-field ind2 is always blank).
  * MeSH headings: 6XX with ind2=2 (650 topical, 651 geographic, 655
    genre; $x subdivisions landed with the item-13 qualifier-enrichment
    slice) resolve against the MeSH preferred-term reverse map built from
    ^entity("mesh", <dui>) at load time (D-UIs only: qualifier nodes
    share the family and are excluded from the descriptor map by the
    UI gate). Resolved headings write
    ^meshEdge(...)= "catalog_indexed" (the new indexing status for
    catalog-recorded indexing; the query gate widens at the serving
    slice) and ^entity(...,"indexing_status")= "catalog_indexed". An
    UNRESOLVED heading has no DUI, so no edge is possible: it is kept
    as typed evidence ^entity(<key>,"unresolved_heading",<n>)=<raw
    heading>, counted+WARNed (live: 64/65 sampled headings resolve;
    the miss was a 655 genre term - kept, not dropped).
  * QUALIFIER SUBDIVISIONS (item 13, Mark's confirmed scope decision):
    each $x of a 6XX ind2=2 field resolves through a SEPARATE
    qualifier reverse map built from the qualifier nodes
    (^entity("mesh", <qui>), Q-UIs only). The map is LOWERCASE-keyed -
    a live NLM fact: all 76 qualifier preferred terms are lowercase
    while MARC $x capitalizes ("History" vs "history"); this is the
    deliberate contrast with the descriptor map, which stays
    exact-cased (trim_heading NEVER lowercases). An UNRESOLVED $x has
    no QUI, so no leaf is possible: it is kept as typed evidence
    ^entity(<key>,"unresolved_subdivision",<n>)=<dui-or-unresolved>~<raw
    $x>, counted+WARNed, never dropped (mirrors unresolved_heading).
    A resolved pair writes the depth-4 leaf
    ^meshEdge(key,dui,ver,qui)= "unrated": the verdict vocabulary is
    {"major","minor"} (PubMed's MajorTopicYN) plus "unrated" - the MARC
    source carries NO major-topic concept, and "unrated" is a named
    constant, never a guess and never a fabricated Y or N. The bare
    descriptor edge is written FIRST (the parent exists by
    construction) and its value stays catalog_indexed; status is never
    duplicated on the leaf. A resolved (dui,qui) pair ABSENT from the
    MeSH adjacency (^entity("mesh",dui,"qual",qui), loaded by
    mesh_loader from desc's AllowableQualifiersList) is kept +
    WARN-counted, never dropped: the record's assertion is evidence,
    and the count is a fact about catalog-vs-thesaurus drift.
  * QUAL ALIAS MAP (Dec 3 2026, queue item 4, Mark's confirmed policy:
    MAP AND REPORT, BOTH): qual_alias.json (versioned repo data next
    to this loader) carries two RECORDED classes, nothing else:
    (1) qualifier_form_aliases: a $x form that misses the authority
    map but is a KNOWN alias of a real qualifier term (NLM's own
    near-neighbors like "pathophysiology"->"physiopathology", plus
    defensible dirt like "stastistics & numerical data"->"statistics
    & numerical data"); the alias resolves the form to the authority
    QUI and the hit is COUNTED (qual_alias_mapped), never silently
    absorbed. (2) allowability_exceptions: (dui,qui) pairs that are
    catalog-vs-thesaurus DRIFT this project has adjudicated as catalog
    practice (the Q000379 methods-on-health-services class, live
    census 951 of 1,245 nonallowable) - the pair still writes its
    leaf, is COUNTED (qual_exception_allowed), and never enters the
    nonallowable drift counter. $a HEADING TYPOS are REPORT-ONLY and
    NEVER mapped (a heading alias would change which node records
    attach to; blast radius too large). Existing records keep
    exactly what they loaded (kept-never-dropped doctrine): the map
    gates FUTURE loads only. Every map entry is validated at load
    time against the live authority (target resolves, dui/qui
    exist, pair not already allowable); a broken entry is WARNED
    and EXCLUDED (safe fallback to pre-map behavior), never a
    silent no-op. A missing map file = empty map (backwards
    compatible).
  * Succession (780 predecessor / 785 successor): two-phase, because
    order-in-file must not decide resolvability. Phase 1 loads
    entities and collects candidates; phase 2 resolves each
    counterpart AFTER all serials are known: $x (ISSN, live-census the
    most common), then $w in the "(DLC)   <lccn>" shape. Unresolved
    counterparts (title-only, or OCoLC-only $w) are kept as EXPLICIT
    unresolved edges ("785~unresolved~<title>"), counted+WARNed.
  * ^record("marc", <c_id>) carries the source INSIDE the value. A
    c_id arriving from a DIFFERENT source than its existing node is
    COUNTED AND WARNED, never re-owned (live fact, Dec 2 2026: the
    December catplus monthly re-publishes 001s the serfile monthly
    loads first, with leaders that disagree across products; the
    existing owner keeps the node AND its tombstone-ledger
    adjudication - a non-owning run never clears a ledger entry).
    A MALFORMED node value stays a trusted-source ABORT, and the pure
    record_value_or_guard keeps its abort as the direct-misuse
    backstop.
  * Every mesh edge is version-stamped with the MeSH release in force
    (^load("mesh","release"); binding rule 2). The loader FAILS LOUD
    before any mutation when no release is in force. A same-day re-run
    is a no-op (skip-if-unchanged gates, same contract as
    mesh_loader/pubmed_loader); refresh is additive, nothing is killed.
  * The citation-serial join (deferred from the PubMed slice, armed by
    its raw_issn + issn_linking evidence): after a serline load,
    --join-citations walks ^entity("work", *) and writes
    ^entity("work", <wid>, "serial") = <resolved serial key> for every
    PubMed work whose issn_linking (preferred: it IS an ISSN-L) or
    raw_issn (via ^issn redirects) resolves. Deterministic exact-key,
    attribute-typed evidence, no ^link; unjoinable evidence is
    counted+WARNed, never guessed. RESOLUTION POLICY (linking slice,
    Dec 2 2026, Mark's confirmed decision): every ISSN form resolves
    through resolve_issn_form - DIRECT SERIAL-KEY EXISTENCE FIRST,
    then the ^issn redirect, against the persistent globals alone
    (never a run's in-memory maps) - so join decisions and succession
    counterparts are reproducible from globals and independent of
    file order, and they read the same priority the OPAC serial
    route serves (direct hit, else redirect). Live baseline at the
    flip: 3,884 of 32,444 redirect sources are also loaded serial
    keys (legitimate succession shape), and the first join resolved
    colliding forms file-order-dependently (1,252 direct-first-only
    / 1,565 join-order-only / 156 unrecoverable classes over 21,019
    joined works; ils/tools/diag_join_split.py). --join-only re-runs
    the join pass with no load: the policy flip is one command.

Source shape (live-grounded Dec 1 2026, whole-serfile + catplus
chunk-1 censuses): MARC 21 slim XML with namespace prefix marc:;
022$l on 49.1% of serials, no-022 on 47.5%; 010 on 34.6% of serials /
23.2% of catplus; 780 on 42,150 and 785 on 35,491 serials ($t/$w/$x
all common); 6XX ind2=2 = 286k serial heading instances / 1.19M
catplus; 999$a census AUTH/NOC/WDN/WTC/ACC/BRF/SMC + partner codes
HSTAR/KIE/HISTLINE/NASA + IDXDEL in the monthlies; the MeSH RDF URIs
of the 2017 tech bull are ABSENT from current data (id.nlm.gov never
appears - not 024, not 650 $0). The parser streams with elem.clear()
per record (625MB serfilebase; mesh_loader's OOM lesson).

Failure posture: one-shot trusted tool, LOUD (nonzero exit, full
traceback) - same contract as mesh_loader/pubmed_loader. An abort
mid-run leaves a partial load that a re-run completes (writes are
keyed and idempotent).
"""
import argparse
import gzip
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

GBLDIR = os.environ.get("ILS_GBLDIR", "/var/lib/yottadb/ols/ils.gld")
ENTITY_GLOBAL = "^entity"
ISSN_GLOBAL = "^issn"
SUC_GLOBAL = "^suc"
MESHEDGE_GLOBAL = "^meshEdge"
RECORD_GLOBAL = "^record"
LOAD_GLOBAL = "^load"
LOAD_FAMILY = "marc"
WORK_FAMILY = "work"
SERIAL_FAMILY = "serial"
AGENT_FAMILY = "agent"
MESH_FAMILY = "mesh"
SOURCES = ("serline", "catline")
CATALOG_STATUS = "catalog_indexed"
ISSN_RE = re.compile(r"^\d{4}-?\d{3}[\dX]$")
LCCN_WS_RE = re.compile(r"\s+")
DLC_PREFIX_RE = re.compile(r"^\(DLC\)\s*")
NODEEND = 150156048  # YDB_ERR_NODEEND; subscript_next signals end-of-level
NODEEND_TEXT = "NODEEND"  # %YDB-E-NODEEND token in wrapper error messages
HEADING_TAGS = ("650", "651", "655")
PERSON_TAGS = {"100": "main", "700": "added"}
CORPORATE_TAGS = {"110": "main", "710": "added"}
MESH_DUI_RE = re.compile(r"^D\d{6,9}$")
MESH_QUI_RE = re.compile(r"^Q\d{6,9}$")
# Versioned alias/exception map (queue item 4); same dir as the loader
# so the guest path is /opt/meshgraph-ils/ils/load/qual_alias.json.
QUAL_ALIAS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "qual_alias.json")


def resolve_ydb_dist():
    """Known-paths installdir probe (same contract as conftest/deploy)."""
    import glob
    candidates = (
        sorted(glob.glob("/usr/local/lib/yottadb/*"), reverse=True)
        + sorted(glob.glob("/usr/lib/yottadb/*"), reverse=True)
        + ["/opt/yottadb/current"]
    )
    for d in candidates:
        if os.path.isfile(os.path.join(d, "ydb")) and os.path.isfile(
            os.path.join(d, "mumps")
        ):
            return d
    return None


def ensure_ydb_env():
    """Set the full YottaDB env BEFORE the first engine call, then import
    the binding lazily (tests import this module without the binding)."""
    d = resolve_ydb_dist()
    if d is None:
        raise RuntimeError("cannot resolve ydb installdir (known-paths probe)")
    os.environ["ydb_dist"] = d
    os.environ["ydb_gbldir"] = GBLDIR
    os.environ["ydb_routines"] = "%s %s/utf8 ." % (d, d)
    import yottadb  # lazy: only after the env is set
    return yottadb


# ------------------------------------------------------------ normalization

def norm_issn(raw):
    """Raw -> canonical upper-case ISSN shape, or None when not
    ISSN-shaped (dirty $a values are ignored, counted by the caller)."""
    v = (raw or "").strip().upper()
    return v if ISSN_RE.match(v) else None


def norm_lccn(raw):
    """010 $a '  2005028374' -> '2005028374' (strip + collapse spaces)."""
    return LCCN_WS_RE.sub(" ", (raw or "").strip()).strip()


def norm_dlc_w(raw):
    """780/785 $w '(DLC)   2015243375' -> LCCN, or None for other shapes
    (live: $w is most often '(OCoLC)...' which is NOT resolvable here)."""
    v = (raw or "").strip()
    if not DLC_PREFIX_RE.match(v):
        return None
    return norm_lccn(DLC_PREFIX_RE.sub("", v))


def clean_title(subs_a, subs_b):
    """245 title: $a (+ $b) joined, trailing catalog punctuation stripped
    (final period kept, as in the PubMed title contract)."""
    parts = [p.strip() for p in (subs_a, subs_b) if p and p.strip()]
    t = " ".join(parts)
    return t.rstrip(" /:;,").strip()


def trim_heading(raw):
    """Heading text -> MeSH-comparable form: whitespace collapsed,
    trailing punctuation (.,;:) removed. NEVER lowercased (MeSH
    preferred terms are cased; the reverse map is exact-match)."""
    v = LCCN_WS_RE.sub(" ", (raw or "").strip()).strip()
    return v.rstrip(".,;:").strip()


def agent_heading(kind, field_subs):
    """Deterministic heading for the composite agent key.

    person: $a (+$c qualifier +$d dates); corporate: $a (+ every $b
    subordination level). Trailing ',' (MARC's pre-$d delimiter) and
    the relator $e are NOT part of the heading.
    """
    picked = []
    for code, val in field_subs:
        if code == "a" or (kind == "corporate" and code == "b") or (
            kind == "person" and code in ("c", "d")):
            picked.append(val.strip())
    return LCCN_WS_RE.sub(" ", " ".join(x for x in picked if x)).rstrip(" ,").strip()


def _needs_write(cur, value):
    """Skip-if-unchanged gate: no ^zchg churn on re-runs."""
    return cur != value.encode("utf-8")


def _walk_level(yottadb, name, subs):
    """Iterate subscripts of name at the level AFTER subs (YDBTP protocol:
    subscript_next(name, subs + (cur,)) = $ORDER-style next; "" is the
    start; NODEEND signals end-of-level). LIVE BINDING FACT (guest smoke
    Dec 1 2026, YottaDB r204 python wrapper 2.0.1): node-end raises the
    dedicated exported yottadb.YDBNodeEnd, which is NOT a YDBError
    subclass, so an `except yottadb.YDBError` never fires (the canonical
    catch is the one in ils/sync/rebuild.py). Bindings without the
    dedicated class signal via YDBError with code=YDB_ERR_NODEEND or the
    %YDB-E-NODEEND token in the message; anything else re-raises."""
    cur = ""
    node_end = getattr(yottadb, "YDBNodeEnd", None)
    while True:
        try:
            nxt = yottadb.subscript_next(name, subs + (cur,))
        except Exception as exc:
            if node_end is not None and isinstance(exc, node_end):
                return
            if getattr(exc, "code", None) == NODEEND or NODEEND_TEXT in str(exc):
                return
            raise
        if nxt is None:
            return
        cur = nxt.decode("utf-8") if isinstance(nxt, bytes) else str(nxt)
        yield cur


def build_mesh_reverse_map(yottadb):
    """preferred-term -> DUI from ^entity("mesh", <dui>) (mesh_loader
    stores the preferred term as the core value). D-UIs ONLY: since the
    item-13 thesaurus slice, qualifier nodes (Q-UIs) share the "mesh"
    family and MUST stay out of the descriptor map (item 13 contract;
    the D/Q prefix disjointness is the gate). Collisions across
    DUIs are counted and surfaced: the map stays exact-match, last wins
    is NOT silent."""
    rev = {}
    collisions = []
    for dui in _walk_level(yottadb, ENTITY_GLOBAL, (MESH_FAMILY,)):
        if not MESH_DUI_RE.match(dui):
            continue
        val = yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, dui))
        if val is None:
            continue
        term = trim_heading(val.decode("utf-8"))
        if term in rev and rev[term] != dui:
            collisions.append((term, rev[term], dui))
        rev[term] = dui
    return rev, collisions


def build_qual_reverse_map(yottadb):
    """lowercased qualifier term -> QUI from ^entity("mesh", <qui>).

    The deliberate contrast with build_mesh_reverse_map: LOWERCASE-keyed
    (live NLM fact: all 76 qualifier preferred terms are lowercase
    while MARC $x capitalizes, e.g. "History" vs "history"). Q-UIs
    only, same walk. Collisions across QUIs are counted and surfaced,
    never silent."""
    qrev = {}
    collisions = []
    for qui in _walk_level(yottadb, ENTITY_GLOBAL, (MESH_FAMILY,)):
        if not MESH_QUI_RE.match(qui):
            continue
        val = yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, qui))
        if val is None:
            continue
        term = trim_qualifier(val.decode("utf-8"))
        if term in qrev and qrev[term] != qui:
            collisions.append((term, qrev[term], qui))
        qrev[term] = qui
    return qrev, collisions


def trim_qualifier(raw):
    """Qualifier text -> comparable form: whitespace collapsed, trailing
    punctuation removed, LOWERCASED (the qualifier-map contrast with
    trim_heading, which never lowercases - recorded live fact: all 76
    authority terms are lowercase, MARC $x capitalizes)."""
    v = LCCN_WS_RE.sub(" ", (raw or "").strip()).strip()
    return v.rstrip(".,;:").strip().lower()


def resolve_heading(heading, rev):
    """6XX $a -> DUI or None. Pure (testable without the engine)."""
    return rev.get(trim_heading(heading))


def resolve_qualifier(sub, qrev):
    """6XX $x -> QUI or None. Pure (testable without the engine)."""
    return qrev.get(trim_qualifier(sub))


def load_qual_alias(path, yottadb, qrev):
    """Load + VALIDATE the qual alias/exception map (queue item 4).

    Returns (aliases, exceptions, warnings):
      aliases    {comparable $x form: comparable authority form}
      exceptions {(dui, qui): why}  - catalog-practice adjudications
      warnings   [str, ...] - every exclusion, loud, never silent

    Contract (Mark's confirmed policy, docstring bullet above):
    * missing file -> ([], {}, []) - empty map, backwards compatible;
    * corrupt JSON / wrong structure -> ValueError ABORT (the map is
      trusted repo data; a torn file must fail loudly, not load
      partially);
    * alias entries: key MUST already be comparable (trim_qualifier
      is the canon - a non-comparable key would silently never fire),
      target MUST resolve in qrev, key must NOT already resolve
      itself (a no-op alias hides a stale entry). Violation -> WARN +
      exclude (pre-map behavior for that form, safe fallback);
    * exception entries: dui and qui MUST exist in the live authority
      and the pair must NOT already be allowable (a no-op exception
      hides a stale entry). Violation -> WARN + exclude.
    """
    if not os.path.exists(path):
        return {}, {}, []
    import json
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict) or "map_rev" not in raw \
            or "qualifier_form_aliases" not in raw \
            or "allowability_exceptions" not in raw:
        raise ValueError(
            "qual alias map %s is malformed (needs map_rev, "
            "qualifier_form_aliases, allowability_exceptions; "
            "trusted-repo-data violation, aborting)" % path)
    warnings = []
    aliases = {}
    for form, ent in raw["qualifier_form_aliases"].items():
        comp = trim_qualifier(form)
        if comp != form:
            warnings.append(
                "qual alias %r is not in comparable form (expected %r); "
                "entry EXCLUDED" % (form, comp))
            continue
        target = ent.get("to") if isinstance(ent, dict) else None
        if not isinstance(target, str):
            warnings.append(
                "qual alias %r has no string 'to' target; entry EXCLUDED"
                % form)
            continue
        tcomp = trim_qualifier(target)
        if tcomp not in qrev:
            warnings.append(
                "qual alias %r targets %r which is NOT in the qualifier "
                "authority; entry EXCLUDED" % (form, target))
            continue
        if form in qrev:
            warnings.append(
                "qual alias %r already resolves directly in the "
                "authority (no-op); entry EXCLUDED" % form)
            continue
        aliases[form] = tcomp
    exceptions = {}
    for ent in raw["allowability_exceptions"]:
        if not isinstance(ent, dict):
            warnings.append("qual exception entry is not an object; EXCLUDED")
            continue
        dui, qui = ent.get("dui"), ent.get("qui")
        if not (isinstance(dui, str) and MESH_DUI_RE.match(dui)
                and isinstance(qui, str) and MESH_QUI_RE.match(qui)):
            warnings.append(
                "qual exception %r has a malformed dui/qui; entry EXCLUDED"
                % (ent,))
            continue
        if yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, dui)) is None:
            warnings.append(
                "qual exception dui %s not in the live authority; "
                "entry EXCLUDED" % dui)
            continue
        if yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, qui)) is None:
            warnings.append(
                "qual exception qui %s not in the live authority; "
                "entry EXCLUDED" % qui)
            continue
        if yottadb.get(ENTITY_GLOBAL, (MESH_FAMILY, dui, "qual", qui)) \
                is not None:
            warnings.append(
                "qual exception (%s,%s) is already allowable in the "
                "adjacency (no-op); entry EXCLUDED" % (dui, qui))
            continue
        exceptions[(dui, qui)] = ent.get("why", "")
    return aliases, exceptions, warnings


def resolve_issn_form(yottadb, form):
    """THE ISSN-form resolution policy (linking slice, Dec 2 2026,
    Mark's confirmed decision): DIRECT SERIAL-KEY EXISTENCE FIRST,
    then the ^issn redirect - against the persistent globals alone,
    never a run's in-memory maps. Deterministic and reproducible: the
    citation join, succession counterparts, and the OPAC serial route
    all read this one priority and can never disagree. A form that is
    both a loaded serial key and a redirect source resolves to ITSELF:
    the key form is a record's identity (an ISSN-L), while the
    redirect is variant evidence another record carries (live
    baseline: 3,884 of 32,444 redirect sources are also keys -
    legitimate succession shape, e.g. 0032-5821 "Le Poumon et le
    coeur." whose successor 0761-8417 carries it as an 022 variant;
    the first join resolved those forms file-order-dependently).
    Returns the serial key or None; callers count unresolvable
    evidence, never guess."""
    nl = norm_issn(form)
    if nl is None:
        return None
    if yottadb.get(ENTITY_GLOBAL, (SERIAL_FAMILY, nl)) is not None:
        return nl
    got = yottadb.get(ISSN_GLOBAL, (nl,))
    return got.decode("utf-8") if got is not None else None


def resolve_counterpart(x_raw, w_raw, lccn_map, yottadb=None):
    """780/785 counterpart -> serial key or None. $x first (ISSN),
    resolved through resolve_issn_form (THE policy: direct key >
    redirect, globals-only); then $w in the DLC-LCCN shape against
    this run's lccn_map (LCCN carries no persistent redirect global,
    so that leg stays run-scoped by design, first-writer-wins
    in-run; live census: 14 shared 010s across serfile). Without an
    engine the $x leg resolves nothing; pure given the map."""
    key = None
    if yottadb is not None:
        key = resolve_issn_form(yottadb, x_raw)
    if key is None:
        dl = norm_dlc_w(w_raw)
        if dl is not None:
            key = lccn_map.get(dl)
    return key


def record_key(rec, src):
    """The entity key this record owns (pure; the anti-fix pins its shape):
    serial -> the canonical ISSN-L, or the LOCAL key "serline:<cid>"
    (never a raw ISSN); work -> "<src>:<cid>" ALWAYS."""
    if rec["kind"] == "serial":
        return rec["issn_l"] if rec["issn_l"] else "serline:%s" % rec["cid"]
    return "%s:%s" % (src, rec["cid"])


def record_value_or_guard(existing, src, asof, cid):
    """^record("marc",<cid>) value, with the cross-source guard.

    Returns the value to write; RAISES when an existing node was
    written by a DIFFERENT source (trusted-source violation - the
    ownership rule must never silently re-own a record). Pure.
    """
    if existing is not None:
        comps = existing.decode("utf-8").split("~")
        if len(comps) != 4 or comps[1] != src:
            raise RuntimeError(
                "record %s already carries source %r, refusing to re-own "
                "from %r (trusted-source violation, aborting)"
                % (cid, comps[1] if len(comps) > 1 else existing, src))
    return "marcxml~%s~%s~%s" % (src, asof, cid)


# ------------------------------------------------------------------ parsing

def _open_stream(path):
    """Plain or gzip XML stream (lease files ship both)."""
    f = open(path, "rb")
    if f.read(2) == b"\x1f\x8b":
        f.seek(0)
        return gzip.GzipFile(fileobj=f)
    f.seek(0)
    return f


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _datafields(elem):
    """(tag, ind1, ind2, [(code, text), ...]) in document order."""
    for f in elem:
        if _local(f.tag) != "datafield":
            continue
        subs = []
        for s in f:
            if _local(s.tag) == "subfield":
                subs.append((s.get("code"), s.text or ""))
        yield f.get("tag"), f.get("ind1") or " ", f.get("ind2") or " ", subs


def _first_control(elem, tag):
    for c in elem:
        if _local(c.tag) == "controlfield" and c.get("tag") == tag:
            return c.text or ""
    return None


def _leader(elem):
    for c in elem:
        if _local(c.tag) == "leader":
            return c.text or ""
    return None


def _sub(subs, code):
    for c, v in subs:
        if c == code:
            return v
    return None


def _sub_all(subs, code):
    return [v for c, v in subs if c == code]


def _route_record(leader, source):
    """Leader-source ownership: 'serial' | 'work' | None (skip+WARN)."""
    is_serial = leader[7] == "s"
    if is_serial and source == "serline":
        return "serial"
    if not is_serial and source == "catline":
        return "work"
    return None


def parse_record(elem, source):
    """One marc:record -> ("ok", kind, rec) or ("skip", reason, cid).

    LOUD on trusted-source contract violations (empty 001, malformed
    leader, empty title); counted-and-kept on dirty but survivable data
    (non-ISSN-shaped 022 values; 6XX ind2=2 without $a, a live corpus
    fact since the catplusbase chunk 2 load, Dec 3 2026).
    """
    leader = _leader(elem)
    if not leader or len(leader) < 8:
        raise ValueError("record without a well-formed leader (trusted source, aborting)")
    cid = _first_control(elem, "001")
    if not cid or not cid.strip():
        raise ValueError("record without 001 (trusted source, aborting)")
    cid = cid.strip()

    kind = _route_record(leader, source)

    issn_l = None
    raw_issns = []          # every shaped raw form (a/y/z), for redirects
    bad_issn = 0
    bad_issn_l = 0
    lccn = None
    isbn = None
    collection = None
    title = None
    agents = []             # (kind, heading, role)
    headings = []           # 6XX ind2=2 per-field pairs: ($a, ($x, ...))
    missing_headings = []   # 6XX ind2=2 without $a: raw field evidence
    succession = []         # (tag, x, w, t)
    for tag, ind1, ind2, subs in _datafields(elem):
        if tag == "022":
            for code, val in subs:
                if code == "l":
                    if issn_l is None:
                        nx = norm_issn(val)
                        if nx is None:
                            # LIVE DATA FACT (full serfilebase.2026 load,
                            # Dec 1 2026, record 101539225): dirty $l
                            # values exist in the real base ('235-0186',
                            # mis-hyphenated). Not corruption — count it,
                            # WARN, fall back to the local serline:<cid>
                            # key; a later well-formed $l still takes over.
                            bad_issn_l += 1
                        else:
                            issn_l = nx
                elif code in ("a", "y", "z"):
                    nx = norm_issn(val)
                    if nx is None:
                        bad_issn += 1
                    elif nx not in raw_issns:
                        raw_issns.append(nx)
                # $2 (medium) and any other subfield: ignored (live-census dirty)
        elif tag == "010":
            lccn = norm_lccn(_sub(subs, "a") or "") or None
        elif tag == "020":
            if isbn is None:
                a = _sub(subs, "a")
                if a:
                    isbn = re.sub(r"\s*\(.*$", "", a).strip() or None
        elif tag == "245":
            if title is None:
                title = clean_title(_sub(subs, "a"), _sub(subs, "b"))
        elif tag == "999":
            a = _sub(subs, "a")
            if a:
                collection = a.strip()
        elif tag in PERSON_TAGS:
            h = agent_heading("person", subs)
            if h:
                agents.append(("person", h, PERSON_TAGS[tag]))
        elif tag in CORPORATE_TAGS:
            h = agent_heading("corporate", subs)
            if h:
                agents.append(("corporate", h, CORPORATE_TAGS[tag]))
        elif tag in HEADING_TAGS:
            if ind2 == "2":
                a = (_sub(subs, "a") or "").strip()
                if not a:
                    # LIVE DATA FACT (catplusbase chunk 2 load, Dec 3
                    # 2026, record 9918351159906676): the real corpus
                    # carries a secondary-level 650 (ind1=2) with ONLY
                    # $x - the previous heading subdivided again, $a
                    # not restated. Not corruption: count it, keep
                    # typed evidence, never abort (the 022 dirty-$l
                    # precedent). No $a -> no DUI -> no edge possible;
                    # the whole field is evidence (mirrors
                    # unresolved_heading).
                    missing_headings.append(
                        "~".join([tag] + ["%s:%s" % (c, v) for c, v in subs if c]))
                    continue
                # per-field pairing (item 13): the $x list rides the $a it
                # subdivides, in subfield order; $y/$z stay out of scope
                # (chronological/geographic are not MeSH qualifiers).
                xs = [v.strip() for c, v in subs if c == "x" and v and v.strip()]
                headings.append((a, tuple(xs)))
        elif tag in ("780", "785"):
            succession.append((tag, _sub(subs, "x"), _sub(subs, "w"), _sub(subs, "t")))
    if collection == "IDXDEL":
        return "skip", "idxdel", cid
    if kind is None:
        return "skip", "ownership", cid
    if not title:
        raise ValueError("record %s without 245 title (trusted source, aborting)" % cid)

    rec = {
        "cid": cid,
        "kind": kind,           # "serial" | "work"
        "title": title,
        "issn_l": issn_l,       # canonical key form; None -> local key
        "raw_issns": raw_issns,
        "bad_issn": bad_issn,
        "bad_issn_l": bad_issn_l,
        "lccn": lccn,
        "isbn": isbn,
        "collection": collection,
        "agents": agents,
        "headings": headings,
        "missing_headings": missing_headings,
        "succession": succession,
    }
    return "ok", kind, rec


def _tail_is_record_boundary(stream, _n=65536):
    """True if the stream's final non-whitespace bytes close a record.

    The eof gate (iter_records) uses this to tell a source-side
    truncation at a CLEAN record boundary (every record complete, the
    root tag simply never closed) from a mid-record cut (a partial
    final record: a damaged file or an incomplete download - still an
    abort). Non-seekable streams are conservatively NOT clean.
    """
    try:
        size = stream.seek(0, 2)
        if not isinstance(size, int):
            return False
        stream.seek(max(0, size - _n))
        tail = stream.read(_n)
    except (OSError, ValueError, AttributeError):
        return False
    return re.search(rb"</[^<>]*record>[ \t\r\n]*$", tail) is not None


def iter_records(stream, source):
    """Stream parsed records from a MARCXML byte stream.

    A 001 appearing twice within ONE stream is a trusted-source abort
    here at the parse contract (a c_id re-encountered across files of
    one run is idempotent under the churn gates, never an abort).
    elem.clear() after every record: the serfile base is 625MB.
    A stream whose final bytes close a record but whose root element
    never closes yields a final ("eof", "eof-no-root-close", <err>)
    marker AFTER the last record (counted by the caller, never an
    abort); a cut anywhere inside a record still aborts.
    """
    if source not in SOURCES:
        raise ValueError("unknown source %r (expected one of %s)" % (source, SOURCES))
    seen = set()
    try:
        for _event, elem in ET.iterparse(stream, events=("end",)):
            if _local(elem.tag) != "record":
                continue
            try:
                status, kind, payload = parse_record(elem, source)
                if status == "ok":
                    if payload["cid"] in seen:
                        raise ValueError(
                            "duplicate 001 %s within one stream (trusted source, aborting)"
                            % payload["cid"])
                    seen.add(payload["cid"])
            finally:
                elem.clear()
            yield status, kind, payload
    except ET.ParseError as exc:
        # LIVE DATA FACT (Dec 3 2026): catplusbase4of4.2026.marcxml.xml,
        # the NLM lease file itself, ends after a complete </record>
        # with NO closing root tag (on-disk bytes verified against the
        # server Content-Length 309060489 / ETag "126be389-6488653a2682d"
        # at fetch time). Every record was already yielded above; the
        # root never closing loses nothing. Same class as the 022 $l
        # and 6XX-no-$a gates: a trusted-source assumption (well-formed
        # XML) disproven by the real corpus - counted, WARNed, never an
        # abort. A mid-record cut fails the tail check and still aborts
        # (that is a damaged file, not a corpus fact).
        if _tail_is_record_boundary(stream):
            yield "eof", "eof-no-root-close", str(exc)
            return
        raise


# -------------------------------------------------------------- engine writes

def tombstone_idxdel(yottadb, cid, asof):
    """IDXDEL -> 'tombstoned' | 'repeat' | 'deferred' (the refresh-slice
    ledger semantics, module docstring). First-sighting: the ledger
    entry is written only if absent, so the recurring monthly lists
    churn nothing. The record node itself stays (historical evidence);
    only the ledger records the deletion."""
    if yottadb.get(RECORD_GLOBAL, (LOAD_FAMILY, cid)) is None:
        return "deferred"
    if yottadb.get(LOAD_GLOBAL, ("idxdel", cid)) is not None:
        return "repeat"
    yottadb.set(LOAD_GLOBAL, ("idxdel", cid), asof)
    return "tombstoned"


def apply_record(rec, src, yottadb, rev, qrev, version, asof,
                 qual_alias=None, qual_exception=None):
    """Write one catalog record's globals; returns a stats dict.

    ALLOWED WRITE FAMILIES (anti-fix audit harness relies on this):
    ^entity("work"|"serial"|"agent", ...), ^issn, ^suc (via the caller's
    phase 2), ^meshEdge, ^record("marc", ...), ^load("marc", ...).
    This loader NEVER writes ^link, ^linkIdx, or any identity/merge
    decision (binding rules; the offline linking job owns those).

    qual_alias / qual_exception: the validated map (load_qual_alias),
    keyword-only with None defaults so the gate is invisible when
    no map is in force (backwards compatible; every counter stays
    comparable across the map's introduction).
    """
    stats = {"writes": 0, "skips": 0, "edges": 0, "unresolved": 0,
             "qual_edges": 0, "unresolved_sub": 0, "nonallowable": 0,
             "qual_alias_mapped": 0, "qual_exception_allowed": 0,
             "missing": 0, "agents": 0, "redirects": 0,
             "bad_issn": rec["bad_issn"],
             "bad_issn_l": rec["bad_issn_l"], "revived": 0}

    # Cross-owned record node (the monthly case, live Dec 2 2026: the
    # December catplus monthly re-publishes a 001 the serfile monthly
    # had just loaded, with a leader that routes it as a work): the
    # EXISTING owner keeps the node, this run skips the record LOUDLY.
    # The check sits BEFORE the revival block on purpose: a run that
    # does not own the record node never clears its tombstone ledger
    # entry either (the owning line adjudicates revival). A malformed
    # node value stays a trusted-source ABORT.
    existing = yottadb.get(RECORD_GLOBAL, (LOAD_FAMILY, rec["cid"]))
    if existing is not None:
        comps = existing.decode("utf-8").split("~")
        if len(comps) != 4:
            raise RuntimeError(
                "record %s carries a malformed node value %r "
                "(trusted-source violation, aborting)"
                % (rec["cid"], existing))
        if comps[1] != src:
            stats["cross_owner"] = 1
            return stats

    # Revival: a live record re-asserts a tombstoned record node; the
    # deletion ledger entry is cleared (first-sighting bounds the
    # deletion on the way in, an honest revival clears it on the way
    # back; revival counted, never silent).
    if yottadb.get(LOAD_GLOBAL, ("idxdel", rec["cid"])) is not None:
        yottadb.delete_node(LOAD_GLOBAL, ("idxdel", rec["cid"]))
        stats["revived"] = 1

    def gated_set(name, subs, value):
        if _needs_write(yottadb.get(name, subs), value):
            yottadb.set(name, subs, value)
            stats["writes"] += 1
        else:
            stats["skips"] += 1

    if rec["kind"] == "serial":
        family = SERIAL_FAMILY
    else:
        family = WORK_FAMILY
    key = record_key(rec, src)

    # Same-source churn path (the cross-owner pre-check above owns the
    # monthly skip policy; record_value_or_guard stays as the abort
    # backstop for direct misuse).
    gated_set(RECORD_GLOBAL, (LOAD_FAMILY, rec["cid"]),
              record_value_or_guard(existing, src, asof, rec["cid"]))

    gated_set(ENTITY_GLOBAL, (family, key), rec["title"])
    gated_set(ENTITY_GLOBAL, (family, key, "indexing_status"), CATALOG_STATUS)
    if rec["kind"] == "serial":
        if rec["raw_issns"]:
            gated_set(ENTITY_GLOBAL, (family, key, "raw_issn"),
                      ",".join(rec["raw_issns"]))
        for raw in rec["raw_issns"]:
            if raw != key:  # the key form itself is not a redirect
                gated_set(ISSN_GLOBAL, (raw,), key)
                stats["redirects"] += 1
    if rec["lccn"]:
        gated_set(ENTITY_GLOBAL, (family, key, "lccn"), rec["lccn"])
    if rec["kind"] == "work" and rec["isbn"]:
        gated_set(ENTITY_GLOBAL, (family, key, "isbn"), rec["isbn"])
    if rec["collection"]:
        gated_set(ENTITY_GLOBAL, (family, key, "collection"), rec["collection"])
    for kind, heading, role in rec["agents"]:
        gated_set(ENTITY_GLOBAL,
                  (AGENT_FAMILY, "~".join((kind, heading, "%s:%s" % (src, rec["cid"])))),
                  role)
        stats["agents"] += 1
    for miss_n, raw in enumerate(rec.get("missing_headings", ()), start=1):
        # counted-and-kept (the parse gate's live-data softening):
        # ^entity(family, key, "missing_heading", n) = tag~code:value...
        gated_set(ENTITY_GLOBAL, (family, key, "missing_heading", str(miss_n)),
                  raw)
        stats["missing"] += 1
    sub_n = 0
    for i, (heading, xs) in enumerate(rec["headings"], start=1):
        dui = resolve_heading(heading, rev)
        if dui is None:
            gated_set(ENTITY_GLOBAL, (family, key, "unresolved_heading", str(i)),
                      heading)
            stats["unresolved"] += 1
        else:
            gated_set(MESHEDGE_GLOBAL, (key, dui, version), CATALOG_STATUS)
            stats["edges"] += 1
        # $x subdivisions (item 13): resolved or not, NOTHING is dropped;
        # evidence keeps the dui it hung on ("unresolved" when the $a
        # itself did not resolve). A leaf is only possible when BOTH the
        # $a and the $x resolved: the parent bare edge must exist by
        # construction, and an unresolvable $a makes the whole field
        # unresolved evidence (never a leaf on a None DUI).
        for x in xs:
            sub_n += 1
            qui = resolve_qualifier(x, qrev)
            alias_mapped = False
            if qui is None and qual_alias:
                # queue item 4: a RECORDED alias form resolves to the
                # authority term; the hit is counted, never absorbed.
                target = qual_alias.get(trim_qualifier(x))
                if target is not None:
                    qui = qrev.get(target)
                    alias_mapped = qui is not None
                    if alias_mapped:
                        stats["qual_alias_mapped"] += 1
            if qui is None or dui is None:
                gated_set(ENTITY_GLOBAL,
                          (family, key, "unresolved_subdivision", str(sub_n)),
                          "%s~%s" % (dui if dui else "unresolved", x))
                stats["unresolved_sub"] += 1
            else:
                # bare edge first: the parent (key,dui,version) exists by
                # construction; verdict "unrated" (MARC has no major-topic
                # concept; named constant, never a fabricated Y or N).
                gated_set(MESHEDGE_GLOBAL, (key, dui, version, qui),
                          "unrated")
                stats["qual_edges"] += 1
                if yottadb.get(ENTITY_GLOBAL,
                               (MESH_FAMILY, dui, "qual", qui)) is None:
                    if qual_exception and (dui, qui) in qual_exception:
                        # queue item 4: adjudicated catalog practice -
                        # counted separately, never as drift.
                        stats["qual_exception_allowed"] += 1
                    else:
                        stats["nonallowable"] += 1
    stats["key"] = key
    return stats


def resolve_successions(candidates, lccn_map, yottadb, gated=True):
    """Phase 2: write ^suc edges after all serials are known.

    candidates: (serial_key, tag, x, w, t) in load order. Unresolved
    counterparts are kept as EXPLICIT unresolved edges (never dropped).
    Returns (resolved, unresolved, writes, skips).
    """
    seq = {}
    resolved = unresolved = writes = skips = 0

    def gated_set(name, subs, value):
        nonlocal writes, skips
        if _needs_write(yottadb.get(name, subs), value):
            yottadb.set(name, subs, value)
            writes += 1
        else:
            skips += 1

    for skey, tag, x, w, t in candidates:
        key = resolve_counterpart(x, w, lccn_map, yottadb)
        n = seq.get(skey, 0) + 1
        seq[skey] = n
        title = (t or "").strip().rstrip(" /:;,.").strip()
        if gated:
            gated_set(SUC_GLOBAL, (skey, str(n)),
                      "%s~%s~%s" % (tag, key if key else "unresolved", title))
        if key:
            resolved += 1
        else:
            unresolved += 1
    return resolved, unresolved, writes, skips


def join_citations(yottadb, gated=True):
    """Post-load pass: join PubMed works to serials by exact key.

    ^entity("work", <wid>, "serial") = <serial key> (attribute-typed
    evidence; no ^link). Preference: issn_linking (it IS an ISSN-L),
    then raw_issn forms in stored order. Every form resolves through
    resolve_issn_form, THE policy helper (direct key > redirect,
    globals-only): join decisions are reproducible from the
    persistent globals alone and independent of file/load order (the
    first join consulted a run's in-memory first-writer map and was
    file-order dependent; closed by the linking slice). Unjoinable
    evidence is counted, never guessed. Returns (joined, unjoinable,
    writes, skips).
    """
    joined = unjoinable = writes = skips = 0

    def gated_set(name, subs, value):
        nonlocal writes, skips
        if _needs_write(yottadb.get(name, subs), value):
            yottadb.set(name, subs, value)
            writes += 1
        else:
            skips += 1

    for wid in _walk_level(yottadb, ENTITY_GLOBAL, (WORK_FAMILY,)):
        linking = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, wid, "issn_linking"))
        raw = yottadb.get(ENTITY_GLOBAL, (WORK_FAMILY, wid, "raw_issn"))
        key = None
        if linking is not None:
            key = resolve_issn_form(yottadb, linking.decode("utf-8"))
        if key is None and raw is not None:
            for rv in raw.decode("utf-8").split(","):
                key = resolve_issn_form(yottadb, rv)
                if key is not None:
                    break
        if key is None:
            if raw is not None or linking is not None:
                unjoinable += 1
            continue
        if gated:
            gated_set(ENTITY_GLOBAL, (WORK_FAMILY, wid, "serial"), key)
        joined += 1
    return joined, unjoinable, writes, skips


def main(argv=None):
    ap = argparse.ArgumentParser(description="NLM CatLine/SerLine MARCXML load (Phase 2)")
    ap.add_argument("--source", required=False, choices=SOURCES,
                    help="which line owns this load (leader-source "
                         "ownership rule; not used with --join-only)")
    ap.add_argument("--file", action="append", default=[],
                    help="MARCXML/XML.GZ file to load (repeatable; "
                         "lease files are downloaded separately)")
    ap.add_argument("--max", type=int, default=0,
                    help="stop after N APPLIED records (smoke run); 0 = all")
    ap.add_argument("--join-citations", action="store_true",
                    help="after a serline load, join PubMed works to serials "
                         "by exact ISSN key (deterministic, attribute-typed)")
    ap.add_argument("--join-only", action="store_true",
                    help="re-run ONLY the citation-serial join pass under "
                         "the linking-slice policy (direct key > redirect, "
                         "globals-only): no file load, no succession pass, "
                         "no ^load bookkeeping")
    ap.add_argument("--qual-alias", default=QUAL_ALIAS_PATH,
                    help="qual alias/exception map path (queue item 4; "
                         "default: qual_alias.json next to the loader; "
                         "a missing file is an EMPTY map, never an error)")
    args = ap.parse_args(argv)
    if args.join_only and (args.file or args.source):
        ap.error("--join-only takes no --file/--source (it loads nothing)")
    if not args.join_only and not args.source:
        ap.error("--source is required (which line owns this load)")
    if not args.join_only and not args.file:
        ap.error("--file is required (lease products are local files; "
                 "this loader never downloads)")

    yottadb = ensure_ydb_env()

    # Version-in-force gate BEFORE any mutation (fail-before-mutation).
    ver_b = yottadb.get(LOAD_GLOBAL, (MESH_FAMILY, "release"))
    if ver_b is None:
        raise RuntimeError(
            'no ^load("mesh","release") in force: run the MeSH foundation load '
            "(mesh_loader.py) first - catalog mesh edges are version-stamped "
            "with the release in force and none may be invented")
    version = ver_b.decode("utf-8")

    if args.join_only:
        # Linking-slice policy re-run: files untouched, succession
        # untouched, ^load bookkeeping untouched - ONLY the join pass,
        # reproducible from the persistent globals alone.
        t0 = time.perf_counter()
        joined, unjoinable, join_writes, join_skips = join_citations(yottadb)
        elapsed = time.perf_counter() - t0
        rate = joined / elapsed if elapsed > 0 else 0.0
        print("MARC citation-serial join (policy: direct key > redirect, "
              "globals-only)")
        print("  citation-serial join: joined=%d unjoinable=%d"
              % (joined, unjoinable))
        print("  writes: applied=%d skipped-unchanged=%d"
              % (join_writes, join_skips))
        print("  rate: %.0f/s over %.1fs" % (rate, elapsed))
        return 0

    rev, collisions = build_mesh_reverse_map(yottadb)
    if collisions:
        print("  WARNING: %d MeSH preferred terms carry more than one DUI "
              "(exact-match map, last wins): %s"
              % (len(collisions), collisions[:5]))
    qrev, qcollisions = build_qual_reverse_map(yottadb)
    if qcollisions:
        print("  WARNING: %d qualifier terms carry more than one QUI "
              "(lowercase map, last wins): %s"
              % (len(qcollisions), qcollisions[:5]))
    # queue item 4: the validated alias/exception map (empty when the
    # file is absent; every exclusion WARNs above its reason).
    qual_alias, qual_exception, alias_warn = load_qual_alias(
        args.qual_alias, yottadb, qrev)
    for w in alias_warn:
        print("  WARNING: %s" % w)
    if os.path.exists(args.qual_alias):
        import json as _json
        with open(args.qual_alias, "r", encoding="utf-8") as _f:
            _rev = _json.load(_f).get("map_rev", "?")
        print("  qual alias map: rev=%s aliases=%d exceptions=%d"
              % (_rev, len(qual_alias), len(qual_exception)))

    t0 = time.perf_counter()
    ts = int(time.time())
    asof = time.strftime("%Y-%m-%d", time.gmtime())
    src = args.source

    seen = applied = skipped_own = skipped_idx = writes = skips = 0
    cross_own = 0          # cross-published 001s: node owned by other source
    cross_samples = []     # first 5 c_ids for the WARN
    edges = unresolved = agents = redirects = bad_issn = bad_issn_l = 0
    qual_edges = unresolved_sub = nonallowable = missing = 0
    qual_alias_mapped = qual_exception_allowed = 0
    idx_tomb = idx_repeat = idx_deferred = revived = merged = 0
    eof_no_root = 0    # streams whose root tag never closed (live fact:
                       # catplusbase4of4.2026, the lease file itself)
    key_owners = {}       # serial key -> first claiming c_id (this run)
    merged_keys = []      # first (key, first_cid, second_cid) for the WARN
    lccn_map = {}       # serial LCCN -> serial key (this run; the $w
                        # succession leg only - LCCN has no persistent
                        # redirect global, live census 14 shared 010s)
    candidates = []     # phase-2 succession
    for path in args.file:
        with _open_stream(path) as stream:
            for status, kind, payload in iter_records(stream, src):
                if status == "eof":
                    # source-side truncation at a clean record boundary;
                    # the marker carries the parser's error text
                    eof_no_root += 1
                    continue
                seen += 1
                if status == "skip":
                    if kind == "idxdel":
                        skipped_idx += 1
                        v = tombstone_idxdel(yottadb, payload, asof)
                        if v == "tombstoned":
                            idx_tomb += 1
                        elif v == "repeat":
                            idx_repeat += 1
                        else:
                            idx_deferred += 1
                    else:
                        skipped_own += 1
                    continue
                st = apply_record(payload, src, yottadb, rev, qrev, version,
                                  asof, qual_alias=qual_alias,
                                  qual_exception=qual_exception)
                if st.get("cross_owner"):
                    # the existing owner keeps the node; NOT applied
                    cross_own += 1
                    if len(cross_samples) < 5:
                        cross_samples.append(payload["cid"])
                    continue
                writes += st["writes"]
                skips += st["skips"]
                edges += st["edges"]
                unresolved += st["unresolved"]
                missing += st["missing"]
                qual_edges += st["qual_edges"]
                unresolved_sub += st["unresolved_sub"]
                nonallowable += st["nonallowable"]
                qual_alias_mapped += st["qual_alias_mapped"]
                qual_exception_allowed += st["qual_exception_allowed"]
                agents += st["agents"]
                redirects += st["redirects"]
                bad_issn += st["bad_issn"]
                bad_issn_l += st["bad_issn_l"]
                revived += st["revived"]
                key = st["key"]
                if (payload["kind"] == "serial"
                        and not key.startswith("serline:")):
                    first = key_owners.setdefault(key, payload["cid"])
                    if first != payload["cid"]:
                        merged += 1
                        if len(merged_keys) < 5:
                            merged_keys.append((key, first, payload["cid"]))
                if payload["lccn"] and payload["kind"] == "serial":
                    lccn_map.setdefault(payload["lccn"], key)
                for tag, x, w, t in payload["succession"]:
                    candidates.append((key, tag, x, w, t))
                applied += 1
                if args.max and applied >= args.max:
                    break
        if args.max and applied >= args.max:
            break

    suc_res = suc_unres = suc_writes = suc_skips = 0
    if src == "serline":
        (suc_res, suc_unres, suc_writes,
         suc_skips) = resolve_successions(candidates, lccn_map, yottadb)
        writes += suc_writes
        skips += suc_skips

    joined = unjoinable = join_writes = join_skips = 0
    if src == "serline" and args.join_citations:
        joined, unjoinable, join_writes, join_skips = join_citations(yottadb)
        writes += join_writes
        skips += join_skips

    elapsed = time.perf_counter() - t0
    rate = applied / elapsed if elapsed > 0 else 0.0
    flag = "partial" if (args.max and applied >= args.max) else "full"

    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "source"), src)
    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "asof"), str(ts))
    yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "runs", str(ts)),
                "%s,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%.0f/s,%s"
                % (src, seen, applied, skipped_own, skipped_idx, writes, skips,
                   edges, qual_edges, unresolved, unresolved_sub, nonallowable,
                   agents, rate, flag))
    # queue item 4 counters APPENDED (positional parsers of the
    # 15-field runs tuple above are unaffected)
    if qual_alias_mapped or qual_exception_allowed:
        yottadb.set(LOAD_GLOBAL, (LOAD_FAMILY, "qualalias", str(ts)),
                    "mapped=%d,exception=%d"
                    % (qual_alias_mapped, qual_exception_allowed))

    print("MARC load source=%s" % src)
    print("  records: seen=%d applied=%d skipped-owner=%d skipped-idxdel=%d (%s)"
          % (seen, applied, skipped_own, skipped_idx, flag))
    print("  writes: applied=%d skipped-unchanged=%d mesh-edges=%d "
          "qual-edges=%d unresolved-headings=%d missing-headings=%d "
          "agents=%d issn-redirects=%d"
          % (writes, skips, edges, qual_edges, unresolved, missing,
             agents, redirects))
    if os.path.exists(args.qual_alias) and (qual_alias or qual_exception):
        print("  qual alias gate: alias-mapped=%d exception-allowed=%d "
              "(of qual-edges=%d; every hit counted, never absorbed)"
              % (qual_alias_mapped, qual_exception_allowed, qual_edges))
    if src == "serline":
        print("  succession: resolved=%d unresolved=%d" % (suc_res, suc_unres))
    if args.join_citations:
        if src != "serline":
            print("  WARNING: --join-citations ignored (serials are serline-owned)")
        else:
            print("  citation-serial join: joined=%d unjoinable=%d"
                  % (joined, unjoinable))
    if bad_issn:
        print("  WARNING: %d non-ISSN-shaped 022 subfield values ignored "
              "(dirty $a/$y/$z; $2 medium codes are ignored by design)" % bad_issn)
    if bad_issn_l:
        print("  WARNING: %d dirty 022$l values ignored (records fell back "
              "to local serline:<c_id> keys; live fact from the full "
              "serfilebase.2026 load)" % bad_issn_l)
    if eof_no_root:
        print("  WARNING: %d MARCXML stream(s) ended without the closing "
              "root tag at a clean record boundary (source-side truncation "
              "of the lease file itself, download verified byte-exact "
              "upstream; every record kept, never an abort; live fact: "
              "catplusbase4of4.2026)" % eof_no_root)
    if skipped_own:
        print("  WARNING: %d records skipped by the leader-source ownership rule "
              "('%s' does not own their leader pos7; expected in mixed monthlies)"
              % (skipped_own, src))
    if cross_own:
        print("  WARNING: %d records skipped, record node owned by the other "
              "source (cross-published 001s, leaders disagree across "
              "products; existing owner keeps the node and its ledger "
              "adjudication, counted, never re-owned) sample=%s"
              % (cross_own, cross_samples[:5]))
    if skipped_idx:
        print("  idxdel ledger: tombstoned=%d repeat=%d deferred=%d "
              "(of %d delete notifications)"
              % (idx_tomb, idx_repeat, idx_deferred, skipped_idx))
        if idx_deferred:
            print("  WARNING: %d IDXDEL notifications name records never "
                  "loaded (deferred deletions, the catplus chunks 2-4 "
                  "case; they tombstone only if their records ever load "
                  "and delete again)" % idx_deferred)
    if revived:
        print("  revival: %d records re-asserted tombstoned record nodes "
              "(ledger entries cleared)" % revived)
    if merged:
        print("  WARNING: %d serial records merged onto existing ISSN-L "
              "keys (one key, two c_ids; counted, never split; lineage "
              "adjudication: ils/tools/diag_shared_l.py) sample=%s"
              % (merged, merged_keys[:3]))
    if unresolved:
        print("  WARNING: %d headings unresolved against MeSH (kept as "
              "unresolved_heading evidence, no edge possible)" % unresolved)
    if missing:
        print("  WARNING: %d 6XX ind2=2 fields carried no $a (kept as "
              "missing_heading evidence, no edge possible; live fact: "
              "catplusbase chunk 2, record 9918351159906676)" % missing)
    if unresolved_sub:
        print("  WARNING: %d $x subdivisions unresolved against the qualifier "
              "authority (kept as unresolved_subdivision evidence, no leaf "
              "possible) - $y/$z are out of scope by design" % unresolved_sub)
    if nonallowable:
        print("  WARNING: %d resolved (dui,qui) pairs absent from the MeSH "
              "adjacency (kept, never dropped: catalog-vs-thesaurus drift "
              "is a recorded fact, not a repair)" % nonallowable)
    if suc_unres:
        print("  WARNING: %d succession counterparts unresolved (kept as "
              "explicit unresolved edges)" % suc_unres)
    if unjoinable:
        print("  WARNING: %d PubMed works carry ISSN evidence that resolves to "
              "no serial (serial not in this load; a later serline load joins them)"
              % unjoinable)
    print("  rate: %.0f/s over %.1fs" % (rate, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
