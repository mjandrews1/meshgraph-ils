#!/usr/bin/env bash
# ils/probes/build_pforth.sh - build pForth with the read-only YottaDB
# probe words (the ILS probe ABI freeze). Runs INSIDE the ils guest,
# invoked by 50-pforth.sh apply mode as ./ils/probes/build_pforth.sh
# from the repo root. Output contract (cross-layer, Nov 27 2026):
# binary at /opt/pforth/build/pforth_standalone - 50-pforth.sh probes
# exactly that path.
#
# All magic is committed at build time (design doc decision 2026-11-23):
# the pinned upstream commit + this repo's pforth_custom.c are the only
# inputs; nothing compiles or loads at probe time.
set -euo pipefail

# Pinned upstream tree (philburk/pforth, master e561763, 2026-07-28).
# pforth_custom.c in this repo was written and studied against exactly
# this tree: extension points (csrc/pfcustom.c, CustomFunctionTable,
# CompileCustomFunctions, CreateGlueToC max 5 cell params), the CMake
# 4-step build (pforth -> pforth.dic from system.fth -> pfdicdat.h ->
# pforth_standalone), BYE-CODE as the exit-status channel (added in
# V2.0.0), and 64-bit cells on x86_64 (cell_t == int64_t, pointers
# round-trip through the stack). Do not float this pin casually.
readonly PFORTH_PIN=e5617638c3a397c644fe82c6301711867a0ca1bf
readonly PFORTH_SRC=https://github.com/philburk/pforth.git
readonly PFORTH_DIR=/opt/pforth
readonly BUILD_OUT="$PFORTH_DIR/build"

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# Script lives at <root>/ils/probes/: repo root is TWO levels up (found
# live Nov 29 2026 - one level produced /ils/ils/probes/ and the abort).
REPO_ROOT=$(dirname "$(dirname "$SCRIPT_DIR")")
test -f "$REPO_ROOT/ils/probes/pforth_custom.c" || { echo "pforth_custom.c not found at $REPO_ROOT/ils/probes/" >&2; exit 1; }

# Guest build deps (Ubuntu 26.04): cmake drives the 4-step build; gcc and
# git for the clone. Install only what is missing.
need=()
command -v gcc   >/dev/null 2>&1 || need+=(build-essential)
command -v cmake >/dev/null 2>&1 || need+=(cmake)
command -v git   >/dev/null 2>&1 || need+=(git)
if [ "${#need[@]}" -gt 0 ]; then
    echo "installing build deps: ${need[*]}"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "${need[@]}"
fi

# Resolve the YottaDB installdir by probing known paths (same set as
# 20-yottadb.sh; NEVER command -v/readlink chains inside lxc exec -
# found live Nov 29 2026).
d=""
for x in /usr/local/lib/yottadb/* /opt/yottadb /opt/yottadb/*; do
    test -x "$x/ydb" && d="$x" && break
done
test -n "$d" || { echo "ydb installdir not found" >&2; exit 1; }
echo "ydb installdir: $d"

# Fresh clone at the pinned commit. /opt/pforth is disposable: rm first so
# every build is exact and idempotent (no drift from a previous tree).
rm -rf "$PFORTH_DIR"
git clone --quiet "$PFORTH_SRC" "$PFORTH_DIR"
git -C "$PFORTH_DIR" checkout --quiet "$PFORTH_PIN"

# Freeze the probe ABI: our words replace csrc/pfcustom.c, the documented
# pForth extension point (upstream default carries only CTest0/CTest1).
cp "$REPO_ROOT/ils/probes/pforth_custom.c" "$PFORTH_DIR/csrc/pfcustom.c"

# Build against the YottaDB headers and library in the installdir. The
# library goes in CMAKE_C_STANDARD_LIBRARIES, which CMake appends at the
# END of every executable link line: CMAKE_EXE_LINKER_FLAGS land BEFORE
# the objects, so -lyottadb there cannot resolve symbols from the static
# libPForth_lib.a (found live attempt 3: undefined reference to
# ydb_get_s and friends). rpath is a plain flag, so linker flags are
# fine for it: the binary finds libyottadb.so without LD_LIBRARY_PATH
# (probes only need to export ydb_dist + ydb_gbldir).
cmake -S "$PFORTH_DIR" -B "$PFORTH_DIR/guestbuild" \
    -DCMAKE_C_FLAGS="-I$d" \
    -DCMAKE_C_STANDARD_LIBRARIES="-L$d -lyottadb" \
    -DCMAKE_CXX_STANDARD_LIBRARIES="-L$d -lyottadb" \
    -DCMAKE_EXE_LINKER_FLAGS="-Wl,-rpath,$d"
cmake --build "$PFORTH_DIR/guestbuild" -j"$(nproc)"

# Output contract: the CMake build puts binaries in fth/; the infra
# scripts expect /opt/pforth/build/pforth_standalone.
mkdir -p "$BUILD_OUT"
cp "$PFORTH_DIR/fth/pforth_standalone" "$BUILD_OUT/pforth_standalone"
echo "binary: $BUILD_OUT/pforth_standalone"

# Self-verify: a real read-only round trip against the live (empty)
# entity region. YDB.NEXT with no subscript = $O(^entity("")) - first
# subscript or a clean empty result, never an error on a healthy region.
# Exit-code contract (found live, attempt 3): the probe file does NOT end
# with BYE - a BYE thrown from inside an included source file unwinds
# through the include machinery and the process exit code becomes
# (THROW_BYE & 0xff) = 0, MASKING the verdict (SMOKE-FAIL printed yet the
# build script read success). The clean EOF exit is the path that returns
# BYE-CODE (pForth's own mkdicdat.fth terminates by EOF, never BYE);
# stdin </dev/null guarantees it even from an interactive terminal.
export ydb_dist="$d" ydb_gbldir=/var/lib/yottadb/ols/ils.gld
cat > /tmp/pforth-smoke.4th << 'EOF'
: smoke
    s" entity" s" " YDB.NEXT
    IF  ." SMOKE-FAIL" CR  -1 BYE-CODE !
    THEN ." SMOKE-OK" CR
;
smoke
EOF
"$BUILD_OUT/pforth_standalone" -q /tmp/pforth-smoke.4th < /dev/null
echo "build complete: probe ABI frozen, smoke passed"
