#!/usr/bin/env bash
# Shared helpers for the integration-CI scripts (CI-1, docs/PARIS_CI_RELEASE_DESIGN.md section 4/5). Source it; do not run it.
# A CHECK line is printed only by a check that ran; the failing word comes from FW (TI-1 convention of the other workflows).
FW=FAIL
COMPOSE="docker compose -f frappe_docker/pwd.yml"
B=/home/frappe/frappe-bench
SITE=frontend
REL=${REL_DIR:-/tmp/release}          # evidence folder (uploaded as an artifact by the workflow)
mkdir -p "$REL/logs"

# check <name> <PASS|FAIL|NOT TESTED> <expected> <actual>   (status FAIL is passed as "$FW")
check() { echo "CHECK paris_release $1=$2 expected=$3 actual=$4"; printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >> "$REL/checks.tsv"; }
info()  { echo "INFO paris_release $*"; }
ok_or_fail() { [ "$1" = 0 ] && echo PASS || echo "$FW"; }      # exit code -> status word

wait_ping() { local i; for i in $(seq 1 "${1:-60}"); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && return 0; sleep 5; done; return 1; }
bx() { $COMPOSE exec -T backend bench --site $SITE "$@"; }          # bench against the test site
dbroot_password() { grep -oE 'db-root-password=[^ ;]+' frappe_docker/pwd.yml | head -1 | cut -d= -f2; }
