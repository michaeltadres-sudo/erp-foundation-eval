# R3 re-review, round 1: T3 daily branch report after the R3 fixes (Claude, 24 Dec 2026)
Reviewer: Claude (independent re-reviewer, D-072; wrote neither T3 nor the R3 fixes). Method: the fix diff `92656cc..3bc2543` read in full
(code, docs, tests), the code around it re-read (`permission_rules.decide / require`, `branch.user_branches / is_restricted`, `owner.is_owner`,
`blind.owner_only_figures / is_blind`, `roles.py`, the PARIS Permission Rule doctype), both CI runs' job logs read line by line, the F20 claim
checked by running the real `reason_rules.problem` locally, local unit tests run. No code or test changed; no Frappe site here, so runtime
behaviour is taken from the CI logs.

## Verdict: PASS WITH FIXES
R3-1 (the only FAIL cause) is fixed, and the red-before run proves the new checks catch it. R3-2 is fixed with three runtime checks that
would fail without the owner-only guard. R3-4..R3-7 are rightly documented. Nothing else is loosened. Two minor R3 items stay open (R3-3, R3-8,
neither a D-093 defect) and this round adds three minor / info findings, one of them a flaky F20 check that turns the branch's CI red about one
run in three (R3R1-1). None is a security, permission, data-leak or money / stock defect.

## CI evidence
| Run | Workflow | Branch @ commit | Result | What it shows |
|---|---|---|---|---|
| 51578195721 | paris-features | paris-reports @ 3bc2543 (fix head) | success | `CHECK paris_features t3_runtime_attacks=PASS checks=70 failed=0 tracebacks=0 exit=0`; `f20_runtime_attacks=PASS checks=96 failed=0`; `unit=PASS` (159 passed) |
| 51578218263 | paris-features | paris-reports-r3pre @ 98eb2a5 | failure (expected) | `t3_runtime_attacks=FAIL checks=70 failed=2`: exactly `r3_manager_accountant_without_branch_refused=FAIL not refused` and `r3_manager_accountant_without_branch_refused_named=FAIL not refused`; `f20_runtime_attacks=FAIL checks=96 failed=1` (`six_numbers_refused`, see R3R1-1); unit PASS |
| local | pytest | 3bc2543 | 159 passed | `tests/paris/test_*.py` without `test_pos_api.py` |

98eb2a5 is checked to be the red-before it claims: `git diff 98eb2a5 3bc2543` touches only `daily_report.py` and `docs/features/T3.md`
(the fix), and `git diff 92656cc 98eb2a5` touches only `tests/paris/t3_runtime_attacks.py` (the final tests). So the same 70 checks ran
on the code before and after the fix; only the two R3-1 checks change from FAIL to PASS. T3 had 62 checks at R3; 70 = 62 + 8 new, none removed.

F20 `six_numbers_refused` on 98eb2a5 is **unrelated to the fix** (claim verified). The check saves the settings with the reason
`f"TEST F20 six numbers {TAG}"`, `TAG = secrets.token_hex(3)` (`tests/paris/f20_runtime_attacks.py:22,383`). Under `reason_rules.problem`
"test" is a placeholder and "f20" has one letter, so the reason has three real words only when the random tag has two different letters.
The red run's tag is `0b0097` (from the F20 user ids in its log: one letter, `b`) and the green run's `695fa5`; locally
`problem("TEST F20 six numbers 0b0097")` = `REASON_QUALITY`, with `695fa5` = None, and over 20,000 random tags 33.5 % fail. The settings
then refuse with `[REASON_QUALITY]` before the five-number rule, so the check (which wants `BAD_PAYLOAD`) fails. The T3 fix touches no F20
or reason file. Flaky, not a regression: R3R1-1.

## R3 findings
| # | Status | Evidence |
|---|---|---|
| R3-1 permission defect | **Fixed** | `daily_report.has_permission` now passes the default roles to `PR.decide / PR.require` only for a branch in `B.user_branches(user)` (`roles_for`), `()` for any other, on all three paths (list, named branch, nothing granted). A chain-wide non-owner holding PARIS Branch Manager therefore falls to the owner's rule or Block. Runtime: `r3_manager_accountant_without_branch_refused=PASS [NOT_ALLOWED]`, `..._named=PASS [NOT_ALLOWED]`; the same checks FAIL "not refused" on 98eb2a5. Positive: `r3_manager_accountant_with_owner_grant_sees_the_chain_positive=PASS [BR4, BR5]`. The test's premise is right: such a user cannot be on a POS Profile (`r3_manager_accountant_cannot_be_on_a_sales_screen=PASS [CASHIER_ROLES]`; `roles.py` refuses the mix on the POS Profile, POS Profile User, User, Has Role and Role Profile routes, System Manager included, only the owner exempt), so "his own branches" is empty for him and the default opens nothing; the `own` set is defence in depth for any future chain-wide role on a profile. |
| R3-2 test gap on the rule guard | **Fixed** | With an owner designated (D-036 block), a non-owner System Manager, who has create / write / delete on the doctype (`paris_permission_rule.json`), is refused `[OWNER_ONLY]` when making, changing (Block → Grant) and deleting a rule: `r3_system_manager_cannot_make_a_rule / _change_a_rule / _delete_a_rule=PASS`. Only `_only_owner` throws `[OWNER_ONLY]` (the `[ACCESS_OWNER_ONLY]` codes elsewhere do not contain that string). Without the guard each call passes every other check in `validate` (another user, not the owner, reason ≥ 10 characters, no duplicate: the kept rule is for branch B, the new one for A), so all three would report "not refused" and fail. The audit row of the refusal is not asserted (R3R1-2). The manager checks are kept as they were. |
| R3-3 minor (test) | Open, accepted | No change. The owner-designated case is covered by `d036_system_manager_refused` / `_named_branch` (`[COMPANY_FIGURES]`); the after-request audit path over real HTTP is still not exercised. Not a defect. |
| R3-4 minor (Failed closings) | Documented | T3.md Known limits: "A submitted closing with status Failed ... is not shown; PARIS sells through Sales Invoices, so it does not happen today". Code unchanged (`daily_report.py` still drops `status == "Failed"`). Acceptable while PARIS does not consolidate POS Invoices; must be revisited if it ever does. |
| R3-5 minor (loyalty / write-off) | Documented | Sections table now says the amount is the invoices' rounded total and more than the payments with loyalty points or a write-off; Known limits line added. |
| R3-6 minor (time zone) | Documented | Known limits: report day is Cairo time, System Settings must stay Africa/Cairo. |
| R3-7 minor (current-state sections) | Documented | Known limits: open shifts and pending cash moves show the state now, also for an older day. |
| R3-8 info (echoed day text) | Open | `[BAD_PAYLOAD]` still echoes the caller's own text (`garbage_day_refused=PASS ... 'yesterday' is not a date`). Own request only, escaped by the page. Not a defect. |
| R3-9 info (D-114 at merge) | Open, for the merge | Unchanged; with R3-1 fixed, T3 now gates every chain-wide reader per branch by owner rule, which is what D-114 asks. |

