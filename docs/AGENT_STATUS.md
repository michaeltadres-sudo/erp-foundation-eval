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

## F2 (D-076, D-079): RF1 fixes + SUP-PL supplier claim report — code written, tests green locally (pure logic, 174 tests); NOT run on a bench / CI

### RF1 fixes (tests first: `tests/paris/test_season_fixes_rf1.py`, red commit 3af04e1 then green)
- B1 fixed: `hooks.py` creates `doc_events["Item"]` before reading it; `test_B1_M2_hooks_import_and_wiring` now EXECUTES hooks.py (M2). The old text-only `test_hooks_wired` is kept unchanged (it is not weakened; the new test is the real one).
- B2 fixed: `season.required()` reads the raw `tabSingles` row (no row = mandatory, only a stored 0 switches it off); `install.LIMIT_DEFAULTS` stores `season_required=1`; patch `season_required_default` (idempotent, never touches a stored value).
- M3 fixed (option a): on submit of a PI/PR a line season sets `Item.paris_season` when the item has none; a different season is a comment on the document, never an overwrite.
- M4 fixed (limit roles): the season report is for System Manager / Accounts Manager / Accounts User only and refuses any branch-restricted user.
- m2 (disabled season refused at submit) and m3 (`apply_defaults` is the code that runs) fixed.
- M1: runtime attack script written, `tests/paris/f1_runtime_attacks.py` (staff / manager+System Manager write on PARIS Season refused, unstored season_required = mandatory, staff item-season change refused, non-PUR-VIEW user and the reports). NOT RUN (no bench here).
- Old tests unchanged (no old-test edits, so no reasons to record).

### F2 SUP-PL
- `lot_ledger.py` (pure, the PARIS Lot Ledger, study 6.1-6.5, rules R-1..R-9), `supplier_claim.py` (reads Stock Ledger Entry + voucher lines, builds events), report **PARIS Supplier Claim** (views Owner / Supplier / Price drops; owner AND PUR-VIEW only, roles System Manager / Accounts Manager; supplier view needs one supplier, shows lot cost = purchase price, invoice number and date, sale price, claim, NO profit / branch / customer; convention line "matched oldest first"; price-drop table with later outcome). Season = the purchase invoice's season. `stock_queue|lot_ledger` added to the cost census words.
- Tests first (`tests/paris/test_supplier_claim_logic.py`, 36 tests): study 1.6 (claim 120, compensation 300), bought at 400 then 200 (claim 450, compensation 2000, agreed compensation => no double claim), transfers keep lot ids (FT-07), same-price rebuy = two lots, returns pro rata, internal wholesale excluded with the original lot following, counts, negative stock, unknown opening lots.
- Owner D-079: FIFO from day one. The code does not set the company valuation method; the go-live checklist must (D-F1). A test in CI should read Company / Stock Settings = FIFO (FT-01, FT-02): NOT written yet.

### FIFO decisions I ASSUMED (owner to confirm; numbering of the study 8.1)
- D-F1 FIFO on every Company and Stock Settings before the first stock move: assumed per D-079; not enforced in code yet.
- D-F2 source = the Lot Ledger replayed on demand from Stock Ledger Entries (not stored, not ERPNext `incoming_rate`); no Batch tracking.
- D-F3 claim price = `base_net_rate` of the purchase line (after discounts, before landed cost / VAT). Landed share column is 0 (not built).
- D-F4 sale exactly at cost: included, difference 0. Zero-price pieces (gifts): excluded and listed.
- D-F5 partial return of a multi-lot line: pro rata over the lots (largest remainder).
- D-F6 counts: Material Issue / Receipt and Stock Reconciliation are read as shrinkage / surplus; the screen that posts counts as Stock Entries is NOT built.
- D-F7 freezing: only "provisional" message while a Repost Item Valuation is queued. Snapshot record of an issued claim NOT built (`snapshot_hash` exists).
- D-F9 convention line printed on the supplier version.
- D-F10 opening lots: a Material Receipt with is_opening becomes a lot with supplier UNKNOWN unless the loader gives one; excluded and listed. The newest-first reconstruction tool is NOT built.
- D-F11 model key = Item.variant_of or the item code (no supplier style code field yet).
- D-F12 negative stock: a sale beyond lot stock becomes a "no lot" row, never claimed, listed in `problems`; the setting itself is not enforced here.
- D-F13 agreed compensation: the next N pieces of that lot carry the new price (the supplier view shows that price as purchase price); pieces sold earlier keep the old price. Agree / reject are events; no desk screen or doctype to record them yet.
- Also assumed: a Purchase Receipt's own number is the lot "invoice" when the stock came in by receipt (a later Purchase Invoice that bills it is not linked); inter-company purchases take the sold lots via `inter_company_invoice_reference`; a Delivery Note out counts as a sale at its net rate.

