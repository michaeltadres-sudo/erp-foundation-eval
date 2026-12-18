#!/usr/bin/env bash
# OWNER LAB clean snapshot of the site's database (D-072: the test environment can always be returned to a clean state).
#   lab/snapshot.sh take          dump the site database to lab_state/clean.sql.gz and its fingerprint to lab_state/clean_fingerprint.json
#   lab/snapshot.sh restore       put that dump back (web and workers stopped meanwhile), empty the caches and queues, start again
#   lab/snapshot.sh fingerprint   print the current fingerprint (counts of the fake data)
# The dump stays in this workspace (lab_state/, ignored by git). The database itself is reachable only inside Docker; its root password is the one
# frappe_docker's pwd.yml sets (read from that file, never written anywhere else).
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
say() { echo "[$(date +%H:%M:%S)] $*"; }
WEB="backend frontend websocket queue-short queue-long scheduler"
ROOTPW=$(grep -oE '(MYSQL|MARIADB)_ROOT_PASSWORD: *[^ ]+' frappe_docker/pwd.yml | head -1 | sed -E 's/.*: *//')
DBNAME=$($COMPOSE exec -T backend cat sites/frontend/site_config.json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["db_name"])' 2>/dev/null)
dbq() { $COMPOSE exec -T -e MYSQL_PWD="$ROOTPW" db sh -c 'command -v mariadb >/dev/null && exec mariadb -uroot "$@" || exec mysql -uroot "$@"' sh "$@"; }
dump() { $COMPOSE exec -T -e MYSQL_PWD="$ROOTPW" db sh -c 'command -v mariadb-dump >/dev/null && exec mariadb-dump -uroot "$@" || exec mysqldump -uroot "$@"' sh "$@"; }
wait_erp() { for i in $(seq 1 "$1"); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && return 0; sleep 5; done; return 1; }

fingerprint() {
  $COMPOSE exec -T backend bash -c 'cat > /tmp/lab_seed.py' < lab/lab_seed.py
  $COMPOSE exec -T backend bash -c 'echo "{}" > /tmp/lab_none.json; cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/lab_seed.py /tmp/lab_none.json fingerprint' 2>/dev/null \
    | grep "^LAB_FINGERPRINT " | sed 's/^LAB_FINGERPRINT //'
}

[ -n "$ROOTPW" ] && [ -n "$DBNAME" ] || { say "snapshot: database name or root password not found"; exit 1; }
case "${1:-}" in
  take)
    mkdir -p lab_state && chmod 700 lab_state
    umask 077
    dump --single-transaction --quick --routines --triggers "$DBNAME" | gzip > lab_state/clean.sql.gz.tmp || { say "dump failed"; exit 1; }
    [ "$(gzip -dc lab_state/clean.sql.gz.tmp | head -c 100000 | grep -c 'CREATE TABLE')" -gt 0 ] || { say "dump is empty"; exit 1; }
    mv lab_state/clean.sql.gz.tmp lab_state/clean.sql.gz
    fingerprint > lab_state/clean_fingerprint.json
    [ -s lab_state/clean_fingerprint.json ] || { say "fingerprint failed"; exit 1; }
    say "snapshot taken: $(du -h lab_state/clean.sql.gz | cut -f1), fingerprint $(cat lab_state/clean_fingerprint.json)"
    ;;
  restore)
    [ -s lab_state/clean.sql.gz ] || { say "no clean snapshot in lab_state/ (set the lab up first)"; exit 1; }
    say "stopping the web and the workers"
    $COMPOSE stop $WEB > /dev/null 2>&1
    say "restoring the database $DBNAME from the clean snapshot"
    dbq -e "DROP DATABASE IF EXISTS \`$DBNAME\`; CREATE DATABASE \`$DBNAME\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;" || { say "could not recreate the database"; exit 1; }
    gzip -dc lab_state/clean.sql.gz | dbq "$DBNAME" || { say "loading the snapshot failed"; exit 1; }
    say "emptying the caches and the job queues"
    for r in redis-cache redis-queue; do $COMPOSE exec -T "$r" redis-cli FLUSHALL > /dev/null 2>&1; done
    # starting the stack runs frappe_docker's configurator again (it also runs when only one dependent service is started: run 48466337585),
    # which rewrites sites/apps.txt without the copied apps (paris_erp). Put them back exactly as scripts/demo_up.sh does after a restart and
    # restart the services; reset.sh holds the set-up lock meanwhile and verifies the guards before it says RESET OK.
    $COMPOSE start $WEB > /dev/null 2>&1
    for i in $(seq 1 30); do st=$(docker inspect -f '{{.State.Status}}' frappe_docker-configurator-1 2>/dev/null); [ "$st" = exited ] && break; sleep 2; done
    bash scripts/apps_txt.sh --restart | tail -2
    # the restart above can still be in progress ("container is restarting", run 50378173047): wait up to 90 s for the backend before reading apps.txt
    for _ in $(seq 1 45); do $COMPOSE exec -T backend true > /dev/null 2>&1 && break; sleep 2; done
    $COMPOSE exec -T backend grep -qx paris_erp sites/apps.txt || { say "paris_erp is not in apps.txt after the restore"; exit 1; }
    wait_erp 60 || { say "ERPNext does not answer after the restore"; exit 1; }
    $COMPOSE exec -T backend bench --site frontend clear-cache > /dev/null 2>&1
    say "database restored"
    ;;
  fingerprint) fingerprint ;;
  *) echo "usage: lab/snapshot.sh take|restore|fingerprint"; exit 2 ;;
esac
