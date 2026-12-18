# RF2 — Independent review (D-072) of F2 SUP-PL supplier claim report and the RF1 fixes on `paris-f-seasons`

- Reviewer: PARIS ERP agent, task RF2 (D-076 / D-077 queue). I did not write F2 or the RF1 fixes. **No code was changed by this review.**
- Scope: the commits after the RF1 review `bc8aa1f`: `3af04e1` (RF1 fix tests, red), `e08989d` (RF1 fixes), `ccd7324` (runtime script + F2 tests, red), `68545d0` (F2 implementation + status). Diff: `git diff bc8aa1f 68545d0`. 19 files, all under `apps/paris_erp/**`, `tests/paris/**` and `docs/AGENT_STATUS.md`.
- Decisions checked (origin/main `docs/PARIS_MASTER_PLAN.md`): **D-072** (tests, independent review, no weakened attack test, no security gate bypassed, old-test changes give a reason), **D-078** (2) SUP-PL with FIFO lot cost (tests first, CI, review), **D-079** (1) season mandatory on every purchase line, (2) FIFO from day one. Also `docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md` 6.1–6.6 and P-09 as the implementation cites them, and `docs/reviews/RF1_seasons.md`.
- CI on this branch, all `workflow_dispatch` on `68545d0`:

| Run | Workflow | Result | Notes |
|---|---|---|---|
| 48684669883 | paris-erp | **success** | `CHECK paris_runtime app_installed_on_site=PASS`, `python_import_in_every_container=PASS`; `RESULT erpnext pass=13 fail=0`, `pass=31 fail=0 not_tested=3`, `RESULT paris pass=22 fail=0 not_tested=1`, `paris_cc pass=9 fail=0`. The `F_*=FAIL` lines are the feature-off negative control (expected). The pytest step still runs only `test_cash_logic.py test_runtime_scripts.py`. |
| 48684673192 | paris-pos-api | **success** | `RESULT erpnext pass=13 fail=0`, `RESULT paris_pos pass=55 fail=0` |
| 48684666636 | paris-audit | **static job FAILED**; integration job still running after more than 3 h at review time | `CHECK paris_audit_static no_sql_built_from_variable_text=FAIL expected=[] actual=['…/paris_season_sell_through.py:23', '…/paris_season_sell_through.py:27']`. The same check is **PASS** on base paris-audit (run 48461556096). It already failed on the F1 commit (run 48679267124, lines :20 :27), which RF1 did not report. |

- Local run: `pytest tests/paris/test_season_logic.py tests/paris/test_season_fixes_rf1.py tests/paris/test_supplier_claim_logic.py` gave **76 passed**. These are pure Python. None of them runs in CI.
- ERPNext v16 sources read for the loader findings (via the GitHub API, `frappe/erpnext@version-16`): `stock/doctype/stock_reconciliation/stock_reconciliation.py` `get_sle_for_items`, `stock/doctype/stock_entry/stock_entry.json`, `controllers/selling_controller.py` `get_sle_for_target_warehouse`.
- The probes below call `lot_ledger.events_from_ledger` and `Ledger.apply` directly on fake rows shaped like real Stock Ledger Entries. Script: see Appendix.

## Verdict: **FAIL**

The RF1 blockers are fixed and proven at runtime: the app installs and imports, and paris-erp and paris-pos-api are green. F2 has three problems:

1. A required security gate is red on this branch (B1).
2. The report crashes on the first Stock Reconciliation (B2).
3. Several real ERPNext stock-ledger shapes are mapped wrongly, so claim figures sent to a supplier can be wrong (M1, M2).

None of F2 has run on a bench. Its access control is tested only by grepping source text (M3). That is the pattern RF1 M2 rejected.

The pure FIFO lot engine (`Ledger`) is well built, and its tests are real. The problems are at the ERPNext boundary and in the proof of access.

## Findings

### BLOCKER