### Left
- Run everything on a bench / CI. Add `test_season_logic.py`, `test_season_fixes_rf1.py`, `test_supplier_claim_logic.py` to the pytest line of `.github/workflows/paris-erp.yml` and call `f1_runtime_attacks.py` (the token has no `workflows` permission; Michael or a token with it).
- `supplier_claim.py` SQL and `cost_census` with the new words are unverified: the census may list new unclassified ERPNext functions (A2_I09) that need classifying.
- Not built: claim snapshots (owner-only record), compensation Agreed/Rejected doctype and screen, count-as-Stock-Entry screen, opening-lot reconstruction, tie-out check (FT-27), runtime FT tests, supplier-claim access tests by every route (FT-26), FIFO/negative-stock checks (FT-01, FT-02, FT-12).
- RF1 m1 (season_required switch logged with reason), m4 (open POS Invoices not in the season report), m5 (trailing newline) not done. A fresh review (D-072) of F1 and F2 is needed.

## RF2 (D-072): independent review of F2 SUP-PL + RF1 fixes — verdict FAIL (`docs/reviews/RF2_suppl.md`); no code changed
Done
- Reviewed `bc8aa1f..68545d0`. CI on 68545d0: paris-erp and paris-pos-api green (app installs; RF1 B1 proven fixed). paris-audit static job RED: `no_sql_built_from_variable_text=FAIL` on `paris_season_sell_through.py:23,27` (PASS on base; already red on F1, missed by RF1); its integration job was still running (more than 3 h) at review time.
- RF1 B1, B2, M2, M3, M4, m2, m3 fixed. RF1 M1 (runtime tests in CI) is still open.
- Local: the three new unit files give 76 passed (pure Python, none in CI).
Left (for the F2 fix task, then a new review)
- B1: rewrite the season report SQL as static text (no allow-list) and get the gate green.
- B2: Stock Reconciliation SLEs (actual_qty 0, absolute qty_after_transaction) crash the claim report (`count: quantity must not be zero`).
- M1: claim prices ignore conversion_factor (UOM ≠ stock UOM).
- M2: loader mis-maps real SLE shapes: `is_opening` is a Select ("No" is truthy); branching on stock_entry_type, not purpose (custom transfer types dropped); internal DN target-warehouse leg read as a return (lots lost); returns with no detail link dropped.
- M3: F2 access is tested only by text search; add unit files to the CI pytest line plus an F2 runtime attack set (needs `workflows` permission or Michael).
- Minor m1–m9 in the review (record the reason for the edit to `test_events_from_ledger_rows`; a dead assertion; the price-drop season filter; no compensation record yet, which risks a double claim; PR number shown as the invoice; scale; item-season audit; quote the census output).

## XF2_1: fixes for RF2 (docs/reviews/RF2_suppl.md) — code + pure tests green locally (112 passed); NOT run on a bench / CI; needs a new review

Tests first: `tests/paris/test_supplier_claim_rf2.py` (red commit before the fixes). SLE-shaped rows as in ERPNext v16.

