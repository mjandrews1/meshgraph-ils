#!/usr/bin/env bash
# install_zchgtrig.sh - install the ZCHGTRIG change-log triggers (Phase 1).
#
# Guest-side, idempotent, run as root INSIDE the ils guest:
#   sudo lxc exec ils -- bash /opt/meshgraph-ils/ils/m/install_zchgtrig.sh
#
# What it does:
#   1. resolves the YottaDB installdir by probing known paths
#   2. installs + compiles ZCHGTRIG.m (and ZCHGTRB.m, the negative-test
#      fixture routine) into the installdir: M objects in $ydb_dist and,
#      when the utf8 tree exists, UTF-8 twin objects in $ydb_dist/utf8
#      (best-effort; see below)
#   3. loads ils/m/zchgtrig.trg via mupip trigger (identical-signature
#      reloads are no-ops)
#   4. end-to-end smoke: one ^entity write bumps ^zchgSeq by exactly 1
#      and appends a record naming the smoke node; the cleanup KILL is
#      logged too (the two smoke records stay in ^zchg; the sync daemon
#      reconciles them from ^entity truth, where the node is gone)
#
# Live-verified findings this script encodes (sandbox rehearsal + first
# guest run, YottaDB r2.06/r2.04, Nov 29 2026):
#   - Trigger definitions are CHSET-BOUND: a def loaded by an M-chset
#     process makes UTF-8 writers fail-closed and vice versa, and
#     dual-chset coexistence is impossible (verified: both chsets fail).
#     Nothing in the guest stack sets ydb_chset (20-yottadb.sh, deploy.sh,
#     the sync daemon and the venv tests all run the default M chset), so
#     this script deliberately does NOT set ydb_chset and loads the defs
#     in M. A UTF-8 writer would fail LOUDLY, which is the drafts 7.2
#     fail-closed posture, never silent divergence.
#   - The UTF-8 twin-object compile is BEST-EFFORT and must not abort the
#     install: the live guest cannot even start utf8-mode mumps
#     (%YDB-E-DLLNOOPEN libicuio.so missing), which is harmless because
#     the canonical posture is M anyway. No trigger may depend on the
#     utf8 tree.
#   - WRITER PROCESSES MUST EXPORT ydb_routines INCLUDING $ydb_dist, or
#     trigger routines do not resolve and writes FAIL CLOSED
#     (ZLINKFILE FILENOTFND). The sync daemon only writes ^syncState
#     (untriggered), so it is unaffected; the test suite's conftest
#     exports it.
#   - Routine lookup is CASE-SENSITIVE: sources are UPPERCASE
#     (ZCHGTRIG.m, ZCHGTRB.m) and the -xecute lines reference UPPERCASE
#     labels; the .o internal module name must match the file case.
#   - A YottaDB upgrade replaces the installdir tree: RE-RUN this script
#     after any YottaDB upgrade.
set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

[[ $EUID -eq 0 ]] || { echo "must run as root" >&2; exit 1; }

for f in ZCHGTRIG.m ZCHGTRB.m zchgtrig.trg; do
    [[ -f "$SRC_DIR/$f" ]] || { echo "missing $SRC_DIR/$f" >&2; exit 1; }
done

# Installdir: probe known paths (same set as 20-yottadb.sh / 50-pforth.sh;
# command -v/readlink chains are unreliable under lxc exec - found live).
# ILS_YDB_DIST / ILS_GBLDIR exist for sandbox rehearsal only; the guest
# always uses the probe and the canonical gld.
if [[ -n "${ILS_YDB_DIST:-}" ]]; then
    YDB_DIST="$ILS_YDB_DIST"