**B1 — Security static gate `no_sql_built_from_variable_text` is red on this branch and passes on base.**
- File: `apps/paris_erp/paris_erp/paris_erp/report/paris_season_sell_through/paris_season_sell_through.py:23-29`. Both queries are f-strings: `{cond}` at :26, and `{", sum(b.stock_value) as value" if cost else ""}` at :28.
- Evidence: paris-audit run 48684666636, static job: `no_sql_built_from_variable_text=FAIL … :23, :27`. The same check passed on base run 48461556096. The RF1 fix commit `e08989d` edited this file and left it failing. `docs/AGENT_STATUS.md` says "NOT run on a bench / CI" and does not mention the red gate. D-072 (3) requires the required tests to pass, no failed result hidden, and no gate bypassed. The values are bound parameters, so I found no injection path. But a red gate blocks merge and deploy, and the fix must not be an exemption.
- Fix: write static SQL, e.g. `where si.docstatus = 1 and (%(season)s is null or i.paris_season = %(season)s) and (%(item_group)s is null or i.item_group = %(item_group)s)`. Use two fixed query strings for the cost and no-cost Bin query, or always select `stock_value` and drop it in Python for non-PUR-VIEW users, as `:31-33` already does. Do not add an allow-list entry. Re-run paris-audit and quote the PASS.

**B2 — The supplier claim report crashes on any site that has a Stock Reconciliation. When it does not crash, it reads the count wrongly.**
- Files: `apps/paris_erp/paris_erp/lot_ledger.py:343-344` (Stock Reconciliation → `count` with `qty=actual_qty`), `lot_ledger.py:203-206` (`_on_count` raises on 0), `supplier_claim.py:34-35` (reads only `actual_qty`).
- Evidence: ERPNext v16 `stock_reconciliation.py` `get_sle_for_items` writes `"actual_qty": 0` and puts the counted quantity in `qty_after_transaction` for every non-batch row. `stock_ledger.py` then treats the row as a balance reset, not a delta. Probe 1: a purchase followed by a Stock Reconciliation SLE (`qty=0`) gives `ValueError: count: quantity must not be zero`. `Ledger.apply` stops, so `execute()` returns a server error for the owner. Stock Reconciliation is the standard ERPNext way to load opening stock and to post a count (the F4 monthly stocktake, D-078 (4), will likely post one). Even if the 0 were skipped, the difference would be lost and the lot queue would drift from the books.
- Fix: load `qty_after_transaction` and compare it with the replayed queue quantity for that (item, warehouse). Emit `count` with the difference, and skip it when the difference is 0. Treat a reconciliation whose `purpose` is "Opening Stock" as opening lots (D-F10). Add tests with SLE rows shaped like ERPNext's (actual_qty 0, absolute qty_after_transaction).

### MAJOR

**M1 — Wrong claim prices when the purchase or sale UOM is not the stock UOM.**
- Files: `supplier_claim.py:41,43,44,45,46` (`base_net_rate`), `supplier_claim.py:56` (`net_rate=d.get("base_net_rate")`), `lot_ledger.py:325,331`.
- Evidence: the SLE quantity (`actual_qty`) is in the stock UOM. `base_net_rate` on a Purchase, Sales, POS or Delivery line is per transaction UOM, and `conversion_factor` relates the two. Example: an item bought by the dozen at 1,200 per dozen gets a lot price of 1,200 per piece. Every piece sold under 1,200 then becomes a "claim". That figure goes to the supplier in the Supplier view. No test uses a UOM other than 1:1.
- Fix: price per stock unit = `base_net_rate / conversion_factor` (or `base_net_amount / stock_qty`), for both purchase and sale lines. Add tests with `conversion_factor=12`.

