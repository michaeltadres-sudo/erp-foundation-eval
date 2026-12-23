#!/usr/bin/env bash
# Add a custom Frappe app from this repository to an already running stock ERPNext (frappe_docker pwd.yml),
# without building a custom image. Generalises scripts/posawesome_runtime.sh.
#   scripts/app_runtime.sh <app_dir> <app_name>    copy, pip install, list in apps.txt, install on the site, migrate, guards
#   scripts/app_runtime.sh --guards <app_name>     guard checks only
# Containers keep the copied app across "compose stop/start"; "compose down" or recreating a container removes it.
# Guard checks print "CHECK paris_runtime <name>=PASS|FAIL ..." lines; the script exits 1 if any guard fails.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
B=/home/frappe/frappe-bench
SERVICES="backend frontend queue-short queue-long scheduler websocket"
SITE=frontend

wait_ping() { for i in $(seq 1 "${1:-60}"); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && return 0; sleep 5; done; return 1; }

guards() {  # app
  local app=$1 bad=0 apps n res imp_ok imp_bad
  apps=$($COMPOSE exec -T backend bench --site $SITE list-apps 2>/dev/null | tr -d '\r')
  if echo "$apps" | grep -q "^$app\b"; then echo "CHECK paris_runtime app_installed_on_site=PASS expected=listed actual=listed"
  else echo "CHECK paris_runtime app_installed_on_site=FAIL expected=listed actual=$(echo $apps | tr '\n' ' ')"; bad=1; fi
  imp_ok=""; imp_bad=""
  for svc in $SERVICES; do
    res=$($COMPOSE exec -T "$svc" bash -c "cd $B && ./env/bin/python -c 'import $app, os; print(os.path.dirname($app.__file__))'" 2>&1 | tr -d '\r' | tail -1)
    case "$res" in "$B/apps/$app/$app") imp_ok="$imp_ok $svc";; *) imp_bad="$imp_bad $svc(${res:0:80})";; esac
  done
  if [ -z "$imp_bad" ]; then echo "CHECK paris_runtime python_import_in_every_container=PASS expected=all6 actual=ok:$imp_ok"
  else echo "CHECK paris_runtime python_import_in_every_container=FAIL expected=all6 actual=ok:$imp_ok bad:$imp_bad"; bad=1
    case "$imp_bad" in *websocket*) $COMPOSE logs --no-color --tail 25 websocket 2>&1 | cut -c1-220 | sed 's/^/    websocket log: /';; esac; fi
  n=$($COMPOSE exec -T backend bash -c "grep -cx '$app' $B/sites/apps.txt" 2>/dev/null | tr -d '\r')
  if [ "$n" = "1" ]; then echo "CHECK paris_runtime apps_txt_lists_app_once=PASS expected=1 actual=$n"
  else echo "CHECK paris_runtime apps_txt_lists_app_once=FAIL expected=1 actual=${n:-?}"; bad=1; fi
  return $bad
}

# The script runs "rm -rf apps/<app_name>" inside every container: never for the framework, ERPNext or POS Awesome.
refuse_reserved() {
  case "$1" in frappe|erpnext|posawesome|"") echo "app_runtime: app name '$1' refused (reserved; this script only installs this repository's own apps)"; exit 2;; esac
}
if [ "${1:-}" = "--guards" ]; then refuse_reserved "${2:-}"; guards "$2"; exit $?; fi
refuse_reserved "${2:-}"

APP_DIR=${1:?usage: app_runtime.sh <app_dir> <app_name>}
APP=${2:?usage: app_runtime.sh <app_dir> <app_name>}
[ -f "$APP_DIR/pyproject.toml" ] && [ -d "$APP_DIR/$APP" ] || { echo "app_runtime: $APP_DIR is not a Frappe app folder for $APP"; exit 1; }
size=$(du -sk "$APP_DIR" | cut -f1); echo "app_runtime: $APP source size ${size} KB"
# paris-lab merge (16 Dec 2026): the 38 merged features make the source about 5.1 MB; the cap is a sanity guard against copying a wrong
# folder (it is streamed over stdin, no size limit there), raised to 10 MB for the merged app.
[ "$size" -lt 10240 ] || { echo "app_runtime: $APP is larger than 10 MB"; exit 1; }

