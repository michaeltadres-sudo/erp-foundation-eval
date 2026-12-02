#!/usr/bin/env bash
# Upgrade test and rollback test of the integration CI (design section 5). Run from the repository root; one phase per call so that every phase is a
# visible step in the workflow and a later phase can still run after an earlier one failed.
#   PREV / TARGET   full commit ids (env)
#   extract         app code and tests of both commits into /tmp/code/<prev|target> and /tmp/tests/<prev|target>; the dataset is generated per commit
#   prepare         start from the PREVIOUS code: stack, setup wizard, paris_erp (previous), site config, enforcement on, synthetic dataset, extra
#                   transactions, probe "pre", `bench backup --with-files`
#   upgrade         switch the code to the TARGET, `bench migrate`, restart, probe "post", patches applied once, a second migrate changes nothing
#   smoke <prev|target> <label>   the smoke suite: audit core (audit_pos.py) and the cashier API (pos_api_test.py) with the tests of that commit
#   rollback        previous code back, restore the backup taken by `prepare`, probe "restored", equal to "pre"; the caller runs the smoke suite next
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
export COMPOSE
: "${PREV:?PREV}" "${TARGET:?TARGET}"
CODE=/tmp/code; TESTS=/tmp/tests; LOGS=$REL/logs
mkdir -p "$LOGS"
sha_of() { [ "$1" = prev ] && echo "$PREV" || echo "$TARGET"; }

restart_all() {
  $COMPOSE restart backend frontend websocket queue-short queue-long scheduler > /dev/null 2>&1
  wait_ping 60 || { info "the site did not answer after the restart"; return 1; }
}
set_mode_enforce() {
  bx execute paris_erp.access_control.set_mode --kwargs "{'mode': 'enforce', 'reason': 'integration CI: enforcement on for the suites'}" 2>&1 | tail -1
}

phase_extract() {
  rm -rf $CODE $TESTS; mkdir -p $CODE $TESTS
  for label in prev target; do
    sha=$(sha_of $label)
    mkdir -p $CODE/$label $TESTS/$label
    git archive "$sha" apps/paris_erp | tar -x -C $CODE/$label || exit 1
    git archive "$sha" tests data | tar -x -C $TESTS/$label || exit 1
    (cd $TESTS/$label && python3 data/generate.py > /dev/null && mkdir -p evidence) || { echo "dataset generation failed for $label"; exit 1; }
    info "$label = $sha: app $(du -sk $CODE/$label/apps/paris_erp | cut -f1) KB, tests $(ls $TESTS/$label/tests/paris | wc -l) files in tests/paris"
  done
  cp $CODE/prev/apps/paris_erp/paris_erp/patches.txt "$REL/patches_prev.txt"
  cp $CODE/target/apps/paris_erp/paris_erp/patches.txt "$REL/patches_target.txt"
}

