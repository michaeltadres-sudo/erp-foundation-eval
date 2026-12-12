# Agent status — OFF-1 (task T4, branch paris-off1)

## Claim: the leak was proved at runtime on the base by `audit_pos` G07 (run 48461556096); the OFF-1 test never ran red (R4 F5/F7)
`tests/paris/off1_runtime_attacks.py` checks A1–A3 (their first real result is green, after the fix; earlier runs stopped in the fixture): a BR1 cashier calls `pos.bootstrap`. Before this change the code returned every enabled
customer with `mobile`, `loyalty_points`, `outstanding`, `credit_limit` (no limit, no scope, no check) — `pos.py` bootstrap built the list from
`frappe.get_all("Customer")` + `_outstanding_all` + `_limits_all`. The same file asserts the fix (A1–A4 PASS only once the list is gone).
CI result of the runtime file: read with `gh run list -b paris-off1` (workflow paris-features, job runtime; lines `CHECK off1 <name>=PASS|FAIL`).
Earlier CI runs failed only because of the unit import (module not yet written) and a fixture error (credit limit needs a reason) — both fixed in this change.

## Fix (smallest that keeps the cashier screen working; D-090)
- `bootstrap` no longer returns customers (`"customers": []`); no financial field leaves it. The browser no longer caches customers.
- New `pos.customer_lookup(pos_profile, mobile)`: exact 11-digit mobile only (Arabic digits, spaces, dashes normalised; partial, `%`, `_`, `*`, names → BAD_PAYLOAD).
  Returns only: customer, name, mobile, outstanding, oldest_unpaid_days, overdue, overdue_days, loyalty_program, loyalty_points, loyalty_value.
  The screen shows the age and a warning colour when overdue; points are redeemed on the invoice by the existing loyalty path.
- Every lookup (hit, miss, refused) is a PARIS Audit Log row: user, branch (POS Profile warehouse), customer, time; the mobile is masked in the details.
- Rate limit per user: 6 per minute and 60 per hour (Redis counters). Site config `paris_customer_lookup_per_minute/_per_hour` can only LOWER them.
- `customer_balance` and `loyalty_balance` answer only for the profile's walk-in customer or a customer THIS user found by lookup (8 h grant, per user, per customer):
  no id guessing, no other customer's credit limit.
- Pure rules in `paris_erp/customer_lookup_logic.py` (29 pytest cases pass locally).

## Old tests changed (reason recorded)
- `audit_pos.py` G07: it recorded the leak as "observed" (chain-wide customer data); now expects no customers and CUSTOMER_NOT_SELECTED. Reason: OFF-1 fixed.
- `pos_api_test.py` P01: `walk_in_in_customers` → `customers_in_bootstrap == 0`. Reason: bootstrap no longer lists customers.
- `off1_runtime_attacks.py`: fixture sets `paris_credit_limit_reason` (fixture error, no attack weakened).

## Left
- `pos_api_test.py` P35/P10-family and loyalty tests (lines ~551, 807–850, 1123) and `audit_pos.py` line ~410 call `customer_balance` / `loyalty_balance` / `bootstrap["customers"]`
  directly and need a `customer_lookup` step first; not run here (they need the full stack). `pos_ui_e2e.py` U14 likewise.
- D-097: the lookup is open to anyone on the POS Profile; a per-person grant needs the capability store, but the PERM-1 never-list blocks PARIS Cashier from
  holding capabilities — a decision for the owner, not taken here. Limits are config-lowerable only.
- Grant/rate counters live in Redis: a cache flush resets them (the log rows stay).

---
# R4 — independent review of OFF-1 (D-072), 11 Dec 2026

**Verdict: FAIL** (D-093, data leak). Full report: `docs/reviews/R4_off1.md`. No product code changed. The review's evidence is `tests/paris/r4_runtime_attacks.py`.

## Done
- CI run 48874987756 (paris-features, dispatched by R4 on the OFF-1 code): `off1_runtime_attacks` 23/23 PASS; `r4_runtime_attacks` 8 of 11 FAIL.
- The original leak was proven at runtime by `audit_pos` G07 on the base (paris-audit run 48461556096). The OFF-1 test itself never ran red: every pre-fix run failed in its fixture.
- Still open: a cashier lists every customer's mobile (`/api/resource/Customer`, `frappe.client.get_list`, reportview), finds customers by a partial mobile
  (`search_link`), and reads any customer's credit limit (`/api/resource/Customer/<id>`). All of this was proven over real HTTP.