Fixed
- B1 static SQL gate: the season report's two `frappe.db.sql` queries are constant text (optional filters are `(%(x)s is null or ...)` bound parameters; `stock_value` is always read and removed in Python before the report builder for users without PUR-VIEW). No allow-list entry. A test parses the file and demands constant strings. Re-run paris-audit to quote the PASS: NOT done here.
- B2 Stock Reconciliation: the loader reads `qty_after_transaction`; new event `count_to` compares it with the replayed queue and counts only the difference (0 = no event, surplus = COUNT-SURPLUS lot, shortage = shrinkage). Purpose "Opening Stock" makes unknown-supplier opening lots priced at the valuation rate.
- M1 UOM: lot and sale price = `base_net_rate / conversion_factor` (loader reads `conversion_factor`). Tests with factor 12.
- M2: branch on `purpose` (custom-named Stock Entry Types work; fallback to the type name only if purpose is missing); `is_opening` is true only for 1/"1"/"Yes"; target-warehouse leg of an internal sale/delivery moves the lots (no more "return beyond sold"); the internal Purchase Receipt's from-warehouse leg is skipped and its receipt leg moves the lots from the transit warehouse without doubling; a return without a line link matches by voucher + item, oldest sold first, otherwise it is listed in `problems`; every unclassified voucher type / Stock Entry purpose becomes an `unsupported movement` problem, and the report note shows how many (never silent).
- m3 comment corrected (the real gate is `is_owner()`); m4 Price drops view honours Season; m8 Item season set from a purchase line now leaves a comment on the Item.
- m1 reason (D-072 (6)): in `test_supplier_claim_logic.py` the red-commit assertion `led.stock(BR1,"M1")[0][1] == 3` became `sum(...) == 3` plus a lot-identity assertion, because the ledger does not merge slots (module docstring); it is stronger, not weaker. Also: in my own new `test_M1_sale_by_the_dozen_prices_per_piece` I corrected a wrong expectation before any green run (equal price gives a zero-claim row, as in the existing design); no old test was changed in this task.
- m2: the dead assertion named in the review is not in the file at the current line numbers (the zero-quantity case has its own `raises`); nothing to change.

Left
- M3: runtime proof. `tests/paris/f2_runtime_attacks.py` written (non-owner System Manager / Accounts Manager / Accounts User / Branch Manager+Accounts Manager / cashier refused on run, export and execute; owner views; Supplier view has exactly the 12 keys) but NOT RUN and not called from a workflow; `f1_runtime_attacks.py` also not run. The pytest-line edit of `.github/workflows/paris-erp.yml` was REFUSED by the push (token has no `workflows` permission): Michael must add `tests/paris/test_season_logic.py test_season_fixes_rf1.py test_supplier_claim_logic.py test_supplier_claim_rf2.py` to the pytest line and call the two runtime attack scripts. Still needed: seed fake PI -> SI -> return -> transfer -> reconciliation docs on a bench and compare with hand figures.
- m5 (agreed/rejected compensation has no doctype: double recovery possible before a supplier version is sent), m6 (PR vs PI number), m7 (scale), m9 (census run) unchanged. The return-without-any-link and the internal-delivery paths are proven on SLE-shaped rows only, not against Frappe.

## RF2r1: independent re-review (D-072) of the RF2 fixes — verdict PASS WITH FIXES (docs/reviews/RF2_suppl_r1.md); no code changed

Done (verified)
- B1 static SQL gate: PASS in CI (paris-audit 48709789858 static, `no_sql_built_from_variable_text=PASS`). B2 Stock Reconciliation as counted balance, M1 UOM, and M2 (is_opening Select, purpose mapping, internal sale target leg, unlinked returns, unsupported movements listed): fixed, with real tests. Those tests were red at `fac32a9` (14 of 15) and pass now (112 pure tests pass locally). paris-erp and paris-pos-api are green on `c23185b`.
- m1, m3, m4, m8 fixed. m2 of RF2 was a wrong finding (withdrawn). Nothing was weakened and ERPNext core is untouched.

Left
- N1 (MAJOR, new): an internal DN/SI return puts phantom lots in the target warehouse and leaves Main short (`lot_ledger.py:385-386`, `abs(q)`). Map the negative target leg of a return as a transfer back, and add a two-leg test.
- M3 + N2 (MAJOR): `f2_runtime_attacks.py` has a wrong import (`paris_erp.report…` must be `paris_erp.paris_erp.report…`). Its `_refused` and export checks cannot fail: "no rows" counts as refused, and `export_query` returns None. Make the checks strict, seed fake data, and add an owner positive control. Then Michael (workflows permission) adds the unit files and both runtime scripts to CI.
- n1–n5 minors (problem-count wording, batch SR legs, no owner warning in the Supplier view, text-only m4 test). m5 compensation record is needed before any real supplier version; m6, m7 and m9 (quote the census once the paris-audit integration job ends) are also still open.

## XF2r1_2: fixes for RF2r1 (docs/reviews/RF2_suppl_r1.md) — pure tests green locally (119 passed); NOT run on a bench / CI; needs a new review

Tests first: appended to `tests/paris/test_supplier_claim_rf2.py` (red commit before the fixes: 6 failed). No old test changed, no test weakened.

