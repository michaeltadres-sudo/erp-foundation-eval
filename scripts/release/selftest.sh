#!/usr/bin/env bash
# Offline self-test of the pure scripts (no Docker, no network): runs in the lint job and by hand.
#   scripts/release/selftest.sh [commit]     commit defaults to HEAD; needs a full clone for patch_list
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
REL_DIR=${REL_DIR:-/tmp/release_selftest}; rm -rf "$REL_DIR"; mkdir -p "$REL_DIR"
C=${1:-HEAD}; T=$(git rev-parse "$C"); bad=0
t() { if [ "$2" = 0 ]; then echo "SELFTEST $1=PASS"; else echo "SELFTEST $1=$FW"; bad=1; fi; }
for f in scripts/release/*.sh; do bash -n "$f"; t "bash_syntax_$(basename "$f")" $?; done
for f in scripts/release/*.py; do python3 -m py_compile "$f"; t "python_syntax_$(basename "$f")" $?; done
tmp=$(mktemp -d); git archive "$T" apps/paris_erp | tar -x -C "$tmp"
python3 scripts/release/site_config_keys.py "$tmp/apps/paris_erp" > "$tmp/keys.json"; t site_config_keys_finds_admin_login_ips "$(python3 -c "import json,sys; sys.exit(0 if 'admin_login_ips' in json.load(open('$tmp/keys.json')) else 1)"; echo $?)"
python3 scripts/release/patch_list.py "$T" "$T" > "$tmp/patches.json"; t patch_list_runs "$?"
t patch_list_every_patch_has_its_introducing_commit "$(python3 -c "import json,sys; d=json.load(open('$tmp/patches.json')); sys.exit(0 if d and all((x['file_added'] or x['listed_in_patches_txt']) for x in d) else 1)"; echo $?)"
# probe comparison and patch check on synthetic probes
python3 - "$tmp" <<'PY'
import json, sys
d = sys.argv[1]
base = {"counts": {"Item": 3, "GL Entry": 9}, "checksums": {"Item": "1"}, "paris": {"PARIS Audit Row": 4}, "patches": {"paris_erp.patches.a": 1}, "settings": {"mode": "enforce", "hash": "x", "fields": 3}, "apps": {}}
json.dump(base, open(d + "/pre.json", "w"))
up = json.loads(json.dumps(base)); up["patches"]["paris_erp.patches.b"] = 1; up["paris"]["PARIS Audit Row"] = 6
json.dump(up, open(d + "/post.json", "w"))
broken = json.loads(json.dumps(base)); broken["counts"]["Item"] = 2
json.dump(broken, open(d + "/broken.json", "w"))
open(d + "/prev.txt", "w").write("[post_model_sync]\nparis_erp.patches.a\n")
open(d + "/tgt.txt", "w").write("[post_model_sync]\nparis_erp.patches.a\nparis_erp.patches.b  # new\n")
PY
python3 scripts/release/compare_probe.py "$tmp/pre.json" "$tmp/post.json" upgrade > /dev/null; t compare_upgrade_accepts_a_good_upgrade "$?"
python3 scripts/release/compare_probe.py "$tmp/pre.json" "$tmp/broken.json" upgrade > /dev/null; r=$?; t compare_upgrade_refuses_lost_rows "$([ $r = 1 ] && echo 0 || echo 1)"
python3 scripts/release/compare_probe.py "$tmp/pre.json" "$tmp/post.json" restore > /dev/null; r=$?; t compare_restore_refuses_a_site_that_is_not_the_backup "$([ $r = 1 ] && echo 0 || echo 1)"
python3 scripts/release/compare_probe.py "$tmp/pre.json" "$tmp/pre.json" restore > /dev/null; t compare_restore_accepts_the_same_site "$?"
python3 scripts/release/patch_check.py "$tmp/prev.txt" "$tmp/tgt.txt" "$tmp/pre.json" "$tmp/post.json" "$tmp/post.json" > /dev/null; t patch_check_accepts_a_good_upgrade "$?"
python3 scripts/release/patch_check.py "$tmp/prev.txt" "$tmp/tgt.txt" "$tmp/pre.json" "$tmp/pre.json" > /dev/null; r=$?; t patch_check_refuses_a_patch_that_did_not_run "$([ $r = 1 ] && echo 0 || echo 1)"
printf 'RESULT x pass=2 fail=1 not_tested=0 blocked=0\nFAILED: a\nCHECK x a=FAIL expected=1 actual=2\nCHECK x b=PASS expected=1 actual=1\n' > "$tmp/log.txt"
python3 scripts/release/collect_results.py "$tmp/log.txt" | python3 -c "import json,sys; d=list(json.load(sys.stdin).values())[0]; sys.exit(0 if d['checks']['FAIL']==1 and d['result'] else 1)"; t collect_results_reads_result_and_check_lines "$?"
rm -rf "$tmp"
echo "SELFTEST done: $([ $bad = 0 ] && echo all passed || echo "some $FW")"
exit $bad