- From the code (not run): `submit_invoice` accepts any customer id or phone without a lookup, and its LOYALTY_BALANCE / CREDIT_LIMIT refusals state the points, limit and outstanding balance, with no log or rate limit.
- paris-pos-api on dd8dc60: ruff red, and P21/P22/P35/P37/P46/P50 red (old loyalty/credit tests were not given a lookup step).

## Left (for the OFF-1 fix agent, round 2)
- Close the Customer read/list/search routes for cashiers and the submit_invoice oracle. Make `r4_runtime_attacks.py` green without weakening it. Add HTTP attack tests for submit_invoice.
- Update the six paris-pos-api tests and U14 with a lookup step (reason recorded). Fix ruff. Correct the "proved before the fix" wording.
- Owner decision (D-097): a per-person capability for the customer lookup. `capabilities.py` NEVER_ROLES currently blocks PARIS Cashier.

---
# X4_1 — round 2 fix of R4 (11 Dec 2026)

## Done (tests first: `tests/paris/x4_1_runtime_attacks.py`, F4 + new-customer path, in-process and HTTP; `r4_runtime_attacks.py` untouched)
- F1–F3: new `paris_erp/customer_guard.py` + hooks (`permission_query_conditions` / `has_permission` for Customer). A till user (PARIS Cashier, not manager/owner/chain-wide)
  lists no customer (list, reportview, search_link, /api/resource), and opens one document only for the POS Profile's walk-in customer, a customer he looked up by exact mobile,
  or one he created in a sale. Create stays open. ERPNext core untouched. Credit limit of a looked-up customer stays visible (D-090 shows it at the till).
- F4: `_build_and_submit` refuses an existing customer (by id or by phone match) not looked up: `CUSTOMER_NOT_SELECTED`, same answer for a missing id (no existence oracle); the
  LOYALTY_BALANCE text of a not-looked-up customer (offline sync path only) carries no figures. `loyalty_balance` / `customer_balance` check the selection before existence (F7).
- F6: ruff E402 (import moved to top of pos.py) and E702 fixed. F7: the off1 test prints honest PASS details; wording above corrected.
- F5 (old tests changed, reason recorded in each): `pos_api_test.py` `api()` does the exact-mobile lookup first for submit_invoice/loyalty_balance/customer_balance on an existing customer
  (P21, P22, P35, P37, P46, P50 and similar); P35's second part now reads the lookup instead of the bootstrap cache (bootstrap holds no customers). `pos_ui_e2e.py` U14 clicks "find" first. No expectation weakened.

## Left / not verified here
- I could not run anything locally (no pytest / ruff / site): read the results of paris-features and paris-pos-api with `gh run list -b paris-off1`.
- `audit_pos.py`: tests there that sell to LOYAL_A/LOYAL_B/CRED by id (lines ~561–600, 1047–1070, 1549–1592, 1797) and the `"customer_missing"` case need the same lookup step; not changed (paris-audit runs per batch, D-093).
- D-097 / F8 owner decision: a per-person capability (e.g. `POS-CUSTOMER-LOOKUP`, default allow for cashiers) needs the grant store; `capabilities.py` NEVER_ROLES blocks PARIS Cashier. Put to Michael.
- Offline sync still lets through a not-looked-up customer id (a sale made before the 8 h grant expired); its refusals show no figures, but the Sync Issue for an over-limit credit holds them (managers only).

---
# R4r1 — independent re-review of OFF-1 round 2 (11 Dec 2026): verdict **FAIL** (docs/reviews/R4_off1_r1.md)

## Done
- Reviewed `3b6d325` against R4_off1.md. R4 F1–F3 are fixed for the Customer doctype, F4 is fixed online, F6 and F7 are fixed, and F5 is fixed except P49. F8 stays an owner item.
- Probe (tests only): `tests/paris/r4r1_runtime_attacks.py`. paris-features run 48880669934: 16 checks, 5 FAIL.
- **N1 (FAIL, data leak, proven over HTTP):** a cashier lists every customer's mobile, and the customer id → mobile map, through **Contact** (`/api/resource/Contact`,
  `get_list` with Dynamic Link). PARIS Cashier holds Contact read (`install.py:88`) and nothing scopes it.

