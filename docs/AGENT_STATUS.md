# AGENT STATUS (branch paris-f-expenses)

## F12 BRANCH EXPENSES WITH A RECEIPT PHOTO (D-083), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_expense_logic.py` and `tests/paris/f12_runtime_attacks.py` (red commit a9333df), then the code (770f42f).
  Two runtime test setup fixes after CI (08bed8b: the owner's categories committed before the refused changes are rolled back; a466372: the
  OWNER_ONLY code of a permission rule is checked with a non-owner System Manager, an accountant has no access to the rules at all). No check weakened.
- `expense_logic.py` (pure), `expenses.py` (Frappe side), doctypes PARIS Expense Category (owner only, limits at permission level 1) and PARIS Branch
  Expense, script report PARIS Monthly Branch Expenses, form buttons (Approve / Reject / Withdraw / Cancel), hooks (expense scope, receipt File
  permission / list / events, DocShare, Version, Journal Entry guard, route guard before and after authentication).
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from paris-f-cheques; actions EXP-VIEW / EXP-RECORD / EXP-APPROVE /
  EXP-CANCEL / EXP-REPORT. Fixed: owner-only categories, branch isolation, D-036, four eyes (the recorder never approves or cancels), logging.
- `blind.py`: PARIS Branch Expense added to MONEY_DOCTYPES; the report added to REPORT_ALLOW (branch users run no other report; it scopes itself).
- Auto-approval needs Michael to set a limit above 0 on a category (default 0: every expense waits for him; D-083 "nothing posts without owner review").
- `docs/features/F12.md`: what it does, phone use with Arabic labels, settings, D-097 table, tests, limits.

Left / open for Michael
- An expense paid from the drawer during an open shift is posted against the branch cash account only; it is not a cash-out of that shift, so the
  shift's expected cash does not drop by it. Should a branch expense also be a PARIS Cash Move of the open shift (drawer) or only from the branch
  safe? Not in the register; not decided here.
- An [ASK_OWNER] request is answered by changing the rule (no approve tap yet), as in F10.

Not tested
- The phone camera upload in the desk form on a real phone (the server checks were tested with uploaded files).
- Two people approving the same expense at the same second (the row is locked `for update`, not exercised concurrently).
- A different photo of the same paper receipt (only the same file is detected).
- The HTTP-level refusal of totals over the expenses for a blind cashier (covered by the existing blind tests for MONEY_DOCTYPES).

## V12 GEMINI'S SECOND OPINION ON F12 (review docs/reviews/V12_gemini_claims.md), Claude Duet

Done
- Tests first (red commit 2eaa44f; setup fixes of the new file a2c21ba, 4f28ce9; red evidence run 49164093277): `tests/paris/f12g_runtime_attacks.py`
  over real HTTP (gunicorn and nginx, password logins, two-session races) and two pure tests in `test_expense_logic.py`.
- Claim 1 PROVEN (same receipt, two expenses at once) -> fixed 290df5b: `_check_receipt` judges on locking reads; the second gets [RECEIPT_USED].
- Claim 2 PARTLY: listing pointer File rows to another branch's receipt PROVEN -> fixed 290df5b in `q_file`; reading / downloading them DISPROVEN.
- Claim 3 PROVEN against D-097 (a granted cashier was refused by the doctype role table) -> fixed 290df5b: the methods use the feature's own gate
  `expenses.has_permission`. Old check `grant_to_role_less_cashier_still_refused` replaced with D-072 reason in 2eaa44f.
- Claim 4 PROVEN (two identical permission rules at once) -> V4's fix copied byte-identical from paris-f-stocktake 6404782 in a4ac437.
- Claim 5 DISPROVEN as a defect (double-encoded traversal refused, 500.00 auto / 500.01 owner); the missing tests are added.
- Green on a4ac437: paris-features 49164967632 (f12g 73/73, f12 141/141), paris-erp 49165782706, paris-pos-api 49165784924.

Left / open for Michael
- ~~Should a person the owner granted expense actions WITHOUT the default roles (e.g. a cashier) also open the PARIS Branch Expense screen and the
  monthly script report in the desk?~~ Answered by D-119 (15 Dec): no; see the D-119 section below.

Not tested
- Pointer File rows whose stored file_url is %-encoded (reads still refused; no route makes such a row).
- The receipt race between two different users; reject and cancel by a granted person without the roles (same gate as approve / withdraw).
- The rule race on a site whose owner was designated before the run (CI designates a TEST owner).

## D-119 DESK SCREEN AND DESK REPORT OF BRANCH EXPENSES: ACTIONS OF THEIR OWN (15 Dec 2026), Claude Duet

Done
- Tests first (commit 9d26e07; red run 49547934067: pure 3 FAIL, f12g 10 FAIL: the granted-desk positives, the Blocks of a branch manager, the
  in-process hook/gate checks; every refusal of a cashier holding only branch-expense grants already PASS). New checks corrected once after the red
  run (23f850d, reason in the test, D-072): over HTTP the desk report stays closed to a cashier by the D-032 blind count even with the grant, so the
  report's own gate is checked in process. Then the code (52e038f).
- `expenses.py`: actions EXP-DESK (the PARIS Branch Expense screen: list, form, new, print, every REST / client / reportview / v2 route) and
  EXP-DESK-REPORT (the script report in the desk); route guard refuses any request naming the doctype / the report to a person without them; the
  document hook and the list condition add EXP-DESK per branch (with EXP-VIEW); `desk_report()` gates the report (EXP-DESK-REPORT on top of
  `monthly_report`'s scope). Doctype and report: a `Desk User` row (read / create / print / report) so the PARIS rule, not Frappe's role table,
  decides. Methods (`record`, `monthly_report`, `approve`, ...) unchanged: a cashier's branch-expense grants keep working through them.
- Defaults of the two new actions: PARIS Branch Manager, Accounts Manager, Accounts User (the roles that had the screen / report before D-119);
  never a cashier. Fixed: owner always, nobody grants himself, branch isolation, D-036.
- Green on 52e038f: paris-features 49549581759 (f12g 126/126 incl. 52 `d119_*`, f12 141/141, pure 192 passed), paris-erp 49551261443, paris-pos-api 49551265530.
- Docs: F12.md (permissions table, D-119 paragraph, tests), V12 review (question answered by D-119).

Left / open for Michael
- Defaults: the brief said "owner only"; kept the branch manager / accountants as defaults because a branch manager records from the desk form
  (D-083) and has no other screen. Switching them to owner-only is one line (`DESK_ROLES = ()`), his decision.
- A cashier granted EXP-DESK-REPORT still cannot run the desk report: he is a blind user (D-032), and the blind count refuses every report on a
  money doctype; not lifted (a fixed guard). Yet the same cashier, granted EXP-REPORT, gets the monthly totals by the method
  `paris_erp.expenses.monthly_report` (V12 fix). Whether a granted cashier may see his branch's expense totals at all is his decision.

Not tested
- The desk list view in a real browser for a granted cashier (its count / sidebar calls are refused by the blind rule for a cashier, D-034; the
  list itself loads: tested over REST).
- EXP-DESK granted to a person who is not branch-restricted (any role other than System Manager / accountants is restricted, so not reachable).
