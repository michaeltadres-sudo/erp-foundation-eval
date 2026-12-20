# SHIFT-1 — الكاشير بيفتح ورديته من غير صلاحية "مدير مبيعات" (قرار D-132، 20 ديسمبر 2026، الاختيار A)

**بالبلدي لمايكل:** الكاشير دلوقتي بيفتح الوردية من شاشة الكاشير بزرار واحد زي الأول، بس البرنامج نفسه هو اللي بيتأكد قبل ما يفتحها إن الكاشير ده
كاشير الفرع ده فعلاً، وبيفتح باسمه هو مش باسم حد تاني، ومعندوش وردية تانية مفتوحة، ومفيش حد تاني فاتح على نفس الجهاز، والفلوس اللي كاتبها رقم سليم
(مش سالب ولا كلام ولا رقم خيالي). ولو حاول يفتح وردية من أي طريق تاني غير الشاشة، بيعدّي على نفس الفحوصات بالظبط، واللي مش سليم بيترفض.
كل فتح وردية وكل رفض بيتسجل في سجل المراجعة باسم الكاشير والمبلغ (قبل وبعد)، وبيظهر كامل في تقرير الاستثناءات بتاعك. الكاشير ماخدش صلاحية
"مدير مبيعات" ولا أي صلاحية واسعة. لو اتنين داسوا "فتح" في نفس اللحظة، بتتفتح وردية واحدة بس (اتجرب: من غير الفحص كانت بتتفتح 4 ورديات).
قفل الوردية زي ما هو بالظبط. إنت (المالك) زي ما إنت، وبتفتح وردية باسمك من غير الفحوصات دي زي الأول. بيانات تجريبية بس.
محتاج منك قرار صغير واحد: أقصى مبلغ لبداية الوردية في كل طريقة دفع حالياً 500,000 جنيه (عشان غلطة صفر زيادة تترفض)؛ لو عايز رقم تاني قول.

## Technical
Base paris-integ 33fd9f3, branch paris-integ-shift. First build 8a1c681 / 6523e9c; regression fix after paris-audit run 50573030157 (below).

What it is:
- `paris_erp.api.pos.open_shift(pos_profile, opening_cash)` (POST only, no Guest) → `shift_open.check_caller` + the cashier API gate `_profile` +
  `shift_open.open_for`: `shift_open.check_opening` (shared), then insert + submit with ignore_permissions inside the writing guard
  `shift_open._opening()`, audit row `shift_opened`.
- `shift_open.check_opening(pos_profile, fail, opening_cash | doc_rows, doc_user)` — the ONE set of D-132 checks: PARIS Cashier, listed on the
  enabled profile, branch warehouse of its company and one of his branches (`check_caller`), the shift in his own name, amounts
  (`shift_open_logic.opening_rows` for the screen, `document_rows` for a document: modes of the profile once each, >= 0, 2 decimals,
  <= 500,000), User + POS Profile row locks and a LOCKING re-read of the open shifts (SHIFT_ALREADY_OPEN / SHIFT_OPEN_ELSEWHERE / SHIFT_BUSY).
  Every refusal (except Guest / unknown profile) is logged `shift_open_refused` with transaction `POS Opening Entry (new)` (or the draft),
  before `{"open shift": <his open shift or no>}`, after `{"open shift": "refused", "code"}`.
- Document route (hooks.py, appended): POS Opening Entry before_insert / before_submit → `shift_open.guard_opening`: for a branch-restricted user
  (`branch.is_restricted`) outside `_opening()`, `check_opening` on the document (REST insert, frappe.client, ERPNext create_opening_voucher, a submit
  of a draft, ignore_permissions code); refusals raise `[CODE]` as PermissionError (PERMISSION / NOT_A_CASHIER) or ValidationError. on_submit →
  `shift_open.log_opening`: `shift_opened` (before `{"open shift": "no"}`, after `{"open shift": name, "pos_profile", "opening"}`).
- Chain-wide users (owner / System Manager, Accounts Manager / User, Administrator): their existing path, ERPNext's checks only, no row.
- `install.CASHIER_PERMS["POS Opening Entry"]` = read, write, create, submit — exactly the rights of 33fd9f3 (before SHIFT-1).
  `install.WITHDRAWN_PERMS` switches cancel / delete / amend off at every migrate (`ensure_withdrawn`).
- The page (`paris_pos.js`) calls `open_shift` with {mode: amount}. Arabic texts for the new codes.

Regression fix (paris-audit run 50573030157 on 6523e9c, 5 new failures):
1-2. `paris_a2 poc_ra14_ra15 / poc_a2new byte_identical`: 6523e9c had edited the copied-unchanged PoC files (and review2-13_attacks.py) to open
   shifts through a compat helper. All restored to their 33fd9f3 bytes (also audit_pos.py, paris_cash_diff.py, pos_api_test.py, pos_ui_e2e.py);
   `tests/paris/shift_open_compat.py` removed. No old test is changed any more.
3. `paris_review3 T01`: the owner (System Manager, no PARIS Cashier) opening a shift as himself went through the compat helper → open_shift →
   NOT_A_CASHIER. With the restored test he uses his own REST insert again, which is unchanged for chain-wide users. Lab: T01 PASS.
4-5. `paris_audit H02` / `paris_review5 N03`: `shift_opened` / `shift_open_refused` rows lacked before / after (and the refusal its transaction).
   Both rows now carry them. Lab: all 176 shift rows written after the fix are complete (58 older rows from 6523e9c are not).
Design choice (for the reviewer): instead of refusing every other route (6523e9c: no create right + `[SHIFT_OPEN_PATH]`), every other route now
passes the same checks as open_shift. Compared with 33fd9f3 nothing is looser (same role rights, plus the checks, locks and logs on every route);
compared with 6523e9c the cashier's own REST insert of a VALID opening is accepted again (the older suites and pos_ui_e2e rely on it).

Finding (first build): on 33fd9f3 the cashier never needed Sales Manager (OPS-1 point 5 was out of date): PARIS Cashier could create / submit a
shift directly with only ERPNext's checks. Proven by `docs/lab/shift1_checks_before_code.txt`.

Tests: `tests/paris/test_shift_open_logic.py` (pure, 41), `tests/paris/test_shift_open_static.py` (13), runtime `tests/paris/shift1_runtime_attacks.py`
(suite paris_shift1, 103 checks: open_shift refusals; every other route refused with the same codes (another name, another branch, disabled profile,
no cashier role, bad / too large / unknown-mode amounts, draft submit, create_opening_voucher, ignore_permissions); a valid document-route opening
opens, is logged, and the one-shift rules hold across both routes; owner opens for a cashier and in his own name unchanged (the latter needs a
designated owner on the site: NOT TESTED on the lab, which has none; review3 T01 covers it); 4 parallel open_shift calls and 4 parallel REST inserts
give one shift each; every shift row complete for the owner's report).
Lab: 103 / 103 PASS (`docs/lab/shift1_checks.txt`); negative control with the document-route checks switched off: 30 FAIL, 4 parallel REST inserts
→ 4 shifts (`docs/lab/shift1_checks_negative_control.txt`); review3_attacks.py unchanged: 11 / 11 PASS incl. T01; review5_attacks.py: N03's shift rows
complete, its other lab-only failures are older rows / lab state (`docs/lab/shift1_old_suites_lab.txt`). Pure suite 2697 passed / 1 skipped.

Not tested: the browser e2e and the full paris-audit / paris-erp suites (CI dispatched), a closed month, real devices.
