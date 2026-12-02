#!/usr/bin/env bash
# meshgraph ils: OPAC/staff serving deploy (serving slice, item 9, idempotent).
# Run INSIDE the ils guest:  sudo lxc exec ils -- bash /opt/meshgraph-ils/ils/opac/deploy.sh
# Reuses the sync venv (run ils/sync/deploy.sh first), stages /etc/ils/opac.env
# (root:600, same posture as sync.env), installs and starts ils-opac.service,
# then smokes the wire: one public browse (expect 200) and one
# unauthenticated staff probe (expect 401 - a real 401 line for the
# fail2ban jail on the bouncer comes through Caddy at the public chain).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"   # ils/opac -> repo root
VENV="$REPO_ROOT/.venv"
UNIT_SRC="$REPO_ROOT/ils/opac/ils-opac.service"
UNIT_DST="/etc/systemd/system/ils-opac.service"
ENV_FILE="/etc/ils/opac.env"
BIND="0.0.0.0"   # guest ufw: default deny; 8080 exposed only via the container-host LXD proxy (75-opac-expose.sh)
PORT=8080

[[ $EUID -eq 0 ]] || { echo "deploy.sh must run as root (sudo)" >&2; exit 1; }
[[ -x "$VENV/bin/python" ]] || {
    echo "ABORT: no venv at $VENV; run ils/sync/deploy.sh first" >&2; exit 1
}

# Staff token: generated fresh each deploy (deploy is the rotation point);
# the known readonly token exercises the 403 path live. Live staff tests
# read the staff token back from this env file (pytest runs as root).
STAFF_TOKEN="$("$VENV/bin/python" -c 'import secrets; print(secrets.token_hex(16))')"
mkdir -p /etc/ils
cat > "$ENV_FILE" << EOF
OPAC_BIND=$BIND
OPAC_PORT=$PORT
TNT_HOST=127.0.0.1
TNT_PORT=3301
ILS_STAFF_TOKENS=$STAFF_TOKEN:staff,ils-test-token:readonly
EOF
chmod 600 "$ENV_FILE"

cp "$UNIT_SRC" "$UNIT_DST"
systemctl daemon-reload
systemctl enable --now ils-opac
# Re-deploys must pick up new serving code (same restart-when-active as sync:
# enable --now alone leaves a running unit on its old process).
systemctl is-active --quiet ils-opac && systemctl restart ils-opac || true
sleep 2
systemctl is-active --quiet ils-opac && echo "ils-opac active" || {
    systemctl status ils-opac --no-pager || true
    echo "ABORT: ils-opac did not come up" >&2
    exit 1
}

# Wire smoke (stdlib http.client: no curl dependency in the guest). Browse
# answers 200 even on an empty projection (absent dui -> empty results),
# and the staff route answers 401 without a token.
"$VENV/bin/python" - << EOF
import http.client

def probe(path, auth=None):
    c = http.client.HTTPConnection("127.0.0.1", $PORT, timeout=10)
    hdrs = {"Authorization": auth} if auth else {}
    c.request("GET", path, headers=hdrs)
    r = c.getresponse()
    r.read()
    c.close()
    return r.status

browse = probe("/opac/mesh/D009157")
staff = probe("/staff/space/citation/count")
assert browse == 200, "smoke browse status %d" % browse
assert staff == 401, "smoke staff status %d" % staff
print("smoke OK: browse 200, staff 401 without token")
EOF
echo "opac deploy complete: ils-opac active on $BIND:$PORT (guest ufw default-deny; tailnet exposure is 75-opac-expose.sh)"
