# SHIFT-1 — الكاشير بيفتح ورديته من غير صلاحية "مدير مبيعات" (قرار D-132، 20 ديسمبر 2026، الاختيار A)

**بالبلدي لمايكل:** الكاشير دلوقتي بيفتح الوردية من شاشة الكاشير بزرار واحد زي الأول، بس البرنامج نفسه هو اللي بيفتحها بعد ما يتأكد إن الكاشير ده
كاشير الفرع ده فعلاً، ومعندوش وردية تانية مفتوحة، ومفيش حد تاني فاتح على نفس الجهاز، والفلوس اللي كاتبها رقم سليم (مش سالب ولا كلام ولا رقم
خيالي). كل فتح وردية بيتسجل في سجل المراجعة باسم الكاشير والمبلغ. الكاشير ماخدش صلاحية "مدير مبيعات" ولا أي صلاحية واسعة، وكمان اتشالت منه
صلاحية إنه يعمل "وردية" بنفسه من أي طريق تاني (اتجرب: اترفض من كل الطرق). لو اتنين داسوا "فتح" في نفس اللحظة، بتتفتح وردية واحدة بس
(اتجرب: من غير القفل اللي اتعمل كانت بتتفتح 4 ورديات). قفل الوردية زي ما هو بالظبط. إنت (المالك) زي ما إنت. بيانات تجريبية بس.
محتاج منك قرار صغير واحد: أقصى مبلغ لبداية الوردية في كل طريقة دفع حالياً 500,000 جنيه (عشان غلطة صفر زيادة تترفض)؛ لو عايز رقم تاني قول.

## Technical
Base paris-integ 33fd9f3, branch paris-integ-shift.

What it is:
- `paris_erp.api.pos.open_shift(pos_profile, opening_cash)` (POST only, no Guest): `shift_open.check_caller` (PARIS Cashier, listed on the
  profile, enabled, branch warehouse of its company; refusals logged `shift_open_refused`), then the cashier API gate `_profile`, then
  `shift_open.open_for`: amounts (`shift_open_logic.opening_rows`: number or {mode: amount}, >= 0, 2 decimals, <= 500,000, modes of the
  profile only), row locks (User, then POS Profile, `for update`), a LOCKING re-read of the open shifts (own anywhere → SHIFT_ALREADY_OPEN; the
  profile's → SHIFT_OPEN_ELSEWHERE; lock conflict → SHIFT_BUSY), insert + submit with ignore_permissions inside the writing guard
  `shift_open._opening()` (a `frappe.local` counter, the attendance.py pattern), audit row `shift_opened` with the amounts.
- `shift_open.guard_opening` (POS Opening Entry before_insert / before_submit, appended in hooks.py): a branch-restricted user (`branch.is_restricted`)
  outside the guard is refused `[SHIFT_OPEN_PATH]` and logged, whatever made the document (ERPNext create_opening_voucher, REST, frappe.client,
  a submit of a draft made for him, ignore_permissions code). Owner / System Manager, Accounts Manager / User, Administrator: unchanged.
- `install.CASHIER_PERMS["POS Opening Entry"]` = read, write, submit (no create). write + submit stay because ERPNext's closing saves the
  submitted opening with the cashier's permissions and Frappe checks `submit` for a change after submit (proven in the lab: without submit
  close_shift failed with PermissionError). `install.WITHDRAWN_PERMS` switches create / cancel / delete / amend off on existing sites at every migrate
  (`ensure_withdrawn`, called by `ensure_role_perms`).
- The page (`paris_pos.js`) calls `open_shift` with {mode: amount}; ERPNext's create_opening_voucher is no longer used. Arabic texts for the new codes.

Finding: OPS-1 open point 5 said the cashier needed Sales Manager. On this base he never did: PARIS Cashier had its own create / submit
right on POS Opening Entry (Review 2 P01), so the cashier could make a shift directly (REST / frappe.client / create_opening_voucher), with only
ERPNext's checks. Proven on 33fd9f3 by `docs/lab/shift1_checks_before_code.txt` (direct insert, draft insert and create_opening_voucher "not refused").
D-132 closes that.

Tests: `tests/paris/test_shift_open_logic.py` (pure, 38), `tests/paris/test_shift_open_static.py` (11), runtime `tests/paris/shift1_runtime_attacks.py`
(suite paris_shift1, 77 checks). Lab: before the code 17 PASS / 30 FAIL; with the code 77 / 77 PASS (`docs/lab/shift1_checks.txt`).
Negative control: with the locks removed, 4 parallel openings made 4 shifts.

Old tests changed (D-072, reason D-132 in each): the cashier-session shift setup of the HTTP suites goes through `tests/paris/shift_open_compat.py`
(`post_opening`: open_shift with the same amounts, same answer shape; falls back to the REST insert on app code without open_shift):
pos_ui_e2e U18c, pos_api_test, audit_pos, paris_cash_diff (cashier sessions only), poc_a2new, poc_ra14_ra15, review2-13. No check changed.

Not tested: the browser e2e (paris-pos-ui dispatched), paris-audit / paris-erp suites with the changed setup (not run); a closed month (the
existing month lock guard covers POS Opening Entry; not exercised here); real devices.
