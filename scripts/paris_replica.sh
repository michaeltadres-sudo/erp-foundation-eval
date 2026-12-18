#!/usr/bin/env bash
# B4 (D-105, owner conditions D-106, policy D-107): live standby database server. Study / design / test build only (D-106): not approved for operation or merge.
# Deployment + switch-over tool for TWO database servers in different data centres plus a small WITNESS in a third place (docs/PARIS_DATA_PROTECTION.md, sections 11-16).
#
# NODES are named db1, db2 (letters, digits, '-'). How a node is reached:
#   host mode (production)   PARIS_MODE=host; $PARIS_CNF_DIR/<node>.cnf = a 0600 [client] file (host, port, user, password, ssl-ca) of an admin login on that node
#                            (every call adds --ssl --ssl-verify-server-cert: never a plain link, B6); $PARIS_CNF_DIR/<node>.repl_host = the name the OTHER node uses to
#                            reach it for replication (over TLS).
#   compose mode (test)      default when frappe_docker/pwd.yml exists: db1 = the stack's `db` container, other nodes = container paris-<node>; root login from the
#                            container's own environment (MYSQL_PWD inside the container, never on a command line, never printed).
# Witness: PARIS_WITNESS=host:port (compose: witness:7070 on network paris_wit). B6 (RB4 F3): every message to it is signed with an enrolled key and every answer is
#   checked (scripts/paris_witness.py client): this tool signs as the operator ($PARIS_WIT_OP_NAME, default op; key file $PARIS_WIT_OP_KEY, 0600), each database
#   host's watchdog with its own node key (/etc/mysql/paris-wit.key, 0600).
#
# COMMANDS (deployment)
#   cnf <server_id> [slow_ms]           print the MariaDB settings for a node (identical on both except server_id; boots READ-ONLY; semi-sync AFTER_SYNC; TLS)
#   certs <dir> <name>...               a private CA + one server certificate for the given host names (replication TLS); keys mode 0600
#   witness-enrol <state_dir>           make the owner's switch-over code secret on the witness host (0600); the otpauth URI is shown ONLY on a terminal, for the owner to scan
#   witness-key <state_dir> <name> node|operator   make one enrolled key on the witness host (0600, never shown): copy nodes/<node>.key to that database host as
#                                       /etc/mysql/paris-wit.key (0600, root) and operators/<name>.key to the switch-over tool's host ($PARIS_WIT_OP_KEY); restart the witness
#   init <node>                         first primary: the witness records it (epoch 1), the node becomes writable, its watchdog starts
#   clone <src> <dst>                   make <dst> an exact, read-only, semi-sync standby of <src> over TLS (consistent dump with its GTID; replication user REQUIRE SSL)
#   status [node...]                    one line per node: role, read_only, semi-sync, replication threads, lag, TLS, GTID positions
# COMMANDS (switch-over, docs/PARIS_DATA_PROTECTION.md section 14: each needs the OWNER's switch-over code, checked by the witness)
#   promote <node> <owner_code> [FENCED]  apply everything received, ask the witness (refused while the old primary's lease runs, unless the owner confirms FENCED),
#                                       stop replication, make <node> writable, start its watchdog, point the application at it
#   fence <node>                        make <node> read-only now and end the application's sessions (if it can be reached)
#   point-app <primary> [standby]       the application's database = <primary>; the backups (B1-B3) read from <standby> (or <primary> while there is none)
#   rebuild <old> <new>                 the old primary becomes a standby of <new>: transactions only the old one has are SAVED for the owner first, then it is re-cloned
# COMMANDS (test stack only, compose mode)
#   compose-up <secret_file>            build the test topology: networks paris_repl + paris_wit, TLS, db2 container, witness container, init db1, clone db1 -> db2
#   kill|start|stop|pause|unpause|wipe <node>, cut|heal <node> <repl|wit>, corrupt <node> <database>, witness-status, ci-agent
#   B6: repl-probe <standby> <primary> (the replication login: plain refused / TLS works), watchdog-state|watchdog-kill|watchdog-stop|watchdog-start <node>,
#   wd-login break|fix <node> (the watchdog's own database login), fake-witness <node> on|off (an attacker answering for the witness), witness-probe <case> (code on
#   the ci-agent line), witness-log, witness-restart
# Nothing here prints a password or the switch-over secret. Fake data only in the test stack.
set -uo pipefail
cd "$(dirname "$0")/.."
REPO=$(pwd)
LOGIC="$REPO/apps/paris_erp/paris_erp/replica_logic.py"
COMPOSE="docker compose -f frappe_docker/pwd.yml"
MODE=${PARIS_MODE:-$([ -f frappe_docker/pwd.yml ] && echo compose || echo host)}
WITNESS=${PARIS_WITNESS:-witness:7070}
NET_REPL=paris_repl; NET_WIT=paris_wit
TLS_DIR=/etc/mysql/paris-tls
SITE=${PARIS_SITE:-frontend}
die() { echo "paris_replica: $*" >&2; exit 1; }
okname() { [[ "$1" =~ ^[a-z][a-z0-9-]{0,40}$ ]] || die "bad node name"; }
py() { python3 -I -c "import importlib.util,sys; s=importlib.util.spec_from_file_location('rl','$LOGIC'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); $1"; }