Fixed
- N1 (MAJOR): internal DN/SI return. `abs()` removed. The negative target leg and the positive source leg of a return are paired (either order, by voucher + line + item) and become one transfer from the branch back to the source; a lone negative leg is listed as `unsupported movement`. Plain customer returns unchanged. Tests: both leg orders, lone leg, plain return.
- N2 (MAJOR, part of M3): `f2_runtime_attacks.py` import path corrected (`paris_erp.paris_erp.report...`); `_refused` now accepts ONLY a PermissionError (no rows != refused); export check asserts PermissionError and no `frappe.response` file content; owner positive control added for the three views. A test checks these properties of the script text.
- n1: note counts unsupported movements separately from other problems (`LL.problem_summary`). n2: batch/serial Stock Reconciliation legs: only the last balance of (voucher, item, warehouse) counts. n3: owner gets an on-screen `msgprint` in the Supplier view when ledger problems exist (not in the exported data).

Left
- M3: still NOT run. The runtime script still does not seed fake PI -> SI documents, so the positive control checks only that the owner's run returns columns, not rows. Michael (token with `workflows` permission) must add the four unit files to the pytest line of paris-erp.yml and call `f1_runtime_attacks.py` and `f2_runtime_attacks.py`, then quote the `CHECK paris_f1` / `CHECK paris_f2` lines. F2 must not go to the Owner Lab until then.
- n4 (bench confirmation of SLE order), n5 (m4 test is a text search; a behavioural test needs Frappe), m5 (compensation record before any real supplier version), m6, m7, m9 (quote the census line from paris-audit 48709789858 or later) unchanged.

## RF2r1r2: independent re-review round 2 (D-072) of F2 SUP-PL + RF2r1 fixes — verdict PASS WITH FIXES (docs/reviews/RF2_suppl_r1_r2.md)

No code changed by this review. CI on `ecdab51`: paris-erp 48733421143 success, paris-pos-api 48733424882 success, paris-audit 48733416744 static success (`no_sql_built_from_variable_text=PASS`), integration still running. Local: 119 passed; red commit `e2949ce` had 6 failed for the right reasons.

Done (confirmed fixed)
- Round 1: N1 internal return (paired legs to a transfer, both orders, lone leg listed), n1 problem note split, n2 batch SR legs (last balance only), n3 Supplier-view on-screen warning. N2: import path and strict `_refused` fixed.
- Round 0: B1 (CI-proven), B2, M1, M2, m1, m3, m4, m8 still fixed; m2 withdrawn.

Left
- R2-1 (MAJOR, part of M3): `f2_runtime_attacks.py:46` calls `export_query(filters=..., report_name=...)`, but Frappe v15/v16 `export_query()` takes no arguments (reads `frappe.local.form_dict`). The script would stop with a TypeError at the first user. Set `form_dict` and call with no arguments; turn unexpected exceptions into FAIL lines; seed fake PI -> SI data so the owner positive control asserts rows.
- M3: still not run in CI. Michael (or a token with `workflows` permission) must add the F1/F2 unit files to the pytest line and run both runtime scripts, then quote the `CHECK paris_f1` / `CHECK paris_f2` lines. F2 must not go to the Owner Lab until then.
- R2-2 (MINOR, existed before this round): Price drops "sold later" counts internal deliveries, even ones that were returned (`lot_ledger.py:334`). R2-3: the Supplier-view warning counts chain-wide problems. R2-4: the N2 test only checks the script text.
- n4, n5, m5 (compensation record before any real supplier version), m6, m7, m9 (census line: 48709789858 was cancelled; quote it from 48733416744 or a later run).

## XF2r1r2_3: Seasons / SUP-PL fixes after review RF2r1r2 (paris-f-seasons)

Done (tests first; commit cf93d82):
- R2-1: checked in Frappe 16.60.2 `frappe/desk/query_report.py`: `export_query()` takes no arguments and reads `frappe.local.form_dict`. `f2_runtime_attacks.py` now sets `form_dict` and calls it with no arguments. Any unexpected exception (also a leak assertion) now prints `INFO unexpected <Class>` and counts as not refused (a FAIL line), so it no longer crashes the script and hides the other checks.
- First real run, F1 FAILs fixed in the code (no check changed):
  - `manager_*_season_refused`: Frappe does not run `has_permission` hooks for a check without a document, so System Manager's write/create/delete in the doctype JSON let a branch manager holding System Manager through. Write/create/delete moved to `PARIS Owner` (Administrator always bypasses); System Manager only reads. The staff-refusal hook stays.
  - `PARIS_Season_Sell-Through_refused_for_branch_user`: the report now refuses anyone holding a staff role (PARIS Cashier / PARIS Branch Manager) even if he also holds Accounts User.
