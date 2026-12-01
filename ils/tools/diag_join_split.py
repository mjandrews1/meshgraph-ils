#!/usr/bin/env python3
"""diag_join_split.py - join-integrity diagnostic (staff tool, Dec 1 2026).

One-shot READ-ONLY probe born from a live acceptance bite: the engine
scenario "Engine: ISSN-L join never splits a serial across title
changes" re-derives every joined PubMed work's serial and reported
mismatching evidence; this tool classifies those mismatches so the fix
is grounded in data, not guesswork.

What it reports:
  * B2 unambiguity scan: every ^issn redirect source that is ALSO a
    loaded serial key (one form, two identities - the linking slice
    owns the policy if any exist).
  * Per joined work, the re-derived key under BOTH resolution orders
    (direct-key first, the steps' semantic order; redirect first, the
    join pass' order), classified: ok / norm-gap (stored evidence not
    in canonical ISSN form) / linking-not-issn-shaped /
    direct-first-only / join-order-only / both-orders-mismatch.
  * Top serials by mismatch count and 12 detailed samples (the form,
    its redirect target, its direct-key title, both derived keys).
  * Succession census: resolved ^suc edges and how many are
    self-edges (succ == pred, e.g. a 785 $x naming the record's own
    key - live data fact, first seen on 0000-0671, Dec 1 2026).

Usage (inside the ils guest):
  env ydb_dist=/usr/local/lib/yottadb/r204 \
      ydb_gbldir=/var/lib/yottadb/ols/ils.gld \
      ydb_routines="/usr/local/lib/yottadb/r204 /usr/local/lib/yottadb/r204/utf8 ." \
      /opt/meshgraph-ils/.venv/bin/python \
      /opt/meshgraph-ils/ils/tools/diag_join_split.py

Reads only; never writes a global. Same walk protocol as the loaders
(""-start $ORDER, YDBNodeEnd class-or-message).
"""
import re

import yottadb as y


def get(name, subs):
    v = y.get(name, tuple(subs))
    return v.decode("utf-8") if v is not None else None


NE = getattr(y, "YDBNodeEnd", None)


def walk(name, subs):
    cur = ""
    while True:
        try:
            cur = y.subscript_next(name, tuple(subs) + (cur,)).decode("utf-8")
        except Exception as e:
            if (NE is not None and isinstance(e, NE)) or "NODEEND" in str(e):
                return
            raise
        if cur == "":
            return
        yield cur


ISSN_RE = re.compile(r"^\d{4}-?\d{3}[\dX]$")


def norm(raw):
    v = (raw or "").strip().upper()
    return v if ISSN_RE.match(v) else None


# B2 scan: redirect sources that are ALSO serial keys
b2 = []
b2_count = 0
for src in walk("^issn", ()):
    if get("^entity", ("serial", src)) is not None:
        b2_count += 1
        if len(b2) < 20:
            b2.append(src)
print("B2 redirect-sources-that-are-serial-keys: count=", b2_count, " sample=", b2)


def resolve(form, direct_first):
    nl = norm(form)
    if nl is None:
        return None
    if direct_first:
        if get("^entity", ("serial", nl)) is not None:
            return nl
        return get("^issn", (nl,))
    rd = get("^issn", (nl,))
    if rd is not None:
        return rd
    if get("^entity", ("serial", nl)) is not None:
        return nl
    return None


joined = 0
mm_direct = mm_join = norm_gap = 0
cats = {}
serial_hist = {}
samples = []
for wid in walk("^entity", ("work",)):
    if not wid.startswith("PMID_"):
        break
    serial = get("^entity", ("work", wid, "serial"))
    if not serial:
        continue
    joined += 1
    linking = get("^entity", ("work", wid, "issn_linking"))
    raw = get("^entity", ("work", wid, "raw_issn"))

    def rederive(direct_first):
        key = None
        if linking:
            key = resolve(linking, direct_first)
        if key is None and raw:
            for rv in raw.split(","):
                key = resolve(rv, direct_first)
                if key is not None:
                    break
        return key

    kd = rederive(True)    # steps-like order (direct-key first)
    kj = rederive(False)   # join-like order (redirect first)
    if linking and norm(linking) is None:
        cat = "linking-not-issn-shaped"
    elif linking and norm(linking) != linking:
        cat = "norm-gap"
    elif kd != serial and kj != serial:
        cat = "both-orders-mismatch"
    elif kd != serial:
        cat = "direct-first-only"
    elif kj != serial:
        cat = "join-order-only"
    else:
        cat = "ok"
    cats[cat] = cats.get(cat, 0) + 1
    if kd != serial or kj != serial:
        mm_direct += (kd != serial)
        mm_join += (kj != serial)
        if linking and norm(linking) != linking and norm(linking) is not None:
            norm_gap += 1
        serial_hist[serial] = serial_hist.get(serial, 0) + 1
        if len(samples) < 12:
            nl = norm(linking) if linking else None
            samples.append((wid, serial, linking, nl, raw,
                            get("^issn", (nl,)) if nl else None,
                            get("^entity", ("serial", nl)) if nl else None,
                            kd, kj))

print("joined works checked:", joined)
print("mismatch direct-first(steps order):", mm_direct)
print("mismatch redirect-first(join order):", mm_join)
print("norm-gap linking values among mismatches:", norm_gap)
print("categories:", cats)
print("top mismatch serials:", sorted(serial_hist.items(), key=lambda kv: -kv[1])[:8])
for s in samples:
    print("SAMPLE wid=%s serial=%s linking=%r norm=%r raw=%r issn_redirect=%r "
          "direct_title=%r kd=%r kj=%r" % s)

self_edge = resolved_edges = 0
for pred in walk("^suc", ()):
    for seq in walk("^suc", (pred,)):
        val = get("^suc", (pred, seq)) or ""
        parts = val.split("~", 2)
        if len(parts) >= 3 and parts[1] not in ("", "unresolved"):
            resolved_edges += 1
            if parts[1] == pred:
                self_edge += 1
print("resolved succession edges:", resolved_edges,
      " self-edges (succ==pred):", self_edge)