cname() {  # node -> container (compose mode)
  local v="PARIS_C_${1//-/_}"
  if [ -n "${!v:-}" ]; then echo "${!v}"; elif [ "$1" = db1 ]; then $COMPOSE ps -aq db | head -1; else echo "paris-$1"; fi
}
sqlx() {  # node; SQL on stdin; tab-separated rows out
  if [ "$MODE" = compose ]; then docker exec -i "$(cname "$1")" sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot -N -B'
  else mariadb --defaults-extra-file="$PARIS_CNF_DIR/$1.cnf" --ssl --ssl-verify-server-cert -N -B; fi
}
q() { echo "$2" | sqlx "$1"; }
slave_status() {  # node -> "Name: value" lines of SHOW SLAVE STATUS (column names kept)
  if [ "$MODE" = compose ]; then echo "SHOW SLAVE STATUS\G" | docker exec -i "$(cname "$1")" sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot'
  else echo "SHOW SLAVE STATUS\G" | mariadb --defaults-extra-file="$PARIS_CNF_DIR/$1.cnf" --ssl --ssl-verify-server-cert; fi
}
dumpx() {  # node args...
  local n=$1; shift
  if [ "$MODE" = compose ]; then docker exec -i "$(cname "$n")" sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb-dump -uroot "$@"' -- "$@"
  else mariadb-dump --defaults-extra-file="$PARIS_CNF_DIR/$n.cnf" --ssl --ssl-verify-server-cert "$@"; fi
}
repl_host() { if [ "$MODE" = compose ]; then echo "$1-repl"; else cat "$PARIS_CNF_DIR/$1.repl_host"; fi; }
wit() {  # one witness command line on stdin -> the VERIFIED answer (signed as the operator; a PROMOTE code travels only as its proof)
  local h=${WITNESS%:*} p=${WITNESS#*:}
  if [ "$MODE" = compose ]; then timeout 20 docker exec -i paris-witness python3 -I /w/logic/paris_witness.py client 127.0.0.1 "$p" op /w/operators/op.key /w/logic/replica_logic.py
  else timeout 20 python3 -I scripts/paris_witness.py client "$h" "$p" "${PARIS_WIT_OP_NAME:-op}" "${PARIS_WIT_OP_KEY:?operator key file}"; fi
}
epoch_set() {  # node epoch
  if [ "$MODE" = compose ]; then docker exec "$(cname "$1")" sh -c "echo $2 > /var/lib/mysql/paris_epoch"
  else echo "write $2 into /var/lib/mysql/paris_epoch on $1 (the watchdog reads it)"; ssh "${PARIS_SSH_USER:-root}@$(repl_host "$1")" "echo $2 > /var/lib/mysql/paris_epoch"; fi
}
wd_setup() {  # node: the watchdog's own local login paris_wd@localhost (not binary-logged: each host has its own) + its 0600 option file (compose mode)
  local n=$1 c pw; c=$(cname "$n"); pw=$(openssl rand -hex 24)
  printf "SET SESSION sql_log_bin = 0;\nCREATE USER IF NOT EXISTS 'paris_wd'@'localhost' IDENTIFIED BY '%s';\nALTER USER 'paris_wd'@'localhost' IDENTIFIED BY '%s';\nGRANT SELECT, INSERT, DELETE, CREATE ON paris_ha.* TO 'paris_wd'@'localhost';\nGRANT READ_ONLY ADMIN, CONNECTION ADMIN, BINLOG ADMIN, PROCESS ON *.* TO 'paris_wd'@'localhost';\n" "$pw" "$pw" | sqlx "$n" || return 1
  printf "[client]\nuser=paris_wd\npassword=%s\n" "$pw" | docker exec -i -u 0 "$c" sh -c 'umask 077; cat > /etc/mysql/paris-wd.cnf'
}
watchdog_stop() {  # node (compose mode): the supervisor first, then the watchdog
  docker exec -u 0 "$(cname "$1")" sh -c 'for f in /var/lib/mysql/paris_wd_sup.pid /var/lib/mysql/paris_watchdog.pid; do [ -f "$f" ] && kill -9 "$(cat "$f")" 2>/dev/null; done; pkill -9 -f "/usr/local/bin/paris_watchdog[.]sh" 2>/dev/null; true'
}
watchdog_start() {
  local h=${WITNESS%:*} p=${WITNESS#*:}
  if [ "$MODE" = compose ]; then
    local c; c=$(cname "$1")
    docker cp scripts/paris_watchdog.sh "$c:/usr/local/bin/paris_watchdog.sh" >/dev/null && docker exec -u 0 "$c" chmod 0755 /usr/local/bin/paris_watchdog.sh
    wd_setup "$1" || echo "watchdog: could not set up its login on $1 (it falls back to the local socket to fence)"
    watchdog_stop "$1"
    # B6 / RB4 F2: a supervisor restarts the watchdog when it dies (production: systemd Restart=always, docs/PARIS_DATA_PROTECTION.md section B6)
    docker exec -d -u 0 "$c" bash -c 'echo $$ > /var/lib/mysql/paris_wd_sup.pid; while true; do PARIS_WD_DEFAULTS=/etc/mysql/paris-wd.cnf /usr/local/bin/paris_watchdog.sh "$@" >> /var/lib/mysql/paris_watchdog.log 2>&1; echo "$(date -u +%FT%TZ) supervisor: the watchdog stopped ($?), starting it again" >> /var/lib/mysql/paris_watchdog.log; sleep 1; done' \
      sup "$1" "$h" "$p" "${PARIS_FENCE_AFTER_S:-20}" 3
  else
    echo "start the watchdog service on $1: systemctl restart paris-watchdog (Restart=always; ExecStart=scripts/paris_watchdog.sh $1 $h $p; Environment=PARIS_WD_DEFAULTS=/etc/mysql/paris-wd.cnf)"
  fi
}

st_line() {  # node -> status line
  local n=$1 v s r
  v=$(q "$n" "SELECT @@server_id, @@read_only, @@rpl_semi_sync_master_enabled, @@rpl_semi_sync_master_wait_point, @@rpl_semi_sync_master_timeout, COALESCE(NULLIF(@@gtid_binlog_pos,''),'-'), COALESCE(NULLIF(@@gtid_slave_pos,''),'-')" 2>/dev/null | tr '\t' ' ') || true
  [ -n "$v" ] || { echo "node=$n reachable=0"; return; }
  set -- $v
  s=$(q "$n" "SHOW GLOBAL STATUS WHERE Variable_name IN ('Rpl_semi_sync_master_status','Rpl_semi_sync_master_clients','Rpl_semi_sync_master_no_tx','Rpl_semi_sync_master_yes_tx')" | awk '{printf "%s=%s ", tolower($1), $2}')
  r=$(slave_status "$n" 2>/dev/null | awk -F': ' '/^ *(Slave_IO_Running|Slave_SQL_Running|Seconds_Behind_Master|Master_SSL_Allowed|Master_Host|Gtid_IO_Pos|Last_IO_Errno|Last_SQL_Errno):/ {gsub(/^ +/,"",$1); printf "%s=%s ", tolower($1), ($2==""?"-":$2)}')
  echo "node=$n reachable=1 server_id=$1 read_only=$2 semi_enabled=$3 wait_point=$4 timeout_ms=$5 gtid_binlog_pos=${6:--} gtid_slave_pos=${7:--} $s$r"
}

point_app() {  # primary [standby]
  local p=$1 s=${2:-$1}
  if [ "$MODE" = compose ] && [ -n "${PARIS_NO_APP:-}" ]; then
    echo "point-app: (no application in this stack)"
  elif [ "$MODE" = compose ]; then
    local host_p=$p host_s=$s
    [ "$p" = db1 ] && host_p=db; [ "$s" = db1 ] && host_s=db
    $COMPOSE exec -T backend bench --site "$SITE" set-config db_host "$host_p" >/dev/null
    # B6 (RB5 R5-01): the backups (B1 base dumps, B3 stream and segments) read the PRIMARY, never the standby: a standby that is down or behind must not stop them
    $COMPOSE exec -T backend bench --site "$SITE" set-config paris_binlog_db_host "$host_p" >/dev/null
    $COMPOSE exec -T backend bench --site "$SITE" set-config paris_replica_primary "$p" >/dev/null
    $COMPOSE exec -T backend bench --site "$SITE" set-config paris_replica_standby "$([ "$s" = "$p" ] && echo "" || echo "$s")" >/dev/null
    $COMPOSE exec -T backend bench --site "$SITE" set-config paris_replica_host "$([ "$s" = "$p" ] && echo "" || echo "$host_s")" >/dev/null
    $COMPOSE exec -T backend sh -c 'kill -HUP 1' 2>/dev/null || true          # gunicorn reloads its workers (new connections to the new primary)
    $COMPOSE restart queue-short queue-long scheduler >/dev/null 2>&1 || true
  else
    echo "on the application server: bench --site $SITE set-config db_host <$p address>; set-config paris_binlog_db_host <$p address>; set-config paris_replica_host <$s address>; bench restart"
  fi
  echo "point-app: application and backups -> $p, standby monitoring -> $s"
}

clone() {  # src dst
  local src=$1 dst=$2 pw dbs tmp
  okname "$src"; okname "$dst"; [ "$src" != "$dst" ] || die "src = dst"
  [ "$(q "$src" 'SELECT @@read_only')" = 0 ] || die "$src is not the writable primary"
  q "$dst" "SET GLOBAL read_only = 1; STOP ALL SLAVES; RESET SLAVE ALL" || die "$dst unreachable"
  # replication login (REQUIRE SSL) and monitoring login on the source; they replicate to the standby with everything else
  pw=$(openssl rand -hex 24)
  printf "CREATE USER IF NOT EXISTS 'paris_repl'@'%%' IDENTIFIED BY '%s' REQUIRE SSL;\nALTER USER 'paris_repl'@'%%' IDENTIFIED BY '%s' REQUIRE SSL;\nGRANT REPLICATION SLAVE, SLAVE MONITOR ON *.* TO 'paris_repl'@'%%';\n" "$pw" "$pw" | sqlx "$src" || die "replication login"
  # wipe the destination's own databases (never the system ones), then load one consistent dump of the source with its GTID
  dbs=$(q "$src" "SELECT schema_name FROM information_schema.schemata WHERE schema_name NOT IN ('mysql','sys','information_schema','performance_schema')" | tr '\n' ' ')
  for d in $(q "$dst" "SELECT schema_name FROM information_schema.schemata WHERE schema_name NOT IN ('mysql','sys','information_schema','performance_schema')"); do
    q "$dst" "SET SESSION sql_log_bin = 0; DROP DATABASE \`$d\`" || die "drop $d on $dst"
  done
  q "$dst" "RESET MASTER" || die "reset master on $dst"
  tmp=$(mktemp -d); chmod 0700 "$tmp"
  dumpx "$src" --single-transaction --quick --master-data=1 --gtid --routines --events --triggers --databases $dbs > "$tmp/data.sql" 2> "$tmp/err" || { rm -rf "$tmp"; die "dump of $src failed"; }
  dumpx "$src" --system=users --insert-ignore > "$tmp/users.sql" 2>> "$tmp/err" || { rm -rf "$tmp"; die "users dump of $src failed"; }
  local gtid; gtid=$(grep -m1 -oE "gtid_slave_pos='[0-9,-]*'" "$tmp/data.sql" | cut -d"'" -f2)
  { echo "SET SESSION sql_log_bin = 0;"; cat "$tmp/users.sql"; echo "FLUSH PRIVILEGES;"; } | sqlx "$dst" || { rm -rf "$tmp"; die "users load on $dst failed"; }
  { echo "SET SESSION sql_log_bin = 0;"; cat "$tmp/data.sql"; } | sqlx "$dst" || { rm -rf "$tmp"; die "data load on $dst failed"; }
  rm -rf "$tmp"
  printf "SET GLOBAL gtid_slave_pos = '%s';\nCHANGE MASTER TO MASTER_HOST='%s', MASTER_PORT=3306, MASTER_USER='paris_repl', MASTER_PASSWORD='%s', MASTER_USE_GTID=slave_pos, MASTER_SSL=1, MASTER_SSL_CA='%s/ca.pem', MASTER_SSL_VERIFY_SERVER_CERT=1, MASTER_CONNECT_RETRY=2, MASTER_HEARTBEAT_PERIOD=1;\nSET GLOBAL slave_net_timeout = 10;\nSTART SLAVE;\n" \
    "$gtid" "$(repl_host "$src")" "$pw" "$TLS_DIR" | sqlx "$dst" || die "replication start on $dst failed"
  for i in $(seq 1 60); do
    q "$src" "CREATE DATABASE IF NOT EXISTS paris_ha; CREATE TABLE IF NOT EXISTS paris_ha.heartbeat (id INT PRIMARY KEY, ts TIMESTAMP(6)) ENGINE=InnoDB; REPLACE INTO paris_ha.heartbeat VALUES (1, NOW(6))" >/dev/null 2>&1
    st_line "$dst" | grep -q "slave_io_running=Yes" && st_line "$dst" | grep -q "slave_sql_running=Yes" && st_line "$src" | grep -q "rpl_semi_sync_master_status=ON" && break
    sleep 1
  done
  echo "clone: $dst is a standby of $src from GTID $gtid"
  st_line "$src"; st_line "$dst"
}

promote() {  # node code [FENCED]
  local n=$1 code=$2 flag=${3:-} ans ep io sl
  okname "$n"; [[ "$code" =~ ^[0-9]{6}$ ]] || die "the owner's 6-digit switch-over code is required"
  [ -z "$flag" ] || [ "$flag" = FENCED ] || die "bad flag"
  # 1. apply everything the standby RECEIVED (with AFTER_SYNC that is every sale a till saw as done) before it may take writes
  q "$n" "STOP SLAVE IO_THREAD" 2>/dev/null || true
  for i in $(seq 1 120); do
    io=$(slave_status "$n" | awk -F': ' '/^ *Gtid_IO_Pos:/ {print $2}')
    sl=$(q "$n" "SELECT @@gtid_slave_pos")
    py "sys.exit(0 if m.promotion_ready({'gtid_io_pos': '$io', 'gtid_slave_pos': '$sl', 'sql_running': True})[0] else 1)" && break
    sleep 1
  done
  py "sys.exit(0 if m.promotion_ready({'gtid_io_pos': '$io', 'gtid_slave_pos': '$sl', 'sql_running': True})[0] else 1)" || die "$n has received transactions it has not applied (io $io, applied $sl): not promoted"
  # 2. the witness: owner code, old lease expired or owner-confirmed fencing; raises the epoch
  ans=$(echo "PROMOTE $n $code $flag" | wit) || die "witness unreachable: not promoted"
  case "$ans" in OK*) ep=${ans#OK };; *) q "$n" "START SLAVE IO_THREAD" 2>/dev/null; die "witness refused: $ans";; esac
  # 3. standby -> primary
  epoch_set "$n" "$ep"
  q "$n" "STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = 0" || die "could not make $n writable"
  watchdog_start "$n"
  echo "promote: $n is the primary (epoch $ep, GTID $(q "$n" 'SELECT @@gtid_binlog_pos'))"
}

fence() {
  local n=$1
  if q "$n" "SET GLOBAL read_only = 1" 2>/dev/null; then
    for id in $(q "$n" "SELECT id FROM information_schema.processlist WHERE user NOT IN ('root','system user','event_scheduler','paris_repl','paris_mon','') AND id <> CONNECTION_ID()"); do q "$n" "KILL $id" 2>/dev/null || true; done
    echo "fence: $n is read-only, application sessions ended"
  else
    echo "fence: $n cannot be reached: power it off / isolate it at the provider, then promote with FENCED (the owner confirms)"; return 1
  fi
}

rebuild() {  # old new
  local old=$1 new=$2 ob nb tmp
  okname "$old"; okname "$new"
  [ "$(q "$new" 'SELECT @@read_only')" = 0 ] || die "$new is not the writable primary"
  q "$old" "SET GLOBAL read_only = 1" || die "$old unreachable"
  ob=$(q "$old" "SELECT @@gtid_binlog_pos"); nb=$(q "$new" "SELECT @@gtid_binlog_state")
  if ! py "sys.exit(1 if m.errant('$ob', '$nb') else 0)"; then
    # the old primary holds transactions the new one never got (only possible for a sale committed WITHOUT protection: degrade mode, the 'not protected' period)
    local f errs
    errs=$(py "print(','.join(m.errant('$ob', '$nb')))")
    tmp="${PARIS_ERRANT_DIR:-$([ "$MODE" = compose ] && echo /tmp/paris-errant || echo /var/lib/paris-errant)}"
    mkdir -p "$tmp" && chmod 0700 "$tmp" || die "cannot create $tmp: NOTHING was wiped on $old"
    f="$tmp/errant-$old-$(date -u +%Y%m%dT%H%M%SZ).sql"
    ( umask 077; dumpx "$old" --single-transaction --all-databases --no-create-info --skip-triggers > "$f" ) || die "could not save $old's data: NOTHING was wiped on $old"
    [ -s "$f" ] || die "the saved file is empty: NOTHING was wiped on $old"
    echo "rebuild: WARNING $old has transactions $new never got ($errs): its full data was saved to $f ($(stat -c %s "$f") bytes) for the owner's review BEFORE the re-clone"
  fi
  clone "$new" "$old"
}

# ------------------------------------------------------------------------------------------------------------------------------ test stack (compose mode)
compose_up() {  # secret_file
  [ "$MODE" = compose ] || die "compose-up is for the test stack only"
  local sf=${1:?secret file} c1 appnet tls wd img
  c1=$(cname db1); [ -n "$c1" ] || die "no db container"
  appnet=$(docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$c1" | awk '{print $1}')
  docker network create "$NET_REPL" >/dev/null 2>&1 || true
  docker network create "$NET_WIT" >/dev/null 2>&1 || true
  tls=$(mktemp -d); chmod 0700 "$tls"
  certs "$tls" db db1 db2 db1-repl db2-repl localhost >/dev/null || die "certificates"
  # B6 / RB4 F8: the application (and every bench command, all sites) connects to the database over TLS and verifies the server certificate with this CA. Set
  # BEFORE the servers restart with require_secure_transport = ON (from then on a plain TCP login is refused).
  if [ -z "${PARIS_NO_APP:-}" ]; then
    docker exec -i -u 0 "$($COMPOSE ps -q backend | head -1)" sh -c 'mkdir -p /home/frappe/frappe-bench/sites/paris-db-tls && cat > /home/frappe/frappe-bench/sites/paris-db-tls/ca.pem && chmod 0755 /home/frappe/frappe-bench/sites/paris-db-tls && chmod 0644 /home/frappe/frappe-bench/sites/paris-db-tls/ca.pem' < "$tls/ca.pem" || die "CA into the application"
    $COMPOSE exec -T backend bench set-config -g db_ssl_ca /home/frappe/frappe-bench/sites/paris-db-tls/ca.pem >/dev/null || die "db_ssl_ca"
    $COMPOSE exec -T backend bench set-config -g -p db_ssl_check_hostname True >/dev/null || die "db_ssl_check_hostname"
  fi
  # db2: same image and root login as db1 (the test stack's published root password stays inside the containers)
  docker rm -f paris-db2 >/dev/null 2>&1 || true; docker volume rm paris-db2-data >/dev/null 2>&1 || true
  img=$(docker inspect -f '{{.Config.Image}}' "$c1")
  docker exec "$c1" sh -c 'printf "MARIADB_ROOT_PASSWORD=%s\n" "$MARIADB_ROOT_PASSWORD"' > "$tls/env" && chmod 0600 "$tls/env"
  docker create --name paris-db2 --network "$appnet" --network-alias db2 --env-file "$tls/env" -v paris-db2-data:/var/lib/mysql \
    --health-cmd "healthcheck.sh --connect --innodb_initialized" --health-interval 3s "$img" \
    --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci --skip-character-set-client-handshake --innodb-snapshot-isolation=OFF >/dev/null || die "db2 create"
  rm -f "$tls/env"
  docker start paris-db2 >/dev/null || die "db2 start"
  for i in $(seq 1 90); do [ "$(docker inspect -f '{{.State.Health.Status}}' paris-db2 2>/dev/null)" = healthy ] && break; sleep 2; done
  for pair in "db1:$c1:1" "db2:paris-db2:2"; do
    IFS=: read -r n c sid <<< "$pair"
    cnf "$sid" "${PARIS_SLOW_MS:-2000}" > "$tls/61-paris-replica.cnf"
    docker exec -u 0 "$c" mkdir -p "$TLS_DIR" && docker cp "$tls/." "$c:$TLS_DIR" || die "certificates into $n"
    docker exec -u 0 "$c" sh -c "mv $TLS_DIR/61-paris-replica.cnf /etc/mysql/conf.d/ && chmod 0644 /etc/mysql/conf.d/61-paris-replica.cnf && chown -R mysql:mysql $TLS_DIR && chmod 0700 $TLS_DIR && chmod 0600 $TLS_DIR/*key*.pem && rm -f $TLS_DIR/ca-key.pem" || die "cnf on $n"
    docker network connect --alias "$n-repl" "$NET_REPL" "$c" 2>/dev/null || true
    docker network connect --alias "$n" "$NET_WIT" "$c" 2>/dev/null || true
  done
  rm -rf "$tls"
  docker restart "$c1" paris-db2 >/dev/null
  for c in "$c1" paris-db2; do
    for i in $(seq 1 90); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$c" 2>/dev/null)" = healthy ] && break; sleep 2; done
  done
  # the witness: third place, its own network only; enrolled keys (B6 / RB4 F3): one per database node (copied to that node only) and the operator's (this tool)
  wd=$(mktemp -d); chmod 0700 "$wd"; install -m 0600 "$sf" "$wd/secret"; mkdir -p "$wd/logic"; cp scripts/paris_witness.py "$LOGIC" "$wd/logic/"
  witness_key "$wd" db1 node >/dev/null && witness_key "$wd" db2 node >/dev/null && witness_key "$wd" op operator >/dev/null || die "witness keys"
  for pair in "db1:$c1" "db2:paris-db2"; do
    IFS=: read -r n c <<< "$pair"
    docker exec -i -u 0 "$c" sh -c 'umask 077; cat > /etc/mysql/paris-wit.key' < "$wd/nodes/$n.key" || die "witness key into $n"
  done
  docker rm -f paris-witness >/dev/null 2>&1 || true
  img=$(docker image inspect frappe/erpnext:v16.60.0 >/dev/null 2>&1 && echo frappe/erpnext:v16.60.0 || echo python:3.12-slim)
  docker run -d --name paris-witness --network "$NET_WIT" --network-alias witness --user "$(id -u):$(id -g)" -e PARIS_LEASE_S="${PARIS_LEASE_S:-30}" \
    -e PARIS_WITNESS_LOCK_S="${PARIS_WITNESS_LOCK_S:-60}" -v "$wd:/w" --entrypoint python3 "$img" -I /w/logic/paris_witness.py serve /w 7070 /w/logic/replica_logic.py >/dev/null || die "witness"
  echo "$wd" > /tmp/paris_witness_dir
  for i in $(seq 1 30); do echo STATUS | wit 2>/dev/null | grep -q ^STATUS && break; sleep 1; done
  init db1 || die "init db1"
  clone db1 db2 || die "clone"
  point_app db1 db2
}

init() {
  local n=$1 ans
  ans=$(echo "INIT $n" | wit) || die "witness unreachable"
  case "$ans" in OK*) ;; *) die "witness: $ans";; esac
  epoch_set "$n" 1
  q "$n" "SET GLOBAL read_only = 0" || die "writable"
  watchdog_start "$n"
  echo "init: $n is the first primary (epoch 1)"
}

