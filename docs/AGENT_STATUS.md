# AGENT STATUS (branch paris-f-seasons)

## F1 SEASONS (D-076, owner decisions D-079) — code written, tests green locally (pure logic); runtime CI not yet run

Done
- `season_logic.py` (pure rules): names `Summer YYYY` / `Winter YYYY` (Arabic labels صيفي / شتوي + year), master consistency, default-from-item, mandatory check, sell-through, report build.
- Doctype **PARIS Season** (type, year, name, Arabic label, start/end dates). Write: System Manager only; the others read. `season.has_permission` also denies write to PARIS Cashier / Branch Manager whatever else they hold.
- Custom fields `paris_season` (Link PARIS Season) on Item, Purchase Invoice Item, Purchase Receipt Item (fixtures, module PARIS ERP).
- Hooks: validate defaults an empty line season from the item (a typed one is kept); **before_submit refuses a Purchase Invoice / Purchase Receipt with a line without a season** (D-079). `PARIS Settings.season_required` (default on, permission level 1) lets the owner change the rule. Item season changes by branch staff are refused.
- Report **PARIS Season Sell-Through** (sold qty / sales amount / stock qty / sell-through % by season and item group). Stock value column only when `sees_cost()` (PUR-VIEW); report roles exclude branch staff.
- Tests first: `tests/paris/test_season_logic.py` (28 tests). NOT yet in a workflow: the push token has no `workflows` permission, so add `tests/paris/test_season_logic.py` to the pytest line of .github/workflows/paris-erp.yml by hand. Red commit precedes the implementation.

Left / caveats
- `docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md` (section 6.2) is NOT in this branch, so it could not be read; the season-from-purchase-line rule follows the task text (P-09 rule 4). Check against the study.
- No bench in this environment: nothing was run against Frappe. Needed in CI: a runtime attack test (cashier REST write to PARIS Season refused; a user without PUR-VIEW gets no `stock_value` from the report; submit without season refused; set `season_required` off then on). Migrate must create the doctype, fields and report.
- Verify the `season_required` toggle audit-logging (limits-style reason + log) — not wired; the field is only permission-level 1.
- Seasons are not yet on Sales/stock ledger lines; the report derives season from the item (the latest purchase season). A per-batch season (FIFO study) is a follow-up.
- Existing purchase documents have no season; they are not touched (the rule applies at submit of new ones; amending an old draft will require a season).
