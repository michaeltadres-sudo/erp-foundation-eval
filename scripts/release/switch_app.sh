#!/usr/bin/env bash
# Replace the paris_erp code in every running container of the compose stack by the code in <app_dir> (a folder holding pyproject.toml and the
# paris_erp package), keep sites/apps.txt listing it. No migrate, no restart: the caller decides (that is the point of the upgrade test).
# This is the same copy method as scripts/app_runtime.sh (the way the suite workflows put the app on the stock image).
#   scripts/release/switch_app.sh <app_dir>
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
APP=paris_erp
APP_DIR=${1:?usage: switch_app.sh <app_dir>}
[ -f "$APP_DIR/pyproject.toml" ] && [ -d "$APP_DIR/$APP" ] || { echo "switch_app: $APP_DIR is not a $APP folder"; exit 1; }
SERVICES="backend frontend queue-short queue-long scheduler websocket"
PKG=$(mktemp /tmp/switch_app_XXXX.tgz)
tar --exclude=.git --exclude=__pycache__ -C "$(dirname "$APP_DIR")" -czf "$PKG" "$(basename "$APP_DIR")"
copy_into() {
  $COMPOSE start "$1" > /dev/null 2>&1 || true
  for i in $(seq 1 30); do [ "$($COMPOSE ps --status running -q "$1" | wc -l)" -ge 1 ] && break; sleep 2; done
  $COMPOSE exec -T "$1" bash -c "set -e; cd $B/apps && rm -rf $APP && mkdir $APP && tar -xzf - -C $APP --strip-components=1 \
    && cd $B && if ./env/bin/python -c 'import flit_core' 2>/dev/null; then nb=--no-build-isolation; else nb=; fi \
    && ./env/bin/pip install -q --no-deps \$nb -e apps/$APP && ./env/bin/python -c 'import $APP'" < "$PKG"
}
for svc in $SERVICES; do
  ok=no
  for attempt in 1 2 3; do
    if copy_into "$svc" > "/tmp/switch_copy_$svc.log" 2>&1; then ok=yes; break; fi
    echo "switch_app: copy into $svc failed (attempt $attempt)"; tail -8 "/tmp/switch_copy_$svc.log" | sed 's/^/    /'; sleep 10
  done
  if [ "$ok" != yes ]; then
    if [ "$svc" = websocket ]; then echo "switch_app: websocket copy failed (non-fatal: Node.js service, the app ships no realtime handlers)"; continue; fi
    rm -f "$PKG"; exit 1
  fi
  echo "switch_app: $svc ok"
done
rm -f "$PKG"
bash scripts/apps_txt.sh || exit 1
# which code is on the disk now: the tree hash of the package folder as the containers see it (sha256 over sorted file hashes)
$COMPOSE exec -T backend bash -c "cd $B/apps/$APP && find . -name __pycache__ -prune -o -type f -print | sort | xargs sha256sum | sha256sum | cut -c1-16" | tr -d '\r' | sed 's/^/switch_app: code fingerprint in backend: /'