certs() {  # dir names...
  # B6: a CA and a server certificate that also pass strict X.509 checks (Python 3.13+ verifies with VERIFY_X509_STRICT: key usage on the CA, key identifiers)
  local d=$1; shift; local san="" i=1
  for h in "$@"; do san="${san}DNS.$i = $h"$'\n'; i=$((i + 1)); done
  ( umask 077
    printf "[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=v3ca\n[dn]\nCN=PARIS database CA (test)\n[v3ca]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n" > "$d/ca.cnf"
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$d/ca.cnf" -keyout "$d/ca-key.pem" -out "$d/ca.pem" 2>/dev/null
    printf "[req]\ndistinguished_name=dn\n[dn]\n[ext]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth,clientAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\nsubjectAltName=@alt\n[alt]\n%s" "$san" > "$d/ext.cnf"
    openssl req -newkey rsa:2048 -nodes -subj "/CN=$1" -keyout "$d/server-key.pem" -out "$d/server.csr" 2>/dev/null
    openssl x509 -req -in "$d/server.csr" -CA "$d/ca.pem" -CAkey "$d/ca-key.pem" -CAcreateserial -days 3650 -extfile "$d/ext.cnf" -extensions ext -out "$d/server-cert.pem" 2>/dev/null
    rm -f "$d/server.csr" "$d/ext.cnf" "$d/ca.cnf" "$d/ca.srl" ) || return 1
  openssl verify -x509_strict -CAfile "$d/ca.pem" "$d/server-cert.pem" >/dev/null || return 1
  chmod 0644 "$d/ca.pem" "$d/server-cert.pem"
  echo "certs: CA + server certificate for: $* (keep ca-key.pem offline; it is not needed on the servers)"
}

