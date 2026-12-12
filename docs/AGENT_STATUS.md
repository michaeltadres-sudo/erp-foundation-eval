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
