# R4 — Independent review of OFF-1 (D-072), branch `paris-off1`

Reviewer: R4 queue agent (Opus), 11 Dec 2026. Reviewed commits: `917ede2`, `9f0a80c`, `0124fd7`, `dd8dc60` (T4 / OFF-1 + D-090).
This review changed no product code. It adds one test file with the review's evidence: `tests/paris/r4_runtime_attacks.py`. CI picks it up by name (D-092).

## Verdict: **FAIL** (D-093: data leak)

The bootstrap leak is closed, and the new exact-mobile lookup works as D-090 describes. But a cashier can still get the **same data** (every customer's
mobile, a partial-mobile search, and another customer's credit limit) through standard Frappe routes. The fix did not touch them. A runtime test
over real HTTP proves this. D-090 says "no listing/browsing of customers … OFF-1 bulk exposure stays fixed", so this is a data-leak defect. Under D-093 that means FAIL.

## Evidence (CI)

| Run | Commit | What it shows |
|---|---|---|
| paris-audit 48461556096 | `bb4e25f` (base, before OFF-1) | `G07_customer_data_is_chain_wide_observed=PASS actual=(True, 'ok', 500.0)`: a BR5 cashier's `bootstrap` held BR4 customers, and `customer_balance` gave a credit limit. **This is the runtime proof of the original leak.** |
| paris-features 48827780868 / 48829064585 / 48830498606 | `917ede2`, `9f0a80c`, `0124fd7` (tests-first commits) | `off1_runtime_attacks` stopped at `00_fixture=FAIL` each time (payment method; cashier roles; credit-limit reason). **The OFF-1 test itself never ran against the unfixed code.** |
| paris-features 48874987756 (dispatched by R4) | R4 probe commit (product code = `dd8dc60`) | `off1_runtime_attacks=PASS checks=23 failed=0`; `r4_runtime_attacks=FAIL checks=11 failed=8` (below) |
| paris-pos-api 48873529157 | `dd8dc60` | ruff FAIL (E402 `pos.py:420`, E702 in the off1 test); P21, P22, P35, P37, P46, P50 FAIL (old tests now get `CUSTOMER_NOT_SELECTED`) |

No paris-features run was started by the push of `dd8dc60`. All earlier runs were `workflow_dispatch`. R4 started run 48874987756 so the fix would have a runtime result.

## Questions asked by the task

1. **Was the leak proven by a real test?** Yes, but not by the OFF-1 test. The pre-existing regression check `audit_pos.py` G07 recorded it at runtime on the
   base (run 48461556096 above). The new A1–A3 checks were written first, but every pre-fix run failed in the fixture, so they never showed red. Their first
   real result is green, after the fix. `docs/AGENT_STATUS.md` says "proved by test (before the fix)". That claim is inaccurate (F5).
2. **Is the fix complete (no other path returns the data)?** **No** (F1–F3).
3. **Does the cashier screen still work?** Mostly yes. Bootstrap still serves items, profile and payment modes (A4). Lookup → select → `customer_balance` /
   `loyalty_balance` work for the looked-up customer and for walk-in (C9, C12). Six old paris-pos-api checks are red and were left unchanged, so loyalty
   earn and redeem, live balance, offline credit over the limit and concurrent redemption are **unverified** on this branch (F4).
4. **Are the tests real?** The OFF-1 runtime tests are real. They call the actual whitelisted functions on a real ERPNext 16.60.0 site, and the D-090
   attacks pass: partial/wildcard input, enumeration (6 answered of 41, then RATE_LIMIT), refusals logged, per-cashier and per-customer grant. Their
   weaknesses: they call functions in-process as the user, so they never take the HTTP route where F1–F3 live, and a few PASS lines print misleading
   detail text (F7).

## Findings

### F1 — FAIL — Every customer's name and mobile is still listable by a cashier (runtime-proven)
`install.py` `CASHIER_PERMS` gives PARIS Cashier `Customer: read, select`. Customer has no `permission_query_conditions`, so nothing scopes it.
- `R4_01` `frappe.client.get_list("Customer", fields=[name, customer_name, paris_mobile, mobile_no], limit_page_length=0)` → ok, 15 rows, including the other customer's mobile.
- `R4_02` `frappe.desk.reportview.get` → same.
- `R4_H1` `GET /api/resource/Customer?fields=["name","paris_mobile"]&limit_page_length=0` (real HTTP session of the cashier, all before_request guards active) → HTTP 200 with the mobile.

This is the OFF-1 bulk exposure (name + mobile of every customer), reached through a different URL. It also makes the lookup's rate limit and log moot.

### F2 — FAIL — A partial mobile finds customers (runtime-proven)
`R4_03` / `R4_H3`: `frappe.desk.search.search_link("Customer", txt=<first 6 digits>)` → HTTP 200 and the customer. D-090 says "no partial search".

### F3 — FAIL — Another customer's credit limit is readable without a lookup (runtime-proven)
`R4_04` / `R4_H2`: `frappe.client.get("Customer", X)` and `GET /api/resource/Customer/X` return the `credit_limits` child table (4321 in the fixture)
for a customer the cashier never looked up. `customer_balance` now refuses this (`CUSTOMER_NOT_SELECTED`), but the document route still gives it.
The T4 task names this attack explicitly ("another branch's credit details beyond the selected customer").

Not leaking (checked, PASS): `erpnext.accounts.utils.get_balance_on` over HTTP is refused (403, blind-count guard). The in-process call returns the
balance, but the real route is closed. ERPNext's `get_loyalty_program_details_with_points` was not found on 16.60.0 (404 / DoesNotExist), so that check proves nothing either way.

### F4 — FAIL — Points, credit limit and outstanding of any customer leak through `submit_invoice` (from the code; not runtime-proven by R4)
`submit_invoice` → `_build_and_submit` → `_resolve_customer` accepts **any customer id** (`data.customer`) or **any phone** (the exact `paris_mobile` match),
with no `_require_selected`, no lookup log and no rate limit. Its refusals then disclose that customer's figures:
- `redeem_points` above the balance → `LOYALTY_BALANCE "<n> points asked, <live> available"` (`pos.py` ~line 692);
- an unpaid (credit) sale → `CREDIT_LIMIT "customer X: … (limit L, would owe O+unpaid)"` (`_check_credit`, ~line 798).

Either one is an unlogged, unlimited oracle for a customer's points, credit limit and outstanding balance. The rate limit and log D-090 requires can be bypassed this way.
It needs an open shift and one valid line, so R4 did not build it in the probe. A fix should add it as a runtime attack test.

### F5 — FAIL (test coverage of money paths) — Old money tests left red, not updated
paris-pos-api on `dd8dc60`: P21 (loyalty earned), P22 (redeem online), P35 (live balance), P37 (offline credit over limit logged), P46 (concurrent
redemption), P50 (return after redeemed points) fail. Their helpers now get `CUSTOMER_NOT_SELECTED` (or a `TypeError` from it). `AGENT_STATUS.md` lists them under "Left".
The result is that loyalty and credit behaviour (money) is unverified on the branch after a change to the endpoints those checks use. Each one needs a
`customer_lookup` step first, with the reason recorded. No expectation may be weakened. `pos_ui_e2e.py` U14 is likewise listed as untouched.

### F6 — minor — CI static check red
ruff E402 (`from paris_erp import customer_lookup_logic as CL` at `pos.py:420`, mid-module) and E702 (`off1_runtime_attacks.py:90`, semicolons).

### F7 — minor — Test and status wording
- `off1_runtime_attacks.py` prints fixed detail strings on PASS: `A3 … =PASS financial keys present`, `C2 … =PASS a listing function exists`. This misleads a log reader.
- `AGENT_STATUS.md`: "Claim: proved by test (before the fix)" should say it was proven by `audit_pos` G07 at base (run 48461556096), and that the
  OFF-1 test never ran red (fixture errors).
- `loyalty_balance` checks `exists` before `_require_selected`, so `BAD_PAYLOAD does not exist` vs `CUSTOMER_NOT_SELECTED` tells whether a customer id exists.
  This is minor, but it is an unlogged existence oracle.

### F8 — open item for the owner (D-097)
D-097 requires every permission a feature checks to be configurable per person. The lookup is open to everyone listed on the POS Profile, and its limits are
site-wide (they can only be lowered). `capabilities.py` puts `PARIS Cashier` in `NEVER_ROLES`, so a per-person grant is impossible today. The developer flagged this
correctly as an owner decision. It should be put to Michael, with a capability id (e.g. `POS-CUSTOMER-LOOKUP`, default = allow for cashiers) once the grant store exists.

## What is good (keep)
- `bootstrap` returns `customers: []`. The browser no longer caches customers (`saveBoot`).
- `customer_lookup`: exact 11-digit mobile only (Arabic digits normalised), minimal D-090 fields, age of the oldest unpaid invoice and an overdue flag,
  loyalty value. Rate limit per user (6/min, 60/h) with an atomic Redis counter. Every hit, miss and refusal is logged with a masked mobile. Config can only lower the limits.
- `customer_balance` / `loyalty_balance` answer only for walk-in or a customer this user looked up (8 h, per user, per customer).
- Old-test changes (G07, P01) record their reason and do not weaken an attack. G07 now asserts the closed state.
- Pure rules are unit-tested (`test_customer_lookup.py`, green in CI).

## Required before re-review (round 2, D-093)
1. Close F1–F3 at the permission layer, without changing ERPNext core. For example, remove PARIS Cashier's Customer list/read and replace it with the cashier API (with the
   `create` the new-customer path needs), or add a `permission_query_conditions` / `has_permission` hook for Customer that restricts cashiers to walk-in plus
   the customers they looked up. Also strip `credit_limits` for them. Then check that sale validation still reads the customer with the cashier's permissions
   (`_resolve_customer` inserts with the cashier's own permission).
2. Close F4: `submit_invoice` must refuse an existing customer that was not looked up (or treat a phone match as a logged, rate-limited lookup), and its
   refusal texts must not state the limit, outstanding or points of a customer that was not looked up.
3. Turn `r4_runtime_attacks.py` green, and add attack tests for F4 over HTTP. Do not weaken any R4 check (D-072).
4. Update P21/P22/P35/P37/P46/P50 (and U14) with a lookup step, giving the reason. Make paris-pos-api green, ruff included.
5. Correct the AGENT_STATUS wording (F7).