witness_key() {  # state_dir name node|operator: one enrolled key (32 random bytes, hex), mode 0600, never shown
  local d=$1 n=$2 kind=$3 sub
  okname "$n"; case "$kind" in node) sub=nodes ;; operator) sub=operators ;; *) die "node|operator" ;; esac
  mkdir -p "$d/$sub" && chmod 0700 "$d" "$d/$sub" || die "cannot create $d/$sub"
  [ ! -e "$d/nodes/$n.key" ] && [ ! -e "$d/operators/$n.key" ] || die "$n is already enrolled (delete its key file to replace it)"
  ( umask 077; openssl rand -hex 32 > "$d/$sub/$n.key" ) || die "key"
  echo "witness-key: $d/$sub/$n.key written (not shown). Copy it over a secure channel ($([ "$kind" = node ] && echo "to $n as /etc/mysql/paris-wit.key, 0600 root" || echo "to the switch-over tool's host, PARIS_WIT_OP_KEY")); restart the witness"
}

cnf() { py "print(m.server_cnf(int('${1:?server_id}'), '$TLS_DIR', slow_ms=int('${2:-2000}')), end='')"; }

chaos() {  # cmd node [net]
  [ "$MODE" = compose ] || die "test stack only"
  local c; c=$(cname "$2")
  case "$1" in
    kill) docker kill "$c" >/dev/null ;;
    stop) docker stop -t 20 "$c" >/dev/null ;;
    start) docker start "$c" >/dev/null; for i in $(seq 1 90); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$c")" = healthy ] && break; sleep 2; done ;;
    pause) docker pause "$c" >/dev/null ;;
    unpause) docker unpause "$c" >/dev/null ;;
    cut) case "$3" in repl) docker network disconnect "$NET_REPL" "$c";; wit) docker network disconnect "$NET_WIT" "$c";; *) die "repl|wit";; esac ;;
    heal) case "$3" in repl) docker network connect --alias "$2-repl" "$NET_REPL" "$c";; wit) docker network connect --alias "$2" "$NET_WIT" "$c";; *) die "repl|wit";; esac ;;
    corrupt)
      # garbage over the data pages of the sales table file while the server is down (a disk / controller fault on pages already written out, so the redo log
      # cannot repair them); InnoDB must notice it; the standby must not have it
      local f t; docker stop -t 30 "$c" >/dev/null 2>&1 || true
      t=$(mktemp -d)
      f=$(docker run --rm -v "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Name}}{{end}}{{end}}' "$c"):/v" --entrypoint sh "$(docker inspect -f '{{.Config.Image}}' "$c")" \
          -c 'f=/v/'"${3:?database}"'/tabSales@0020Invoice.ibd; s=$(stat -c %s "$f"); n=$(( s / 16384 - 1 )); [ $n -ge 1 ] || n=1; dd if=/dev/urandom of="$f" bs=16384 seek=1 count=$n conv=notrunc 2>/dev/null; echo "$f $s"') || die "corrupt"
      rm -rf "$t"; echo "corrupt: $f" ;;
    wipe)
      # the node's data directory is emptied and the container started again: MariaDB initialises an empty server (same root login from the container's environment;
      # the replica settings and TLS files stay in the container). Used to rebuild a node whose data is corrupted.
      docker stop -t 20 "$c" >/dev/null 2>&1 || true
      docker run --rm -v "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Name}}{{end}}{{end}}' "$c"):/v" --entrypoint sh "$(docker inspect -f '{{.Config.Image}}' "$c")" \
        -c 'find /v -mindepth 1 -delete' || die "wipe"
      docker start "$c" >/dev/null; for i in $(seq 1 90); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$c")" = healthy ] && break; sleep 2; done ;;
    *) die "unknown" ;;
  esac
  echo "$1 $2 ${3:-}: done"
}

