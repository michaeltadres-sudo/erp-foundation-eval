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

## RF1 independent review (D-072) of F1 SEASONS — done: verdict **FAIL** (docs/reviews/RF1_seasons.md)

Done
- Reviewed the F1 diff `bb4e25f..3e078b3` against D-078 / D-079, the F1 task and the FIFO study 6.2. Read CI runs 48679271012 (paris-erp), 48679274793 (paris-pos-api) and 48679267124 (paris-audit). Ran the 28 unit tests locally (pass). No code was changed.

Left (for the F1 fix task, then a new review)
- B1: `hooks.py:152` KeyError 'Item' at import. The app does not install, so paris-erp and paris-pos-api are red (both green on base).
- B2: `season_required` reads 0 when never stored (Frappe casts None to 0 for Check). D-079 "mandatory" is off by default: add an install step and a patch, or invert the flag.
- M1/M2: no runtime tests (cashier/branch manager write on season, no `stock_value` for non-PUR-VIEW, submit without season refused). The unit file is not in the paris-erp.yml pytest line, which needs a token with `workflows` permission or Michael. `test_hooks_wired` is text-only.
- M3: the report uses `Item.paris_season`, and nothing writes it from the purchase line. M4: the report's raw SQL ignores branch scope for branch-restricted Stock/Purchase roles.
- Minor: m1 to m5 in the review.