## Left (for the developer, round 2 of D-093)
- Close N1 (Contact for a till user: only the walk-in, looked-up or self-created customers). Turn r4r1 K1/K2/K_H1 green without editing them.
- N2: the sync path answers differently for a missing id (BAD_PAYLOAD) and an existing one. Test a valid offline sale to a customer not looked up.
- N3: P49 is red on paris-pos-api 48878238589 (a customer with no mobile cannot be looked up). Update it with a reason.
- N4: the x4_1 HTTP section never runs (MandatoryError creating the second cashier).
- K5 (`get_loyalty_details` in-process only; HTTP 403) is recorded in the review; no route today.
- Owner (D-097): F8 lookup capability; the fixed till-user rule in `customer_guard` could become a capability. Put both to Michael.

---
# X4r1_2 — round 3 fix of R4r1 (11 Dec 2026)

## Done (tests first: `tests/paris/x4r1_2_runtime_attacks.py`; `r4r1_runtime_attacks.py`, `r4_` and `off1_` files untouched)
- N1 (Contact leak): `customer_guard.contact_query_conditions` + `contact_has_permission`, hooked on Contact (no ERPNext core change). A till user lists/reads only contacts he
  created himself or those linked (Dynamic Link) to the walk-in, a looked-up or a self-created customer. Create stays open. The grant now also keeps a per-user list
  (needed for the SQL condition; a lost update only hides a contact). Tests: C1–C9 (list, Dynamic Link join, document, filter by mobile, new-customer path), CH1/CH2 over HTTP. Address: the cashier has no Address permission (unchanged).
- N2: `_build_and_submit` no longer lets a not-looked-up customer through on the offline path: a missing and an existing id both end as the same review row (`CUSTOMER_NOT_SELECTED`),
  nothing is sold. Tests S5–S10 (by id and by phone; after a lookup the offline sale is posted).
  Behaviour change to tell Michael: an offline sale made after the 8 h lookup grant expired goes to review instead of posting.
- N3: P49 updated with a recorded reason (a customer with no mobile cannot be chosen at the till; asserts the refusal and 0 points; walk-in half unchanged).
- N4: x4_1 HTTP section fixed (`ignore_mandatory` on the profile save); a probe that cannot run now prints FAIL, not INFO.
- K5 (`get_loyalty_details` in-process): not changed. Reason: it is an ERPNext whitelisted function, refused over HTTP (403, K_H4); no PARIS method passes a customer id into it. K5 stays an in-process FAIL line by design; the next reviewer may accept an HTTP-only check.

## Left / not verified
- I ran nothing locally (no pytest/ruff/site): read paris-features and paris-pos-api with `gh run list -b paris-off1`. The r4r1 K1/K2/K_H1 result must be confirmed from CI.
- Online, submit_invoice by phone still tells "exists" (refused) from "new" (created, when a name is given); only existence of a mobile, as the lookup itself shows it, but unlogged. Not changed.
- Owner (D-097): F8 per-person lookup capability, and the fixed till-user rule in `customer_guard` as a capability (default block for cashiers); also the Contact guard uses the same rule. Put to Michael.

---
# R4r1r2: independent re-review round 2 of OFF-1 (11 Dec 2026), verdict FAIL → escalate to Michael (D-093, last round)

## Done
- Review written: `docs/reviews/R4_off1_r1_r2.md`. No product code changed. Test-only probe added: `tests/paris/r4r2_runtime_attacks.py` (paris-features 48885888157).
- Confirmed fixed: R4r1 N1 (Contact: r4r1 K1/K2/K_H1 PASS, files unchanged), N2 (sync gives one answer, nothing sold without a lookup), N3 (P49 PASS, reason recorded); R4 F1–F5 and F7 hold.
- K5 accepted as in-process only (HTTP 403).

## Left (for the fix agent / Michael)
- N5 FAIL: any cashier of a branch lists, searches by partial phone, and reads the customer id + mobile of every branch sale (Sales Invoice list/REST/document,
  `find_invoice_for_return` by date). Proven over HTTP (r4r2 I1–I4, I_H1, I_H2). How returns find a sale may need Michael's decision.
