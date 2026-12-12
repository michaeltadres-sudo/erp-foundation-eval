# Agent status — F16 employee advances (branch paris-f-advances)

Builder: Claude Duet, from `paris-audit` d51a473. Test site only, fake data only. Merge note: F10 also creates this file; keep both sections.

## HRMS evidence
Not installed on the test site. CI paris-features run 49016982124 (head 064b02b):
`CHECK paris_f16 hrms_absent_so_the_paris_doctype_is_used=PASS hrms_app=False employee_advance_doctype=False salary_slip_doctype=False`
(the check reads `frappe.get_installed_apps()` and whether the DocTypes "Employee Advance" and "Salary Slip" exist). So F16 is a PARIS doctype on
ERPNext's Employee; the payroll stays the owner's Excel sheet.

## Done
- PARIS Employee Advance / PARIS Advance Deduction, advances.py (+ pure rules advance_logic.py), hooks, owner-only settings, phone page
  `/paris-advances`, payroll sheet + CSV, open advances report, F26 `cashflow_items`, F29 `approve(name, note)` / `reject(name, reason)`.
- Tests first (16452da), code (064b02b). Details: docs/features/F16.md.

## Left
- Independent review RF16 (queue).
- Merge points with F10 (permission_rules files identical; hooks / blind / limits / install one line each), F26 (read `cashflow_items` as
  outflow), F29 (names already aligned).
- Desk form buttons for the actions (today: whitelisted API + F29 inbox).

## Not tested
- The step-up path (cookie session of the designated owner changing the advance settings in enforce mode) — only the bench / console path ran.
- The phone page in a real browser (rendered HTML / CSP / fetch); the API calls it makes are tested.
- Concurrency (two deductions of the same month at once): serialised by a row lock, not raced in CI.
- Multi-currency accounts.
