#!/usr/bin/env bash
# meshgraph ils: sync-daemon guest deploy (Phase 1, idempotent).
# Run INSIDE the ils guest:  sudo lxc exec ils -- bash /opt/meshgraph-ils/ils/sync/deploy.sh
# Builds the venv, installs the YottaDB python binding (source-built against
# the live installdir via ydb_dist), stages /etc/ils/sync.env, installs and
# starts ils-sync.service.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"   # ils/sync -> repo root
VENV="$REPO_ROOT/.venv"
UNIT_SRC="$REPO_ROOT/ils/sync/ils-sync.service"
UNIT_DST="/etc/systemd/system/ils-sync.service"
ENV_FILE="/etc/ils/sync.env"
GBLDIR="/var/lib/yottadb/ols/ils.gld"

[[ $EUID -eq 0 ]] || { echo "deploy.sh must run as root (sudo)" >&2; exit 1; }

# Resolve the YottaDB installdir (known-paths loop, same contract as the
# pforth probe): follow the /usr/local/bin symlink first, then known roots.
YDB_DIST=""
for cand in "$(dirname "$(readlink -f /usr/local/bin/ydb 2>/dev/null || echo /nonexistent)")" \
            /usr/local/lib/yottadb/* /usr/lib/yottadb/* /opt/yottadb/*; do
    if [[ -f "$cand/libyottadb.so" && -x "$cand/mumps" ]]; then
        YDB_DIST="$cand"
        break
    fi
done
[[ -n "$YDB_DIST" ]] || { echo "ABORT: cannot resolve ydb installdir" >&2; exit 1; }
echo "ydb installdir: $YDB_DIST"
[[ -f "$GBLDIR" ]] || { echo "ABORT: missing gld at $GBLDIR" >&2; exit 1; }

# Build deps: python3-venv/pip for the venv; python3-dev + libffi-dev because
# the yottadb binding is a C extension (_yottadb links -lyottadb -lffi and
# rpaths to the installdir). PyPI ships only cp312 manylinux wheels, so the
# guest python builds from sdist; setup.py REQUIRES ydb_dist (lowercase).
apt-get update -qq
apt-get install -y python3-venv python3-pip python3-dev libffi-dev

python3 -m venv "$VENV"
export ydb_dist="$YDB_DIST"
"$VENV/bin/pip" install --upgrade pip
"$VENV/bin/pip" install yottadb tarantool
"$VENV/bin/pip" install -r "$REPO_ROOT/requirements-tests.txt"

# Runtime environment for the unit (systemd EnvironmentFile; lowercase keys
# are legal). Also the env the pytest fencing test needs.
mkdir -p /etc/ils
cat > "$ENV_FILE" << EOF
ydb_dist=$YDB_DIST
ydb_gbldir=$GBLDIR
ILS_SYNC_POLL=5
EOF
chmod 600 "$ENV_FILE"

# Evidence: the binding must read the live db through the real gld before
# the unit is trusted (get on an undefined node returns None, no raise).
ydb_dist="$YDB_DIST" ydb_gbldir="$GBLDIR" "$VENV/bin/python" -c \
    'import yottadb; yottadb.get("^syncState", ("mesh",)); print("yottadb binding OK")'
"$VENV/bin/python" -c \
    'import tarantool; c = tarantool.Connection("127.0.0.1", 3301); c.ping(); print("tarantool OK")'

cp "$UNIT_SRC" "$UNIT_DST"
systemctl daemon-reload
systemctl enable --now ils-sync
# Re-deploys must pick up new daemon code: restart when already active
# (enable --now alone leaves a running unit on its old process).
systemctl is-active --quiet ils-sync && systemctl restart ils-sync || true
sleep 3
systemctl is-active --quiet ils-sync && echo "ils-sync active" || {
    systemctl status ils-sync --no-pager || true
    echo "ABORT: ils-sync did not come up" >&2
    exit 1
}
echo "deploy complete: ils-sync active, venv at $VENV"