else
    YDB_DIST=""
    for d in /usr/local/lib/yottadb/* /usr/lib/yottadb/* /opt/yottadb/current; do
        [[ -x "$d/ydb" && -x "$d/mumps" && -e "$d/libyottadb.so" ]] && YDB_DIST="$d" && break
    done
fi
[[ -n "$YDB_DIST" ]] || { echo "ydb installdir not found" >&2; exit 1; }

ILS_GBLDIR="${ILS_GBLDIR:-/var/lib/yottadb/ols/ils.gld}"
[[ -f "$ILS_GBLDIR" ]] || { echo "gld not found: $ILS_GBLDIR" >&2; exit 1; }

export ydb_dist="$YDB_DIST"
export ydb_gbldir="$ILS_GBLDIR"
# ydb_routines incl. the installdir: the smoke write below is a triggered
# writer, and every future M writer needs the same export.
export ydb_routines="$YDB_DIST $YDB_DIST/utf8 ."

echo "ydb installdir: $YDB_DIST"
echo "ydb gbldir: $ILS_GBLDIR"

# 1) Routine sources into the installdir - the one location every
#    writer's ydb_routines already covers.
install -m 644 "$SRC_DIR/ZCHGTRIG.m" "$SRC_DIR/ZCHGTRB.m" "$YDB_DIST/"
# mumps writes the .o next to its CWD; M objects sit in the installdir
# root (the default-chset lookup path).
( cd "$YDB_DIST" && ./mumps ZCHGTRIG.m && ./mumps ZCHGTRB.m )
echo "M objects compiled: $YDB_DIST/ZCHGTRIG.o $YDB_DIST/ZCHGTRB.o"
if [[ -d "$YDB_DIST/utf8" ]]; then
    if ( cd "$YDB_DIST/utf8" && ydb_chset=UTF-8 "$YDB_DIST/mumps" "$YDB_DIST/ZCHGTRIG.m" \
        && ydb_chset=UTF-8 "$YDB_DIST/mumps" "$YDB_DIST/ZCHGTRB.m" ); then
        echo "UTF-8 objects compiled: $YDB_DIST/utf8/ZCHGTRIG.o $YDB_DIST/utf8/ZCHGTRB.o"
    else
        echo "WARN: UTF-8 twin-object compile failed (utf8-mode mumps unusable"
        echo "      here, e.g. missing ICU libs). Continuing: the canonical"
        echo "      posture is M-chset; no trigger may depend on the utf8 tree."
    fi
fi

# 2) Trigger definitions. Idempotent: identical-signature reload reports
#    "N trigger file entries did not update" and succeeds.
"$YDB_DIST/mupip" trigger -triggerfile="$SRC_DIR/zchgtrig.trg"

# 3) End-to-end smoke. $GET(...,0) because ^zchgSeq starts undefined.
#    mumps -direct exits 0 even after an in-session error, so the parses
#    and checks below are the real gate, not the exit code.
SMOKE_OUT="$("$YDB_DIST/mumps" -direct <<'MEOF'
set bef=$GET(^zchgSeq,0)
set ^entity("mesh","ZCHGSMOKE","probe")="x"
set aft=$GET(^zchgSeq,0)
set rec=$GET(^zchg(aft))
kill ^entity("mesh","ZCHGSMOKE","probe")
set fin=$GET(^zchgSeq,0)
write "bef=",bef," aft=",aft," fin=",fin,!
write "rec=",rec,!
halt
MEOF
)"
echo "$SMOKE_OUT"
LINE1="$(printf '%s\n' "$SMOKE_OUT" | sed -n 's/^bef=\([0-9]*\) aft=\([0-9]*\) fin=\([0-9]*\)$/\1 \2 \3/p')"
REC="$(printf '%s\n' "$SMOKE_OUT" | sed -n 's/^rec=//p')"
[[ -n "$LINE1" && -n "$REC" ]] || { echo "smoke FAIL: unparseable output" >&2; exit 1; }
read -r BEF AFT FIN <<< "$LINE1"
[[ "$AFT" -eq $((BEF + 1)) ]] || { echo "smoke FAIL: set bumped seq $BEF -> $AFT, expected exactly +1" >&2; exit 1; }
case "$REC" in
    mesh,ZCHGSMOKE,S,*) ;;
    *) echo "smoke FAIL: bad record: $REC" >&2; exit 1 ;;
esac
[[ "$FIN" -eq $((AFT + 1)) ]] || { echo "smoke FAIL: kill not logged ($AFT -> $FIN)" >&2; exit 1; }
echo "smoke OK: set seq $BEF -> $AFT record '$REC'; kill logged -> $FIN"
echo "install complete: ZCHGTRIG routines + 11 trigger defs live"
