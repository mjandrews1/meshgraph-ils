#!/usr/bin/env python3
r"""rxn_stype.py - read-only RXNREL AUI/CUI census (item 15 live find).

The Dec 6 live rxn_loader run measured that ALL 2,274,869 SAB=RXNORM
rows in the native RXNREL are STYPE=RXAUI on both sides (cui-level=0),
so the loader's STYPE-based CUI-level filter loaded ZERO relation
edges - the Metathesaurus MRREL DERIVES CUI-level relations, the
native release ships them atom-level. This probe answers the two
questions that decide the rel-pass fix, from bytes:

(1) DIRECT CLASS: do the AUI-typed rows carry populated RXCUI1/RXCUI2
    fields anyway (the denormalized-join class)? If yes, the fix is a
    small loader patch (accept rows with both RXCUIs non-empty,
    regardless of STYPE).
(2) RESOLVED CLASS: if not, does the RXAUI->RXCUI map from RXNCONSO
    resolve the rows? Counts: resolvable rows, the distinct
    (cui1, label, cui2) edge set they would yield (the real would-be
    edge count), the cui1==cui2 self-collision class (same-CUI atom
    pairs, meaningless as graph edges, counted for the fix's skip
    gate), unresolvable counts per side, top RELA among resolvable
    rows, and 5 resolved samples.

Also prints the (stype1, stype2) census and the rxcui1/rxcui2
emptiness cross-tab (the shapes the live run's counters could not
separate), plus the RXNCONSO RXAUI map size.

Read-only: streams the staged zip's members (no whole-archive
extraction), stdlib only, latin-1 byte-safe (probe discipline), no
engine access, no writes. Run on the guest against the staged zip.
"""
import argparse
import io
import zipfile

CONSO_MEMBER = "rrf/RXNCONSO.RRF"
REL_MEMBER = "rrf/RXNREL.RRF"


def _bump(d, key):
    d[key] = d.get(key, 0) + 1


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="read-only RXNREL AUI/CUI census (item 15)")
    ap.add_argument("--zip-file", required=True)
    ap.add_argument("--sample", type=int, default=5)
    args = ap.parse_args(argv)
    zf = zipfile.ZipFile(args.zip_file)

    # --- pass 1: RXAUI -> RXCUI map from RXNCONSO (ALL SABs: the RXAUI
    # is the release-global atom identifier; resolution is global) ---
    aui2cui = {}
    conso_rows = 0
    with io.TextIOWrapper(zf.open(CONSO_MEMBER), encoding="latin-1") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line:
                continue
            fl = line.split("|")
            if len(fl) < 12:
                continue
            conso_rows += 1
            rxaui, rxcui = fl[7], fl[0]
            if rxaui and rxcui:
                aui2cui[rxaui] = rxcui
    print("conso: rows=%d aui-map=%d" % (conso_rows, len(aui2cui)))

    # --- pass 2: the census over RXNREL SAB=RXNORM rows ---
    stype_pairs = {}
    cui_cross = {}
    rel_rows = rel_rx = 0
    direct = 0            # both RXCUI fields populated (joinable as-is)
    direct_rela = {}
    direct_samples = []
    res_both = 0          # both AUIs resolve to RXCUIs
    res_self = 0          # resolved but cui1 == cui2 (self-collision)
    unres1 = unres2 = 0
    res_rela = {}
    edges = set()         # "cui1~label~cui2" distinct would-be edges
    res_samples = []
    with io.TextIOWrapper(zf.open(REL_MEMBER), encoding="latin-1") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line:
                continue
            fl = line.split("|")
            if len(fl) < 11:
                continue
            rel_rows += 1
            if fl[10] != "RXNORM":
                continue
            rel_rx += 1
            rxcui1, rxaui1, stype1 = fl[0], fl[1], fl[2]
            rxcui2, rxaui2, stype2 = fl[4], fl[5], fl[6]
            rela = fl[7] or fl[3]
            _bump(stype_pairs, "%s/%s" % (stype1, stype2))
            _bump(cui_cross, "%s/%s"
                  % ("E" if not rxcui1 else "P", "E" if not rxcui2 else "P"))
            if rxcui1 and rxcui2:
                direct += 1
                _bump(direct_rela, rela or "(empty)")
                if len(direct_samples) < args.sample:
                    direct_samples.append(line[:160])
            cui1 = aui2cui.get(rxaui1)
            cui2 = aui2cui.get(rxaui2)
            if cui1 is None:
                unres1 += 1
            if cui2 is None:
                unres2 += 1
            if cui1 is None or cui2 is None:
                continue
            res_both += 1
            _bump(res_rela, rela or "(empty)")
            if cui1 == cui2:
                res_self += 1
                continue
            edges.add("%s~%s~%s" % (cui1, rela, cui2))
            if len(res_samples) < args.sample:
                res_samples.append((rxaui1, cui1, rela, rxaui2, cui2))
    print("rel: rows=%d rxnorm-rows=%d" % (rel_rows, rel_rx))
    print("stype census: %s" % " ".join(
        "%s=%d" % kv for kv in sorted(
            stype_pairs.items(), key=lambda kv: (-kv[1], kv[0]))[:6]))
    print("rxcui cross-tab P/E (1/2): %s" % " ".join(
        "%s=%d" % kv for kv in sorted(
            cui_cross.items(), key=lambda kv: (-kv[1], kv[0]))))
    print("direct class (both RXCUI fields populated): rows=%d" % direct)
    print("  direct rela top: %s" % " ".join(
        "%s=%d" % kv for kv in sorted(
            direct_rela.items(), key=lambda kv: (-kv[1], kv[0]))[:8]))
    for s in direct_samples:
        print("  direct sample: %s" % s)
    print("resolved class (RXAUI->RXCUI via conso): both=%d self-collisions=%d "
          "unres-aui1=%d unres-aui2=%d"
          % (res_both, res_self, unres1, unres2))
    print("  would-be distinct CUI-level edges (cui1!=cui2): %d"
          % len(edges))
    print("  resolved rela top: %s" % " ".join(
        "%s=%d" % kv for kv in sorted(
            res_rela.items(), key=lambda kv: (-kv[1], kv[0]))[:8]))
    for a1, c1, rela, a2, c2 in res_samples:
        print("  resolved sample: aui1=%s -> cui1=%s | %s | aui2=%s -> "
              "cui2=%s" % (a1, c1, rela, a2, c2))
    print("VERDICT HINT: direct=%d resolved_edges=%d (fix shape: direct "
          "if direct>0, else AUI-resolution)"
          % (direct, len(edges)))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