# ------------------------------------------------------------------------------------------------------------------------------ B6 test-stack probes (compose mode)
repl_probe() {  # standby primary: the replication login, from the standby, plain (must be REFUSED by the server) and over TLS with the CA (must work)
  [ "$MODE" = compose ] || die "test stack only"
  okname "$1"; okname "$2"
  docker exec -i "$(cname "$1")" bash -s -- "$(repl_host "$2")" "$TLS_DIR" <<'EOS'
pw=$(sed -n 6p /var/lib/mysql/master.info); h=$1; d=$2          # the replication password stays inside this container (MYSQL_PWD), never printed
if out=$(MYSQL_PWD="$pw" timeout 15 mariadb --skip-ssl -h "$h" -u paris_repl --connect-timeout=5 -N -B -e "SELECT 1" 2>&1); then echo "repl-probe plain=ACCEPTED"
else echo "repl-probe plain=refused ($(echo "$out" | head -1 | cut -c1-90))"; fi
if c=$(MYSQL_PWD="$pw" timeout 15 mariadb --ssl --ssl-ca="$d/ca.pem" --ssl-verify-server-cert -h "$h" -u paris_repl --connect-timeout=5 -N -B -e "SHOW SESSION STATUS LIKE 'Ssl_cipher'" 2>&1); then
  echo "repl-probe tls=ok cipher=$(echo "$c" | awk '{print $2}')"
else echo "repl-probe tls=FAILED ($(echo "$c" | head -1 | cut -c1-90))"; fi
EOS
}

