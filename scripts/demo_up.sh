#!/usr/bin/env bash
# Hands-on cashier trial, ONE system at a time. The system is named in trial/TARGET: native | posawesome | odoo | paris
#   native      ERPNext 16.60.0 with its own POS screen
#   posawesome  ERPNext 16.60.0 + POS Awesome 15.36.0
#   odoo        Odoo Community 19 POS
#   paris       ERPNext 16.60.0 + the paris_erp app: the PARIS cashier screen /desk/paris-pos (docs/PARIS_POS_UI.md)
#   lab         OWNER LAB (D-074): ERPNext 16.60.0 + paris_erp, the whole program on fake data, one user per role, lab/reset.sh (docs/OWNER_LAB.md)
# Synthetic TEST data only. Nothing here talks to any PARIS system, to ETA, or to any paid service.
# Only the web port of the running system is published (8080 or 8069); databases stay inside Docker.
set -uo pipefail
cd "$(dirname "$0")/.."
export TZ=Africa/Cairo
TARGET=${TRIAL_TARGET:-$(tr -d ' \n\r' < trial/TARGET)}   # TRIAL_TARGET is only set by the rehearsal workflow
COMPOSE="docker compose -f frappe_docker/pwd.yml"
say() { echo "[$(date +%H:%M:%S)] $*"; }
disk() { say "disk free: $(df -h / | awk 'NR==2{print $4}')"; }
wait_erp() { for i in $(seq 1 "$1"); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && return 0; sleep 10; done; return 1; }
wait_odoo() { for i in $(seq 1 60); do [ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8069/web/login || true)" = "200" ] && return 0; sleep 5; done; return 1; }
fail() { say "STOP: $*"; echo "SETUP FAILED: $*  (see demo.log)" > DEMO_LOGIN.txt; exit 1; }
# Apps of this repository (apps/<name>) named in trial/EXTRA_APPS. They are added to the native and paris targets:
# with POS Awesome they are not tested yet (plan task T4), so that target keeps its earlier behaviour.
repo_apps() { grep -v '^[[:space:]]*#' trial/EXTRA_APPS 2>/dev/null | tr -d ' \r' | while read -r a; do [ -n "$a" ] && [ -f "apps/$a/pyproject.toml" ] && echo "$a"; done; }

# Only one setup at a time: a second start (for example the editor reconnecting) must not run alongside the first.
exec 9>/tmp/erp_trial_setup.lock
if ! flock -n 9; then say "Another setup is already running; this one stops and leaves it alone."; exit 0; fi
# Raise SETUP_REV when a fix needs an already-built system to be set up again from scratch.
SETUP_REV=2
READY_TAG="$TARGET@$SETUP_REV"
case "$TARGET" in native|posawesome|odoo|paris|lab) ;; *) fail "trial/TARGET must be native, posawesome, odoo, paris or lab";; esac
for i in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1 || fail "Docker is not available here"