**M2 — Loader mis-maps common ERPNext stock movements. Lots vanish or are misclassified. All probes reproduced.**
- `lot_ledger.py:338`, `supplier_claim.py:47`: `Stock Entry.is_opening` is a **Select "No"/"Yes"** in ERPNext v15 and v16 (`stock_entry.json`), not a Check. `r.get("is_opening")` is truthy for `"No"`. Probe 2: a normal Material Receipt with `is_opening="No"` becomes `purchase` from `UNKNOWN` (an "opening lot"), not a count surplus (R-7).
- `lot_ledger.py:333-334`, `supplier_claim.py:47,59`: the loader branches on `stock_entry_type`, which is a Link to a user-nameable *Stock Entry Type*, and not on `purpose`. Probe 3: a transfer whose type is named e.g. "Branch Transfer" (purpose Material Transfer) gives **no event**. Its lots stay in the source warehouse, and sales in the target branch become "no lot (negative stock)" rows that are never claimed. Other purposes (Repack, Disassemble, Receive from Customer…) are also dropped silently.
- `lot_ledger.py:328-329`: ERPNext `selling_controller.get_sle_for_target_warehouse` adds a **positive** SLE in the target warehouse for an internal-customer Delivery Note or Sales Invoice. The loader reads every positive sales-voucher row as `sale_return`, with `against_line=None`. Probe 4: the pieces go to `problems` as "return beyond sold" and are **lost** (BR1 stock `[]`). The internal Purchase Receipt's negative `from_warehouse` leg then becomes a spurious "purchase return without lot stock". R-6 ("the buyer's slots keep the supplier lot") holds only if a matching internal PR exists. The same-company transfer by DN to a target warehouse loses the lots.
- `lot_ledger.py:329`: when a return line has no `sales_invoice_item` / `pos_invoice_item` / `dn_detail`, `against_line` falls back to the *voucher* number. This happens for consolidated POS credit notes and for returns made without "update stock from original". No sale row has a voucher number as its line, so the returned pieces are dropped from stock.
- Fix: branch on `purpose` (and `is_opening == "Yes"`). Treat a target-warehouse leg of an internal sale as a transfer to that warehouse. Skip the PR `from_warehouse` leg when its lots already moved. When the original line is unknown, match the return by voucher and item (oldest sold first) rather than dropping it. Add a test per case with SLE-shaped rows. List every dropped voucher type or purpose in `problems` so it is never silent.

**M3 — F2 access control and cost visibility are not tested at runtime, only by text search. RF1 M1 (runtime suite) is still open.**
- Files: `tests/paris/test_supplier_claim_logic.py:317-334`. `test_report_code_demands_owner_and_pur_view_and_holds_no_secret` asserts `"is_owner" in src and "sees_cost" in src and "PermissionError" in src`, and `"provisional" in src.lower()`. `tests/paris/f1_runtime_attacks.py` is written but **never run** and not called from any workflow. `.github/workflows/paris-erp.yml` pytest line: unchanged.
- Evidence: RF1 M2 rejected exactly this kind of test. A guard placed after the data is built, or an inverted condition, would still pass. No test runs `execute()` as a non-owner Accounts Manager, a System Manager, a PUR-VIEW back-office user, an impersonation session, or the owner, and checks the refusal or the columns. No test runs the report through `frappe.desk.query_report.run` or `export_query`. None of `supplier_claim.py` (the SQL loader) has run against Frappe. The status doc says so honestly, but D-078 requires CI for each feature.
- Fix: (1) Michael, or a token with `workflows` permission, adds the three unit files to the pytest line and calls the runtime scripts from the integration job. (2) Add an F2 runtime attack set that must end in refusal: non-owner System Manager, Accounts Manager, Accounts User, and a PARIS Branch Manager holding Accounts Manager each run `PARIS Supplier Claim` (desk run, export, prepared report) and get `PermissionError` with no rows. The owner gets the three views, and the Supplier view has exactly the 12 allowed keys. Also seed fake PI → SI → return → transfer → reconciliation documents and check the claim against hand-computed figures.

### MINOR

**m1 — A red-commit test was edited in the green commit without a recorded reason.** `tests/paris/test_supplier_claim_logic.py:309-310` (diff `ccd7324..68545d0`): `led.stock(BR1,"M1")[0][1] == 3` became `sum(...) == 3` plus a lot-identity assertion. This is not a weakening. The new assertion checks lot identity, which is stronger, and it gives up only the merging of slots, which the module docstring says it does not do. But the status says "no old-test edits, so no reasons to record". Record the reason in the status or commit message (D-072 (6)).

**m2 — Dead assertion.** `test_supplier_claim_logic.py:213-216` `test_unknown_version_refused`: the second statement inside `pytest.raises` (`ledger(buy(..., 0, 100))`) never runs, because the first raises. The zero-quantity case is covered by `test_negative_or_zero_quantity_refused`. Remove the line or give it its own `raises`.

