#!/usr/bin/env bash
# Keep sites/apps.txt listing every extra app named in trial/EXTRA_APPS whose code is in the containers.
# frappe_docker's configurator service rewrites sites/apps.txt ("ls -1 apps") from its own image every time the
# stack starts, which drops apps that were copied into the running containers. Without the entry Frappe silently
# stops loading the app's hooks even though the site still lists the app as installed.
#   scripts/apps_txt.sh             add what is missing
#   scripts/apps_txt.sh --restart   also restart the services that read the file, if anything was added
# An app already listed is never added again (grep -qx), so the file never holds a duplicate.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
EXTRA=$(grep -v '^[[:space:]]*#' trial/EXTRA_APPS | tr -d ' \r' | grep -v '^$' | tr '\n' ' ')
added=$($COMPOSE exec -T backend bash -s -- $EXTRA <<'SH'
cd /home/frappe/frappe-bench || exit 1
f=sites/apps.txt
for app in "$@"; do
  if [ ! -d "apps/$app" ]; then echo "apps_txt: $app not in this bench, not listed" >&2; continue; fi
  if grep -qx "$app" "$f"; then echo "apps_txt: $app already listed" >&2; continue; fi
  [ -s "$f" ] && [ -n "$(tail -c1 "$f")" ] && echo >> "$f"
  echo "$app" >> "$f"
  echo "apps_txt: $app added" >&2
  echo "$app"
done
SH
)
rc=$?
[ $rc -eq 0 ] || { echo "apps_txt: could not read or update sites/apps.txt (exit $rc)"; exit 1; }
echo "apps_txt: sites/apps.txt now: $($COMPOSE exec -T backend cat /home/frappe/frappe-bench/sites/apps.txt | tr '\n' ' ')"
if [ -n "$added" ] && [ "${1:-}" = "--restart" ]; then
  echo "apps_txt: restarting services after adding: $(echo $added)"
  $COMPOSE restart backend queue-short queue-long scheduler websocket frontend > /dev/null 2>&1
fi
exit 0