if [ -f .demo_ready ] && [ "$(cat .demo_ready)" = "$READY_TAG" ]; then
  say "System '$TARGET' is already built. Starting it again..."
  if [ "$TARGET" = "odoo" ]; then
    docker update --restart unless-stopped db odoo >/dev/null 2>&1
    docker start db >/dev/null
    for i in $(seq 1 60); do docker exec db pg_isready -U odoo >/dev/null 2>&1 && break; sleep 2; done
    docker restart odoo >/dev/null
    ok=no; wait_odoo && ok=yes
  else
    $COMPOSE start 2>&1 | tail -1; ok=no; wait_erp 60 && ok=yes
    if [ "$ok" = yes ] && [ "$TARGET" != lab ]; then
      $COMPOSE exec -T backend bench --site frontend execute frappe.utils.password.update_password \
        --kwargs "{'user': 'cashier@test.example', 'pwd': 'Test2026pos', 'logout_all_sessions': True}" > /dev/null 2>&1 \
        && sed -i -E 's#(cashier@test.example +password: )[^ ]+#\1Test2026pos#' DEMO_LOGIN.txt && say "Cashier password set to the fixed trial password"
    fi
    if [ "$ok" = yes ]; then
      # The configurator rewrites sites/apps.txt on every start and drops the apps copied into the containers
      # (POS Awesome, paris_erp). Without the entry their hooks silently stop loading. Put them back.
      for i in $(seq 1 30); do st=$(docker inspect -f '{{.State.Status}}' frappe_docker-configurator-1 2>/dev/null); [ "$st" = exited ] && break; sleep 2; done
      bash scripts/apps_txt.sh --restart; ok=no; wait_erp 60 && ok=yes
    fi
    if [ "$TARGET" = "posawesome" ] && [ "$ok" = yes ]; then
      $COMPOSE exec -T backend bench --site frontend list-apps 2>/dev/null | grep -q "^posawesome" && say "POS Awesome is active on the site" || { say "POS Awesome is NOT active after restart"; ok=no; }
    fi
    if [ "$ok" = yes ]; then
      for app in $(repo_apps); do
        if ! $COMPOSE exec -T backend bench --site frontend list-apps 2>/dev/null | grep -q "^$app\b"; then
          say "$app is not installed on this site (set up before it was added); left as is"; continue
        fi
        if bash scripts/app_runtime.sh --guards "$app" > /tmp/app_guards.log 2>&1; then
          say "$app is active: $(grep -c '=PASS' /tmp/app_guards.log) guard checks pass"
        else
          # Self-heal: a recreated container has lost the copied app; copy and install it again.
          say "self-heal: $app guard failed ($(grep '=FAIL' /tmp/app_guards.log | cut -c1-160 | tr '\n' ' ')); running app_runtime.sh again"
          bash scripts/app_runtime.sh "apps/$app" "$app" 2>&1 | tail -5 && bash scripts/app_runtime.sh --guards "$app" > /tmp/app_guards.log 2>&1 \
            && say "self-heal: $app active again" || { say "self-heal: $app still failing"; ok=no; }
          wait_erp 60 || ok=no
        fi
      done
    fi
  fi
  if [ "$ok" = "yes" ]; then say "READY ($TARGET). Logins are in DEMO_LOGIN.txt"; exit 0; fi
  say "NOT ANSWERING after restart ($TARGET). Container state and last log lines:"
  docker ps -a --format '{{.Names}} {{.Status}}' | head -12
  [ "$TARGET" = "odoo" ] && docker logs odoo 2>&1 | tail -15 | cut -c1-300
  exit 1
fi

if [ -f .demo_ready ]; then
  say "Switching from '$(cat .demo_ready)' to '$TARGET': removing the previous system to free memory and disk"
  [ -d frappe_docker ] && $COMPOSE down -v 2>&1 | tail -1
  docker rm -f odoo db >/dev/null 2>&1; docker network rm evalnet >/dev/null 2>&1
  docker image prune -af >/dev/null 2>&1; docker builder prune -af >/dev/null 2>&1; docker volume prune -af >/dev/null 2>&1
  rm -f .demo_ready DEMO_LOGIN.txt; [ -d frappe_docker ] && git -C frappe_docker checkout -q pwd.yml
fi
# A setup that stopped half-way leaves containers behind; start every fresh setup from nothing.
if [ -d frappe_docker ] && [ -n "$(docker ps -aq --filter name=frappe_docker- 2>/dev/null)" ]; then
  say "Removing leftovers of an unfinished setup"
  $COMPOSE down -v > /dev/null 2>&1 || true
fi
docker rm -f odoo db > /dev/null 2>&1 || true
echo "Setting up '$TARGET'... not ready yet. Follow demo.log" > DEMO_LOGIN.txt

say "STEP 1 dataset (the same generated TEST data for every system)"; disk
command -v python3 >/dev/null 2>&1 || { sudo apt-get update -qq >/dev/null 2>&1; sudo apt-get install -y -qq python3 python3-requests >/dev/null 2>&1; }
command -v python3 >/dev/null 2>&1 || fail "Python could not be installed"
python3 data/generate.py > /dev/null && mkdir -p evidence
[ -f data/out/expected.json ] || fail "the TEST dataset was not generated"
python3 -c "import requests" 2>/dev/null || pip install -q requests >/dev/null 2>&1 || pip install -q --break-system-packages requests >/dev/null 2>&1 \
  || { sudo apt-get update -qq >/dev/null 2>&1; sudo apt-get install -y -qq python3-requests >/dev/null 2>&1; }
python3 -c "import requests" 2>/dev/null || fail "Python 'requests' could not be installed"
# Fixed, easy-to-type cashier password for the hands-on trial: the account is a limited test user on
# synthetic data, reachable only through the owner's private Codespace port. The review (admin) password stays random.
CASHIER_PW="Test2026pos"; ADMIN_PW="A$(openssl rand -hex 8)"; export CASHIER_PW ADMIN_PW