**m3 — "owner AND PUR-VIEW" is just "owner".** `paris_supplier_claim.py:35`: `cost_guard.sees_cost()` returns True for every `is_owner()` user (`cost_guard.py:99`), so the second term never refuses. The rule is still correct (owner only, impersonation and jobs excluded by `owner.is_owner`). The comment and the status overstate a second gate. Note that before an owner is designated (D-033), Administrator is the owner and gets the report.

**m4 — The Price drops view ignores the Season filter.** `paris_supplier_claim.py:40-43` applies only the supplier filter, and the JS offers Season for every view.

**m5 — Agreed or rejected compensation can never be recorded, so a double recovery is possible in real use.** `events_from_ledger` never emits `agree_compensation` or `reject_compensation`, and no doctype exists. On a site, every price-drop row stays "Proposed", and the claim keeps the old price on pieces the supplier may already have compensated (R-9, FT-29). This is documented as left. It must be built before a supplier version is ever sent.

**m6 — Supplier version may show an internal Purchase Receipt number as "Purchase Invoice".** When stock came in by PR, `invoice` is the PR name (`lot_ledger.py:325`), which is not the supplier's invoice number. This is a documented assumption. Link PR → PI (`purchase_receipt` on the PI line) before the supplier view is used.

**m7 — Cost and scale.** Every run reads the whole Stock Ledger Entry table and builds `name in (…)` lists of every detail row (`supplier_claim.py:34-47`). `_price_drop_check` calls `remaining()`, which scans every queue, for every older lot on each purchase (`lot_ledger.py:88-89,118-129`), which is quadratic. That is acceptable on fake data. Before a real ledger, keep a per-lot remaining counter and filter the SLE read by item or date.

**m8 — `on_submit_purchase_lines` writes `Item.paris_season` with `frappe.db.set_value`** (`season.py:70`). This leaves no Version row, and bypasses `guard_item_season` (by design, server-side). Who set an item's season is therefore not traceable. Consider `add_comment` on the Item or a Version entry.

**m9 — The cost census was widened (`cost_guard.py:86`, `+stock_queue|lot_ledger`) but not run.** Widening is a strengthening. The census scans only frappe and erpnext, so `lot_ledger` matches nothing, while `stock_queue` may add unclassified ERPNext functions (A2_I09). Quote the census output from paris-audit once the integration job finishes.

## RF1 fixes — re-check

| RF1 item | Status | Evidence |
|---|---|---|
| B1 hooks KeyError | **Fixed, proven** | `hooks.py:152-154` (Item entry created at :153 before it is read at :154). CI `app_installed_on_site=PASS`, `python_import_in_every_container=PASS`. `test_B1_M2_hooks_import_and_wiring` executes hooks.py. |
| B2 season_required off by default | **Fixed** (unit level) | `season.py:35-37` reads the raw `tabSingles` row. `install.LIMIT_DEFAULTS` stores 1 only when nothing is stored (`install.py:34-39`, run on install and migrate). The patch is idempotent. Runtime proof is in `f1_runtime_attacks.py`, which has not run. |
| M1 runtime tests | **Open** | Script written, never run, not in any workflow. See M3. |
| M2 vacuous hooks test | **Fixed** | Hooks are executed. The old `test_hooks_wired` is kept unchanged, not weakened. |
| M3 item season from line | **Fixed** (option a) | `season.py:66-72`, `season_logic.item_season_updates`. A conflict becomes a comment, never an overwrite. See m8. |
| M4 report branch scope | **Fixed** (limit roles) | Roles are System Manager, Accounts Manager and Accounts User. `branch.is_restricted()` refuses everyone else. The JSON role list matches. |
| m2 disabled season | **Fixed** | `season.py:60-61`, `season_logic.check_lines(..., disabled)`. |
| m3 tested helper runs | **Fixed** | `season.py:49-54` calls `L.apply_defaults`. |
| m1, m4, m5 | Open (listed as left) | — |
| *(missed by RF1)* static SQL gate | **Open** | See B1 above. |

