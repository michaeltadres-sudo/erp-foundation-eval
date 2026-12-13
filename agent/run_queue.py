"""D-076 queue runner (GitHub Actions). Picks the first pending task, runs it with the Claude Agent SDK on the API key."""
import asyncio, datetime, json, os, subprocess, sys
Q = "agent/queue.json"; S = "agent/spend.json"
def sh(*a, cwd=None, check=True): return subprocess.run(a, cwd=cwd, check=check, text=True, capture_output=True)
def out(k, v):
    with open(os.environ["GITHUB_OUTPUT"], "a") as f: f.write(f"{k}={v}\n")
q = json.load(open(Q)); spend = json.load(open(S)) if os.path.exists(S) else {}
today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
if datetime.datetime.utcnow().strftime("%Y%m%d") > "20261222" and not q.get("extended"):
    print("STOP: D-076 window ended"); out("ran", "no"); sys.exit(0)
if spend.get(today, 0) >= q["daily_cap_usd"]:
    print(f"STOP: daily cap reached ({spend.get(today)} USD)"); out("ran", "no"); sys.exit(0)
if q.get("paused"):
    print("STOP: queue paused:", q["paused"]); out("ran", "no"); sys.exit(0)
if any(t["status"] == "blocked" for t in q["tasks"]):
    print("STOP: a task is blocked (failed twice); waiting for Michael/Claude"); out("ran", "no"); sys.exit(0)
done_ids = {t["id"] for t in q["tasks"] if t["status"] == "done"}
# D-094: a task with "after" waits until that task is done (Duet builds some features; the queue reviews them)
task = next((t for t in q["tasks"] if t["status"] == "pending" and t.get("after", t["id"]) in done_ids | {t["id"]}), None)
if not task: print("Queue empty"); out("ran", "no"); sys.exit(0)
br = task["branch"]
inserted = None
if task["id"].startswith("R"):
    import time
    for _ in range(15):  # D-092: wait up to 75 min for this branch's fast CI (paris-features, paris-erp, paris-pos-api); the 3 h paris-audit regression is not awaited (it runs before merge into paris-lab)
        r = sh("gh", "run", "list", "-b", br, "-L", "20", "--json", "status,workflowName", "--jq", '[.[]|select(.status!="completed" and .workflowName!="paris-audit")]|length', check=False)
        if r.stdout.strip() in ("0", ""): break
        print("waiting for CI on", br, flush=True); time.sleep(300)
assert br.startswith("paris-"), "test branches only"
# prepare work tree
if sh("git", "ls-remote", "--exit-code", "origin", br, check=False).returncode != 0:
    sh("git", "fetch", "origin", task["base"]); sh("git", "push", "origin", f"origin/{task['base']}:refs/heads/{br}")
sh("git", "fetch", "origin", br); sh("git", "worktree", "add", "work", f"origin/{br}"); sh("git", "checkout", "-B", br, cwd="work")
rules = (f"You are a PARIS ERP agent (decision D-076), task {task['id']}. Repository: ./ (branch {br}). Hard rules: commit and push ONLY to branch {br} "
         "(git push origin HEAD:" + br + "); never touch main or non-paris-* branches; no ERPNext core changes; fake data only; never print or write any secret "
         "or environment variable; never weaken an attack test (D-072); every old-test change records its reason; tests first; commit messages end with "
         "'Co-Authored-By: Claude <noreply@anthropic.com>'. You cannot edit .github/workflows (no permission): CI finds your tests by name instead (D-092): pure-Python tests in tests/paris/test_*.py run with pytest; tests that need a real site go in tests/paris/<taskid lower case>_runtime_attacks.py, are piped into `bench --site frontend console` (module level runs them), and print one line per check: CHECK <suite> <name>=PASS or =FAIL. The workflow paris-features runs both on every push; read its result with gh run list -b <branch>. Commit and push after every meaningful step (a later attempt continues from the branch). Before coding, read the newest owner decisions on main (git show origin/main:docs/PARIS_MASTER_PLAN.md, rows D-088 and later; D-097: every permission a feature checks is configurable per person by the owner) and follow them. Finish by updating docs/AGENT_STATUS.md on the branch (what is done, what is left).\nTASK:\n")
