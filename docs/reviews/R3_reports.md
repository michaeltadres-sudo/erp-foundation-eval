# R3 — T3 daily branch report (Claude, 24 Dec 2026)
Reviewer: Claude (independent, D-072; did not build T3). Method: the T3 diff `d51a473..0f08151` read in full (code, desk page, doctype, tests, docs),
the framework behaviour checked in the Frappe / ERPNext v16 sources, CI logs read, local unit tests run. No code or test changed; no new runtime
attack run by the reviewer (no Frappe site here), so findings marked "code reading" are reasoned, not executed.

## Verdict: FAIL (D-093)
One permission defect (R3-1): a user who holds an accountant role (or an accountant System Manager) **and** the PARIS Branch Manager role gets
the report of every branch by default, without the owner's grant. Under D-093 a permission defect is a FAIL, even though no cost leaks and the
person can already read the chain's sales documents on this base. Everything else is correct or minor.

## CI evidence
| Run | Workflow | Commit | Result | What it shows |
|---|---|---|---|---|
| 48975269685 | paris-features | e2d3df8 (code) | failure | runtime job: `refusal_logged=FAIL`, `manager_cannot_grant_another=FAIL`; unit PASS |
| 48976306058 | paris-features | 0f08151 (T3 head) | success | `CHECK paris_features t3_runtime_attacks=PASS checks=62 failed=0 tracebacks=0 exit=0`; `CHECK paris_features unit=PASS` (124 passed, includes test_daily_report_logic.py) |
| 48977474220 | paris-erp | 0f08151 | success | static + integration regression green (`RESULT paris pass=22 fail=0 not_tested=1`, `RESULT erpnext pass=31 fail=0 not_tested=3`); no T3 checks in it |
| 49012065023 | paris-features | 87c5230 (later F20 head) | success | `t3_runtime_attacks=PASS checks=62 failed=0` again; T3 files unchanged after 0f08151 |
| local | pytest | 8448c27 | 159 passed | `tests/paris/test_*.py` (without test_pos_api.py); `test_daily_report_logic.py` 26 passed |

Key runtime lines (run 48976306058): `sales_count_and_total=PASS count +2.0 total +230.0 want 230.0`, `returns_count_and_total=PASS +1.0 +90.0`,
`discount_of_the_sale=PASS lines 20.0`, `drawer_shortage_is_minus_seven=PASS ... difference -7.0`, `manager_b_refused_branch_a=PASS [NOT_YOUR_BRANCH]`,
`manager_b_refused_odd_branch_0..4=PASS` (list, dict, SQL text, case + trailing space, `%`), `cashier_refused_after_closing=PASS [BLIND_COUNT]`,
`guest_refused=PASS`, `accountant_refused_by_default=PASS [NOT_ALLOWED]`, `d036_system_manager_refused=PASS [COMPANY_FIGURES]`,
`d036_administrator_refused=PASS`, `manager_selling_himself_is_blind=PASS`, `owner_report_has_no_cost_field=PASS`, `manager_a_report_has_no_cost_field=PASS`,
`page_refused_to_cashier=PASS`, `rule_never_opens_another_branch=PASS`, `rule_never_opens_the_report_to_a_cashier=PASS`.

## What was checked
1. **CI**: green at the T3 head (table above). The one red run (e2d3df8) was fixed in 0f08151 by changing two checks of the new test file; the
   change is reviewed under R3-2 / R3-3.
2. **Branch scope**: every changed path is under `apps/paris_erp/`, `docs/` or `tests/paris/` (`git diff --name-only d51a473..0f08151`); no
   Frappe / ERPNext core file, no `.github/` workflow change. Later commits (F20, RF20) touch no T3 file (`daily_report*.py`,
   `permission_rules.py`, the PARIS Permission Rule doctype, the page).
3. **Permissions** (`daily_report.py:50-75`, `permission_rules.py:41-77`, `blind.py:88-140`, `branch.py:83-108`):
   - Guest refused (`daily_report.py:57`, and the method is not `allow_guest`).
   - D-036: Administrator and a non-accountant System Manager refused once an owner is designated (`blind.owner_only_figures`, line 59).
   - Cashier and any restricted non-manager: `[BLIND_COUNT]` before any rule is read (line 61); a manager with his own open shift too.
   - Branch-restricted manager: candidates = the warehouses of the POS Profiles he is listed on (`B.user_branches`); a named branch must be an exact
     member of that server list (line 68: non-string or not in list → `[NOT_YOUR_BRANCH]`, logged). A rule is evaluated only over those candidates,
     so it never opens another branch.
   - Accountant / System Manager: chain-wide candidates, default Block, Grant only by an owner rule (per branch or general). Exception: R3-1.
   - PARIS Permission Rule writes: `validate` / `on_trash` / `before_rename` refuse everyone but the designated owner (`paris_permission_rule.py:15-61`);
     code is correct, but no test exercises it for a role that has doctype write rights (R3-2).
   - Whitelisted method `get_daily_report` (GET/POST) goes through `has_permission` before any read; the day is parsed after the gate.