## Nothing else loosened
- **Branch manager on a POS Profile**: restricted, `candidates = own = user_branches`, so the default role still applies to each of his branches;
  `manager_a_sees_his_branch_only`, `manager_b_own_branch_positive`, `page_opens_for_manager_positive`, `d036_manager_still_reads_his_branch_positive`
  all PASS; branch isolation unchanged (`manager_b_refused_branch_a`, `manager_b_refused_odd_branch_0..4`, `rule_never_opens_another_branch*` PASS).
- **Owner**: `decide` returns Grant for the owner before any rule or role, so `()` does not matter: `owner_sees_all_branches`, `owner_chain_totals`,
  `d036_owner_reads_positive` PASS.
- **Administrator before an owner is designated**: `is_designated` names Administrator then, so `decide` = Grant. In CI no owner was designated
  at the start (`non_owner_system_manager_refused_by_default` ran), so `OWNER = "Administrator"` (`t3_runtime_attacks.py:196`) and
  `owner_baseline_report_for_branch_a` / `owner_sees_all_branches` PASS as Administrator. Before the fix Administrator also reached Grant through
  the default role (he holds every role); now he reaches it as the owner only. After designation he is still `[COMPANY_FIGURES]`
  (`d036_administrator_refused=PASS`).
- **Grant / Ask / Block**: rules are read before the default roles in `decide`, and only the default changed: `rule_block_refuses_own_branch`,
  `rule_block_refuses_without_branch`, `rule_removed_access_back_positive`, `rule_ask_refuses_with_ask_owner [ASK_OWNER]`,
  `accountant_with_owner_grant_sees_the_chain` PASS; `accountant_refused_by_default [NOT_ALLOWED]` PASS.
- **Blind count and D-036** run before the change and are untouched (`cashier_*`, `ordinary_user_refused`, `manager_selling_himself_is_blind`,
  `d036_*` PASS).
- **Tests not weakened**: `git diff 92656cc..HEAD -- tests/` only adds lines (the one "deletion" is the `U = {...}` line that gained a comma);
  no check was removed, renamed or relaxed.
- **Scope**: the fix commits change only `apps/paris_erp/paris_erp/daily_report.py`, `docs/features/T3.md`, `tests/paris/t3_runtime_attacks.py`.
  No secret, key or server address in the diff.

## New findings
| # | Severity (D-093) | Finding | Evidence |
|---|---|---|---|
| R3R1-1 | Minor (test, flaky CI) | F20 `six_numbers_refused` fails in about 1 run in 3: its reason `TEST F20 six numbers {TAG}` has three real words only when the random hex tag has two different letters, otherwise `[REASON_QUALITY]` comes before the `[BAD_PAYLOAD]` it expects. Fix: a reason with three fixed real words (e.g. "owner tries six numbers in the morning summary {TAG}"). The neighbouring `acc_change_dropped` reason has the same weakness but its check accepts either outcome. Outside T3; it reddens paris-features on this branch at random. | `tests/paris/f20_runtime_attacks.py:22,383`; run 51578218263 tag `0b0097`; local rate 33.5 % |
| R3R1-2 | Minor (test) | The R3-2 checks assert the `[OWNER_ONLY]` refusal and that the rule stays Block, but not the `control_change_refused` audit row the guard defers (suggested in R3). `r3_rule_unchanged_after_the_attempts` reads after a rollback, so it cannot by itself tell an uncommitted save from a refused one; the refusal checks carry the proof. Add one audit-row check in a follow-up. | `t3_runtime_attacks.py` R3-2 block; `paris_permission_rule.py:_only_owner` |
| R3R1-3 | Info | Behaviour change, stricter: a restricted branch manager on no POS Profile used to get an empty report (the default role granted the `require` on no branch); he is now refused `[NOT_ALLOWED]`. T3.md's new line says a manager-accountant reads "his own branches by default, like any manager", but he can never be on a POS Profile, so in practice he reads nothing without the owner's grant; the line could say so. No defect. | `daily_report.py` "if not granted" path; `docs/features/T3.md` "Who may do what" |

Round 1 closes R3 for the permission findings. R3R1-1 should be fixed before the branch's CI is used as merge evidence; R3R1-2, R3R1-3,
R3-3 and R3-8 can follow with the next T3 change.