watchdog_ops() {  # state|kill|stop|start node
  [ "$MODE" = compose ] || die "test stack only"
  local c; c=$(cname "$2")
  case "$1" in
    state) docker exec "$c" bash -c 'p=$(cat /var/lib/mysql/paris_watchdog.pid 2>/dev/null); s=$(cat /var/lib/mysql/paris_wd_sup.pid 2>/dev/null); a=0; b=0
             [ -n "$p" ] && kill -0 "$p" 2>/dev/null && a=1; [ -n "$s" ] && kill -0 "$s" 2>/dev/null && b=1
             read -r up _ < /proc/uptime; up=${up/./}; hb=$(cut -d" " -f1 /var/lib/mysql/paris_watchdog.hb 2>/dev/null); age=-1
             [[ "$hb" =~ ^[0-9]+$ ]] && age=$(( (10#$up - hb) / 100 )); echo "watchdog pid=$p alive=$a sup=$b hb_age=$age"; tail -2 /var/lib/mysql/paris_watchdog.log' ;;
    kill) docker exec -u 0 "$c" sh -c 'kill -9 "$(cat /var/lib/mysql/paris_watchdog.pid)"' && echo "watchdog on $2 killed (its supervisor should start it again)" ;;
    stop) watchdog_stop "$2"; echo "watchdog and its supervisor on $2 stopped" ;;
    start) watchdog_start "$2"; echo "watchdog on $2 started" ;;
  esac
}

