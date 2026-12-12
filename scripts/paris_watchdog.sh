#!/usr/bin/env bash
# B4 (D-105 / D-106): the split-brain WATCHDOG. Runs on EVERY database host (production: a systemd service next to MariaDB; test stack: inside the db container).
#   paris_watchdog.sh <node> <witness_host> <witness_port> [fence_after_s=20] [every_s=3]
# While this node is WRITABLE (read_only = 0) it renews its lease at the witness every few seconds with its epoch (file $PARIS_EPOCH_FILE). If the witness says DENY
# (another node was promoted: higher epoch) the node makes itself read-only AT ONCE; if the witness cannot be reached for fence_after_s (less than the witness lease,
# replica_logic.FENCE_AFTER_S < LEASE_S) it makes itself read-only too, BEFORE the witness can let the standby take over. A read-only node has nothing to fence.
# Database login: $PARIS_WD_DEFAULTS (a 0600 [client] file, production) or the container's own root password from its environment (test stack, via MYSQL_PWD,
# never on a command line). Nothing secret is printed.
set -uo pipefail
node=${1:?node}; wh=${2:?witness host}; wp=${3:?witness port}; FA=${4:-20}; EV=${5:-3}
EPF=${PARIS_EPOCH_FILE:-/var/lib/mysql/paris_epoch}
sqlq() {
  if [ -n "${PARIS_WD_DEFAULTS:-}" ]; then mariadb --defaults-extra-file="$PARIS_WD_DEFAULTS" -N -B -e "$1"
  else MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-}" mariadb -uroot -N -B -e "$1"; fi
}
log() { echo "$(date -u +%FT%TZ) watchdog $node: $*"; }
fence() {
  sqlq "SET GLOBAL read_only = 1" && log "FENCED (read-only): $1"
  # end the application's open sessions so nothing half-done commits later (admin / replication threads keep running)
  for id in $(sqlq "SELECT id FROM information_schema.processlist WHERE user NOT IN ('root','system user','event_scheduler','paris_repl','paris_mon','') AND id <> CONNECTION_ID()" 2>/dev/null); do
    sqlq "KILL $id" 2>/dev/null || true
  done
}
last=$(date +%s)
log "started (witness $wh:$wp, fence after ${FA}s)"
while true; do
  now=$(date +%s)
  ro=$(sqlq "SELECT @@read_only" 2>/dev/null || echo "?")
  if [ "$ro" = 0 ]; then
    ep=$(cat "$EPF" 2>/dev/null || echo 0)
    ans=$(timeout 2 bash -c "exec 3<>/dev/tcp/$wh/$wp && echo 'RENEW $node $ep' >&3 && head -1 <&3" 2>/dev/null || true)
    case "$ans" in
      OK*) last=$now ;;
      DENY*) fence "witness: $ans" ;;
      *) [ $((now - last)) -gt "$FA" ] && fence "no lease for $((now - last))s (witness unreachable)" ;;
    esac
  else
    last=$now
  fi
  sleep "$EV"
done
