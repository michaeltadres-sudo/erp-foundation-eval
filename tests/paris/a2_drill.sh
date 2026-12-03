#!/usr/bin/env bash
# D-057 condition (9): backup, restore and rollback drill of repair round A2, run by .github/workflows/paris-audit.yml (input a2_drill, default yes).
#   backup_and_restore         on the A2 rollback point d4189bf (installed first by the workflow), BEFORE the code under test is installed: bench backup, a second site
#                              restored from that backup, the two compared (row counts of the money / access / audit tables, the PARIS Settings rows, the audit chain).
#   rollback_restore_forward   after every suite: (1) the code of d4189bf goes back on the same site (data kept) and the d4189bf repair round A suite runs (its own
#                              expectations); (2) the pre-A2 backup is restored over the site and compared with the numbers taken at backup time, and the d4189bf step 0
#                              (recovery paths) runs on it; (3) the code under test goes forward again on the restored site (migrate) and the A2 smoke section, then the proof / token / cost / recovery / passkey / binding sections run.
# Every result line is "CHECK paris_a2_drill <id>=PASS|<the word in $FW>"; the word of a failure is never written literally in this file (the workflow sets FW).
set -uo pipefail
cd "$(dirname "$0")/../.."
COMPOSE="docker compose -f $PWD/frappe_docker/pwd.yml"
export COMPOSE                    # the suites of the base commit run from their own folder: they find the containers through this (d041_fixtures.compose)
FW=${FW:-FAIL}
DBPW=admin                       # the CI MariaDB root password of the pinned frappe_docker pwd.yml (test only)
B=/home/frappe/frappe-bench
KEEP=$B/a2-pre-backup.sql.gz      # inside the backend container (the container file system survives "compose restart")
BASE_DIR=/tmp/a2base              # git archive of d4189bf (apps + tests), made by the workflow's first drill step
RC=0

bx() { $COMPOSE exec -T backend bench --site "${SITE:-frontend}" execute "$@" 2>&1 | tr -d '\r' | tail -1; }
check() {  # id, ok(0/1), expected, actual
  if [ "$2" = 0 ]; then echo "CHECK paris_a2_drill $1=PASS expected=$3 actual=$4"; else echo "CHECK paris_a2_drill $1=$FW expected=$3 actual=$4"; RC=1; fi
}
fingerprint() {  # site -> one line: counts of the tables that matter and the PARIS Settings rows
  local s=$1 out=""
  for dt in "User" "Has Role" "Item" "Customer" "Sales Invoice" "POS Profile" "PARIS Audit Log" "PARIS Audit Seal" "PARIS Owner Device" "Journal Entry" "GL Entry"; do
    out="$out $dt=$(SITE=$s bx frappe.db.count --args "['$dt']")"
  done
  out="$out mode=$(SITE=$s bx frappe.db.sql --args "[\"select value from tabSingles where doctype='PARIS Settings' and field='access_guard_mode'\"]")"
  out="$out owner=$(SITE=$s bx frappe.db.sql --args "[\"select ifnull(value,'') from tabSingles where doctype='PARIS Settings' and field='owner_account'\"]")"
  echo "$out"
}

