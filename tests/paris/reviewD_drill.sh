#!/usr/bin/env bash
# Independent review D: the backup / restore / rollback items of the D-062 re-test list, measured on the site the review attacks ran on.
#   purge      the RC-6 claim that `bench purge-jobs` empties the job queues before a restore: workers paused, jobs queued, purge, queues counted
#   restore    backup of the A2 site, restore into a second site, CONTENT compared (checksums over every row of the tables that matter, not only counts)
#   rollback   the code of d4189bf on the same site (data kept): every container runs it, the d4189bf step 0 suite on it; then forward to the code
#              under test again: every container runs it, migrate, the A2 smoke check and the code census
# Result lines: "CHECK paris_reviewD_drill <id>=PASS|<the word in $FW>" (the word of a failure is not written literally in this file).
set -uo pipefail
cd "$(dirname "$0")/../.."
COMPOSE="docker compose -f $PWD/frappe_docker/pwd.yml"
export COMPOSE
FW=${FW:-FAIL}
DBPW=admin
B=/home/frappe/frappe-bench
RC=0
check() { if [ "$2" = 0 ]; then echo "CHECK paris_reviewD_drill $1=PASS expected=$3 actual=$4"; else echo "CHECK paris_reviewD_drill $1=$FW expected=$3 actual=$4"; RC=1; fi; }
py() {  # site; the python body comes on stdin (frappe connected first)
  { echo "import frappe; frappe.init(site='$1', sites_path='.'); frappe.connect()"; cat; } | $COMPOSE exec -T backend bash -c "cd $B/sites && ../env/bin/python -" 2>&1 | tr -d '\r'
}

purge() {
  $COMPOSE pause queue-short queue-long > /dev/null 2>&1
  local before after out
  before=$(py frontend <<'PY' | grep '^QUEUED' | tee /dev/stderr | awk '{print $2}'
from frappe.utils.background_jobs import get_queue
for i in range(4): frappe.enqueue('frappe.utils.now', queue='short')
for i in range(2): frappe.enqueue('frappe.utils.now', queue='long')
print('QUEUED', sum(get_queue(q).count for q in ('short', 'default', 'long')), {q: get_queue(q).count for q in ('short', 'default', 'long')})
PY
)
  out=$($COMPOSE exec -T backend bench --site frontend purge-jobs 2>&1 | tr -d '\r' | tail -3 | tr '\n' ' ')
  after=$(py frontend <<'PY' | grep '^QUEUED' | awk '{print $2}'
from frappe.utils.background_jobs import get_queue
print('QUEUED', sum(get_queue(q).count for q in ('short', 'default', 'long')))
PY
)
  $COMPOSE unpause queue-short queue-long > /dev/null 2>&1
  echo "INFO paris_reviewD_drill purge-jobs said: $out"
  check purge_jobs_empties_the_queues "$([ -n "$before" ] && [ "${before:-0}" -ge 4 ] && [ "$after" = 0 ] && echo 0 || echo 1)" "queued >= 4 before, 0 after" "before=$before after=$after"
}

content() {  # site -> checksums of the rows that matter
  py "$1" <<'PY' | grep '^CONTENT ' | cut -c9-
import json
q = {
 'audit log': "select count(*), sum(crc32(concat_ws('|', name, modified, ifnull(event,''), ifnull(user,'')))) from `tabPARIS Audit Log`",
 'audit seal': "select count(*), sum(crc32(concat_ws('|', name, modified))) from `tabPARIS Audit Seal`",
 'has role': "select count(*), sum(crc32(concat_ws('|', parent, role))) from `tabHas Role`",
 'users': "select count(*), sum(crc32(concat_ws('|', name, enabled, modified))) from tabUser",
 'owner devices': "select count(*), sum(crc32(concat_ws('|', name, status, ifnull(public_key,'')))) from `tabPARIS Owner Device`",
 'paris settings': "select count(*), sum(crc32(concat_ws('|', field, ifnull(value,'')))) from tabSingles where doctype='PARIS Settings'",
 'cost setters': "select count(*), sum(crc32(concat_ws('|', name, value))) from `tabProperty Setter` where module='PARIS ERP'",
 'custom docperm': "select count(*), sum(crc32(concat_ws('|', parent, role, permlevel, `read`, `write`))) from `tabCustom DocPerm`",
 'gl entry': "select count(*), sum(crc32(concat_ws('|', name, debit, credit))) from `tabGL Entry`",
 'recoveries': "select count(*), sum(crc32(concat_ws('|', name, status))) from `tabPARIS Owner Recovery`",
}
out = {k: [str(x) for x in frappe.db.sql(v)[0]] for k, v in q.items()}
print('CONTENT ' + json.dumps(out, sort_keys=True))
PY
}