if [ "$TARGET" = "odoo" ]; then
  say "STEP 2 Odoo Community 19: download and start"
  DBPW=$(openssl rand -hex 16)
  docker network create evalnet >/dev/null 2>&1 || true
  docker run -d --restart unless-stopped --name db --network evalnet -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD="$DBPW" -e POSTGRES_DB=postgres postgres:16 >/dev/null
  for i in $(seq 1 30); do docker exec db pg_isready -U odoo >/dev/null 2>&1 && break; sleep 2; done
  docker run --rm --network evalnet -e HOST=db -e USER=odoo -e PASSWORD="$DBPW" odoo:19.0 \
    odoo -d evaldb -i base,point_of_sale,stock,purchase,sale_management,account,l10n_eg,sale_product_matrix,purchase_product_matrix --stop-after-init 2>&1 | grep -E "CRITICAL|Modules loaded" | tail -3
  docker run -d --restart unless-stopped --name odoo --network evalnet -p 8069:8069 -e HOST=db -e USER=odoo -e PASSWORD="$DBPW" odoo:19.0 odoo -d evaldb --proxy-mode >/dev/null
  wait_odoo || fail "Odoo did not start"
  say "STEP 3 load TEST data"; python3 tests/odoo_load.py > load.log 2>&1; grep -E "^RESULT|^FAILED" load.log || { tail -6 load.log | cut -c1-400; fail "loading TEST data failed"; }
  say "STEP 4 shop, cashier account, passwords"; python3 tests/trial_odoo.py || fail "Odoo trial setup failed"
  cat > DEMO_LOGIN.txt <<TXT
SYSTEM 3 of 3: Odoo Community 19 POS   (TEST data only)

Port: 8069   (PORTS tab -> globe icon next to 8069)
Cashier account   user: cashier    password: $CASHIER_PW
Open the cashier: Point of Sale app -> shop "TEST POS BR1" -> Open Register
Warehouse: TEST-WH-BR1    Payment: TEST Cash BR1, TEST Card BR1

Review account (stock/accounting after the trial)   user: admin   password: $ADMIN_PW
TXT
else
  # Pinned: upstream moved pwd.yml to ERPNext v16.61.0 on 26 Nov 2026; every phase of this study used v16.60.0.
  FD_COMMIT=cf568a829790ef658d232daa75457dadf4e1ecc9
  if [ ! -d frappe_docker ]; then
    git init -q frappe_docker && git -C frappe_docker remote add origin https://github.com/frappe/frappe_docker
    git -C frappe_docker fetch -q --depth 1 origin "$FD_COMMIT" && git -C frappe_docker checkout -q FETCH_HEAD || fail "could not fetch the pinned frappe_docker"
  fi
  sed -i -E 's#frappe/erpnext:v[0-9.]+#frappe/erpnext:v16.60.0#g' frappe_docker/pwd.yml
  # TRIAL-HOST (D-135): on the trial server the web port answers only on the server itself (Caddy serves https in front of it)
  [ "${TRIAL_BIND_LOCAL:-}" = 1 ] && sed -i -E 's#- "8080:8080"#- "127.0.0.1:8080:8080"#' frappe_docker/pwd.yml
  # TRIAL-HOST (coordinator, 23 Dec): a second layer: the trial site is created with a random Administrator password, not the default "admin"
  # (replaced again at LAB 0; the holding page keeps the site off the internet until the build is locked anyway)
  [ "${TRIAL_BIND_LOCAL:-}" = 1 ] && grep -q -- '--admin-password=admin ' frappe_docker/pwd.yml \
    && sed -i -E "s#--admin-password=admin #--admin-password=$(python3 -c 'import secrets; print(secrets.token_hex(24))') #" frappe_docker/pwd.yml
  say "compose file uses: $(grep -o 'frappe/erpnext:v[0-9.]*' frappe_docker/pwd.yml | sort -u | tr '\n' ' ')"
  say "STEP 2 ERPNext 16.60.0: download"
  say "STEP 3 start ERPNext"
  # Pull once first: starting nine services that share one image without it downloads the image several times over.
  { docker pull -q frappe/erpnext:v16.60.0 > up.log 2>&1 || { tail -3 up.log; disk; fail "could not download ERPNext (often: not enough disk)"; }; disk; }
  $COMPOSE up -d > up.log 2>&1 || { tail -3 up.log; disk; fail "could not download or start ERPNext (often: not enough disk)"; }
  disk
  wait_erp 150 || fail "ERPNext did not start"
  for i in $(seq 1 120); do st=$(docker inspect -f '{{.State.Status}}' frappe_docker-create-site-1 2>/dev/null || true); [ "$st" = "exited" ] && break; sleep 10; done
  scripts/erpnext_setup.sh > setup.log 2>&1; tail -1 setup.log | cut -c1-300
  if [ "$TARGET" = "posawesome" ]; then
    say "STEP 4 add POS Awesome 15.36.0 to the running ERPNext (no custom image; about 10 minutes)"
    bash scripts/posawesome_runtime.sh || { disk; fail "adding POS Awesome failed"; }
    disk
  fi
  if [ "$TARGET" = "native" ] || [ "$TARGET" = "paris" ] || [ "$TARGET" = "lab" ]; then
    for app in $(repo_apps); do
      say "STEP 4 add $app from this repository to the running ERPNext"
      bash scripts/app_runtime.sh "apps/$app" "$app" || { disk; fail "adding $app failed"; }
    done
  fi
  $COMPOSE exec -T backend bench --site frontend execute frappe.utils.password.get_encryption_key > /dev/null 2>&1
  $COMPOSE restart backend frontend websocket queue-short queue-long scheduler 2>&1 | tail -1
  wait_erp 60 || fail "ERPNext did not come back after restart"
  if [ "$TARGET" = "lab" ]; then
    say "STEP 5 OWNER LAB: fake data, users, protections, clean snapshot (lab/lab_up.sh)"
    bash lab/lab_up.sh || { disk; fail "Owner Lab set-up failed"; }
  else
  say "STEP 5 load TEST data"; python3 tests/erpnext_load.py > load.log 2>&1; grep -E "^RESULT|^FAILED" load.log || { tail -6 load.log | cut -c1-400; fail "loading TEST data failed"; }
  say "STEP 6 POS profile and cashier account"; python3 tests/trial_erpnext.py "$TARGET" || fail "ERPNext trial setup failed"
  if repo_apps | grep -qx paris_erp && [ "$TARGET" = "native" ]; then
    # With paris_erp on, a closing is refused until the company has a PARIS Cash Difference Account (TEST account here).
    say "STEP 6 paris_erp: TEST Cash Difference account"; python3 tests/paris/paris_setup.py || fail "paris_erp setup failed"
  fi
  say "STEP 7 replace the default administrator password"
  $COMPOSE exec -T backend bench --site frontend set-admin-password "$ADMIN_PW" > /dev/null 2>&1 || fail "could not replace the administrator password"
  fi
  if [ "$TARGET" = "lab" ]; then
    :   # lab/lab_up.sh wrote DEMO_LOGIN.txt
  elif [ "$TARGET" = "native" ]; then
    cat > DEMO_LOGIN.txt <<TXT
