# Handover to Claude Duet (D-094, 11 Dec 2026)

Michael (owner of PARIS GROUP, Egypt; phone only; always answer him in Egyptian Arabic) asked Claude Duet to build part of
PARIS ERP with Duet's weekly promotional credit, in parallel with the GitHub Actions queue (D-077) that runs on the API key.

## What you build
Repository: https://github.com/michaeltadres-sudo/erp-foundation-eval (public, TEST ONLY).
Task list: `agent/queue.json` on `main`. Your tasks are the ones with `"status": "duet"`, in file order:
F7, F8, F10, F15, F11, F9, F13, F17 (phase 2: money and suppliers), then F18, F23, F14, F31, F30 (phase 3) — all done 12 Dec. SECOND BATCH (D-108, 12 Dec 14:20), in file order: F4, T3, F25, F12, F5, F37, F19, F22, F29, F35, F36 (phase 1), then F24, F26, F33, F27, F28, F21, F20, F16, F32, F34 (phase 4). The backup set B4/B5 stays with the queue.
Each task's `task` text is the full specification; `branch` is where you push; `base` is the branch to start it from
(`git push origin origin/<base>:refs/heads/<branch>` if the branch does not exist yet).

When you finish a task: set its status to `"done"` in `agent/queue.json` on `main` (pull --rebase first; change only that
line; the queue also writes this file). The queue then runs the independent review `R<id>` with another model on its own.
If that review fails, the queue adds and runs the fix itself; you do not review your own work.

## Hard rules (owner decisions; never weaken them)
- All custom code in `apps/paris_erp` only. No ERPNext/Frappe core changes. ERPNext 16.60.0 / Frappe 16.60.2.
- Push only to `paris-*` test branches (and `agent/queue.json` status lines on main). Never production, never the
  repositories or sites `paris-stores-test` or `Paris-stores`. Fake data only.
- Never print, copy or commit any secret or key. Do not touch `ANTHROPIC_API_KEY` or any GitHub secret.
- Tests first (failing tests, then code). Include attack tests on scope and permissions. Never weaken an existing
  attack test; any change to an old test records its reason (D-072).
- Tests are found by name (D-092): pure-Python tests in `tests/paris/test_*.py`; tests that need a real site in
  `tests/paris/<task id lower case>_runtime_attacks.py`, piped into `bench --site frontend console`, printing one line per
  check `CHECK <suite> <name>=PASS|FAIL`. The workflow `paris-features` runs both on every push to the branch; read it
  with `gh run list -b <branch>` and make it green. You cannot edit `.github/workflows`.
- No security decision on Michael's behalf. A new security issue is proven or disproven by a real test, then reported.
- No new costs, no real data, no legal decisions, nothing irreversible: those need Michael.
- WhatsApp messages are only queued (PARIS WhatsApp Message, pending); never sent.
- Finish each task by updating `docs/AGENT_STATUS.md` on the branch (done / left / not tested).

## Before asking Michael anything
Read the decision register first: many questions are already answered (permission matrix PERM-1 with 11 capabilities and 22 owner questions, discount caps D-027 B, stock keeper D-075, BELLA separate D-081, cashier screen D-090/D-091, his answers to you D-095). Ask only what is truly open, and add every new answer he gives you as a new D-row numbered max(existing D numbers)+1, checked on a fresh pull right before you push (Claude and the queue also add rows), in `docs/PARIS_MASTER_PLAN.md` on main (pull --rebase, add one row, push), so the queue and Claude follow the same decisions.

## Context to read first
`docs/PARIS_MASTER_PLAN.md` (decision register, especially D-072, D-075, D-079–D-093) and `docs/PARIS_PERMISSION_MATRIX.md`
on `paris-audit` for the permission model.

## Reporting to Michael
Short Egyptian Arabic, phone-friendly, honest pros and cons, full clickable https links. Tell him when each feature is
done and what is waiting for review. Spend only this week's promotional credit; if it runs out, stop and tell him.

## Third batch (13 Dec 2026, D-111): independent reviews of work you did NOT build
The API credit of the GitHub queue is used up. Review these two items, which the queue's agents built (not you), so the review is independent: RB4 (live replica and switch-over on paris-f-backup; task text in agent/queue.json) and then B5 (the whole data-protection review required by D-106). Do not change code in a review; write the review file the task names, set the status to done. Do NOT review features you built yourself (F4–F37 set): those wait for Claude or the queue.

## Fourth batch (13 Dec 2026): prove or disprove outside review claims
V25 (status duet): Gemini's second-opinion review of F25 cash handover says FAIL. Prove or disprove each claim with real runtime/HTTP checks as the task text says, fix code only where a check fails, record PROVEN/DISPROVEN per claim. This comes BEFORE RB4/B5.
Also V4 and V12 (Gemini notes on F4 stocktake and F12 expenses, all minor): same method, after V25.
Also V29 (Gemini notes on F29 approvals inbox; claim 1 is a possible security defect): right after V25.

## Fifth batch (D-112): pre-pilot hardening H1–H4 (after V25, V29, V4, V12; before RB4/B5)

## Sixth batch (16 Dec 2026): B6 = group A fixes from RB5 (data protection) before any production rehearsal. Claude reviews it.

Also F37b (D-120: discount caps for back-office/wholesale invoices + RF37 m1), after B6.

Also X25 (D-121: book cash-handover differences on the sender), after F37b.

Also T29 (RF29 t1: four-eyes through the approvals inbox, test first).

Also T5 (RF5 t1: salesperson locked after submit, test first).

Also T23 and INT-H2 (paris-lab integration findings, see agent/queue.json).

X28 (PROVEN money defect of the merge: campaign code discount dropped by F37's plan) - first priority.

BASE-REG: the base full regression is red since 10 Dec (18 security-review checks); prove each real or not (high priority).

## Seventh batch (17 Dec 2026, D-123)
H2-HARD (small hardening from Claude's review RINT_17DEC), then PAI-1 "Ask PARIS" stage 1 (no AI model) once paris-integ is merged into paris-lab (Claude will say so in AGENT_STATUS). PAI-2 stays pending (needs API cost approval).
