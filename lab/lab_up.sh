#!/usr/bin/env bash
# OWNER LAB (D-074) set-up: called by scripts/demo_up.sh for trial/TARGET = lab, once ERPNext 16.60.0 and paris_erp (as on paris-audit) are running.
#   1. random passwords, one fake user per role (written ONLY to DEMO_LOGIN.txt in this workspace; never committed: .gitignore)
#   2. lab/lab_seed.py inside the backend container: fake company data, 300 variants, purchases, 30 days of history, owner designated
#   3. protections as in operation: access guard mode enforce (bench, the documented path), WebAuthn origin of this Codespace's port 8080,
#      Administrator's default password replaced
#   4. the CLEAN SNAPSHOT that lab/reset.sh restores (lab_state/, ignored by git)
# Needs ADMIN_PW in the environment (scripts/demo_up.sh makes it). Fake data only.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
say() { echo "[$(date +%H:%M:%S)] $*"; }
die() { say "LAB STOP: $*"; exit 1; }
B="$COMPOSE exec -T backend"
mkdir -p lab_state && chmod 700 lab_state
: "${ADMIN_PW:?ADMIN_PW is not set}"

pw() { python3 -c 'import secrets
lo, up, dg = "abcdefghijkmnpqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789"
print(secrets.choice(up) + "".join(secrets.choice(lo) for _ in range(4)) + "-" + "".join(secrets.choice(dg) for _ in range(4)) + "-" + "".join(secrets.choice(lo + up) for _ in range(4)))'; }

say "LAB 0 the default Administrator password is replaced first (a failed set-up never leaves it valid)"
$B bench --site frontend set-admin-password "$ADMIN_PW" > /dev/null 2>&1 || die "could not replace the administrator password"
redact() { sed -E 's/[A-Z2-7]{16,}/(redacted)/g'; }    # never let a base32 secret reach demo.log, even from a traceback

say "LAB 1 users and random passwords"
umask 077
# TRIAL-HOST (D-135, option a): the trial copy's owner password is the owner's own (secret TRIAL_OWNER_PW, through stdin; never printed)
if [ -n "${LAB_OWNER_PW:-}" ]; then [ "${#LAB_OWNER_PW}" -ge 12 ] || die "the owner's own password is shorter than 12 characters"; fi
python3 - "$(pw)" "$(pw)" "$(pw)" "$(pw)" "$(pw)" "$(pw)" "$(pw)" > lab_state/users.json <<'PY'
import json, os, sys
keys = ["owner", "manager_br1", "cashier_br1", "cashier_br2", "cashier_br3", "accountant", "stock"]
users = {"owner": "lab.owner@test.example", "manager_br1": "lab.manager.br1@test.example", "cashier_br1": "lab.cashier.br1@test.example",
         "cashier_br2": "lab.cashier.br2@test.example", "cashier_br3": "lab.cashier.br3@test.example", "accountant": "lab.accountant@test.example",
         "stock": "lab.stock@test.example"}
pws = sys.argv[1:]
if os.environ.get("LAB_OWNER_PW"):
    pws[0] = os.environ["LAB_OWNER_PW"]       # from the environment, never on a command line
print(json.dumps({k: {"user": users[k], "password": p} for k, p in zip(keys, pws)}))
PY
umask 022

say "LAB 2 fake data (lab/lab_seed.py in the backend container; about 10-20 minutes on 2 cores)"
$B bash -c 'umask 077; cat > /tmp/lab_users.json' < lab_state/users.json || die "could not hand the users to the container"
$B bash -c 'cat > /tmp/lab_seed.py' < lab/lab_seed.py || die "could not copy the seed"
$B bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/lab_seed.py /tmp/lab_users.json' > lab_state/seed.log 2>&1
rc=$?
$B rm -f /tmp/lab_users.json
umask 077; $B bash -c 'cat /tmp/lab_owner_totp 2>/dev/null; rm -f /tmp/lab_owner_totp' > lab_state/owner_totp; umask 022
chmod 600 lab_state/owner_totp
grep -E "^\[lab_seed\]" lab_state/seed.log | redact | tail -20
[ $rc = 0 ] && grep -q "^\[lab_seed\] DONE" lab_state/seed.log && [ -s lab_state/owner_totp ] || { tail -30 lab_state/seed.log | redact | cut -c1-400; die "the fake data seed failed (lab_state/seed.log)"; }

say "LAB 3 protections as in operation"
if [ -n "${CODESPACE_NAME:-}" ] && [ -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-}" ]; then
  ORIGIN="https://${CODESPACE_NAME}-8080.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
  $B bench --site frontend set-config paris_webauthn_origin "$ORIGIN" > /dev/null && say "passkey origin: $ORIGIN"
  $B bench --site frontend set-config host_name "$ORIGIN" > /dev/null
else
  say "not in a Codespace: passkey origin left to the site's own URL"
fi
# D-126 trial (Michael 19 Dec): the owner's own free Gemini key, stored by him as the Codespaces secret GEMINI_API_KEY, goes to the site config
# through stdin (never on a command line, never printed). The AI page stays OFF until the owner switches it on himself (step-up).
if [ -n "${GEMINI_API_KEY:-}" ]; then
  printf '%s' "$GEMINI_API_KEY" | $B bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -c "import json,sys; p=\"frontend/site_config.json\"; c=json.load(open(p)); c[\"paris_gemini_api_key\"]=sys.stdin.read().strip(); json.dump(c,open(p,\"w\"),indent=1)"' \
    && say "Gemini key: set from the Codespaces secret (the AI page is still off)" || say "Gemini key: could not be set"
else
  say "Gemini key: none (Codespaces secret GEMINI_API_KEY not set); the AI page shows the ready answers"
fi
$B bench --site frontend execute paris_erp.access_control.set_mode --kwargs "{'mode': 'enforce', 'reason': 'Owner Lab: protections on, as in operation (fake data only)'}" 2>&1 | tail -1 | redact | cut -c1-200
mode=$($B bench --site frontend execute frappe.db.get_single_value --args "['PARIS Settings', 'access_guard_mode']" 2>/dev/null | tr -d '\r' | tail -1)
[ "$mode" = "enforce" ] || die "access guard mode is '$mode', not enforce"
say "access guard mode: $mode"

say "LAB 4 clean snapshot (lab/reset.sh returns to it)"
bash lab/snapshot.sh take || die "snapshot failed"
say "LAB ready"

say "LAB 5 DEMO_LOGIN.txt (this workspace only; never committed)"
URL_HINT="PORTS tab -> globe icon next to 8080"
[ -n "${CODESPACE_NAME:-}" ] && URL_HINT="https://${CODESPACE_NAME}-8080.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}  (or: PORTS tab -> globe icon next to 8080)"
TOTP=$(cat lab_state/owner_totp)
python3 - "$URL_HINT" "$TOTP" "$ADMIN_PW" > DEMO_LOGIN.txt <<'PY'
import json, sys
u = json.load(open("lab_state/users.json"))
url, totp, admin = sys.argv[1], sys.argv[2], sys.argv[3]
rows = [("owner", "Owner (everything; sensitive changes need his passkey)"), ("manager_br1", "Branch manager - BR1 PARIS Downtown"),
        ("cashier_br1", "Cashier - BR1 PARIS Downtown"), ("cashier_br2", "Cashier - BR2 PARIS Mall"), ("cashier_br3", "Cashier - BR3 DONNA City"),
        ("accountant", "Accountant (all branches, accounts)"), ("stock", "Stock keeper (stock and transfers)")]
print("PARIS OWNER LAB - FAKE DATA ONLY (TEST PARIS GROUP)\n")
print(f"Open: {url}\nKeep the port Private. Cashier screen: add /desk/paris-pos after the address.\n")
for k, label in rows:
    print(f"{label}\n    user: {u[k]['user']}\n    password: {u[k]['password']}\n")
print("Owner authenticator (for the passkey registration): add this setup key to the iPhone Passwords app")
print(f"(or any authenticator app), account lab.owner@test.example:\n    setup key: {totp}")
print(f"    otpauth://totp/PARIS%20LAB:lab.owner%40test.example?secret={totp}&issuer=PARIS%20LAB\n")
print("First passkey of the owner: in the codespace terminal run   bash lab/owner_device.sh   (see docs/OWNER_LAB.md)")
print("Return the lab to the clean fake state:                       bash lab/reset.sh\n")
print(f"Technical account (not for trying the program)\n    user: Administrator\n    password: {admin}")
PY
chmod 600 DEMO_LOGIN.txt
