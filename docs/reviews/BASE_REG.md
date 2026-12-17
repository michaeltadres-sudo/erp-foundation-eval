# BASE-REG: the 18 red checks of the full paris-audit regression on paris-audit itself

**Task:** BASE-REG (agent/queue.json). **Branch:** `paris-audit-basereg` (from `origin/paris-audit` bb4e25f). **Date:** 17 Dec 2026. **Worker:** Claude (agent).
**Scope:** the 18 FAIL lines of run 48461556096 (paris-audit bb4e25f, 10 Dec, full regression + drill) and the same ones on paris-integ run 49856506479.

## Summary

| | |
|---|---|
| Real security regressions found | **none** (no check went from PASS to FAIL because the application got weaker) |
| Real open findings among the 18 (not regressions) | **3**: T01, T02, X01 - recorded WP6 findings, red since the day they were written (30 Nov), deferred by D-043(6) / D-057(8) / D-058 / D-063; not fixed here (needs Michael's separate decision) |
| Test-environment / teardown faults, fixed in the test harness | **7**: RBZ x2, RCZ, RDZ x2, RD_Y1, RD00 (second, "race" run) |
| Stale reviewer expectations after an owner decision (the application is stricter than the file expects) | **7**: RB_REC x2 (D-057(4)), RB6b x2 (Frappe refuses first; A2_E02 proves ours), RC_B01 (D-062 + RC-4 enrolment code), RD00 first run (D-065 + coordinator decision B), RB13a first run (approved emergency binding_off, D-065/D-066) |
| Intermittent, old-code drill | **1**: RA13_browser in the d4189bf rollback drill (fail-closed "second tab"; PASS in 48444868004, 49856506479, 50012239573, 50030596740, 50030615765) |
| Application code changed | **none** (apps/paris_erp untouched) |
| Test code changed | `tests/paris/d041_fixtures.py` (harness hook, D-072 note in the file), new `tests/paris/test_base_reg_harness.py` (21 pure tests) |

The reviewer files `reviewB_attacks.py`, `reviewC_attacks.py`, `reviewD_attacks.py` are byte-identical copies whose hash the workflow checks; they were **not** edited.
The workflow file cannot be edited by agents. So the 7 stale expectations stay FAIL lines in the full regression until Michael (or the lead) decides how to record
them (question 2 below). Every one of them is covered by a PASS check of the current behaviour, listed per row.

## Runs

| Purpose | Run | Head | Result |
|---|---|---|---|
| Diagnosis, paris-audit full + drill (the 18) | 48461556096 | bb4e25f | 18 FAIL / 1219 PASS |
| Diagnosis, paris-integ | 49856506479 | 2631c75 | the same 17 (RA13 drill PASS there) + integ-only FAILs (see merge note) |
| History: T01/T02 already red on paris-audit | 46352300620 | 6747976 (30 Nov) | T01, T02 FAIL |
| History: T01/T02/X01 red on the review 13 branch | 46396946756 | 8f722a2 (30 Nov) | T01, T02, X01 FAIL |
| History: the same set before 10 Dec | 48137025911, 48397593752, 48431296448, 48444868004, 48454785790 | 8-10 Dec | same reviewer FAILs; RA13 drill PASS in 48444868004 |
| Narrow fix run 1 (hook only) | 50012239573 | 36564a1 | RBZ x2, RCZ, RDZ x2, RD00 race run, RA13 drill PASS; RD_Y1 still FAIL (approval refused STEP_UP_BAD_CODE, fixed next) |
| Narrow fix run 2 | 50030596740 | 8f9e759 | 605 PASS / 7 FAIL = only the 7 stale expectations; RD_Y1 PASS (audit half: sm2's flow saved, fired, refused at run time `[AUTOMATION_IDENTITY]`); same check set as run 1 |
| **Final full regression** (regression=yes, all defaults, drill) | 50030615765 | 8f9e759 | **1227 PASS / 10 FAIL**, same 1237 checks as 48461556096; the 10 left = T01, T02, X01 + the 7 stale expectations; 9 harness approvals, 0 refused |
| paris-erp | 50030619610 | 8f9e759 | 112 PASS / 0 FAIL (same check set as paris-audit run 48461560055) |
| paris-pos-api | 50030623349 | 8f9e759 | 131 PASS / 0 FAIL (same check set as paris-audit run 48461563519) |
| paris-features | 50030626672 | 8f9e759 | unit=PASS (119 pure tests passed, including the 21 of this task); no runtime feature file on this branch |

Reading rule: only lines whose message starts with `CHECK` count (`grep -oE "Z CHECK [^ ]+ [^ ]+=(PASS|FAIL)"`). The 6 `no_exact_comparison_with_the_owner_account=FAIL`
strings in the static job are inside `INFO review13 U05 probe ...` lines: planted mutations that must be detected (expected), not checks.

## The 18, one by one

### 1-2. paris_review11 T01 (Jinja templates render company totals), T02 (reports outside Accounts and Selling) - REAL open findings, NOT a regression
- Evidence (48461556096): T01 actual: Email Template rendered `((166, 36171.0),)` for sm2 and for Administrator (company count and sum); T02 actual: Administrator
  `Stock Ledger report: ANSWERED 1813 rows`, `Stock Ledger through a REST Prepared Report: ANSWERED (Completed)`.
- Not a regression: red in 46352300620 (paris-audit 6747976, 30 Nov) and in every full run since; they never passed.
- Status by decision: review 11 findings R11-4 / R11-6, kept outside the repair rounds: D-043(6) (Notification preview / Query reports reviewed in WP6, not patched
  separately), D-057(8) ("WP6 T01/T02/X01 stay recorded outside the round, not ignored or closed without a separate decision"), D-058, D-062/D-063 (WP6 tests untouched).
- Fix: none here (a fix is WP6 work and needs Michael's decision, question 1). The tests were not touched.

### 3. paris_review13 X01 (expression and query layers) - REAL open finding, NOT a regression
- Evidence (48461556096): `sm2: Notification Jinja message: ANSWERED ((173, 37711.0),)`. Red since 46396946756 (30 Nov). Same decisions as T01/T02 (D-057(8)).
- Fix: none here (question 1).

### 4. paris_reviewB RB13a (first reviewB run) - NOT REAL: runs under the workflow's approved emergency binding_off
- The first reviewB run is preceded by the workflow lowering `binding_off` through the real D-066 approval (coordinator decision B). With binding off and no device,
  D-065 keeps the code-only path by design; that is the residual RB13a measures. The second reviewB run (binding ON) prints RB13a **PASS**
  (copy's role grant 403 STEP_UP_REQUIRED / DEVICE_REQUIRED) in 48461556096, 50012239573 and 50030615765.
- Recorded already in docs/PARIS_REPAIR_ROUND_A2.md section 15 (code-only residual under an approved binding_off). Fix: none possible without editing the byte-identical file
  or the workflow (question 2).

### 5-6. paris_reviewB RB_REC x2 (only the owner may record other people's requests) - NOT REAL, stale after D-057(4)
- Expected `Administrator starts the recorder: ACCESS_OWNER_ONLY`; actual refusal `[CAPTURE_TOOL_CLOSED] AC-CAPTURE-TOOL: frappe.recorder.start is closed for every user
  (D-057 NF-1)` (HTTP 403). The recorder is closed for everybody, the owner included (stricter than the file expects). All other parts of RB_REC PASS (sm2, PARIS IT, cashier
  refused to start and to list).
- Covering PASS checks in the same runs: A2_C01, A2_C02, A2_C02b. Fix: none (question 2).

### 7-8. paris_reviewB RB6b x2 (a non-owner System Manager cannot plant a Web Form script) - NOT REAL
- Expected `ACCESS_OWNER_ONLY`; actual `HTTP 403` from Frappe itself ("does not have doctype access via role permission for document Web Form"): sm2 is refused before our
  guard is reached. The planted script is not saved.
- Covering PASS: A2_E02 grants the doctype permission first and shows `sm2 Web Form: ACCESS_OWNER_ONLY`, `Administrator Web Form: ACCESS_OWNER_ONLY`. RB6 PASS. Fix: none (question 2).

### 9. paris_reviewC RC_B01 (binding on, no code-only path) - NOT REAL, stale after D-062 and the RC-4 enrolment code
- Parts B1-B4 PASS. B5 (3 parallel WebCrypto `register_device` calls without an enrolment code, expected 1 device) gives **0** devices: WebCrypto devices are retired
  (D-062, passkeys only) and a first device needs the one-time enrolment code (91e4e3b) - stricter. B6 is not produced for the same reason.
- Covering PASS: A2_F07, A2_N01, A2_N02, RC_B02. Fix: none (question 2).

### 10-11. paris_reviewB RBZ x2 (site left without owner in audit mode) - test teardown fault, FIXED in the harness
- Old actual `{'owner': None, 'mode': 'enforce'}`. The file ends with `bench set_mode audit`, written before D-066; since D-066 that command only creates a request
  (status Waiting) that acts after a passkey approval. Nobody approved it, so the site correctly stayed in enforce. The security behaviour holds: A2_EM01 (a bench switch
  without an approval has no effect) PASS, A2_D065_01..03 PASS, RD_E4 / RD_E5 PASS.
- Fix (test only): `tests/paris/d041_fixtures.compose` recognises exactly this call of exactly this file (file name, method, lowering value, the file's own reason prefix)
  and carries the file's own request through the real approval (`emergency_harness.approve`, passkey-signed, sealed rows, alerts). D-072 reason in the file.
- After: RBZ PASS twice in 50012239573 (`INFO paris_base_reg ... PER-00514 approved`, `... PER-00804 approved`) and in 50030615765.

### 12. paris_reviewC RCZ (site left without owner, audit, binding off) - test teardown fault, FIXED
- Old actual `{'owner': None, 'mode': 'enforce', 'binding': 'True'}`; same cause (two unapproved requests: `set_binding_required 0` "suite end", `set_mode audit` "end").
- After: PASS in 50012239573 (PER-00689 binding, PER-00703 mode approved; the harness passkey registered for the approval was revoked again because the file's owner had
  none) and in 50030615765.

### 13-14. paris_reviewD RDZ x2 - test teardown fault, FIXED
- Old actual `{'owner': None, 'mode': 'enforce', 'binding': 'True'}`; same cause. After: PASS twice in 50012239573 (PER-01611/01625, PER-01670/01684) and in 50030615765.

### 15. paris_reviewD RD00 x2 (setup: owner designated, enforce, binding flag False)
- **Second ("race") run: test fault, FIXED.** It starts from the state the first run's teardown leaves; with the approved teardown that state is binding off, so RD00 of the
  race run PASS in 50012239573 and 50030615765.
- **First run: NOT REAL, stale after D-065.** The workflow raises every switch before review D on purpose ("review D runs in the shipped state - binding ON",
  coordinator decision B); since D-065 the shipped default is binding ON, and the file (written before D-065) expects `False`. Everything else in RD00 matches. Recorded in
  docs/PARIS_REPAIR_ROUND_A2.md section 15. Fix: none without editing the workflow or the file (question 2).

### 16. paris_reviewD RD_Y1 (flag on: no automation runs as the owner, audit and enforce) - test fault, FIXED
- Old: the file's `set_mode audit` ("auto audit") was an unapproved request, so the "audit" half ran in enforce; there `sm2's flow` is refused `ACCESS_OWNER_ONLY` at save,
  where the file expects it saved and then refused at run time. The real security property held in both halves: every owner-identity run `Failed` with
  `[AUTOMATION_IDENTITY]`, no run as the owner with a step, no grant made (A2_Y01-Y05 PASS).
- Fix 1 (36564a1): the same harness rule covers this one call. Narrow run 50012239573 showed the approval itself refused with `STEP_UP_BAD_CODE`: the harness sent the owner
  a code of a 30-second step the file had just used (the server refuses a replayed code - correct behaviour). Fix 2 (8f9e759, tests first 7e221f1): around the approval the
  file's register of used steps and the harness's are shared both ways (owner's secret only). After: RD_Y1 PASS in 50030596740 (PER-01455 approved; in the audit half sm2's flow is now saved and fired and its run `Failed` with `[AUTOMATION_IDENTITY]`, no grant) and in 50030615765.
- The audit half now really runs in audit: a stronger test than before, not a weaker one.

### 17. paris_a2_drill_rollback_repairA RA13_browser - NOT a regression: intermittent, in the rolled-back d4189bf code
- The D-057(9) drill rolls the site back to d4189bf and runs that commit's own repair-A suite. In 48461556096 the "second tab" step got `('error', '1')` (a refusal: fail
  closed); every other part of the same check and all other RA13 checks PASS (copy of the cookie refused, revoked device refused, bad proofs refused).
- PASS in 48444868004 (paris-audit, 10 Dec), 49856506479 (paris-integ), 50012239573 (this branch, unchanged drill), 50030615765: PASS. Root cause not proven (the old
  page script's per-tab proof; not reproducible on demand). No code of the current application is involved.

## What was changed
1. `tests/paris/test_base_reg_harness.py` (new, pure, 21 tests): the rule matches only the 6 listed calls (positive cases) and nothing else (another file, another reason,
   raising, a non-execute command - negative controls); compose approves only a hit; the used-code registers are shared both ways. Red before the hook (20 failed locally;
   7e221f1 red for the register test), green after (paris-features unit job).
2. `tests/paris/d041_fixtures.py`: `compose` = `_compose_raw` + the rule `_PRE_D066_LOWERINGS` + `_approve_pre_d066` + `_share_code_steps`. D-072 note at the rule: old
   expectation, new behaviour since D-066, reason, what is unchanged. No check, expectation or attack changed; no lowering in any other file is approved; A2_EM01 unaffected.

## Not done / not tested
- T01, T02, X01 not fixed (WP6, needs a decision).
- The 7 stale expectations stay red in the full regression (byte-identical files, workflow not editable by agents).
- RA13_browser root cause in the old d4189bf page script not proven.
- paris-integ was not run with this change (pushing there is not allowed); see the merge note.

## Merge note for paris-integ
- paris-audit is an ancestor of paris-integ (2631c75) and the harness files are identical there, so merging paris-audit-basereg carries the hook unchanged.
- paris-integ 49856506479 also has FAILs that are NOT among the 18 and NOT addressed here (they do not occur on paris-audit): paris_audit_static
  every_whitelisted_method_has_a_permission_gate, paris_audit B01 (BAD_PAYLOAD), paris_review2 P04, paris_review5 N03 (incomplete rows), and 44 paris_poc_expect RA15
  lines (Administrator 1a-4h in audit and enforce; 4g/4h for cash4, mgr4, stk). The paris-integ head commit itself calls them merge-caused; they belong to the
  paris-integ work, not to BASE-REG.

## Questions for Michael (not decided here)
1. T01 / T02 / X01 (review 11 R11-4, R11-6; review 13 X01): open the WP6 fix now? D-057(8) requires a separate decision.
2. The 7 stale reviewer expectations (RD00 first run - D-065; RC_B01 B5/B6 - D-062; RB_REC - D-057(4); RB6b - Frappe refuses first; RB13a first run - approved
   binding_off residual): they can only turn green by a workflow change (an "expected after decision" list, or running those parts in a different state), which agents
   cannot make. Who records them, and how?
3. Accept the harness approach (the file's own pre-D-066 lowering approved through the real D-066 path, for the 6 listed calls only)?

Note: this file and docs/AGENT_STATUS.md were committed after the final runs (documentation only); the code and tests of the final runs are 8f9e759.