4. **No cost reaches a manager**: the only fields read are Sales Invoice `name, is_return, grand_total, rounded_total, discount_amount,
   change_amount, account_for_change_amount`; Sales Invoice Item `item_code, item_name, qty, rate, price_list_rate, amount` (selling side);
   Sales Invoice Payment via `drawer.trusted_payments` (`mode_of_payment, account, type, amount`); POS Closing Entry Detail `mode_of_payment,
   expected_amount, closing_amount`; Bin `actual_qty`; Item `is_stock_item`; counts of PARIS Cash Move and PARIS Audit Log events. No
   `incoming_rate`, `valuation_rate`, `stock_value`, buying price, gross profit or margin anywhere; `assert_no_cost` checks the returned keys
   (`daily_report_logic.py:195`). The desk page shows only what the server returns and escapes every value (`paris_daily_report.js:218-270`).
   D-095 (2) is respected.
5. **Numbers** (server side, `daily_report.py:117-142`, `daily_report_logic.py`): submitted documents only (`docstatus = 1`; cancelled = 2 drop
   out); returns are `is_return` invoices of the day, counted separately and netted; day filter `posting_date = day` on invoices and closings;
   branch filter = every POS Profile of the warehouse (disabled ones included, so an old terminal's sales still count); child rows only if saved
   with their parent (`creation` equality — Frappe gives every child saved through its parent the parent's creation,
   `frappe/model/document.py:1049-1055`); change netted out of the change account's payment row as ERPNext's `get_payments` does; drawer
   difference recomputed as counted − expected; rounding to 2 decimals with a 0.01 tolerance; line discount = (price list rate − rate) × qty on
   sales only, invoice discount = `discount_amount` (the cashier API sets `apply_discount_on = Grand Total`, no taxes, `ignore_pricing_rule`, so
   the two never double count). Cross-checked against the runtime day (two sales 180 + 50, return 90, 10 % line discount = 20, closing 7 short).
   Limits: R3-4 to R3-7.
6. **Tests real**: the pure tests have a firing and a quiet case for each control and assert literal figures; the runtime test drives a real day
   through the cashier API and compares the report with the stored documents and with literals (20 discount, −7 shortage); the scope attacks would
   fail if the branch check or blind check were removed. Gaps: R3-2, R3-3.
7. **Other security**: no SQL built from input (Query Builder / `get_all` filters with values from the server's own lists; `branch` matched
   exactly against the server list, `day` parsed to a date); refusal messages do not echo the branch asked (it is logged, cut to 140 characters);
   the `[BAD_PAYLOAD]` message echoes the day text the caller sent (`daily_report_logic.py:51-53`), only reachable after the gate and only for the
   caller's own request (R3-8); no secret or key in the diff.

## Findings
| # | Severity (D-093) | Finding | Evidence |
|---|---|---|---|
| R3-1 | **Permission defect → FAIL** | A user who is not on any POS Profile and holds PARIS Branch Manager together with Accounts Manager / Accounts User (or with System Manager plus an accountant role) is chain-wide (`branch.is_restricted` false), so `candidates = all_branches()`, and `permission_rules.decide` returns the default **Grant** for every branch because he holds the default role. He reads the sales, payments and drawer expected / counted of every branch with no owner rule, while T3.md says an accountant needs the owner's grant and the default for a manager is "his own branches". The combination is not forbidden (`roles.py` only forbids accountant roles for users listed on a POS Profile; `cost_guard.validate_roles` only Stock / Purchase roles). No cost leaks, and on this base such a user can already read Sales Invoices chain-wide, so the real exposure is small, but the D-097 default is bypassed. Code reading, not executed. | `daily_report.py:63-65`, `permission_rules.py:55`, `branch.py:83-96`, `docs/features/T3.md` "Who may do what" |
| R3-2 | Test gap on a permission guard (fix with R3-1) | The owner-only guard of the new PARIS Permission Rule doctype (the store of every D-097 rule) is not exercised by any test against a role that has doctype write rights. `manager_cannot_grant_another` was changed in 0f08151 from "refused with `[OWNER_ONLY]`" to "any PermissionError" because a branch manager is stopped earlier by Frappe's role permissions; `nobody_grants_himself` passes for the same reason (CI line: "does not have doctype access via role permission"). Removing `_only_owner` would still leave every T3 check green. The change has a recorded reason (allowed by D-072 (6)), and the guard code reads correctly, but the attack that matters (a non-owner System Manager, who has create / write / delete on the doctype, writing or deleting a rule) is untested. | `tests/paris/t3_runtime_attacks.py:372-373`, `paris_permission_rule.json` permissions, run 48975269685 vs 48976306058 |
| R3-3 | Minor (test) | `non_owner_system_manager_refused_by_default` runs only when no owner is designated (`t3_runtime_attacks.py:321-322`); `refusal_logged` now sets `frappe.flags.in_test` to make `audit_log.defer` keep the row in-process — a sound reason (no request in bench console), but the after_request path over real HTTP is not exercised. | `t3_runtime_attacks.py:321-335` |
| R3-4 | Minor (money display, unreachable today) | Submitted closings with status `Failed` are dropped from the drawer (`daily_report.py:134`). ERPNext sets `Failed` on a submitted closing when POS Invoice consolidation fails (`pos_invoice_merge_log.py:683,735`); such a shift is no longer listed as open either, so its difference would vanish from the report. PARIS sells through Sales Invoices (no consolidation), so this is not reachable in the PARIS flow; better to include it with an alert. | `daily_report.py:133-134` |
| R3-5 | Minor (docs / UX) | «إجمالي المبيعات» is the rounded total; with loyalty points redeemed (`api/pos.py:669-680`) or a write-off, «طرق الدفع» totals less than the net sales and nothing in the report explains the gap. T3.md calls the rounded total "what the drawer takes", which is not true in those cases. | `daily_report_logic.py:33-35`, `docs/features/T3.md` |
| R3-6 | Minor (docs) | The day is `clock.today()` (Africa/Cairo from UTC), while invoice / closing `posting_date` (`api/pos.py:654,1340`) and audit `logged_at` (`audit_log.py:151`) follow System Settings' time zone. They agree only while System Settings stays Africa/Cairo (an owner-only setting); worth one line in Known limits. | `daily_report.py:152`, `clock.py:63` |
| R3-7 | Minor (docs) | Open shifts and pending cash moves are the current state, not the state of the day asked: for an older day a shift that was open then but closed since is not shown, and pending moves are not filtered by day. Only out-of-stock is documented as current. | `daily_report.py:137-140` |
| R3-8 | Info | `[BAD_PAYLOAD]` echoes the caller's own day text (`repr`) in the error; returned as JSON and shown by the page through a fixed Arabic text with escaping, so no route to another user. Could print a fixed text instead. | `daily_report_logic.py:51-53`, `paris_daily_report.js:292-295` |
| R3-9 | Info (for the merge) | D-114 (on main, 15 Dec, after this base) makes an accountant's view of every branch a per-person owner permission. T3 already gates accountants per branch through RPT-DAILY-VIEW rules; R3-1 is the one place where it does not. | `git show origin/main:docs/PARIS_MASTER_PLAN.md` D-114 |

## Suggested fixes
- **R3-1** (required): for a chain-wide user who is not the owner, do not apply the default roles — use `PR.decide(user, ACTION, () if chain and not owner.is_owner(user) else DEFAULT_ROLES, b)`, so only an owner rule opens the report to him; or treat a PARIS Branch Manager as branch-restricted for this report whatever else he holds. Add a runtime attack: an unlisted user with `PARIS Branch Manager` + `Accounts Manager` is refused `[NOT_ALLOWED]` by default and sees only the branches the owner grants.
- **R3-2** (required with R3-1): add runtime checks with a designated owner: a non-owner System Manager inserting, changing (decision Block → Grant) and deleting a PARIS Permission Rule is refused with `[OWNER_ONLY]` and logged (`control_change_refused`); keep the manager check as it is now.
- R3-3: run `non_owner_system_manager_refused_by_default` also with an owner designated (expect `[COMPANY_FIGURES]`, already covered) and add one HTTP-level call of the method if the harness allows.
- R3-4: keep `Failed` closings (docstatus 1) in the drawer and add a red alert "closing not consolidated".
- R3-5 / R3-6 / R3-7: one line each in T3.md Known limits (loyalty / write-off gap, time-zone assumption, current-state sections); optionally show loyalty redeemed as its own row.
- R3-8: replace the echoed value with a fixed message.

Re-review after the R3-1 / R3-2 fix (D-093: fixed and re-reviewed at once, at most two rounds; R3-1 touches permissions).
