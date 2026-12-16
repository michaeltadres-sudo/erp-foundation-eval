#!/usr/bin/env bash
# B4 (D-105 / D-106) + B6 (RB4 F2 / F3): the split-brain WATCHDOG. Runs on EVERY database host (production: the systemd service paris-watchdog with Restart=always,
# docs/PARIS_DATA_PROTECTION.md section B6; test stack: inside the db container under a restart loop, scripts/paris_replica.sh watchdog_start).
#   paris_watchdog.sh <node> <witness_host> <witness_port> [fence_after_s=20] [every_s=3]
#   paris_watchdog.sh --selftest-mac <keyfile>              tests only: the HMAC of the first line on stdin
#   paris_watchdog.sh --selftest-check <keyfile> <nonce>    tests only: the words of a VERIFIED witness answer on stdin (nothing if it is not)
# While this node is WRITABLE (read_only = 0) - or its state is UNKNOWN because its own database login or query failed - it renews its lease at the witness every
# few seconds with its epoch (file $PARIS_EPOCH_FILE), in a message signed with this node's own key ($PARIS_WIT_KEY_FILE, 0600, enrolled at the witness). Only an
# answer signed by the witness for THIS request (same nonce) counts: a forged, plain or replayed "OK" is ignored. A verified DENY (another node was promoted: higher
# epoch) makes the node read-only AT ONCE; no verified lease for fence_after_s (less than the witness lease, replica_logic.FENCE_AFTER_S < LEASE_S) makes it
# read-only too, BEFORE the witness can let the standby take over. Time is measured on the monotonic clock (/proc/uptime), never the wall clock; every database
# query and every witness call has a time limit. An unknown state never counts as read-only (RB4 F2): the last lease time is kept and the node fences when it is
# too old. Fencing tries the watchdog's own login, then the local socket as the OS root user (unix_socket), and as the last resort stops the database server
# (it boots read-only). Each round writes a heartbeat file ($PARIS_WD_DIR/paris_watchdog.hb) and, on a writable node, the row paris_ha.watchdog (not binary-logged,
# so it never waits for the standby) which the application's monitor checks (problem watchdog_silent). The logic is replica_logic.watchdog_step (unit-tested).
# Database login: $PARIS_WD_DEFAULTS (a 0600 [client] file of the local login paris_wd@localhost: READ_ONLY ADMIN, CONNECTION ADMIN, BINLOG ADMIN, PROCESS and
# SELECT / INSERT / DELETE / CREATE on paris_ha) or the container's own root password from its environment (MYSQL_PWD, never on a command line).
# Nothing secret is printed; the key never leaves this shell (not exported, not on a command line).
set -uo pipefail
KEYF=${PARIS_WIT_KEY_FILE:-/etc/mysql/paris-wit.key}
IPAD=""; OPAD=""