PKG=$(mktemp /tmp/app_runtime_XXXX.tgz)
tar --exclude=.git --exclude=__pycache__ -C "$(dirname "$APP_DIR")" -czf "$PKG" "$(basename "$APP_DIR")"

copy_into() {  # svc
  # "start", not "up": "up" also re-runs the configurator service, which rewrites sites/apps.txt.
  $COMPOSE start "$1" > /dev/null 2>&1 || true
  for i in $(seq 1 30); do [ "$($COMPOSE ps --status running -q "$1" | wc -l)" -ge 1 ] && break; sleep 2; done
  # Stream the source over stdin, then install it editable. flit_core comes from the bench env when it is there
  # (no network needed); otherwise pip fetches it into an isolated build env.
  $COMPOSE exec -T "$1" bash -c "set -e; cd $B/apps && rm -rf $APP && mkdir $APP && tar -xzf - -C $APP --strip-components=1 \
    && cd $B && if ./env/bin/python -c 'import flit_core' 2>/dev/null; then nb=--no-build-isolation; else nb=; fi \
    && ./env/bin/pip install -q --no-deps \$nb -e apps/$APP && ./env/bin/python -c 'import $APP'" < "$PKG"
}
# UPG-1664 (ERPNext v16.64.0 / Frappe v16.68.0): the image's websocket service refuses to start until webserver_host and webserver_port point at
# the internal backend ("Socket.IO requires ... valid webserver_host and webserver_port settings"). The newer frappe_docker configurator sets
# them; the pinned one does not, so they are set here (the same two values as upstream), then the websocket service is started again.
$COMPOSE exec -T backend bash -c "cd $B && bench set-config -g webserver_host backend && bench set-config -gp webserver_port 8000" > /dev/null 2>&1 \
  || { echo "app_runtime: could not set webserver_host / webserver_port"; exit 1; }
$COMPOSE restart websocket > /dev/null 2>&1
for i in $(seq 1 30); do [ "$($COMPOSE ps --format '{{.State}}' websocket 2>/dev/null | tr -d '\r')" = running ] && break; sleep 2; done
for svc in $SERVICES; do
  ok=no
  for attempt in 1 2 3; do
    if copy_into "$svc" > "/tmp/app_copy_$svc.log" 2>&1; then ok=yes; break; fi
    echo "app_runtime: copy into $svc failed (attempt $attempt):"; tail -15 "/tmp/app_copy_$svc.log" | sed 's/^/    /'
    sleep 10
  done
  if [ "$ok" != yes ]; then
    # The websocket service is Node.js; it loads app code only from realtime/handlers.js, which this app does not ship.
    if [ "$svc" = websocket ]; then
      echo "app_runtime: websocket copy failed (non-fatal: the app ships no realtime handlers); its last log lines (UPG-1664 diagnosis):"
      $COMPOSE logs --no-color --tail 25 websocket 2>&1 | cut -c1-220 | sed 's/^/    /'
      continue
    fi
    rm -f "$PKG"; exit 1
  fi
  echo "app_runtime: $svc ok"
done
rm -f "$PKG"

bash scripts/apps_txt.sh || exit 1
if $COMPOSE exec -T backend bench --site $SITE list-apps 2>/dev/null | grep -q "^$APP\b"; then
  echo "app_runtime: $APP already installed on the site"
else
  $COMPOSE exec -T backend bench --site $SITE install-app "$APP" > /tmp/app_install.log 2>&1 \
    || { echo "app_runtime: install-app failed:"; grep -v "^\s*$" /tmp/app_install.log | tail -25 | cut -c1-200; exit 1; }
  tail -2 /tmp/app_install.log
fi
$COMPOSE exec -T backend bench --site $SITE migrate > /tmp/app_migrate.log 2>&1 || { echo "app_runtime: migrate failed:"; tail -25 /tmp/app_migrate.log; exit 1; }
tail -1 /tmp/app_migrate.log
# Create the site's encryption key once before the restart, so every worker reads the same one (see posawesome.yml).
$COMPOSE exec -T backend bench --site $SITE execute frappe.utils.password.get_encryption_key > /dev/null 2>&1 || true
$COMPOSE restart backend frontend websocket queue-short queue-long scheduler > /dev/null 2>&1
wait_ping 60 || { echo "app_runtime: ERPNext did not answer after the restart"; exit 1; }
guards "$APP"