- Old test changed with its reason: `test_season_logic.py::test_season_doctype_permissions_branch_staff_cannot_edit` used to assert `"System Manager" in writers`; it now asserts write sits on PARIS Owner and not on System Manager (reason above; it is stricter, nothing weakened). New tests in `test_season_fixes_rf1.py` (R2_*). 199 pure tests pass.
- Proof: paris-features run 48805594082 (workflow_dispatch on paris-f-seasons at cf93d82): `f1_runtime_attacks` 13/13 PASS, `f2_runtime_attacks` 32/32 PASS, 0 tracebacks, unit PASS. Note: pushes made with the agent token do not start paris-features by themselves, so I started it with `gh workflow run paris-features --ref paris-f-seasons`.

Left / for the owner:
- Decision flag (D-097): season write now needs the PARIS Owner role (or Administrator). If the designated owner account is not Administrator, he must hold PARIS Owner; the per-person configurable grant (capabilities.py) comes with the permissions screen.
- F2 positive control still checks only `columns`, not rows (no fake PI->SI data is seeded yet). R2-2 (internal deliveries counted as sold in Price drops), R2-3 (Supplier-view warning counts chain-wide problems), n4, n5, m5-m7, m9 stay open.
- The first F2 line (`system_manager_Owner_run_refused`) does not show in the run log (the console prints its banner over it); the other 31 do. Worth a look by whoever owns paris-features.yml.

## RXF2r1r2_3: final independent review (D-072) of seasons + SUP-PL after XF2r1r2_3 — verdict PASS WITH FIXES (docs/reviews/RF2_final.md)

No code changed by this review.

Done (confirmed)
- R2-1 is fixed. The call matches Frappe v16.60.2 `frappe/desk/query_report.py:454-467` (`export_query()` takes no arguments and reads `form_dict`; `can_export` runs first). The system_manager export check shows the call reaches the report's own gate.
- M3 is closed. paris-features 48805594082 ran on `cf93d82` (same code as head `b70be4a`) and passed: unit 199 passed; `f1_runtime_attacks` 13 CHECK lines shown out of 14 run; `f2_runtime_attacks` 32 shown out of 33 run; 0 FAIL, 0 tracebacks, exit 0.
- The earlier run 48771930098 failed on 4 F1 checks and on the F2 `TypeError`; all of these now pass, and no check was changed.
- Tests first: the `cf93d82` tests run on the pre-fix code fail 4 for the right reasons. The changed old test records its reason and is stricter.

Left (MINOR; one fix task, then a Sonnet re-check at the end of the phase, per D-093)
- F-1: the first CHECK line of each runtime script does not show in the CI log, because the grep is anchored with `^CHECK`. FAILs and tracebacks are still caught, because those greps are not anchored. The earlier "F1 13/13, F2 32/32" in this file should read 14 and 33 run. Fixing it needs the workflow owner.
- F-2: no owner export positive control.
- F-3: no fake PI->SI data is seeded, so the owner controls check only `columns`.
- F-4: D-097 capability ids for season edit and SUP-PL view/export once `capabilities.py` exists.
- Still open from before: R2-2, R2-3, R2-4, n4, n5, m5 (before any real supplier version), m6, m7, m9.

## F14: Season-end settlement pack per supplier (D-083) (paris-f-season-pack, from paris-f-seasons 381f0a4)

Done
- `season_pack_logic.py` (pure: every figure and the formula) + `season_pack.py` (ledger readers, permissions, files) + doctype PARIS Season Pack:
  for one supplier / season / company an Arabic PDF + Excel pack and a read-only record: purchases, returns, credit notes, returns awaiting a
  credit note, sold qty / value / FIFO cost and remaining stock at FIFO cost (PARIS Lot Ledger), SUP-PL claims (F2 logic reused), payments in a
  window (GL), open balance (GL party balance) and a proposed settlement P = B + U - A - K (proposal only, nothing posted). Approval locks a
  pack after a hash + recompute check. Details: docs/features/F14.md.
