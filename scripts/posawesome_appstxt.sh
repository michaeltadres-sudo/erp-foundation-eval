#!/usr/bin/env bash
# frappe_docker's configurator service runs "ls -1 apps > sites/apps.txt" every time the stack starts,
# from an apps folder that does not have POS Awesome. Put it back and restart the services that read it.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
if $COMPOSE exec -T backend bash -c "grep -qx posawesome /home/frappe/frappe-bench/sites/apps.txt"; then
  echo "posawesome: listed in sites/apps.txt"
else
  $COMPOSE exec -T backend bash -c "echo posawesome >> /home/frappe/frappe-bench/sites/apps.txt"
  echo "posawesome: added back to sites/apps.txt"
  [ "${1:-}" = "--restart" ] && $COMPOSE restart backend queue-short queue-long scheduler websocket frontend > /dev/null 2>&1
fi
exit 0
