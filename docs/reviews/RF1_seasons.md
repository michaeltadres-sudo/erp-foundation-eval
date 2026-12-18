# RF1 — Independent review (D-072) of F1 SEASONS on `paris-f-seasons`

- Reviewer: PARIS ERP agent, task RF1 (D-076 / D-077 queue). I did not write F1. **No code was changed by this review.**
- Scope: the F1 commits after base `bb4e25f` (paris-audit tip): `ff4c630` (tests, red), `bb9f0dd` (implementation), `3e078b3` (status). Diff: `git diff bb4e25f 3e078b3` — 15 files, only `apps/paris_erp/**`, `tests/paris/test_season_logic.py`, `docs/AGENT_STATUS.md`.
- Decisions checked (origin/main `docs/PARIS_MASTER_PLAN.md`): **D-078** (seasons = feature 1, tests first, CI, review), **D-079** (1) seasons `Summer/Winter + year` (صيفي/شتوي), **MANDATORY on every purchase line**. Task text F1 in `agent/queue.json`; `docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md` 6.2 (season is a Purchase Invoice Item field, mandatory, copied to the lot; P-09 rule 4).
- CI on this branch (`gh run list -b paris-f-seasons`), all `workflow_dispatch` on `3e078b3`:

| Run | Workflow | Result | Base `paris-audit` (run) |
|---|---|---|---|
| 48679271012 | paris-erp | **failure** — `CHECK paris_runtime app_installed_on_site=FAIL` (paris_erp absent), `RESULT paris pass=2 fail=1`, cascade of POS set-up errors | success (48461560055) |
| 48679274793 | paris-pos-api | **failure** (app not installed; uninstall step) | success (48461563519) |
| 48679267124 | paris-audit | failure — RA14/RA15 PoC expectations `actual=MISSING` (app not installed) | failure (known FAILs, 48461556096) |

- Local: `pytest tests/paris/test_season_logic.py` → 28 passed (pure Python, no Frappe).

## Verdict: **FAIL**

The branch does not install: `hooks.py` raises at import, so every runtime check fails and none of F1 has been run against Frappe. Separately, the D-079 mandatory rule would be **off** by default even after the import is fixed. Fix B1 and B2, add the runtime tests (M1, M2), then request a fresh review.

## Findings

### BLOCKER

**B1 — `hooks.py` crashes on import (KeyError 'Item'); the app cannot be installed or loaded.**
- File: `apps/paris_erp/paris_erp/hooks.py:152`
- Evidence: `doc_events.setdefault("Item", {})["validate"] = _as_list(doc_events["Item"].get("validate")) + [...]`. Python evaluates the right side first, so `doc_events["Item"]` is read before `setdefault` creates it. CI paris-erp run 48679271012, step "Install paris_erp at runtime": `File "apps/paris_erp/paris_erp/hooks.py", line 152 ... KeyError: 'Item'`. After that: `app_installed_on_site=FAIL` and `ModuleNotFoundError: No module named 'paris_erp'`. paris-pos-api fails the same way. On the base branch both workflows pass. I reproduced it with plain Python (`d={}; d.setdefault("Item",{})["validate"]=d["Item"]...` → KeyError).
- Fix: `doc_events.setdefault("Item", {})` on its own line first, then assign (as lines 149–151 already do for the purchase doctypes). Add a test that runs hooks.py (see M2).

**B2 — D-079 "mandatory" is OFF by default: `season_required` reads 0 when the value was never stored.**
- Files: `apps/paris_erp/paris_erp/season.py:35-36`, `season_logic.py` `is_required`, `paris_settings.json:119-125`. No install step or patch writes the field (`grep season_required apps/paris_erp/paris_erp/install.py apps/paris_erp/paris_erp/patches*` → nothing).
- Evidence: `required()` calls `frappe.db.get_single_value("PARIS Settings", "season_required")`. In Frappe v16 (`frappe/database/database.py`, version-16, `get_single_value`), a missing row gives `val = None`, then `val = cast_fieldtype(df.fieldtype, val)`. For `Check` that is `cint(sbool(None))` = **0**. The field's `"default": "1"` applies only when the Settings form creates or saves a new document. It is not written into `tabSingles` for an existing site on migrate, or for a fresh site whose PARIS Settings were written by code. So `is_required(0)` → False and `before_submit_purchase_lines` lets a purchase invoice with no season through. The unit test `test_required_by_default_and_owner_can_switch_off` (`tests/paris/test_season_logic.py:69`) asserts `is_required(None) is True`, but `None` never reaches that function at runtime. The test passes while the real behaviour is wrong.
- Fix: either (a) an `after_install` step plus a `patches.txt` patch that writes `season_required = 1` when no value is stored (idempotent), or (b) invert the flag (`season_optional`, default 0) so an absent value means mandatory. Then add a runtime test: on a freshly migrated site, submitting a PI with a line without a season is refused.