- D-097: SPK-VIEW / SPK-GENERATE / SPK-APPROVE owner only by default (an accountant can be granted), SPK-SETTINGS owner only; branch-scoped
  users refused even with a Grant; D-036 COMPANY_FIGURES for Administrator / System Manager once an owner is designated. Settings `spk_*`
  permlevel 1, owner only, reason + log + step-up (limits.py path).
- Files private with a 32-hex token, DocShare refused, delete refused on every route, Version hidden, track_changes 0.
- Tests first (red commit 273cf30): 42 pure tests + `tests/paris/f14_runtime_attacks.py`; paris-features run 48867922136 green (f14 144 checks,
  0 failed; F1 / F2 still green). No existing test changed.

Left / not tested
- No phone screen / desk page (API + read-only record only). No WhatsApp to the supplier (optional in the spec, not built).
- Arabic shaping of the PDF depends on the server's fonts (wkhtmltopdf rendered it in CI; the visual result was not inspected).
- Not tested: multi-currency suppliers, suppliers with purchase taxes (B includes tax, the other terms are net), very large seasons (no size cap
  besides the 2-year payments window), debit notes made by hand (listed as unlinked credit, by design).
- Open for Michael: whether remaining stock should enter the proposal (now shown, not counted); whether B should be the whole supplier balance
  (now) or only this season's; whether the pack should be offered to a Purchase Manager (now refused: branch-scoped, not chain-wide).

### F14 review fixes (independent review "Fable", 11 Dec): 1 blocker + 5 should-fix + test gaps
Done (tests first: red commit e9355fc, then the fixes; D-072 reasons in the commit messages)
- BLOCKER fixed: a debit note made from the Purchase Invoice (ERPNext `make_debit_note` -> `make_return_doc` copies the invoice line's
  `pr_detail` = the ORIGINAL receipt line, verified in erpnext/controllers/sales_and_purchase_return.py) now credits the returns of that
  receipt line, oldest first (partial debit notes leave the remainder awaiting; the part beyond the returns is an unlinked credit). The
  repro (receipt 100 @10, invoice 1000, return 20, debit note 200 from the invoice) gives P = 800 (was 600). Runtime: full and partial
  debit notes made with ERPNext's own mapper.
- Should-fix 1 (K possibly credited already) and 2 (invoice without receipt link while U > 0): new "settlement" controls that FAIL and mark
  P "needs review" (`settlement.needs_review`, shown next to the figure). Nothing records a SUP-PL claim as settled: Michael's question 1.
- Should-fix 3: approval refused ([SPK_STALE]) when the pack is not of today (site date) or any GL / Payment Entry of the supplier in that
  company was made / changed after the pack was generated (a payment dated tomorrow is invisible to the recompute: tested).
- Should-fix 4: company scope for a granted non-owner on get_pack, approve_pack, the list (q_pack), the record (has_permission), its files
  (file_permission, q_file) and the route ([NOT_YOUR_COMPANY]); tested with a pack of another company.
- Should-fix 5: next to the bold figure (PDF and Excel) "تقدير — الرصيد شامل الضريبة وكل المواسم"; U and A with tax shown (the document's
  gross / net ratio); control `no_tax_mixing` FAILs when a season document has tax and U, A or K is counted.