wd_login() {  # break|fix node: the watchdog's own database login (the watchdog must still fence through the local socket)
  [ "$MODE" = compose ] || die "test stack only"
  okname "$2"
  case "$1" in
    break) printf "[client]\nuser=paris_wd\npassword=wrong-%s\n" "$(openssl rand -hex 8)" | docker exec -i -u 0 "$(cname "$2")" sh -c 'umask 077; cat > /etc/mysql/paris-wd.cnf' && echo "wd-login: the watchdog's login on $2 now fails" ;;
    fix) wd_setup "$2" && echo "wd-login: the watchdog's login on $2 works again" ;;
    *) die "break|fix" ;;
  esac
}

fake_witness() {  # node on|off: the node reaches only a FAKE witness that forges "OK" answers (tests/paris/b6_fake_witness.py); off: back to the real one
  [ "$MODE" = compose ] || die "test stack only"
  okname "$1"
  local c n img; c=$(cname "$1")
  case "$2" in
    on) docker network create paris_fake >/dev/null 2>&1 || true
        docker rm -f paris-fakewit >/dev/null 2>&1 || true
        img=$(docker inspect -f '{{.Config.Image}}' paris-witness) || die "no witness image"
        docker run -d --name paris-fakewit --network paris_fake --network-alias witness --user "$(id -u):$(id -g)" -v "$REPO/tests/paris/b6_fake_witness.py:/f.py:ro" \
          --entrypoint python3 "$img" -I /f.py 7070 >/dev/null || die "fake witness"
        docker network disconnect "$NET_WIT" "$c" || die "disconnect"
        docker network connect paris_fake "$c" || die "connect"
        echo "fake-witness: $1 now reaches only a FAKE witness (forged answers)" ;;
    off) n=$(docker logs paris-fakewit 2>&1 | grep -c "forged answer")
         docker network disconnect paris_fake "$c" 2>/dev/null; docker network connect --alias "$1" "$NET_WIT" "$c" 2>/dev/null
         docker rm -f paris-fakewit >/dev/null 2>&1
         echo "fake-witness: off forged=$n" ;;
    *) die "on|off" ;;
  esac
}

witness_probe() {  # case [code]: attack probes INSIDE the witness container (it holds the keys); the code goes on stdin
  [ "$MODE" = compose ] || die "test stack only"
  [[ "$1" =~ ^(attacks|lock|unlocked)$ ]] || die "attacks|lock|unlocked"
  echo "${2:-000000}" | timeout 120 docker exec -i paris-witness python3 -I /w/logic/paris_witness.py probe /w 7070 "$1" /w/logic/replica_logic.py
}

