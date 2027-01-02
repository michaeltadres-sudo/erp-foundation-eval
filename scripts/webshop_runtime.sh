#!/usr/bin/env bash
# WEB-1 (Michael, 1 Jan 2027: «3 اه», the official free store program in the LAB copy only): add Frappe's own Payments and Webshop apps to the
# running lab ERPNext 16 (frappe_docker pwd.yml) after paris_erp, the same way scripts/posawesome_runtime.sh adds POS Awesome. Lab CI only, fake data;
# nothing here is for the trial copy or any real site. Both come from Frappe's own GitHub organisation; the branch is version-16 when it exists,
# else develop, and the exact commit is printed so a run can be repeated.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
B=/home/frappe/frappe-bench
SITE=frontend
APPS="payments webshop"

wait_ping() { for i in $(seq 1 "${1:-60}"); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && return 0; sleep 5; done; return 1; }
pick() {  # app -> branch
  local heads b
  heads=$(git ls-remote --heads "https://github.com/frappe/$1" 2>/dev/null | awk '{print $2}' | sed 's#refs/heads/##')
  for b in version-16 develop; do echo "$heads" | grep -qx "$b" && { echo "$b"; return 0; }; done
  return 1
}

for app in $APPS; do
  br=$(pick "$app") || { echo "webshop_runtime: no version-16 or develop branch for frappe/$app"; exit 1; }
  sha=$(git ls-remote "https://github.com/frappe/$app" "refs/heads/$br" | cut -c1-12)
  echo "webshop_runtime: frappe/$app branch $br at $sha"
  $COMPOSE exec -T backend bash -c "cd $B && rm -rf apps/$app && sed -i '/^$app\$/d' sites/apps.txt && bench get-app --branch $br $app https://github.com/frappe/$app" \
    > "/tmp/ws_getapp_$app.log" 2>&1 || { echo "webshop_runtime: get-app $app failed:"; tail -25 "/tmp/ws_getapp_$app.log" | cut -c1-200; exit 1; }
  tail -2 "/tmp/ws_getapp_$app.log" | cut -c1-200
done

# The store pages load Webshop's own script and style (web.bundle.js). The first phone pictures (run 53298493979) showed the product list empty
# with "web.bundle.js" not found: build the two apps' files here, before they are copied, so every container gets the built files.
echo "webshop_runtime: build the store's screen files (backend container)"
for app in $APPS; do
  $COMPOSE exec -T backend bash -c "cd $B && bench build --app $app" > "/tmp/ws_build_$app.log" 2>&1 \
    || { echo "webshop_runtime: build $app failed:"; tail -20 "/tmp/ws_build_$app.log" | cut -c1-200; exit 1; }
done
$COMPOSE exec -T backend bash -c "grep -q '\"web.bundle.js\"' $B/assets/assets.json" \
  || { echo "webshop_runtime: web.bundle.js is not in the built files list"; exit 1; }

echo "webshop_runtime: copy the two apps into the other containers"
$COMPOSE exec -T backend bash -c "cd $B/apps && find payments webshop -name node_modules -prune -exec rm -rf {} + ; tar --exclude=.git -czf /tmp/ws_apps.tgz $APPS" || exit 1
$COMPOSE cp backend:/tmp/ws_apps.tgz ./ws_apps.tgz || exit 1
for svc in frontend queue-short queue-long scheduler; do
  ok=no
  for attempt in 1 2 3; do
    if $COMPOSE exec -T "$svc" bash -c "cd $B/apps && rm -rf $APPS && tar -xzf - && cd $B && for a in $APPS; do ./env/bin/pip install -q --no-deps -e apps/\$a || exit 1; done" \
        < ./ws_apps.tgz > "/tmp/ws_copy_$svc.log" 2>&1; then ok=yes; break; fi
    sleep 10
  done
  [ "$ok" = yes ] || { echo "webshop_runtime: copy into $svc failed:"; tail -15 "/tmp/ws_copy_$svc.log"; rm -f ws_apps.tgz; exit 1; }
  echo "webshop_runtime: $svc ok"
done
rm -f ws_apps.tgz
# The stock image keeps the built files list (assets.json) and the links to each app's files in $B/assets inside EACH container, so the
# frontend web server would not know the store's files the backend built (as scripts/posawesome_runtime.sh found for POS Awesome).
echo "webshop_runtime: publish the built files list to the other containers"
links=""
for app in $APPS; do links="$links $app=$($COMPOSE exec -T backend bash -c "readlink $B/assets/$app || true" | tr -d '\r')"; done
$COMPOSE exec -T backend bash -c "cd $B/assets && tar -czf - assets.json \$(ls assets-rtl.json 2>/dev/null)" > ./ws_assets.tgz || exit 1
for svc in frontend queue-short queue-long scheduler; do
  $COMPOSE exec -T "$svc" bash -c "cd $B/assets && tar -xzf - && for l in $links; do a=\${l%%=*}; t=\${l#*=}; if [ -n \"\$t\" ]; then ln -sfn \"\$t\" \"\$a\"; fi; done" < ./ws_assets.tgz \
    || { echo "webshop_runtime: publishing the built files to $svc failed"; rm -f ws_assets.tgz; exit 1; }
done
rm -f ws_assets.tgz
$COMPOSE exec -T frontend bash -c "grep -o '\"web.bundle.js\": *\"[^\"]*\"' $B/assets/assets.json" | sed 's/^/webshop_runtime: frontend knows /'
bash scripts/apps_txt.sh || exit 1
for app in $APPS; do
  if $COMPOSE exec -T backend bench --site $SITE list-apps 2>/dev/null | grep -q "^$app\b"; then continue; fi
  $COMPOSE exec -T backend bench --site $SITE install-app "$app" > "/tmp/ws_install_$app.log" 2>&1 \
    || { echo "webshop_runtime: install-app $app failed:"; grep -v "^\s*$" "/tmp/ws_install_$app.log" | tail -25 | cut -c1-200; exit 1; }
  echo "webshop_runtime: $app installed"
done
$COMPOSE exec -T backend bench --site $SITE migrate > /tmp/ws_migrate.log 2>&1 || { echo "webshop_runtime: migrate failed:"; tail -25 /tmp/ws_migrate.log; exit 1; }
$COMPOSE restart backend frontend websocket queue-short queue-long scheduler > /dev/null 2>&1
wait_ping 60 || { echo "webshop_runtime: ERPNext did not answer after the restart"; exit 1; }
echo "webshop_runtime: apps on the site: $($COMPOSE exec -T backend bench --site $SITE list-apps 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