hmac_init() {  # keyfile -> IPAD / OPAD as printf escapes (HMAC-SHA256 inner / outer pads)
  local k="" b i x
  read -r k < "$1" 2>/dev/null || true
  [[ "$k" =~ ^[0-9a-f]{64}$ ]] || return 1
  IPAD=""; OPAD=""
  for ((i = 0; i < 64; i++)); do
    if ((i < 32)); then b=$((16#${k:2*i:2})); else b=0; fi
    printf -v x '\\x%02x' $((b ^ 0x36)); IPAD+=$x
    printf -v x '\\x%02x' $((b ^ 0x5c)); OPAD+=$x
  done
}
mac() {  # text -> hex HMAC-SHA256 with the node key (same as replica_logic.mac)
  local h
  # shellcheck disable=SC2059
  read -r h _ < <({ printf "$OPAD"; { printf "$IPAD"; printf '%s' "$1"; } | openssl dgst -sha256 -binary; } | openssl dgst -sha256 -r)
  echo "$h"
}
verify() {  # answer nonce -> the answer words, only if signed by the witness for this nonce (replica_logic.check_answer)
  local a=${1%$'\r'} n=$2
  [[ "$a" =~ ^A1\ ([0-9a-f]+)\ (.+)\ ([0-9a-f]{64})$ ]] || return 1
  [ "${BASH_REMATCH[1]}" = "$n" ] || return 1
  local words=${BASH_REMATCH[2]} m=${BASH_REMATCH[3]}
  [ "$(mac "A1 $n $words")" = "$m" ] || return 1
  echo "$words"
}

if [ "${1:-}" = --selftest-mac ]; then hmac_init "${2:?keyfile}" || exit 2; IFS= read -r t; mac "$t"; exit 0; fi
if [ "${1:-}" = --selftest-check ]; then hmac_init "${2:?keyfile}" || exit 2; IFS= read -r t; verify "$t" "${3:?nonce}" || true; exit 0; fi

node=${1:?node}; wh=${2:?witness host}; wp=${3:?witness port}; FA=${4:-20}; EV=${5:-3}
EPF=${PARIS_EPOCH_FILE:-/var/lib/mysql/paris_epoch}
DIR=${PARIS_WD_DIR:-/var/lib/mysql}
HB=$DIR/paris_watchdog.hb
[[ "$node" =~ ^[a-z][a-z0-9-]{0,40}$ ]] || { echo "watchdog: bad node name" >&2; exit 2; }
sqlq() {  # the watchdog's own login, with time limits
  if [ -n "${PARIS_WD_DEFAULTS:-}" ]; then timeout 6 mariadb --defaults-extra-file="$PARIS_WD_DEFAULTS" --connect-timeout=3 -N -B -e "$1"
  else MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-}" timeout 6 mariadb -uroot --connect-timeout=3 -N -B -e "$1"; fi
}
sqls() {  # fencing fallback: the local socket as root (unix_socket authentication as the OS root user; where root@localhost has only a password, as in the
  # official MariaDB container image, the container's own MARIADB_ROOT_PASSWORD is used: it never leaves this process's environment)
  MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-}" timeout 6 mariadb --no-defaults --protocol=socket ${PARIS_WD_SOCKET:+--socket="$PARIS_WD_SOCKET"} -uroot --connect-timeout=3 -N -B -e "$1"
}
ro_state() {  # read_only through the own login, then the socket; up to 3 tries 1 s apart before "?" (a busy server is not taken as unknown at once)
  local i v
  for i in 1 2 3; do
    v=$(sqlq "SELECT @@read_only" 2>/dev/null) || v=$(sqls "SELECT @@read_only" 2>/dev/null) || v=""
    [[ "$v" =~ ^[01]$ ]] && { echo "$v"; return 0; }
    [ "$i" -lt 3 ] && sleep 1
  done
  echo "?"
}
log() { echo "$(date -u +%FT%TZ) watchdog $node: $*"; }
MONO=0
mono() { local up; read -r up _ < /proc/uptime; up=${up/./}; MONO=$((10#$up)); }          # centiseconds since boot: never jumps with the wall clock
fenced_for=""
fence() {
  local why=$1 how ids id was
  # a node that is already read-only (e.g. a standby whose own login fails and is told DENY) has nothing to fence: its sessions (backups) are left alone
  was=$(ro_state)
  if [ "$was" = 1 ]; then fenced_for=$why; return 0; fi
  if sqlq "SET GLOBAL read_only = 1" >/dev/null 2>&1; then how=login
  elif sqls "SET GLOBAL read_only = 1" >/dev/null 2>&1; then how=socket
  elif sleep 2 && [ "$(ro_state)" = 1 ]; then fenced_for=$why; return 0
  elif [ "${PARIS_WD_STOP_LAST_RESORT:-1}" = 1 ] && { pkill -TERM -x mariadbd 2>/dev/null || pkill -TERM -x mysqld 2>/dev/null; }; then how="server stopped (it boots read-only)"
  else how="FAILED: could not make the server read-only"; fi
  [ "$why" = "$fenced_for" ] || log "FENCED (read-only, via $how): $why"
  fenced_for=$why
  # end the application's open sessions so nothing half-done commits later (admin / replication threads keep running)
  local sel="SELECT id FROM information_schema.processlist WHERE user NOT IN ('root','system user','event_scheduler','paris_repl','paris_mon','paris_wd','') AND id <> CONNECTION_ID()"
  ids=$(sqlq "$sel" 2>/dev/null) || ids=$(sqls "$sel" 2>/dev/null) || ids=""
  for id in $ids; do
    [[ "$id" =~ ^[0-9]+$ ]] || continue
    sqlq "KILL $id" >/dev/null 2>&1 || sqls "KILL $id" >/dev/null 2>&1 || true
  done
}

echo $$ > "$DIR/paris_watchdog.pid"
if ! hmac_init "$KEYF"; then log "no valid witness key in $KEYF: no lease can be renewed (a writable node fences itself after ${FA}s)"; fi
mono; last=$MONO
log "started (witness $wh:$wp, fence after ${FA}s, every ${EV}s)"
while true; do
  mono; t0=$MONO
  ro=$(sqlq "SELECT @@read_only" 2>/dev/null) || ro="?"
  [[ "$ro" =~ ^[01]$ ]] || ro=$(sqls "SELECT @@read_only" 2>/dev/null) || ro="?"
  [[ "$ro" =~ ^[01]$ ]] || ro="?"
  v=""; note="no answer"; ans=""
  if [ "$ro" != 1 ] && [ -n "$OPAD" ]; then
    ep=0; read -r ep < "$EPF" 2>/dev/null || true; [[ "$ep" =~ ^[0-9]+$ ]] || ep=0
    read -r u < /proc/sys/kernel/random/uuid; nonce=${u//-/}
    printf -v ts '%(%s)T' -1
    body="V1 $node $ts $nonce RENEW $node $ep"
    raw=$(timeout 3 bash -c 'exec 3<>"/dev/tcp/$0/$1" && printf "%s\n" "$2" >&3 && head -1 <&3' "$wh" "$wp" "$body $(mac "$body")" 2>/dev/null) || true
    if ans=$(verify "$raw" "$nonce"); then
      case "$ans" in OK*) v=OK ;; DENY*) v=DENY ;; *) note="witness: $ans" ;; esac
    elif [ -n "$raw" ]; then note="an answer that is NOT signed by the witness for this request (ignored)"; fi
  fi
  mono; now=$MONO
  # replica_logic.watchdog_step
  if [ "$ro" = 1 ] || [ "$v" = OK ]; then
    last=$now; fenced_for=""
  elif [ "$v" = DENY ]; then
    fence "witness: $ans"
  elif [ $((now - last)) -gt $((FA * 100)) ]; then
    fence "no verified lease for $(((now - last) / 100))s ($note; database state: $([ "$ro" = 0 ] && echo writable || echo UNKNOWN))"
  fi
  age=$(((now - last) / 100))
  printf -v wall '%(%FT%TZ)T' -1
  printf '%s %s ro=%s lease_age=%s\n' "$now" "$wall" "$ro" "$age" > "$HB.tmp" && mv -f "$HB.tmp" "$HB"
  if [ "$ro" = 0 ]; then
    sqlq "SET SESSION sql_log_bin = 0; CREATE DATABASE IF NOT EXISTS paris_ha; CREATE TABLE IF NOT EXISTS paris_ha.watchdog (node VARCHAR(64) PRIMARY KEY, ts TIMESTAMP(6) NOT NULL, lease_age INT NOT NULL) ENGINE=InnoDB; REPLACE INTO paris_ha.watchdog VALUES ('$node', NOW(6), $age)" >/dev/null 2>&1 || true
  fi
  mono; s=$((EV - (MONO - t0) / 100))
  [ "$s" -gt 0 ] && sleep "$s"
done