# ------------------------------------------------------------------------------------------------------------------------------ CI agent
ci_agent() {
  # The runtime test runs INSIDE the backend container (bench console) and has no Docker access. It writes one request file into /tmp/paris_ops; this agent (on the
  # CI runner, started by scripts/erpnext_setup.sh only in the paris-features workflow) runs the matching command of this script and writes the output back.
  # Only the commands below, only node names / net names / a 6-digit code as arguments.
  local be f id cmd out rc
  echo "ci-agent: started $(date -u +%FT%TZ)"
  while true; do
    be=$($COMPOSE ps -q backend 2>/dev/null | head -1)
    if [ -n "$be" ]; then
      docker exec "$be" sh -c 'mkdir -p /tmp/paris_ops && date +%s > /tmp/paris_ops/agent.alive' 2>/dev/null
      for f in $(docker exec "$be" sh -c 'cd /tmp/paris_ops && ls *.req 2>/dev/null' 2>/dev/null); do
        id=${f%.req}; [[ "$id" =~ ^[a-z0-9]{1,32}$ ]] || continue
        cmd=$(docker exec "$be" sh -c "cat /tmp/paris_ops/$f; rm -f /tmp/paris_ops/$f" 2>/dev/null | head -1)
        echo "ci-agent: $id: $(echo "$cmd" | sed -E 's/ [0-9]{6}( |$)/ ******\1/')"
        if [[ "$cmd" =~ ^(status|witness-status|point-app|clone|rebuild|fence|kill|start|stop|pause|unpause|init|wipe)(\ [a-z0-9-]{1,40}){0,2}$ ]] || [[ "$cmd" =~ ^corrupt\ [a-z0-9-]{1,40}\ _[a-z0-9]{1,64}$ ]] \
           || [[ "$cmd" =~ ^(cut|heal)\ [a-z0-9-]{1,40}\ (repl|wit)$ ]] || [[ "$cmd" =~ ^promote\ [a-z0-9-]{1,40}\ [0-9]{6}(\ FENCED)?$ ]] \
           || [[ "$cmd" =~ ^compose-up$ ]] || [[ "$cmd" =~ ^watchdog-log\ [a-z0-9-]{1,40}$ ]] \
           || [[ "$cmd" =~ ^repl-probe\ [a-z0-9-]{1,40}\ [a-z0-9-]{1,40}$ ]] || [[ "$cmd" =~ ^watchdog-(state|kill|stop|start)\ [a-z0-9-]{1,40}$ ]] \
           || [[ "$cmd" =~ ^wd-login\ (break|fix)\ [a-z0-9-]{1,40}$ ]] || [[ "$cmd" =~ ^fake-witness\ [a-z0-9-]{1,40}\ (on|off)$ ]] \
           || [[ "$cmd" =~ ^witness-probe\ (attacks|lock|unlocked)\ [0-9]{6}$ ]] || [[ "$cmd" =~ ^witness-(log|restart)$ ]]; then
          if [ "$cmd" = compose-up ]; then
            docker exec "$be" sh -c 'cat /tmp/paris_ops/witness.secret; rm -f /tmp/paris_ops/witness.secret' > /tmp/paris_ci_secret 2>/dev/null; chmod 0600 /tmp/paris_ci_secret
            out=$(timeout 900 bash scripts/paris_replica.sh compose-up /tmp/paris_ci_secret 2>&1); rc=$?; rm -f /tmp/paris_ci_secret
          else
            # shellcheck disable=SC2086
            out=$(timeout 600 bash scripts/paris_replica.sh $cmd 2>&1); rc=$?
          fi
        else
          out="refused: not an allowed command"; rc=2
        fi
        printf "%s\nEXIT %s\n" "$out" "$rc" | docker exec -i "$be" sh -c "cat > /tmp/paris_ops/$id.tmp && mv /tmp/paris_ops/$id.tmp /tmp/paris_ops/$id.out" 2>/dev/null
        echo "ci-agent: $id: exit $rc"
      done
    fi
    sleep 1
  done
}

cmd=${1:-}; shift || true
case "$cmd" in
  cnf) cnf "$@" ;;
  certs) certs "$@" ;;
  witness-enrol)
    d=${1:?state dir}; mkdir -p "$d" && chmod 0700 "$d"; [ ! -e "$d/secret" ] || die "already enrolled (delete $d/secret to replace it; the old code stops working)"
    ( umask 077; python3 -I -c "import base64,secrets; print(base64.b32encode(secrets.token_bytes(20)).decode().rstrip('='))" > "$d/secret" )
    if [ -t 1 ]; then echo "Show this to the OWNER only, as a QR code, to add 'PARIS switch-over' to his authenticator app:"; echo "otpauth://totp/PARIS:switch-over?secret=$(cat "$d/secret")&issuer=PARIS"
    else echo "witness-enrol: secret written (not shown: run this on a terminal in front of the owner)"; fi ;;
  init) okname "${1:-}"; init "$1" ;;
  clone) clone "${1:?src}" "${2:?dst}" ;;
  status) for n in "${@:-db1 db2}"; do for m in $n; do okname "$m"; st_line "$m"; done; done ;;
  witness-status) echo STATUS | wit ;;
  witness-key) witness_key "${1:?state dir}" "${2:?name}" "${3:?node|operator}" ;;
  repl-probe) repl_probe "${1:?standby}" "${2:?primary}" ;;
  watchdog-state|watchdog-kill|watchdog-stop|watchdog-start) okname "${1:-}"; watchdog_ops "${cmd#watchdog-}" "$1" ;;
  wd-login) wd_login "${1:?break|fix}" "${2:?node}" ;;
  fake-witness) fake_witness "${1:?node}" "${2:?on|off}" ;;
  witness-probe) witness_probe "${1:?case}" "${2:-}" ;;
  witness-log) [ "$MODE" = compose ] || die "test stack only"; docker logs --tail 40 paris-witness 2>&1 ;;
  witness-restart) [ "$MODE" = compose ] || die "test stack only"; docker restart paris-witness >/dev/null; for i in $(seq 1 30); do echo STATUS | wit 2>/dev/null | grep -q ^STATUS && break; sleep 1; done; echo "witness restarted"; echo STATUS | wit ;;
  promote) promote "${1:?node}" "${2:?owner code}" "${3:-}" && point_app "$1" ;;
  fence) okname "${1:-}"; fence "$1" ;;
  point-app) okname "${1:-}"; point_app "$1" "${2:-}" ;;
  rebuild) rebuild "${1:?old}" "${2:?new}" && point_app "$2" "$1" ;;
  compose-up) compose_up "$@" ;;
  watchdog-log) okname "${1:-}"; docker exec "$(cname "$1")" tail -5 /var/lib/mysql/paris_watchdog.log ;;
  kill|stop|start|pause|unpause|cut|heal|corrupt|wipe) okname "${1:-}"; chaos "$cmd" "$@" ;;
  ci-agent) ci_agent ;;
  *) sed -n '2,30p' "$0"; exit 2 ;;
esac
