#!/usr/bin/env python3
"""patch_check.py <prev patches.txt> <target patches.txt> <probe_pre.json> <probe_post.json> [<probe_post2.json>]
Patch-once check of the upgrade (design section 5): after `bench migrate` every patch of the target has exactly one Patch Log row; every patch the target adds
was absent before and has one row now; a second migrate adds no row (idempotent)."""
import json
import sys

FW = "FAIL"


def listed(path):
    names = []
    for line in open(path, encoding="utf-8"):
        s = line.split("#", 1)[0].strip()
        if s and not s.startswith("["):
            names.append(s)
    return names


prev, tgt = listed(sys.argv[1]), listed(sys.argv[2])
pre, post = (json.load(open(p))["patches"] for p in sys.argv[3:5])
post2 = json.load(open(sys.argv[5]))["patches"] if len(sys.argv) > 5 else None
bad = 0


def check(name, ok, expected, actual):
    global bad
    bad += 0 if ok else 1
    print(f"CHECK paris_release {name}={'PASS' if ok else FW} expected={expected} actual={actual}")


new = [p for p in tgt if p not in prev]
dropped = [p for p in prev if p not in tgt]
print(f"INFO paris_release patches: previous {len(prev)}, target {len(tgt)}, added by the target {new}, removed by the target {dropped}")
check("patches_previous_each_recorded_once_before_the_upgrade", all(pre.get(p) == 1 for p in prev), "every previous patch has 1 Patch Log row", {p: pre.get(p) for p in prev if pre.get(p) != 1} or "all 1")
check("patches_new_ones_absent_before_the_upgrade", all(p not in pre for p in new), "no row for a patch the target adds", {p: pre.get(p) for p in new if p in pre} or "none")
check("patches_new_ones_applied_once_by_migrate", all(post.get(p) == 1 for p in new), "1 row for each added patch" if new else "no patch added", {p: post.get(p) for p in new} or "no patch added")
check("patches_every_target_patch_has_exactly_one_row_after_migrate", all(post.get(p) == 1 for p in tgt), "1 row for each patch of the target", {p: post.get(p) for p in tgt if post.get(p) != 1} or "all 1")
extra = sorted(p for p in post if p not in tgt)
print(f"INFO paris_release Patch Log rows for patches not in the target's patches.txt: {extra or 'none'}")
if post2 is not None:
    check("patches_second_migrate_runs_nothing_again", post2 == post, "Patch Log unchanged by a second migrate", "unchanged" if post2 == post else f"first {post} second {post2}")
sys.exit(1 if bad else 0)
