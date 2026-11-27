#!/usr/bin/env bash
# Add POS Awesome 15.36.0 to an already running stock ERPNext 16.60.0 (frappe_docker pwd.yml),
# without building a custom image. Building a custom image needs about 30 GB of disk at its peak,
# which a 32 GB Codespace does not have.
# The app is fetched and built once in the backend container, then copied (with only Vuetify's built files from node_modules)
# into every other container that runs the same image. Containers keep it across stop/start;
# "docker compose down" removes it.
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
REPO=https://github.com/defendicon/POS-Awesome-V15
TAG=15.36.0
B=/home/frappe/frappe-bench

echo "posawesome: fetch, install Python package, build the frontend (backend container)"
# Plain (non-login) shell: a login shell resets PATH and loses the image's Node/Yarn.
$COMPOSE exec -T backend bash -c "command -v node yarn && node --version" | sed 's/^/posawesome: tool /'
$COMPOSE exec -T backend bash -c "cd $B && rm -rf apps/POS-Awesome-V15 apps/posawesome && sed -i '/^posawesome$/d' sites/apps.txt"
$COMPOSE exec -T backend bash -c "cd $B && bench get-app --branch $TAG posawesome $REPO" > pa_getapp.log 2>&1 \
  || { tail -25 pa_getapp.log; exit 1; }
tail -3 pa_getapp.log
$COMPOSE exec -T backend bash -c "test -f $B/apps/posawesome/posawesome/public/dist/js/version.json" \
  || { echo "posawesome: frontend build output missing"; tail -25 pa_getapp.log; exit 1; }

echo "posawesome: copy the app into the other containers"
# The built screen loads Vuetify's stylesheet straight from /assets/posawesome/node_modules/vuetify/dist,
# so keep that folder and drop the rest of the build tools (several hundred MB).
$COMPOSE exec -T backend bash -c "cd $B/apps/posawesome && rm -rf frontend/node_modules && find node_modules -mindepth 1 -maxdepth 1 ! -name vuetify -exec rm -rf {} + && find node_modules/vuetify -mindepth 1 -maxdepth 1 ! -name dist -exec rm -rf {} + && test -f node_modules/vuetify/dist/vuetify.min.css" \
  || { echo "posawesome: Vuetify stylesheet missing after build"; exit 1; }
$COMPOSE exec -T backend bash -c "cd $B/apps && tar --exclude=.git -czf /tmp/posawesome.tgz posawesome"
$COMPOSE cp backend:/tmp/posawesome.tgz ./posawesome.tgz
copy_into() {  # svc
  # "start", not "up": "up" also re-runs the configurator service, which rewrites sites/apps.txt
  # from its own apps folder (without posawesome).
  $COMPOSE start "$1" > /dev/null 2>&1 || true
  for i in $(seq 1 30); do [ "$($COMPOSE ps --status running -q "$1" | wc -l)" -ge 1 ] && break; sleep 2; done
  $COMPOSE exec -T "$1" bash -c "cd $B/apps && rm -rf posawesome && tar -xzf - && cd $B && ./env/bin/pip install -q -e apps/posawesome" < ./posawesome.tgz
}
for svc in frontend queue-short queue-long scheduler websocket; do
  ok=no
  for attempt in 1 2 3; do
    if copy_into "$svc" > "pa_copy_$svc.log" 2>&1; then ok=yes; break; fi
    echo "posawesome: copy into $svc failed (attempt $attempt):"; tail -15 "pa_copy_$svc.log" | sed 's/^/    /'
    $COMPOSE ps -a "$svc" 2>&1 | tail -2 | sed 's/^/    /'
    sleep 10
  done
  if [ "$ok" != yes ]; then
    # The websocket service is Node.js. Frappe loads app event handlers there only if an app ships
    # realtime/handlers.js (POS Awesome 15.36.0 ships none) and skips missing ones with a warning.
    if [ "$svc" = websocket ]; then echo "posawesome: websocket copy skipped (not needed by POS Awesome)"; continue; fi
    exit 1
  fi
  echo "posawesome: $svc ok"
done
rm -f posawesome.tgz

# The stock image keeps built assets in /home/frappe/frappe-bench/assets inside EACH container
# (sites/assets is only a link to it), so the frontend web server does not see what backend built.
echo "posawesome: publish the built screen files to the other containers"
link=$($COMPOSE exec -T backend bash -c "readlink $B/assets/posawesome || true" | tr -d '\r')
echo "posawesome: backend assets/posawesome -> ${link:-(a folder)}"
$COMPOSE exec -T backend bash -c "cd $B/assets && tar -czf - assets.json \$(ls assets-rtl.json 2>/dev/null) \$( [ -L posawesome ] || echo posawesome )" > ./pa_assets.tgz
for svc in frontend queue-short queue-long scheduler; do
  $COMPOSE exec -T "$svc" bash -c "cd $B/assets && tar -xzf - && { [ -z '$link' ] || ln -sfn '$link' posawesome; } && test -f posawesome/dist/js/version.json" < ./pa_assets.tgz \
    || { echo "posawesome: publishing screen files to $svc failed"; exit 1; }
done
rm -f pa_assets.tgz
$COMPOSE exec -T frontend bash -c "ls -la $B/assets/posawesome/dist/js/version.json" | sed 's/^/posawesome: frontend sees /'
$COMPOSE exec -T backend bash -c "rm -f /tmp/posawesome.tgz; du -sh $B/apps/posawesome"

bash scripts/posawesome_appstxt.sh
echo "posawesome: install on the test site"
if $COMPOSE exec -T backend bench --site frontend list-apps 2>/dev/null | grep -q "^posawesome"; then
  echo "posawesome: already installed on the site"
else
  $COMPOSE exec -T backend bench --site frontend install-app posawesome > pa_install.log 2>&1 || { echo "posawesome: install-app failed:"; grep -v "^\s*$" pa_install.log | tail -8 | cut -c1-160; exit 1; }
  tail -1 pa_install.log
fi
$COMPOSE exec -T backend bench --site frontend migrate 2>&1 | tail -1