- N6: `customer_lookup` does not call `customer_guard.grant`, so the looked-up customer's contact stays unreadable (x4r12 C6 FAIL).
- N4 still open: x4_1 HTTP section raises TypeError (`save(ignore_mandatory=...)`; use `prof.flags.ignore_mandatory`).
- N7: ruff F401 in `x4r1_2_runtime_attacks.py` (static red on paris-pos-api / paris-erp).
- Probe T1/T2 lines are the reviewer's own keyword error (`parent=` not `parent_doctype=`), not a finding; HTTP T_H1 passes.
- Owner (D-097): F8 lookup capability and the till-user rule as a capability.

---
# X4_3 — OFF-1 round 4 (owner decision D-098), 12 Dec 2026

## Done (code; CI result to be read with `gh run list -b paris-off1`, not claimed before it is green)
- N5 / D-098: a till user (PARIS Cashier, not manager/owner) reads Sales Invoices only of his OWN open shift (list, REST, reportview, count, document, partial-phone filters):
  `customer_guard.sales_invoice_conditions` (via `branch.q_sales_invoice`) and `sales_invoice_permission` (has_permission hook). Inside the cashier API nothing changes.
- `find_invoice_for_return` for a till user: by date or partial criteria refused; the full invoice number works; a lost receipt needs the branch manager, or the exact full mobile
  of a customer he looked up. The customer id is hidden and the mobile MASKED (0102****567) unless he looked that customer up (or it is the walk-in). Branch manager/owner unchanged.
- N6: `customer_lookup` now calls `CG.grant` (x4r12 C6). N4: `prof.flags.ignore_mandatory = True` in `x4_1_runtime_attacks.py`. N7: unused import removed (ruff clean locally).
- Cashier screen: the return search no longer defaults to today's date; it asks for the full invoice number.
- Tests: `tests/paris/x4_3_runtime_attacks.py` (D98_01..13, H1..H4); `r4r2` I1–I4, I_H1, I_H2 unchanged and kept as permanent checks.

