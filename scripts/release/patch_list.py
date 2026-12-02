#!/usr/bin/env python3
"""patch_list.py <commit> [<previous_commit>] -> JSON list on stdout: every patch in apps/paris_erp/paris_erp/patches.txt at <commit>, with the section
(pre_model_sync / post_model_sync), the commit that added the patch file, the commit that added its line to patches.txt (git log, first addition),
the first paris-build-<n> branch that contains it (null = in no build yet) and whether the previous commit already had it.
Run inside a full clone (fetch-depth 0). Read-only."""
import json
import re
import subprocess
import sys

PATCHES = "apps/paris_erp/paris_erp/patches.txt"


def git(*args, check=False):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(r.stderr)
    return r.stdout.strip()


def parse(text):
    section, out = None, []
    for line in text.splitlines():
        m = re.match(r"\s*\[(\w+)\]", line)
        if m:
            section = m.group(1)
            continue
        s = line.split("#", 1)[0].strip()
        if s:
            out.append((section, s))
    return out


def first_commit(args):
    lines = git("log", "--format=%H%x09%cI%x09%s", *args).splitlines()
    if not lines:
        return None
    h, d, s = lines[-1].split("\t", 2)          # git log is newest first: the last line is the oldest = the commit that added it
    return {"commit": h, "date": d, "subject": s}


def builds():
    refs = git("for-each-ref", "--format=%(refname)", "refs/remotes/origin/paris-build-*", "refs/heads/paris-build-*").splitlines()
    found = {}
    for r in refs:
        m = re.search(r"paris-build-(\d+)$", r)
        if m:
            found[int(m.group(1))] = r
    return dict(sorted(found.items()))


def main():
    commit = sys.argv[1]
    previous = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
    prev_names = {n for _, n in parse(git("show", f"{previous}:{PATCHES}"))} if previous else set()
    bl = builds()
    res = []
    for section, name in parse(git("show", f"{commit}:{PATCHES}", check=True)):
        path = "apps/paris_erp/" + name.replace(".", "/") + ".py"
        added = first_commit(["--diff-filter=A", commit, "--", path])
        listed = first_commit(["-S" + name, commit, "--", PATCHES])
        c = (added or listed or {}).get("commit")
        in_build = None
        if c:
            for n, ref in bl.items():
                if subprocess.run(["git", "merge-base", "--is-ancestor", c, ref]).returncode == 0:
                    in_build = n
                    break
        res.append({"patch": name, "section": section, "file": path, "file_added": added, "listed_in_patches_txt": listed,
                    "first_build": in_build, "in_previous_commit": (name in prev_names) if previous else None})
    print(json.dumps(res, indent=1))


main()
