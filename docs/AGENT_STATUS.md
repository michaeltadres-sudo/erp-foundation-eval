# Agent status — OFF-1 (task T4, branch paris-off1)

## Claim: proved by test (before the fix)
`tests/paris/off1_runtime_attacks.py` checks A1–A3: a BR1 cashier calls `pos.bootstrap`. Before this change the code returned every enabled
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
