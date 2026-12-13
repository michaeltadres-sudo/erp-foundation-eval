"""Build one text file for an outside second-opinion reviewer (e.g. Gemini) of one feature branch.
Usage: python3 agent/review_pack.py <TASK_ID> <out.txt>   (run inside a clone with origin fetched; needs gh for CI results)
Sections: 1 spec (task text) + owner decisions it cites; 2 rules summary; 3 full diff (apps + tests) vs its base;
4 test evidence (CHECK lines of the latest paris-features run); 5 focus questions."""
import json, re, subprocess, sys
tid, out = sys.argv[1], sys.argv[2]
sh = lambda *a: subprocess.run(a, capture_output=True, text=True).stdout
q = json.load(open("agent/queue.json")); t = next(x for x in q["tasks"] if x["id"] == tid)
br, base = t["branch"], t["base"]
sh("git", "fetch", "-q", "origin", f"+refs/heads/{br}:refs/remotes/origin/{br}", f"+refs/heads/{base}:refs/remotes/origin/{base}")
plan = open("docs/PARIS_MASTER_PLAN.md").read()
ids = sorted(set(re.findall(r"D-\d{3}", t["task"])) | {"D-072", "D-093"})
rows = [r for r in plan.splitlines() if any(r.startswith(f"| {i} |") for i in ids)]
diff = sh("git", "diff", f"origin/{base}...origin/{br}", "--", "apps", "tests", "docs/features")
stat = sh("git", "diff", "--stat", f"origin/{base}...origin/{br}", "--", "apps", "tests")
rid = sh("gh", "run", "list", "-w", "paris-features.yml", "-b", br, "-L", "1", "--json", "databaseId,conclusion,headSha", "--jq", '.[0]|"\\(.databaseId) \\(.conclusion) \\(.headSha)"').strip()
log = sh("gh", "run", "view", rid.split()[0], "--log") if rid else ""
checks = [re.sub(r"^.*?(CHECK )", r"\1", l) for l in log.splitlines() if "CHECK " in l and "echo" not in l]
with open(out, "w") as f:
    f.write(f"REVIEW PACK — {tid} — branch {br} (base {base})\nRepository: https://github.com/michaeltadres-sudo/erp-foundation-eval (PARIS ERP on ERPNext 16.60.0 / Frappe 16.60.2; custom app apps/paris_erp only; TEST data only)\n\n")
    f.write("== 1. WHAT THIS FEATURE MUST DO (task specification) ==\n" + t["task"] + "\n\n")
    f.write("== 2. OWNER DECISIONS THAT APPLY (from docs/PARIS_MASTER_PLAN.md) ==\n" + "\n".join(rows) + "\n\n")
    f.write("General rules: all permissions are enforced on the server (hiding a button is not a permission); branch managers see only their branch; the owner decides each permission per person (D-097); cost/profit is closed to managers unless granted; any security, permission, data-leak or money/stock correctness defect = FAIL (D-093); every new finding must be proven by a real test before it is accepted.\n\n")
    f.write(f"== 3. TEST EVIDENCE (latest paris-features run: {rid or 'none found'}) ==\n" + ("\n".join(checks) or "no CHECK lines found") + "\n\n")
    f.write("== 4. FOCUS QUESTIONS FOR THE REVIEWER ==\n"
            "a) Accounting: does every money movement post balanced entries to the right accounts, and do cancel/return/amend reverse them exactly?\n"
            "b) Permissions/API: can any role reach data or actions outside its branch or role through REST, list views, reports, print, search or direct method calls?\n"
            "c) Edge cases: partial payments, returns, cancellations, rounding, concurrency (two users at once), offline/resend duplicates.\n"
            "d) Which existing test is weak or missing? Name the attack you would add.\n"
            "Answer with: each issue + file + line + severity (FAIL / minor) + the exact test that would prove it; then a verdict.\n\n")
    f.write("== 5. CHANGED FILES ==\n" + stat + "\n== 6. FULL DIFF (apps + tests) ==\n" + diff)
print(out, len(open(out).read()), "chars")