from claude_agent_sdk import query, ClaudeAgentOptions, ResultMessage, AssistantMessage, TextBlock
async def go():
    opts = ClaudeAgentOptions(model=task["model"], max_turns=task["max_turns"], allowed_tools=task.get("tools",["Bash","Read","Edit","Write","Glob","Grep"]),
                              permission_mode="bypassPermissions", cwd=os.path.abspath("work"))
    res = None
    try:
        async for m in query(prompt=rules + task["task"], options=opts):
            if isinstance(m, AssistantMessage):
                for b in m.content:
                    if isinstance(b, TextBlock): print("AGENT:", b.text[:1500], flush=True)
            elif isinstance(m, ResultMessage): res = m
    except Exception as e:  # e.g. max turns reached: record the attempt and its cost instead of crashing the chain
        print("AGENT RUN ENDED WITH ERROR:", str(e)[:300], flush=True)
    return res
res = asyncio.run(go())
cost = float(res.total_cost_usd or 0) if res else 0.0
ok = bool(res) and not res.is_error
print(f"RESULT task={task['id']} ok={ok} turns={getattr(res,'num_turns',None)} cost_usd={cost:.4f}")
task["attempts"] += 1; task["cost_usd"] = round(task["cost_usd"] + cost, 4)
task["status"] = "done" if ok else ("blocked" if task["attempts"] >= 2 else "pending")
task["last_run"] = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
spend[today] = round(spend.get(today, 0) + cost, 4); spend["total"] = round(spend.get("total", 0) + cost, 4)
# auto fix loop: a review that is not a clean PASS gets a fix task + a re-review (max 2 rounds)
if ok and task["id"].startswith("R"):
    import glob, re
    files = sorted(glob.glob("work/docs/reviews/*.md"), key=os.path.getmtime)
    verdict = ""
    if files:
        m = re.findall(r"(?i)verdict[^\n]*?(PASS WITH FIXES|FAIL|PASS)", open(files[-1], encoding="utf-8").read())
        verdict = m[-1].upper() if m else ""
    rounds = task.get("round", 0)
    # D-093: FAIL (any security, permission, data-leak or money/stock correctness defect) is fixed and re-reviewed at once (max 2 rounds);
    # PASS WITH FIXES (minor only) gets ONE fix task + a cheap re-check, queued at the end of the current phase instead of at once.
    deferred = verdict == "PASS WITH FIXES" and rounds == 0
    if verdict in ("FAIL", "PASS WITH FIXES") and rounds < 2:
        rel = files[-1].replace("work/", "")
        fix = {"id": f"X{task['id'][1:]}_{rounds+1}", "branch": br, "base": task["base"], "model": "claude-sonnet-5-5", "max_turns": 80, "phase": task.get("phase", 0),
               "ci": ["paris-erp.yml", "paris-pos-api.yml"], "status": "pending", "attempts": 0, "cost_usd": 0, "round": rounds + 1,
               "task": f"Fix every BLOCKER and MAJOR (and MINOR where cheap) in {rel} on this branch, tests first, never weaken a test. Update docs/AGENT_STATUS.md."}
        rev = dict(task, id=f"{task['id']}r{rounds+1}", status="pending", attempts=0, cost_usd=0, round=rounds + 1,
                   task=task["task"].replace(os.path.basename(rel), os.path.basename(rel).replace(".md", f"_r{rounds+1}.md")) + f" This is re-review round {rounds+1}: also confirm each finding of {rel} is fixed.")
        rev.pop("last_run", None)
        i = q["tasks"].index(task) + 1
        if deferred:
            ph = task.get("phase", 0)
            rev["model"] = "claude-sonnet-5-5"; fix["phase"] = rev["phase"] = ph
            i = next((k for k, t in enumerate(q["tasks"]) if k >= i and t.get("phase", 0) > ph and t["status"] == "pending"), len(q["tasks"]))
        q["tasks"][i:i] = [fix, rev]
        inserted = {"items": [fix, rev], "before": q["tasks"][i+2]["id"] if i + 2 < len(q["tasks"]) else None}
        print(f"review verdict {verdict}: added {fix['id']} and {rev['id']}")
json.dump(q, open(Q, "w"), ensure_ascii=False, indent=1); json.dump(spend, open(S, "w"), indent=1)
# the save step re-applies only this run's change onto the newest main, so edits made meanwhile are never lost (no rebase conflicts)
json.dump({"task": task, "inserted": inserted, "today": today, "cost": cost}, open("/tmp/queue_delta.json", "w"), ensure_ascii=False)
out("ran", "yes"); out("branch", br); out("ci", ",".join(task["ci"]) if ok else "")