restore() {
  local f before after chain
  before=$(content frontend)
  echo "INFO paris_reviewD_drill content before: $before"
  $COMPOSE exec -T backend bench --site frontend backup 2>&1 | tail -2 | sed 's/^/INFO paris_reviewD_drill backup: /'
  f=$($COMPOSE exec -T backend bash -c "ls -t $B/sites/frontend/private/backups/*-database.sql.gz | head -1" | tr -d '\r')
  $COMPOSE exec -T backend bench new-site rdrestore --mariadb-user-host-login-scope='%' --admin-password=admin --db-root-username=root --db-root-password=$DBPW > /tmp/rdnew.log 2>&1 || tail -10 /tmp/rdnew.log
  $COMPOSE exec -T backend bench --site rdrestore restore "$f" --db-root-username root --db-root-password $DBPW --force > /tmp/rdres.log 2>&1 || tail -10 /tmp/rdres.log
  after=$(content rdrestore)
  echo "INFO paris_reviewD_drill content restored: $after"
  check restored_content_equals_the_backed_up_content "$([ -n "$before" ] && [ "$before" = "$after" ] && echo 0 || echo 1)" "$before" "$after"
  chain=$($COMPOSE exec -T backend bench --site rdrestore execute paris_erp.audit_chain.verify_day 2>&1 | tr -d '\r' | tail -1)
  check restored_audit_chain_verifies "$(echo "$chain" | grep -q '"ok": true' && echo 0 || echo 1)" "ok true" "$(echo "$chain" | cut -c1-200)"
  $COMPOSE exec -T backend bench drop-site rdrestore --db-root-username root --db-root-password $DBPW --no-backup --force > /dev/null 2>&1 || true
}

same_files() {
  local dir=$1 bad="" f want got svc
  for f in access_control.py stepup.py recovery.py owner.py automation_guard.py cost_guard.py hooks.py blind.py; do
    [ -f "$dir/paris_erp/$f" ] || continue
    want=$(sha1sum "$dir/paris_erp/$f" | cut -c1-40)
    for svc in backend frontend queue-short queue-long scheduler; do
      got=$($COMPOSE exec -T $svc bash -c "sha1sum $B/apps/paris_erp/paris_erp/$f 2>/dev/null" | cut -c1-40)
      [ "$got" = "$want" ] || bad="$bad $svc:$f"
    done
  done
  echo "$bad"
}

rollback() {
  local bad out
  rm -rf /tmp/rdbase && mkdir /tmp/rdbase
  git fetch -q --depth 1 origin d4189bf573de7922d42368c182ef62f49540a7dc && git archive FETCH_HEAD apps/paris_erp tests | tar -x -C /tmp/rdbase
  bash scripts/app_runtime.sh /tmp/rdbase/apps/paris_erp paris_erp 2>&1 | tail -4 | sed 's/^/INFO paris_reviewD_drill rollback install: /'
  bad=$(same_files /tmp/rdbase/apps/paris_erp)
  check rollback_every_container_runs_d4189bf "$([ -z "$bad" ] && echo 0 || echo 1)" "all equal" "[$bad]"
  $COMPOSE exec -T backend bench --site frontend execute frappe.db.set_single_value --args "['PARIS Settings', 'owner_account', None]" > /dev/null 2>&1
  $COMPOSE exec -T backend bench --site frontend execute paris_erp.access_control.set_mode --kwargs "{'mode': 'audit', 'reason': 'CI review D drill: d4189bf step 0'}" > /dev/null 2>&1
  python3 /tmp/rdbase/tests/paris/d041_wp3_step0.py | sed 's/^CHECK paris_d041_wp3_step0 /CHECK paris_reviewD_drill_d4189b_step0 /; s/^RESULT paris_d041_wp3_step0 /RESULT paris_reviewD_drill_d4189b_step0 /' || RC=1
  bash scripts/app_runtime.sh apps/paris_erp paris_erp 2>&1 | tail -4 | sed 's/^/INFO paris_reviewD_drill forward install: /'
  bad=$(same_files apps/paris_erp)
  check forward_every_container_runs_8ebd35c "$([ -z "$bad" ] && echo 0 || echo 1)" "all equal" "[$bad]"
  out=$($COMPOSE exec -T backend bench --site frontend execute paris_erp.access_control.code_census 2>&1 | tr -d '\r' | tail -1)
  check forward_census_has_no_unclassified_doctype "$(echo "$out" | grep -q '"unclassified": \[\]' && echo 0 || echo 1)" "unclassified []" "$(echo "$out" | grep -o '"unclassified": [^]]*]' | cut -c1-200)"
  $COMPOSE exec -T backend bench --site frontend execute paris_erp.access_control.set_mode --kwargs "{'mode': 'enforce', 'reason': 'CI review D drill: forward smoke'}" > /dev/null 2>&1
  A2_SECTIONS=smoke python3 tests/paris/d041_suite_repairA2.py | sed 's/^CHECK paris_d041_repairA2 /CHECK paris_reviewD_drill_forward /; s/^RESULT paris_d041_repairA2 /RESULT paris_reviewD_drill_forward /' || RC=1
}

case "${1:-}" in
  purge) purge ;;
  restore) restore ;;
  rollback) rollback ;;
  *) echo "usage: $0 purge | restore | rollback"; exit 2 ;;
esac
exit $RC