backup_and_restore() {
  local f before after ok
  before=$(fingerprint frontend)
  echo "INFO paris_a2_drill site before the backup:$before"
  echo "$before" > /tmp/a2pre.fingerprint
  $COMPOSE exec -T backend bench --site frontend backup 2>&1 | tail -4 | sed 's/^/INFO paris_a2_drill backup: /'
  f=$($COMPOSE exec -T backend bash -c "ls -t $B/sites/frontend/private/backups/*-database.sql.gz | head -1" | tr -d '\r')
  $COMPOSE exec -T backend bash -c "cp '$f' $KEEP && sha256sum $KEEP" | tr -d '\r' | sed 's/^/INFO paris_a2_drill kept backup: /'
  check backup_file_exists "$([ -n "$f" ] && $COMPOSE exec -T backend test -s $KEEP && echo 0 || echo 1)" "a database backup file" "$f"
  $COMPOSE exec -T backend bench new-site restoretest --mariadb-user-host-login-scope='%' --admin-password=admin --db-root-username=root --db-root-password=$DBPW > /tmp/a2newsite.log 2>&1 \
    || { tail -15 /tmp/a2newsite.log; }
  $COMPOSE exec -T backend bench --site restoretest restore $KEEP --db-root-username root --db-root-password $DBPW --force > /tmp/a2restore.log 2>&1 || tail -20 /tmp/a2restore.log
  tail -3 /tmp/a2restore.log | sed 's/^/INFO paris_a2_drill restore: /'
  $COMPOSE exec -T backend bench --site restoretest migrate > /tmp/a2rmig.log 2>&1 || tail -10 /tmp/a2rmig.log
  after=$(fingerprint restoretest)
  echo "INFO paris_a2_drill restored site:$after"
  ok=1; [ "$before" = "$after" ] && ok=0
  check restored_site_equals_the_backed_up_site "$ok" "$before" "$after"
  apps=$($COMPOSE exec -T backend bench --site restoretest list-apps 2>&1 | tr -d '\r' | tr '\n' ' ')
  check restored_site_has_paris_erp "$(echo "$apps" | grep -q paris_erp && echo 0 || echo 1)" "paris_erp listed" "$apps"
  local chain
  chain=$(SITE=restoretest bx paris_erp.audit_chain.verify_day)
  check restored_site_audit_chain_verifies "$(echo "$chain" | grep -q '"ok": true' && echo 0 || echo 1)" "ok true" "$(echo "$chain" | cut -c1-300)"
  $COMPOSE exec -T backend bench drop-site restoretest --db-root-username root --db-root-password $DBPW --no-backup --force > /dev/null 2>&1 || true
  return $RC
}

same_files() {  # dir of the expected app: every container runs those files
  local dir=$1 bad="" f want got svc
  for f in access_control.py stepup.py owner.py limits.py audit_log.py branch.py hooks.py blind.py; do
    [ -f "$dir/paris_erp/$f" ] || continue
    want=$(sha1sum "$dir/paris_erp/$f" | cut -c1-40)
    for svc in backend frontend queue-short queue-long scheduler; do
      got=$($COMPOSE exec -T $svc bash -c "sha1sum $B/apps/paris_erp/paris_erp/$f" | cut -c1-40)
      [ "$got" = "$want" ] || bad="$bad $svc:$f"
    done
  done
  echo "$bad"
}

