#!/usr/bin/env bash
# B3 (D-104 / D-106): MariaDB binary logs for point-in-time recovery. Deployment config only: nothing here changes ERPNext or Frappe.
#   scripts/paris_binlog.sh cnf [keep_days] [server_id]   print the MariaDB settings (production: save as /etc/mysql/mariadb.conf.d/60-paris-binlog.cnf and restart MariaDB)
#   scripts/paris_binlog.sh enable-compose [keep_days]    test stack (frappe_docker/pwd.yml): put the settings into the db container, restart it, verify
#   scripts/paris_binlog.sh stream <defaults-file> <dir>  CONTINUOUS copy of the binary log (D-106) into <dir>, on the standby / backup host, restarted if it stops:
#                                                         mariadb-binlog --read-from-remote-server --raw --stop-never. <defaults-file> is a 0600 file with [client] host/user/password
#                                                         of the replication login (never on the command line, never printed). B6 (R5-01): host = the PRIMARY (the
#                                                         server the application writes to), never the standby; after a switch-over point it at the new primary.
# No secret is printed. The test stack's root password stays inside the db container (its own environment variable is used there).
set -uo pipefail
cmd=${1:-}
cnf() {
  local days=${1:-14} sid=${2:-1}
  cat <<CNF
# PARIS B3 (D-104 / D-106): binary log for point-in-time recovery and the later standby (D-105)
[mariadb]
log_bin                    = paris-binlog
log_bin_index              = paris-binlog.index
binlog_format              = ROW
binlog_row_image           = FULL
binlog_annotate_row_events = ON
binlog_checksum            = CRC32
server_id                  = ${sid}
gtid_strict_mode           = ON
binlog_expire_logs_seconds = $((days * 86400))
sync_binlog                = 1
innodb_flush_log_at_trx_commit = 1
max_binlog_size            = 256M
CNF
}
case "$cmd" in
  cnf) shift; cnf "$@" ;;
  enable-compose)
    shift
    cd "$(dirname "$0")/.."
    COMPOSE="docker compose -f frappe_docker/pwd.yml"
    cid=$($COMPOSE ps -q db | head -1)
    [ -n "$cid" ] || { echo "paris_binlog: no db container"; exit 1; }
    tmp=$(mktemp); cnf "${1:-14}" 1 > "$tmp"
    docker cp "$tmp" "$cid:/etc/mysql/conf.d/60-paris-binlog.cnf" && rm -f "$tmp"
    docker exec "$cid" chmod 0644 /etc/mysql/conf.d/60-paris-binlog.cnf
    docker restart "$cid" > /dev/null
    for i in $(seq 1 60); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null)" = healthy ] && break; sleep 2; done
    out=$(docker exec "$cid" sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -N -e "select @@log_bin, @@binlog_format, @@server_id, @@binlog_expire_logs_seconds"' 2>/dev/null | tr '\t' ' ')
    echo "paris_binlog: log_bin binlog_format server_id expire_seconds = $out"
    case "$out" in "1 ROW 1 "*) echo "CHECK paris_runtime binlog_enabled=PASS";; *) echo "CHECK paris_runtime binlog_enabled=FAIL"; exit 1;; esac
    # wait until the site answers again (the app reconnects by itself)
    for i in $(seq 1 60); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && break; sleep 2; done
    ;;
  stream)
    defaults=${2:?usage: stream <defaults-file> <dir>}; dir=${3:?usage: stream <defaults-file> <dir>}
    mkdir -p "$dir" && chmod 0700 "$dir"
    [ "$(stat -c %a "$defaults")" = 600 ] || { echo "paris_binlog: $defaults must be mode 0600"; exit 1; }
    # the copy holds PLAIN binary logs (all the shop's data): files older than KEEP_HOURS (default 48, by then shipped sealed every minute) are removed
    ( while sleep 3600; do find "$dir" -maxdepth 1 -type f -regex '.*\.[0-9][0-9][0-9][0-9][0-9][0-9]+' -mmin +$(( ${KEEP_HOURS:-48} * 60 )) -delete; done ) &
    while true; do
      # resume from the newest file already copied (it is fetched again from its start), else from the oldest file the server still has
      first=$(ls -1 "$dir" 2>/dev/null | grep -E '\.[0-9]{6}$' | sort | tail -1)
      [ -n "$first" ] || first=$(mariadb --defaults-extra-file="$defaults" -N -e "SHOW BINARY LOGS" 2>/dev/null | head -1 | cut -f1)
      if [ -n "$first" ]; then
        mariadb-binlog --defaults-extra-file="$defaults" --read-from-remote-server --raw --stop-never --stop-never-slave-server-id=6104 \
          --result-file="$dir/" "$first" 2>> "$dir/.stream.log"
      fi
      echo "$(date -u +%FT%TZ) stream stopped, restarting in 5 s" >> "$dir/.stream.log"
      sleep 5
    done
    ;;
  *) echo "usage: $0 cnf|enable-compose|stream"; exit 2 ;;
esac
