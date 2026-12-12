# AGENT STATUS (branch paris-f-attendance)

## F32 STAFF ATTENDANCE FROM THE PHONE (D-086, D-097, D-036), built by Claude Duet from paris-audit d51a473

HRMS: NOT present. CI evidence (paris-features, runtime job on the pinned frappe/erpnext:v16.60.0 image):
`CHECK paris_f32 hrms_presence_recorded=PASS apps=frappe,erpnext,paris_erp hrms_installed=False attendance_doctype=False employee_checkin=False
salary_slip=False` and `hrms_absent_so_paris_attendance_is_used=PASS hrms_attendance()=None`. ERPNext's Employee is reused; attendance is
the PARIS doctype PARIS Attendance.

Done
- Tests first: `tests/paris/test_attendance_logic.py` (64 pure) and `tests/paris/f32_runtime_attacks.py`, red commit 5bd2ffe; then the code.
  The runtime test was corrected before it first passed (my own new test, no check removed or loosened): the login is linked by the PARIS
  action instead of the Employee insert (ERPNext's Employee.on_update adds the Employee role, refused by D-032 for listed staff, and a User
  Permission); the field-name check no longer matched `late_minutes`; the shift time is compared zero-padded; commits where a real request
  commits (first check-in, the D-036 owner designation) so that later refusals' rollbacks do not undo them.
- `attendance_logic.py` (pure), `attendance.py` (check_in, check_out, my_status, set_branch_location, set_branch_shift,
  set_employee_branch, correct_day, close_month, month_sheet; merge points branch_month_rates, month_rows, employee_month, hrms_attendance;
  Employee field guard; record lock; list / document / DocShare / Version hooks; D-036 route guard), doctypes PARIS Attendance,
  PARIS Attendance Branch, PARIS Attendance Close (read-only, untracked, written by the module only), custom field Employee.paris_branch,
  desk page `paris-attendance` (Arabic RTL, phone first).
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10; actions ATT-SELF, ATT-STAFF-SETUP, ATT-SHIFT-SET,
  ATT-CORRECT, ATT-REPORT, ATT-CLOSE-MONTH; ATT-LOCATION-SET is fixed owner-only (+ step-up), not a per-person permission.
- `docs/features/F32.md`.

Merge notes (additive)
- `hooks.py`: F32 block (doc_events / permission hooks of the three doctypes, DocShare validate prepended, Version hooks appended, Employee
  validate appended, before_request, auth_hooks, `permission_rules.flush_asks` inserted if absent: same pattern as F4 / F5 / F10).
- `fixtures/custom_field.json`: one field appended. `permission_rules.py` + PARIS Permission Rule: identical to F10's (keep one copy).
- F33 (`paris-f-branch-rank`): `paris_erp.attendance.branch_month_rates(branches, start, end)` implements its contract (CI check
  `f33_contract_branch_month_rates`); `f33_detects_the_source` runs once both are on one branch.
- F5 (`paris-f-salesteam`): `employee_month(sales_person.employee, month)`. F16 (advances, `w16`): `employee_month(employee, month)`.
  Payroll sheet: `month_rows(month, branches, employees)`; `closed` says the month is approved.

Checked, no issue: Frappe's `request_ip` (auth.py) takes the FIRST X-Forwarded-For entry, so the runtime test logged in through the real
nginx with a forged `X-Forwarded-For: 203.0.113.9`: Frappe stored the real address (`frappe_request_ip_evidence_recorded ... = 172.18.0.7
... not client-controlled`), so this proxy overwrites the header and AC-ADMIN-IP is not bypassed by it. F32 uses the last hop either way
(`http_forged_forwarded_for_refused`, `http_real_address_in_range_passes_positive_control`).

CI: paris-features GREEN on 077a251 (run 49018589648): f32_runtime_attacks 100 checks, 0 failed, 0 tracebacks; unit PASS.

Not tested
- The desk page in a browser (JS syntax only) and a phone's real geolocation; API-key requests through `after_auth` (same guard as
  before_request); a shift that crosses midnight on a real site (pure tests only); Holiday List holidays on a real site (pure tests only);
  months already approved by payroll other than the test month.