## Checks that passed

- **ERPNext / Frappe core untouched.** `git diff --name-only bc8aa1f..68545d0` lists only `apps/paris_erp/**`, `tests/paris/**` and `docs/AGENT_STATUS.md`. No workflow file changed.
- **Nothing weakened (D-072).** No pre-existing test file was modified (the only changed tests are the three new files). Hooks are appended or prepended, never replaced. The cost census word list only grew. The season report's roles were narrowed (stronger).
- **Branch and role scope of the claim report.** `execute()` refuses everyone but `owner.is_owner()`, which excludes impersonation sessions and owner-identity jobs without a job proof, before any data is read (`paris_supplier_claim.py:35-36`). The report JSON roles are System Manager and Accounts Manager only. No staff role, no Purchase or Stock role. `lot_ledger.py` and `supplier_claim.py` expose no whitelisted method. The owner is chain-wide, so branch scope does not apply.
- **Cost visibility in the Supplier view.** `claim_rows("supplier")` returns exactly model, item, size, colour, season, invoice, invoice date, qty, purchase price, sale price, difference and claim. There is no margin, revenue, branch, customer, sale number, last purchase price or supplier name, and only one supplier per run is enforced (`paris_supplier_claim.py:45-47`). The leak test (`:206`) checks other suppliers' invoices, internal customers and sale ids against the JSON text, which is a real test.
- **Lot engine (pure).** Its tests are real and not vacuous: they assert concrete figures from study 1.6 (claim 120, compensation 300), the 400 → 200 case, FIFO order after a cheaper lot, lot identity through transfers, a same-price rebuy giving two lots, pro-rata partial returns (largest remainder), purchase returns from their own lot, shrinkage and surplus, negative stock never claimed, an unknown opening lot excluded and listed, season from the lot, and agreed compensation preventing double recovery. I checked `_split_pro_rata` (the sum is preserved) and `_portions` (compensated pieces first) by reading the code.
- **Season = purchase invoice season** (P-09 rule 4). The lot carries the line's `paris_season`, not the item's or the sale date's.
- **Fake data and secrets.** None in the diff. The runtime script makes TEST users with random passwords and never prints them.

## Required before re-review
1. B1: the static SQL gate PASSes on paris-audit for this branch.
2. B2, M1, M2 fixed, with tests that use ERPNext-shaped SLE rows (reconciliation with actual_qty 0, conversion factor ≠ 1, `is_opening="No"`, custom-named transfer type, internal DN target leg, return without detail link).
3. M3: the unit files in the CI pytest line, plus an F2 runtime attack set and the F1 runtime script, run in CI with their CHECK lines quoted. Until then nothing of F2 is proven on a bench.
4. Record the reason for the m1 test edit.

## Appendix — probe (fake data, pure Python)
```python
import sys; sys.path.insert(0, sys.argv[1])          # path to apps/paris_erp
from paris_erp import lot_ledger as LL
base=[dict(seq=1,voucher_type="Purchase Invoice",voucher_no="PI-A",detail="d1",item="M1",wh="Main",qty=10,supplier="SUP-A",posting_date="2027-03-01",net_rate=200)]
LL.Ledger().apply(LL.events_from_ledger(base+[dict(seq=2,voucher_type="Stock Reconciliation",voucher_no="SR-1",item="M1",wh="Main",qty=0)]))
#   -> ValueError: count: quantity must not be zero
LL.events_from_ledger([dict(seq=1,voucher_type="Stock Entry",voucher_no="SE-9",item="M1",wh="Main",qty=2,se_type="Material Receipt",is_opening="No")])
#   -> [{'type': 'purchase', 'supplier': 'UNKNOWN', ...}]
LL.events_from_ledger([dict(seq=1,voucher_type="Stock Entry",voucher_no="SE-7",item="M1",wh="Main",qty=-2,se_type="Branch Transfer",s_warehouse="Main",t_warehouse="BR1")])
#   -> []
# internal DN: -3 at Main, +3 at target BR1 -> BR1 stock [] , problems [('return beyond sold', None, 3)]
```