## Old tests changed (reason recorded)
- `r4r2_runtime_attacks.py` T1/T2: `parent_doctype=` → `parent=` (the probe's own TypeError). No I-check touched.
- `pos_api_test.py` P16: the by-date lookup must now be refused for the cashier (D-098); by-number still checked.

## Left / not verified here
- No bench in this environment: nothing was run at runtime by me; CI is the proof. Possible fallout: old audit_pos / pos_api_test steps where a cashier reads an earlier shift's invoice outside the API.
- Mobile on an own-shift invoice document is not masked (only customers he already knows appear there); a global field mask would need permlevel changes (not done).
- D-097: per-person capability for the lookup/return rule still with the owner.

## X4_3 follow-up after CI run 48906043633 (paris-erp 48906045977 and paris-pos-api 48906048721 green; paris-features red on two lines)
- Red: r4r1 K5 (in-process `get_loyalty_details`) -> fixed in code (not the check): `customer_guard.install_loyalty_guard` wraps the ERPNext function in-process (no core file changed).
- Red: x41 X41_H1 now runs (N4 fixed) but hit NO_OPEN_SHIFT: fixture hands the open shift to the second cashier (reason: one open shift per profile). Check unchanged.
- x43, r4r2 I1-I4/I_H, x4r12 C6 were green in that run.
- Final: the loyalty guard blocked `customer_lookup` itself (grant came after the loyalty read); grant moved before it. CI at head (commit "grant the looked-up customer before..."):
  paris-features 48908477064, paris-erp 48908479504, paris-pos-api 48908481825 — all success (incl. x43 D98_*, r4r2 I1–I4/I_H, x4r12 C6, r4r1 K5, x41 H1/H2, ruff).

---
# RX4_3: independent review of OFF-1 after X4_3 against D-098 (12 Dec 2026). Verdict **FAIL**, goes to Michael (docs/reviews/R4_final.md)

## Done
- No product code changed. Test-only probe: `tests/paris/rx4_3_runtime_attacks.py` (paris-features 48914754968: 56 of 62 PASS).
- D-098 for cashiers: confirmed. All my R4r2 attacks (I1–I4, I_H1, I_H2) and the new routes are closed for a cashier who has his own open shift on the same branch.
  The new routes tried: export, print view / print HTML, report builder, group-by count, search_link, global search, validate_link, linked docs, Payment Entry, Loyalty Point Entry, GL / Payment Ledger Entry, Version, Contact, Address, Dynamic Link.
  Lookup by the full number masks the mobile and hides the customer id.
- Earlier findings fixed: N4, N6 (C6), N7 (ruff), K5. CI was green on the X4_3 code: paris-features 48908477064, paris-erp 48909615033, paris-pos-api 48909617571.

## Left (fix agent / Michael)
- **N9 FAIL (branch separation, proven over HTTP):** `hooks.py:158` replaces `branch.has_permission` for Sales Invoice.
  A branch manager of BR2 opens, reads (REST, desk getdoc) and prints any BR1 sale by number (rx43 B1, B2, B_H1–B_H3).
  Fix: register both hooks (a list), or call `branch.has_permission` first. Do not edit the rx43 checks.
- N10: a looked-up customer who has an Address cannot be sold to by the cashier (PermissionError, rx43 F1). Probably older than X4_3; not checked on the base.
- N11 (owner): `find_invoice_for_return` by full number has no log and no rate limit. Sequential numbers let a cashier step through the branch's sales (masked mobile, name when typed).
- D-097: F8 lookup capability and the till-user rule as a capability stay with Michael.
- CI at the branch head is red only through the rx43 FAIL lines (intended evidence).

## X4_4 (OFF-1 round 4 fix, N9) — 12 Dec 2026
- Done: `hooks.py` now registers BOTH `branch.has_permission` and `customer_guard.sales_invoice_permission` for Sales Invoice (Frappe runs every listed hook; either can refuse), so D-025 #2 branch separation and the D-098 cashier rules both apply. X4_3 cashier closures untouched.
- Added a branch rule for Payment Entry (`branch.payment_entry_permission`, `branch.q_payment_entry`: only entries whose references are all Sales Invoices of the user's branches). POS Invoice already had the branch hook.
- Tests: `tests/paris/test_x4_4_hooks.py` (pure Python, hook registration) and `tests/paris/x4_4_runtime_attacks.py` (N9 as a permanent check: another branch's manager vs read/print/email/get/list/print html/report view of Sales Invoice, POS Invoice, Payment Entry; cashier D-098 and Administrator controls). No old test changed or weakened.
- Left: read the CI result of paris-features at head (I could not run pytest or the site locally). N10 (cashier sale to a customer with an Address refused) is NOT fixed here; it is a separate finding.
- paris-features run 48922792851 at head: success, all suites PASS incl. rx43 62/62 and x44 15/15. N10 fixed (also in X4_4): cashier gets Address read/select (`install.CASHIER_PERMS`) limited by `customer_guard.address_query_conditions` / `address_has_permission` (only customers he may read; no write). Verified by rx43 F1. Payment Entry fixture in x4_4 fixed (paid amount).

---
# RX4_4: independent review of OFF-1 after X4_4 (12 Dec 2026). Verdict **PASS WITH FIXES** (docs/reviews/R4_final2.md)

## Done
- No product code changed. Test-only probe: `tests/paris/rx4_4_runtime_attacks.py`.
  It pits a branch manager of BR2 against a BR1 document of EVERY doctype that `branch.has_permission` / `has_permission_by_warehouse` guarded on paris-audit (17), plus Payment Entry and a non-POS Sales Invoice.
  It checks in-process (read, print, client.get) and over HTTP (REST document, desk getdoc, REST list, printview, print html, get_value, report view, find_invoice_for_return). A BR1 manager is the control.
- paris-features 48925059696 (head code `798eccf` + probe): success. rx44 117/117, rx43 62/62 (N9 B1/B2/B_H1–B_H3 green unedited; N10 F1 green), x43 17/17, r4r2 9/9, all other suites PASS. paris-erp/paris-pos-api green at `798eccf`.
- hooks.py compared with paris-audit: only Sales Invoice changed (now both hooks, and Frappe 16 refuses if any hook refuses). Customer, Contact, Address and Payment Entry hooks were added. No branch hook was dropped.

## Left
- Minor fix task (D-093): N12 (an Address shared by several customers shows the other customers' ids to a cashier who may read one of them; require all links readable), N13 (x44 D98 own-shift check asserts nothing).
- Owner: N11 (lookup by invoice number has no log or rate limit) and the D-097 capability items.
- Full paris-audit regression before the batch merge into paris-lab (D-093).