### MAJOR

**M1 — No runtime (Frappe) test for any F1 security or business rule. The new unit tests never run in CI.**
- Files: `tests/paris/test_season_logic.py` (all), `.github/workflows/paris-erp.yml:52` (pytest list = `test_cash_logic.py test_runtime_scripts.py` only). Commit `3e078b3` says the workflow was left alone (the token lacks `workflows` permission).
- Evidence: the task requires tests first, "including that branch staff cannot edit seasons and no cost leaks to users without PUR-VIEW". Those two points are covered only by reading files: JSON role lists, and `"STAFF_ROLES" in src` (`test_item_season_edit_is_not_a_branch_right`, line 135). No test makes a cashier or branch manager try a REST or desk write on PARIS Season or `Item.paris_season`. No test runs the report as a non-PUR-VIEW user and looks for `stock_value`. No test submits a PI or PR without a season. That is why B1 and B2 went unnoticed. D-078 requires CI for each feature.
- Fix: (1) Michael (or a token with `workflows` permission) adds `tests/paris/test_season_logic.py` to the pytest line in paris-erp.yml. (2) Add a runtime suite in the paris-erp job, with attack-style checks that must end in a refusal: a cashier, and a branch manager who also holds System Manager, try to create, write and delete PARIS Season (403); a staff member changes `Item.paris_season`; a non-PUR-VIEW user who holds a report role (e.g. a PARIS Branch Manager who also holds Accounts User) runs the report and gets no `stock_value` column or key; a PI or PR submitted without a season is refused, and accepted when the owner switches the rule off; a line season defaults from the item.

**M2 — `test_hooks_wired` is vacuous: it searches the text of hooks.py and never runs it.**
- File: `tests/paris/test_season_logic.py:141-147`
- Evidence: the test passed locally while hooks.py cannot be imported (B1).
- Fix: run the hooks module against a stub (e.g. inject a fake `frappe` into `sys.modules`, or `exec` the file with minimal globals) and assert on the resulting `doc_events["Item"]["validate"]`, `doc_events["Purchase Invoice"]["before_submit"]` and `has_permission["PARIS Season"]`. Keep the runtime check in CI (`app_installed_on_site`).

**M3 — The report takes the season from Item, and nothing ever writes `Item.paris_season` from the purchase line.**
- Files: `report/paris_season_sell_through/paris_season_sell_through.py:15,21-26`, `season.py:46-51`. The status doc claims "the report derives season from the item (the latest purchase season)".
- Evidence: `validate_purchase_lines` only copies Item → line. When the buyer types a season on a line for an item without one (or changes it, which D-079 and the task allow), the item keeps its old or empty season. The mandatory line season (study 6.2, P-09 rule 4: "season comes from the purchase invoice") therefore never reaches the report. Stock bought as "Winter 2027" can show under "(no season)" or under another season.
- Fix: choose and record one source. Either (a) on PI/PR submit, set `Item.paris_season` from the line when it is empty (and log or flag a conflict), or (b) build the report from purchase lines (or lots, F2) rather than Item. Add a test for the case "line season typed, item empty".