SYSTEM 1 of 3: ERPNext 16 - native POS   (TEST data only)

Port: 8080   (PORTS tab -> globe icon next to 8080)
Cashier account   user: cashier@test.example    password: $CASHIER_PW
Open the cashier: after login, add  /app/point-of-sale  to the end of the address
POS profile: TEST POS BR1    Warehouse: TEST-WH-BR1    Payment: Cash, TEST Card

Review account (stock/accounting after the trial)   user: Administrator   password: $ADMIN_PW
TXT
  elif [ "$TARGET" = "paris" ]; then
    cat > DEMO_LOGIN.txt <<TXT
PARIS cashier screen on ERPNext 16   (TEST data only)

Port: 8080   (PORTS tab -> globe icon next to 8080)
Cashier account   user: cashier@test.example    password: $CASHIER_PW
Open the cashier: after login, add  /desk/paris-pos  to the end of the address
POS profile: TEST PARIS BR1    Warehouse: TEST-WH-BR1    Payment: Cash, TEST Card, Gift Card
Max discount 15%. Credit sales need the customer's name and an Egyptian mobile (default credit limit 1000).
Without internet: open the screen once online first; then sales are kept on the device and sent when it returns.

Review account (stock/accounting after the trial)   user: Administrator   password: $ADMIN_PW
TXT
  else
    cat > DEMO_LOGIN.txt <<TXT
SYSTEM 2 of 3: ERPNext 16 + POS Awesome   (TEST data only)

Port: 8080   (PORTS tab -> globe icon next to 8080)
Cashier account   user: cashier@test.example    password: $CASHIER_PW     cashier PIN: 4826
Open the cashier: after login, add  /app/posapp  to the end of the address
POS profile: TEST PA BR1    Warehouse: TEST-WH-BR1    Payment: Cash, TEST Card

Review account (stock/accounting after the trial)   user: Administrator   password: $ADMIN_PW
TXT
  fi
fi
echo "$READY_TAG" > .demo_ready
disk; free -m | awk 'NR==2{print "memory used MB: "$3" of "$2}'
docker ps --format '{{.Names}} -> {{.Ports}}' | grep -E "0\.0\.0\.0|:::" | sed 's/^/published: /'
say "READY ($TARGET). Logins are in DEMO_LOGIN.txt"
