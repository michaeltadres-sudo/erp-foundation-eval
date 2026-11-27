#!/usr/bin/env bash
# Add POS Awesome 15.36.0 to an already running stock ERPNext 16.60.0 (frappe_docker pwd.yml),
# without building a custom image. Building a custom image needs about 30 GB of disk at its peak,
# which a 32 GB Codespace does not have.
# The app is fetched and built once in the backend container, then copied (without node_modules)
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
$COMPOSE exec -T backend bash -c "cd $B/apps && tar --exclude=node_modules --exclude=.git -czf /tmp/posawesome.tgz posawesome"
$COMPOSE cp backend:/tmp/posawesome.tgz ./posawesome.tgz
for svc in frontend queue-short queue-long scheduler websocket; do
  # Streamed over stdin: a file copied in with "docker cp" is owned by root and the app user cannot remove it.
  $COMPOSE exec -T "$svc" bash -c "cd $B/apps && rm -rf posawesome && tar -xzf - && cd $B && ./env/bin/pip install -q -e apps/posawesome" < ./posawesome.tgz \
    > "pa_copy_$svc.log" 2>&1 || { echo "posawesome: copy into $svc failed"; tail -10 "pa_copy_$svc.log"; exit 1; }
  echo "posawesome: $svc ok"
done
rm -f posawesome.tgz
$COMPOSE exec -T backend bash -c "rm -f /tmp/posawesome.tgz; rm -rf $B/apps/posawesome/node_modules $B/apps/posawesome/frontend/node_modules; du -sh $B/apps/posawesome"

echo "posawesome: install on the test site"
$COMPOSE exec -T backend bench --site frontend install-app posawesome 2>&1 | tail -2
$COMPOSE exec -T backend bench --site frontend migrate 2>&1 | tail -1