**M4 — The report bypasses branch scope: branch-restricted back-office roles see every branch.**
- File: `report/paris_season_sell_through/paris_season_sell_through.py:12,20-26`; report roles in `paris_season_sell_through.json`.
- Evidence: the roles include Purchase Manager, Purchase User and Stock Manager. `branch.is_restricted()` (`branch.py:88-96`) makes every user branch-restricted except the chain-wide roles (System Manager, Accounts Manager, Accounts User). Bin and Sales Invoice are scoped by `permission_query_conditions` / `has_permission_by_warehouse` (`hooks.py:139-140`). The report runs raw `frappe.db.sql` on `tabBin` and `tabSales Invoice`, so a branch-restricted Stock Manager gets the quantities and sales amounts of all branches.
- Fix: for `branch.is_restricted(user)`, filter Bin by the user's branch warehouses and Sales Invoice by its POS profile or warehouse. Or limit the report roles to the chain-wide roles plus the owner. Add a runtime test with a BR1 Stock Manager.

### MINOR

**m1 — `season_required` can be switched off by any System Manager, without a reason or an audit row.**
`paris_settings.json:119-125`: permlevel 1 write = System Manager. Its description says "Only the owner/System Manager". PARIS Settings is in `access_control.PROTECTED_DOCTYPES` (owner-only in enforce mode), which limits this. But unlike the other lowering switches (`limits.py` SETTINGS_FIELDS, written reason, logged), turning off an owner decision (D-079) leaves no reason and no `paris_audit_log` row. Fix: add `season_required` to the reasoned and logged Settings fields (limits.py) and test that switching it off is logged. The F1 status already lists this as left.

**m2 — Disabled seasons are accepted on purchase lines.** `PARIS Season.enabled` exists, but `before_submit_purchase_lines` (`season.py:54-59`) only checks that the field is not blank (Link validation checks existence). Fix: refuse a line whose season is disabled, or add a `link_filters` / `set_query` on enabled.

**m3 — The tested helper is not the code that runs.** `season.validate_purchase_lines` (`season.py:46-51`) re-implements defaulting instead of calling `season_logic.apply_defaults`, which is what `test_default_from_item_only_when_empty` tests. Fix: call `L.apply_defaults`. Also, that test accepts two outcomes (`== [...""] or == [...None]`), which is loose but harmless.

**m4 — Sales from POS Invoices that are not yet consolidated are not counted** (`report ...py:21-23` reads Sales Invoice only). If the PARIS cashier flow creates POS Invoices, sales in an open closing period are missing from sell-through. Fix: include submitted POS Invoices not yet consolidated, or document the limit.

**m5 — Trailing newline removed** from `fixtures/custom_field.json` and `paris_settings.json` (cosmetic diff noise).

## Checks that passed

- **ERPNext / Frappe core untouched:** the diff touches only `apps/paris_erp/**`, one new test file and the status doc. Custom fields come through fixtures (module PARIS ERP). No core file changed.
- **Nothing weakened (D-072):** no existing test, attack test, workflow or guard was changed. `hooks.py` only adds entries. Purchase `validate` / `before_submit` hooks are prepended or appended to existing lists, not replaced.
- **Cost visibility (design):** PARIS Season has no cost field. The report selects `stock_value` only when `cost_guard.sees_cost()` is true, and the cost column only appears then. The report roles equal `cost_guard.COST_READERS` and exclude PARIS Cashier, Branch Manager, Sales User and Stock User. `sales_amount` is a selling figure, not a cost. Not yet proven at runtime (M1).
- **Role scope of the master:** DocType write is System Manager only. `season.has_permission` (only ever denies) refuses write, create, delete, submit, cancel and amend to STAFF_ROLES even if they hold other roles. `guard_item_season` refuses a staff change of `Item.paris_season`. Not yet proven at runtime (M1).
- **Names / Arabic labels:** `^(Summer|Winter) (20\d\d)$` with labels صيفي / شتوي + year, built from type and year; a Winter season may run past the new year. Matches D-079.
- **Purchase line season:** `allow_on_submit = 0` on both line fields, so a submitted line's season cannot be changed afterwards.
- **Fake data only, no secrets:** none in the diff.

## Required before re-review
1. B1 fixed; paris-erp and paris-pos-api green again on this branch (as on base).
2. B2 fixed with a runtime proof that the mandatory rule holds on a freshly migrated site.
3. M1 runtime suite in CI (and the unit file in the pytest line), M2 hooks test.
4. M3 and M4 decided and fixed (or M3 recorded as an owner decision).
