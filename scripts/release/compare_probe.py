#!/usr/bin/env python3
"""compare_probe.py <before.json> <after.json> <upgrade|restore>
upgrade: every core row count equal (an upgrade loses no business data); PARIS tables only reported.
restore: core counts AND checksums equal AND the PARIS tables and Patch Log equal (the restored site is the backed-up site).
Prints CHECK lines (status word FAIL comes from the variable below, TI-1 convention); exit 1 if any failed."""
import json
import sys

FW = "FAIL"
a, b, mode = json.load(open(sys.argv[1])), json.load(open(sys.argv[2])), sys.argv[3]
bad = 0


def check(name, ok, expected, actual):
    global bad
    bad += 0 if ok else 1
    print(f"CHECK paris_release {name}={'PASS' if ok else FW} expected={expected} actual={actual}")


diff = {k: (a["counts"][k], b["counts"].get(k)) for k in a["counts"] if a["counts"][k] != b["counts"].get(k)}
check(f"{mode}_core_row_counts_unchanged", not diff, "every core table has the same row count", "differences " + json.dumps(diff) if diff else f"{len(a['counts'])} tables equal")
if mode == "restore":
    cd = {k: (a["checksums"][k], b["checksums"].get(k)) for k in a["checksums"] if a["checksums"][k] != b["checksums"].get(k)}
    check("restore_core_table_checksums_equal_to_the_backup", not cd, "CHECKSUM TABLE equal for " + ",".join(a["checksums"]), "differences " + json.dumps(cd) if cd else "equal")
    pd = {k: (a["paris"].get(k), b["paris"].get(k)) for k in set(a["paris"]) | set(b["paris"]) if a["paris"].get(k) != b["paris"].get(k)}
    check("restore_paris_tables_equal_to_the_backup", not pd, "same PARIS tables and row counts", "differences " + json.dumps(pd) if pd else f"{len(a['paris'])} tables equal")
    check("restore_patch_log_equal_to_the_backup", a["patches"] == b["patches"], "paris_erp Patch Log as at the backup", "equal" if a["patches"] == b["patches"] else f"before {a['patches']} after {b['patches']}")
    check("restore_paris_settings_equal_to_the_backup", a["settings"] == b["settings"], "mode and field hash as at the backup", f"before {a['settings']} after {b['settings']}")
else:
    pd = {k: (a["paris"].get(k), b["paris"].get(k)) for k in set(a["paris"]) | set(b["paris"]) if a["paris"].get(k) != b["paris"].get(k)}
    print("INFO paris_release PARIS tables changed by the upgrade (informational): " + (json.dumps(pd) if pd else "none"))
    check("upgrade_paris_settings_mode_kept", (a["settings"] or {}).get("mode") == (b["settings"] or {}).get("mode"), f"mode {(a['settings'] or {}).get('mode')}", f"mode {(b['settings'] or {}).get('mode')}")
sys.exit(1 if bad else 0)