rollback_restore_forward() {
  local bad out rc_suite after
  [ -d "$BASE_DIR/apps/paris_erp" ] || { check base_code_present 1 "$BASE_DIR" "missing"; return 1; }
  echo "INFO paris_a2_drill before the rollback: devices $(bx frappe.db.count --args "['PARIS Owner Device']"), audit rows $(bx frappe.db.count --args "['PARIS Audit Log']")"
  # (1) rollback to d4189bf, data kept
  bash scripts/app_runtime.sh "$BASE_DIR/apps/paris_erp" paris_erp 2>&1 | tail -6 | sed 's/^/INFO paris_a2_drill rollback install: /'
  bad=$(same_files "$BASE_DIR/apps/paris_erp")
  check rollback_every_container_runs_the_d4189bf_files "$([ -z "$bad" ] && echo 0 || echo 1)" "all equal" "[$bad]"
  echo "INFO paris_a2_drill rollback leftovers: devices $(bx frappe.db.count --args "['PARIS Owner Device']"), A2 cost property setters $(bx frappe.db.sql --args "[\"select count(*) from \`tabProperty Setter\` where property='permlevel' and value='2' and module='PARIS ERP'\"]")"
  # documented rollback step (docs/PARIS_WP3_ROLLBACK.md 3.3): the old code cannot read proofs of the new format: revoke the devices of the A2 period first
  bx paris_erp.stepup.revoke_all_devices --kwargs "{'reason': 'CI A2 drill: rollback to d4189bf, devices of the A2 period revoked'}" | cut -c1-200 | sed 's/^/INFO paris_a2_drill revoke: /'
  $COMPOSE exec -T backend bench --site frontend execute frappe.installer.update_site_config --args "['paris_stepup_window', 300]" > /dev/null 2>&1
  # the byte-identical PoC leaves its TEST owner designated: the d4189bf suite designates its own, so the designation is cleared first (bench, logged as a bench write)
  echo "INFO paris_a2_drill designated owner before the d4189bf suite: $(bx frappe.db.get_single_value --args "['PARIS Settings', 'owner_account']") (cleared)"
  bx frappe.db.set_single_value --args "['PARIS Settings', 'owner_account', None]" > /dev/null
  bx paris_erp.access_control.set_mode --kwargs "{'mode': 'enforce', 'reason': 'CI A2 drill: the d4189bf repair round A suite after the rollback'}" > /dev/null
  rc_suite=0
  RA_SECTIONS="ra134,ra2,ra9,ra12,ra13,browser,ra7,ra8,ra6,ra5,cap,ra10,ra11" python3 "$BASE_DIR/tests/paris/d041_suite_repairA.py" | sed 's/^CHECK paris_d041_repairA /CHECK paris_a2_drill_rollback_repairA /; s/^RESULT paris_d041_repairA /RESULT paris_a2_drill_rollback_repairA /' || rc_suite=1
  [ "$rc_suite" = 0 ] || RC=1
  # (2) the pre-A2 backup restored over the site (with the d4189bf code that made it)
  # review C RC-6: the d4189bf ra5 / browser sections enqueue owner jobs; a job still queued would run AFTER the restore and write a row into the restored
  # site. The queues are emptied first (and the workers are given time to finish what they run).
  $COMPOSE exec -T backend bench --site frontend purge-jobs > /dev/null 2>&1 || true
  sleep 20
  $COMPOSE exec -T backend bench --site frontend restore $KEEP --db-root-username root --db-root-password $DBPW --force > /tmp/a2restore2.log 2>&1 || tail -20 /tmp/a2restore2.log
  $COMPOSE exec -T backend bench --site frontend migrate > /tmp/a2mig2.log 2>&1 || tail -10 /tmp/a2mig2.log
  $COMPOSE exec -T backend bench --site frontend clear-cache > /dev/null 2>&1
  $COMPOSE restart backend queue-short queue-long scheduler > /dev/null 2>&1
  for i in $(seq 1 60); do curl -s -m 5 http://localhost:8080/api/method/ping | grep -q pong && break; sleep 5; done
  after=$(fingerprint frontend)
  check restore_over_the_site_gives_back_the_pre_A2_state "$([ "$after" = "$(cat /tmp/a2pre.fingerprint)" ] && echo 0 || echo 1)" "$(cat /tmp/a2pre.fingerprint)" "$after"
  rc_suite=0
  python3 "$BASE_DIR/tests/paris/d041_wp3_step0.py" | sed 's/^CHECK paris_d041_wp3_step0 /CHECK paris_a2_drill_restored_step0 /; s/^RESULT paris_d041_wp3_step0 /RESULT paris_a2_drill_restored_step0 /' || rc_suite=1
  [ "$rc_suite" = 0 ] || RC=1
  # (3) forward again: the code under test on the restored site
  bash scripts/app_runtime.sh apps/paris_erp paris_erp 2>&1 | tail -6 | sed 's/^/INFO paris_a2_drill forward install: /'
  bad=$(same_files apps/paris_erp)
  check forward_again_every_container_runs_the_code_under_test "$([ -z "$bad" ] && echo 0 || echo 1)" "all equal" "[$bad]"
  bx paris_erp.access_control.set_mode --kwargs "{'mode': 'enforce', 'reason': 'CI A2 drill: forward again'}" > /dev/null
  rc_suite=0
  A2_SECTIONS=smoke python3 tests/paris/d041_suite_repairA2.py | sed 's/^CHECK paris_d041_repairA2 /CHECK paris_a2_drill_forward /; s/^RESULT paris_d041_repairA2 /RESULT paris_a2_drill_forward /' || rc_suite=1
  # review C RC-6: forward again runs more than the smoke check: proofs, tokens, cost, recovery, passkey, binding, the new review C sections
  A2_SECTIONS=proof,nf4,ra15,recovery,passkey,binding,enrol,cost2 python3 tests/paris/d041_suite_repairA2.py | sed 's/^CHECK paris_d041_repairA2 /CHECK paris_a2_drill_forward_full /; s/^RESULT paris_d041_repairA2 /RESULT paris_a2_drill_forward_full /' || rc_suite=1
  [ "$rc_suite" = 0 ] || RC=1
  return $RC
}

case "${1:-}" in
  backup_and_restore) backup_and_restore ;;
  rollback_restore_forward) rollback_restore_forward ;;
  *) echo "usage: $0 backup_and_restore | rollback_restore_forward"; exit 2 ;;
esac
exit $RC