- Test gaps closed: Administrator via query_report.run / prepared report / reportview get / export over the packs (route guard; a query or
  script report over the packs is the owner's only, even for a granted accountant); a return line's season is the receipt line's, never the
  item's (fixed: it was its own line season, which the F1 hook refills from the item when blank).
- Two existing checks changed with reasons (D-072): the worked example's `check_needed` is now True (DN-2 + JE-1 + K); the runtime
  "documents match the ledger" check reads the four controls of kind "ledger".
- CI: red run 48877329602 on e9355fc (29 new f14 checks failing, as expected); green run paris-features 48878524459 on 86278f8
  (f14 187 checks, 0 failed; F1 13 and F2 32 still pass; unit: all 265 pure tests pass).

Left / not tested after the review
- Whether a credited SUP-PL claim should be recorded (a "claim settled" record) so K can be netted instead of flagged: Michael.
- VAT: U / A with tax are an estimate (gross / net ratio of the document); K's tax treatment is open (flagged, not computed).
- Not tested: multi-currency; a debit note made from an invoice that billed several receipts of the same item (allocated per receipt line).

Merge notes
- `hooks.py`: appends to File / Version permission hooks and File doc_events, DocShare before_insert / validate, PARIS Settings validate,
  before_request and auth_hooks (lists); `after_request.insert(0, flush_asks)` only if absent. F9 / F11 / F23 add similar File / Version /
  route guards: keep all of them (they only deny) and one `flush_asks`.
- `permission_rules.py` and the PARIS Permission Rule doctype are byte-identical to the F10 (w10) / F23 copies.
- `install.ensure_settings_default` now merges `LIMIT_DEFAULTS` and `season_pack_logic.DEFAULTS`; merge with F23's `szc_*` defaults by adding both.

## D-100: supplier shortage claims (البضاعة الناقصة من المورد) in the F14 pack (paris-f-season-pack)
Done (tests first: red commit f682783, then 48230ea; details in docs/features/F14.md, section D-100)
- `shortage_claim_logic.py` (pure) + `shortage_claim.py` + doctypes PARIS Shortage Claim / PARIS Shortage Claim Settlement + custom field
  `paris_shortage_claim` on Purchase Invoice, Journal Entry and Purchase Receipt Item. A claim is made from a submitted invoice line billed
  above the received qty; it goes Draft -> Submitted -> Approved (with the supplier's document, private, token, sha256) / Rejected ->
  Partly settled -> Settled; Goods received; Reversed. Settlement only by a debit note with update_stock 0 or a Journal Entry linked to the
  claim; no Stock Ledger on the claim path (checked on every step); repeated / excess / rejected / unapproved settlement refused; cancelling
  the settlement restores the claim.
- Late goods: a receipt linked to the claim is refused while a deduction stands ([SHORT_CREDITED]); after the deduction is reversed it closes
  the claim (Goods received). An unlinked receipt after a credit is flagged in the pack.
- F14: section "مطالبات البضاعة الناقصة" (PDF + Excel sheet), S on its own line and not in P, no double deduction (claim debit notes and
  journals stay inside B only), U not raised by an invoice above the receipt, controls `shortage_claims_resolved` and
  `no_goods_after_credited_shortage`. P = B + U - A - K unchanged.
- D-097: SHC-VIEW / SHC-CREATE / SHC-APPROVE / SHC-SETTLE owner only by default; fixed rules (owner, no self grant, branch, D-036, log);
  route guard, File / Version / DocShare guards, child query condition.
- Tests: 43 pure tests (local: all 308 pure tests pass) + `tests/paris/f14_shortage_runtime_attacks.py` (143 checks, suite paris_f14_shortage).
- Test-file changes after the red commit (own new files only, reasons in commit 48230ea, D-072): pairing fixture season; Version list checks;
  savepoints; paired fallback (ERPNext refuses invoice 100 on receipt 90: "Over Billing Allowance exceeded", so CI used an invoice without
  receipt link paired by the claim); a real PDF upload; the evidence url check. No existing test changed.
- CI (paris-features): run 48922465855 on 48230ea red (stopped at the evidence upload: fake PDF bytes, a test setup error);
  run 48923257994 on a3a70f9 red (140 checks, 2 failed: a wrong module alias in a test, and a real finding: Frappe keeps identical
  bytes once, so the evidence carried the uploaded file's url and the route guard did not refuse Administrator on it; fixed in 2109dca);
  run 48924261410 on 2109dca **green**: f14_shortage 143 checks, 0 failed; f14 187, F1 13, F2 32 still pass; unit 308 passed.

Left / not tested
- No desk page or phone screen for claims (API + read-only record). No WhatsApp to the supplier.
- Not tested: tax on the debit note (the claim value is net; a taxed debit note is compared by its net), multi-currency, a claim over several
  receipt lines of one invoice line, a supplier credit by Payment Entry (only debit note / journal are accepted).
- The receipt link (`paris_shortage_claim` on a receipt line) has no permission gate of its own: it can only reduce the claim.
- Open for Michael: refuse unlinked receipts of a credited item (alternative 3)?; tax on the deduction; keep or delete the uploaded original
  of the evidence (two private copies are kept now); still open from F14: how an already credited SUP-PL claim is recorded.

## F14 D-109 (13 Dec 2026, Michael)
- D-109 (13 Dec): an unlinked late receipt after a credited shortage is accepted and the season file marked for review (already the behaviour);
  locked by runtime checks d109_unlinked_late_receipt_accepted_not_refused and d109_pack_marked_needs_review (green in run 49070202052).