phase_prepare() {
  bash scripts/release/stack_up.sh || exit 1
  scripts/erpnext_setup.sh > "$LOGS/erpnext_setup.log" 2>&1 || { tail -5 "$LOGS/erpnext_setup.log"; echo "setup wizard failed"; exit 1; }
  bash scripts/app_runtime.sh $CODE/prev/apps/paris_erp paris_erp 2>&1 | tee "$LOGS/install_previous.log" | tail -12
  [ "${PIPESTATUS[0]}" = 0 ] || { echo "installing the previous app failed"; exit 1; }
  bx set-config --parse throttle_user_limit 2000 | tail -1
  cid=$($COMPOSE ps -q backend | head -1)
  net=$(docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$cid" | awk '{print $1}')
  gw=$(docker network inspect "$net" -f '{{(index .IPAM.Config 0).Gateway}}')
  bx set-config admin_login_ips "$gw" | tail -1
  info "site config admin_login_ips = $gw (CI only)"
  info "enforce mode: $(set_mode_enforce)"
  pip install -q requests 2>/dev/null || true
  (cd $TESTS/prev && python3 tests/erpnext_load.py) 2>&1 | tee "$LOGS/dataset_load.log" | grep -E "^(CHECK|RESULT|FAILED)" | tail -15
  [ "${PIPESTATUS[0]}" = 0 ] || { echo "dataset load failed"; exit 1; }
  python3 scripts/release/populate_site.py $TESTS/prev/tests 2>&1 | tee "$LOGS/populate.log" | grep '^INFO' | tail -12
  # no scheduler or worker may touch the data between the probe and the backup
  bash scripts/release/take_probe.sh pre || exit 1
  bx backup --with-files 2>&1 | tee "$LOGS/backup.log" | tail -8
  db=$($COMPOSE exec -T backend bash -c "ls -t $B/sites/$SITE/private/backups/*-database.sql.gz | head -1" | tr -d '\r')
  [ -n "$db" ] || { echo "no backup file found"; exit 1; }
  base=${db%-database.sql.gz}
  pub=$($COMPOSE exec -T backend bash -c "ls $base-files.tar 2>/dev/null || true" | tr -d '\r')
  priv=$($COMPOSE exec -T backend bash -c "ls $base-private-files.tar 2>/dev/null || true" | tr -d '\r')
  sum=$($COMPOSE exec -T backend bash -c "sha256sum $db | cut -c1-64; stat -c %s $db" | tr -d '\r' | tr '\n' ' ')
  printf '%s\n%s\n%s\n' "$db" "$pub" "$priv" > "$REL/backup_paths.txt"
  info "backup: $db public=${pub:-none} private=${priv:-none} sha256/size: $sum"
  echo "$sum" > "$REL/backup_sha256.txt"
  check backup_taken_before_the_upgrade "$([ -n "$db" ] && echo PASS || echo "$FW")" "bench backup --with-files wrote a database dump" "$db ($sum)"
}

phase_upgrade() {
  # the services still run the previous code in memory while the files change: the migrate below is run by the new code, then everything restarts
  bash scripts/release/switch_app.sh $CODE/target/apps/paris_erp 2>&1 | tee "$LOGS/switch_target.log" | tail -4
  [ "${PIPESTATUS[0]}" = 0 ] || { check upgrade_code_switched_to_the_target "$FW" "target code in every container" "copy failed"; exit 1; }
  rc=0; bx migrate > "$LOGS/migrate_1.log" 2>&1 || rc=$?
  tail -6 "$LOGS/migrate_1.log" | cut -c1-200
  tb=$(grep -c "Traceback" "$LOGS/migrate_1.log" || true)
  check upgrade_bench_migrate_exit_code "$(ok_or_fail $rc)" "0 and no traceback" "exit $rc, tracebacks $tb"
  [ "$rc" = 0 ] || { grep -n "Traceback" -A12 "$LOGS/migrate_1.log" | head -40; }
  restart_all; check upgrade_site_answers_after_the_restart "$(ok_or_fail $?)" "ping answers" "see log"
  bash scripts/app_runtime.sh --guards paris_erp 2>&1 | tee "$LOGS/guards_after_upgrade.log" | grep "^CHECK"
  n=$(grep -c '=FAIL' "$LOGS/guards_after_upgrade.log" || true)
  check upgrade_runtime_guards_after_the_upgrade "$([ "${n:-0}" = 0 ] && echo PASS || echo "$FW")" "app listed, importable in every container, apps.txt once" "$(grep -c '=PASS' "$LOGS/guards_after_upgrade.log") pass, $n failing"
  bash scripts/release/take_probe.sh post || exit 1
  rc=0; bx migrate > "$LOGS/migrate_2.log" 2>&1 || rc=$?
  check upgrade_second_migrate_exit_code "$(ok_or_fail $rc)" "0" "exit $rc"
  bash scripts/release/take_probe.sh post2 || exit 1
  python3 scripts/release/compare_probe.py "$REL/probe_pre.json" "$REL/probe_post.json" upgrade | tee "$LOGS/compare_upgrade.log"
  python3 scripts/release/patch_check.py "$REL/patches_prev.txt" "$REL/patches_target.txt" "$REL/probe_pre.json" "$REL/probe_post.json" "$REL/probe_post2.json" | tee "$LOGS/patch_check.log"
  # the versions that really ran
  info "installed apps after the upgrade: $(python3 -c "import json; print(json.load(open('$REL/probe_post.json'))['apps'])")"
  info "enforce mode after the upgrade: $(set_mode_enforce)"
}

phase_smoke() {
  label=${1:?prev|target}; name=${2:?label}
  sha=$(sha_of "$label")
  info "smoke suite $name: tests of $label ($sha), run from the repository root"
  for s in audit_pos pos_api_test; do
    rc=0
    python3 $TESTS/$label/tests/paris/$s.py > "$LOGS/smoke_${name}_$s.log" 2>&1 || rc=$?
    grep -E "^(RESULT|FAILED)" "$LOGS/smoke_${name}_$s.log" | cut -c1-400
    grep -E "^CHECK .*=FAIL" "$LOGS/smoke_${name}_$s.log" | cut -c1-700 | head -40 | sed 's/^/FAILING /'
    check "smoke_${name}_$s" "$(ok_or_fail $rc)" "RESULT with fail=0, exit 0" "exit $rc; $(grep '^RESULT' "$LOGS/smoke_${name}_$s.log" | tail -1)"
  done
}

phase_rollback() {
  db=$(sed -n 1p "$REL/backup_paths.txt"); pub=$(sed -n 2p "$REL/backup_paths.txt"); priv=$(sed -n 3p "$REL/backup_paths.txt")
  [ -n "$db" ] || { echo "no backup recorded by the prepare phase"; exit 1; }
  bash scripts/release/switch_app.sh $CODE/prev/apps/paris_erp 2>&1 | tee "$LOGS/switch_previous.log" | tail -4
  [ "${PIPESTATUS[0]}" = 0 ] || { check rollback_code_switched_to_the_previous "$FW" "previous code in every container" "copy failed"; exit 1; }
  root_pw=$(dbroot_password); root_pw=${root_pw:-admin}
  files=""; [ -n "$pub" ] && files="$files --with-public-files $pub"; [ -n "$priv" ] && files="$files --with-private-files $priv"
  rc=0; $COMPOSE exec -T backend bench --site $SITE restore "$db" $files --db-root-username root --db-root-password "$root_pw" --force > "$LOGS/restore.log" 2>&1 || rc=$?
  sed 's/'"$root_pw"'/***/g' "$LOGS/restore.log" | tail -8 | cut -c1-200
  check rollback_bench_restore_exit_code "$(ok_or_fail $rc)" "0" "exit $rc"
  bx clear-cache > /dev/null 2>&1 || true
  restart_all; check rollback_site_answers_after_the_restore "$(ok_or_fail $?)" "ping answers" "see log"
  bash scripts/app_runtime.sh --guards paris_erp 2>&1 | tee "$LOGS/guards_after_rollback.log" | grep "^CHECK"
  n=$(grep -c '=FAIL' "$LOGS/guards_after_rollback.log" || true)
  check rollback_runtime_guards_after_the_restore "$([ "${n:-0}" = 0 ] && echo PASS || echo "$FW")" "previous app listed, importable in every container, apps.txt once" "$(grep -c '=PASS' "$LOGS/guards_after_rollback.log") pass, $n failing"
  bash scripts/release/take_probe.sh restored || exit 1
  python3 scripts/release/compare_probe.py "$REL/probe_pre.json" "$REL/probe_restored.json" restore | tee "$LOGS/compare_restore.log"
  info "enforce mode after the restore: $(set_mode_enforce)"
}

phase=${1:?phase}; shift
"phase_$phase" "$@"
