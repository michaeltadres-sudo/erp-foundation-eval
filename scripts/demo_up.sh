#!/usr/bin/env bash
# Manual-trial environment: Odoo Community 19 + ERPNext 16 (native POS and POS Awesome on the same test site).
# Synthetic TEST data only. Nothing here talks to any PARIS system, to ETA, or to any paid service.
# First run builds everything (about 30-40 minutes). Later runs only start what already exists.
set -uo pipefail
cd "$(dirname "$0")/.."
export TZ=Africa/Cairo
COMPOSE="docker compose -f frappe_docker/pwd.yml"
say() { echo "[$(date +%H:%M:%S)] $*"; }
disk() { say "disk free: $(df -h / | awk 'NR==2{print $4}')"; }

for i in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1 || { say "STOP: Docker is not available here"; exit 1; }

if [ -f .demo_ready ]; then
  say "Environment already built. Starting it again..."
  docker start db >/dev/null 2>&1; sleep 5; docker start odoo >/dev/null 2>&1
  $COMPOSE start 2>&1 | tail -2
  for i in $(seq 1 60); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && break; sleep 5; done
  say "READY. Logins are in DEMO_LOGIN.txt"
  exit 0
fi

say "STEP 1/7 dataset"; disk
python3 data/generate.py > /dev/null && mkdir -p evidence
python3 -c "import requests" 2>/dev/null || pip install -q requests 2>&1 | tail -1

say "STEP 2/7 Odoo Community 19 (download and start)"
PW=$(openssl rand -hex 16)
docker network create evalnet >/dev/null 2>&1 || true
docker run -d --name db --network evalnet -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD="$PW" -e POSTGRES_DB=postgres postgres:16 >/dev/null
for i in $(seq 1 30); do docker exec db pg_isready -U odoo >/dev/null 2>&1 && break; sleep 2; done
docker run --rm --network evalnet -e HOST=db -e USER=odoo -e PASSWORD="$PW" odoo:19.0 \
  odoo -d evaldb -i base,point_of_sale,stock,purchase,sale_management,account,l10n_eg,sale_product_matrix,purchase_product_matrix --stop-after-init 2>&1 | grep -E "CRITICAL|Modules loaded" | tail -3
docker run -d --name odoo --network evalnet -p 8069:8069 -e HOST=db -e USER=odoo -e PASSWORD="$PW" odoo:19.0 odoo -d evaldb --proxy-mode >/dev/null
for i in $(seq 1 60); do [ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8069/web/login || true)" = "200" ] && break; sleep 5; done
python3 tests/odoo_load.py | grep -E "^RESULT" ; python3 tests/odoo_pos.py | grep -E "^RESULT|^FAILED"
say "Odoo is up"; disk

say "STEP 3/7 build ERPNext 16.60.0 + POS Awesome 15.36.0 image (the long step, about 20 minutes)"
[ -d frappe_docker ] || git clone -q --depth 1 https://github.com/frappe/frappe_docker
IMAGE=erp-eval-posawesome:v16; WITH_PA=1
printf '%s\n' '[{"url":"https://github.com/frappe/erpnext","branch":"v16.60.0"},{"url":"https://github.com/defendicon/POS-Awesome-V15","branch":"15.36.0"}]' > apps.json
if ! DOCKER_BUILDKIT=1 docker build --secret id=apps_json,src=apps.json \
      --build-arg FRAPPE_PATH=https://github.com/frappe/frappe --build-arg FRAPPE_BRANCH=v16.60.2 \
      --tag $IMAGE -f frappe_docker/images/custom/Containerfile frappe_docker > build.log 2>&1; then
  say "WARNING: image build failed (see build.log, last lines below). Continuing with plain ERPNext, WITHOUT POS Awesome."
  tail -5 build.log; WITH_PA=0
  docker builder prune -af >/dev/null 2>&1 || true
fi
disk; docker builder prune -af >/dev/null 2>&1 || true; disk
[ "$WITH_PA" = "1" ] && sed -i "s#frappe/erpnext:v[0-9.]*#$IMAGE#g" frappe_docker/pwd.yml

say "STEP 4/7 start ERPNext"
$COMPOSE up -d 2>&1 | tail -2
for i in $(seq 1 150); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && break; sleep 10; done
for i in $(seq 1 120); do st=$(docker inspect -f '{{.State.Status}}' frappe_docker-create-site-1 2>/dev/null || true); [ "$st" = "exited" ] && break; sleep 10; done
scripts/erpnext_setup.sh | tail -2

if [ "$WITH_PA" = "1" ]; then
  say "STEP 5/7 install POS Awesome on the test site"
  $COMPOSE exec -T backend bench --site frontend install-app posawesome 2>&1 | tail -2
  $COMPOSE exec -T backend bench --site frontend migrate 2>&1 | tail -1
fi
$COMPOSE exec -T backend bench --site frontend execute frappe.utils.password.get_encryption_key > /dev/null 2>&1
$COMPOSE restart backend frontend websocket queue-short queue-long scheduler 2>&1 | tail -1
for i in $(seq 1 60); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && break; sleep 5; done

say "STEP 6/7 load TEST data and create the cashier profiles (by running the same automated scenarios)"
python3 tests/erpnext_load.py | grep -E "^RESULT"
POS_WH=TEST-WH-BR3 POS_NO_STOCK=TEST-M10-BLK-M python3 tests/erpnext_pos.py | grep -E "^RESULT|^FAILED"
[ "$WITH_PA" = "1" ] && python3 tests/posawesome_pos.py | grep -E "^RESULT|^FAILED"

say "STEP 7/7 replace the default passwords with a random one"
DEMO_PW="T$(openssl rand -hex 5)"
$COMPOSE exec -T backend bench --site frontend set-admin-password "$DEMO_PW" > /dev/null 2>&1 && E_OK=yes || E_OK=no
O_OK=$(DEMO_PW="$DEMO_PW" python3 - <<'PY'
import os, sys
sys.path.insert(0, "tests")
try:
    import odoo_api as o
    o.x("res.users", "write", [o.uid], {"password": os.environ["DEMO_PW"]})
    print("yes")
except Exception as e:
    print("no")
PY
)
[ "$E_OK" = "yes" ] && EP="$DEMO_PW" || EP="admin"
[ "$O_OK" = "yes" ] && OP="$DEMO_PW" || OP="admin"
cat > DEMO_LOGIN.txt <<TXT
TRIAL ENVIRONMENT - TEST data only

ERPNext (port 8080)        user: Administrator   password: $EP
  - Native POS screen:      open  /app/point-of-sale     (profile TEST POS BR3)
  - POS Awesome screen:     open  /app/posapp            (profile TEST PA BR1, cashier PIN 4826)   installed: $WITH_PA
Odoo Community (port 8069) user: admin           password: $OP
  - Point of Sale app -> open the TEST shop

Open the PORTS tab, then the globe icon next to 8080 or 8069.
TXT
touch .demo_ready
disk; docker ps --format '{{.Names}} {{.Status}}' | head -14
say "READY. Logins are in DEMO_LOGIN.txt"
