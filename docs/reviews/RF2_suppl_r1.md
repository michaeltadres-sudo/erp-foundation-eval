# RF2r1 — Independent re-review (D-072), round 1, of the F2 SUP-PL supplier claim report and the RF2 fixes on `paris-f-seasons`

- Reviewer: PARIS ERP agent, task RF2r1 (D-076 / D-077 queue). I did not write F2 or its fixes. **No code was changed by this review.**
- Scope: the commits after the RF2 review `a4b806c`: `fac32a9` (tests first, red), `3ab4bd1` (fixes, runtime attack script, status) and `c23185b` (status). Diff: `git diff a4b806c..c23185b`. 8 files, all under `apps/paris_erp/**`, `tests/paris/**` and `docs/AGENT_STATUS.md`.
- Decisions checked (origin/main `docs/PARIS_MASTER_PLAN.md`):
  - **D-072**: (3) required tests pass, no failed result hidden, no gate bypassed; (6) no weakened attack test, and every change to an old test records its reason.
  - **D-078** (2): SUP-PL with FIFO lot cost; tests first, CI and independent review for each feature.
  - **D-079** (1) and (2): season mandatory on every purchase line; FIFO from day one.
  - Previous review: `docs/reviews/RF2_suppl.md`.
- CI on this branch, all `workflow_dispatch` on `c23185b`:

| Run | Workflow | Result | Evidence |
|---|---|---|---|
| 48709789858 | paris-audit | **static job: success.** The integration job was still running (more than 3 h) when this review was written. | `CHECK paris_audit_static no_sql_built_from_variable_text=PASS expected=[] actual=[]`. The `=FAIL` lines in the same log are the planted U05 self-test probes (`INFO review13 U05 probe … planted comparison detected: yes`), which is the expected result. |
| 48709792733 | paris-erp | **success** | `RESULT erpnext pass=13 fail=0`, `pass=31 fail=0 not_tested=3`, `RESULT paris pass=22 fail=0 not_tested=1`, `RESULT paris_cc pass=9 fail=0`. The `F_*=FAIL` lines belong to the feature-off negative control (`feature_off_F_check_fails=PASS`). The pytest step still runs only `test_cash_logic.py test_runtime_scripts.py` (`.github/workflows/paris-erp.yml:52`). |
| 48709795808 | paris-pos-api | **success** | `RESULT erpnext pass=13 fail=0`, `RESULT paris_pos pass=55 fail=0` |

- Local run:
  - `pytest test_season_logic.py test_season_fixes_rf1.py test_supplier_claim_logic.py test_supplier_claim_rf2.py` gave **91 passed**.
  - Adding `test_cash_logic.py` and `test_runtime_scripts.py` gives **112 passed**, the figure the status quotes.
- Tests first, checked: in a temporary worktree at the red commit `fac32a9`, `test_supplier_claim_rf2.py` gives **14 failed, 1 passed**. Every fix test was red before the fix and fails for the right reason (`count: quantity must not be zero`, `1200 == 100`, `['purchase'] == ['count']`, `return beyond sold`, non-constant SQL, and so on).
- Probes: pure Python, fake rows shaped like ERPNext Stock Ledger Entries, calling `lot_ledger.events_from_ledger` and `Ledger.apply`. See the Appendix.

## Verdict: **PASS WITH FIXES**

Both blockers are fixed:
- B1: the static SQL gate is PASS in CI.
- B2: Stock Reconciliation is read as a counted balance.

M1 (UOM) is fixed. Most of M2 is fixed, and each part has a real test on rows shaped like ERPNext's.

What remains:
- **N1 (MAJOR, new)**: an internal Delivery Note *return* creates phantom stock in the branch.
- **M3 (MAJOR, still open)**: there is still no runtime proof of F2 access control. The runtime script written for it would crash and also contains vacuous checks (N2).

Neither of these is a blocker for the test branch:
- The report is owner-only by code, and nothing leaks to non-owners.
- The unit tests are real.

**F2 must not go to the Owner Lab or be shown as proven** until:
- M3 runs in CI with the `paris_f2` CHECK lines quoted, and
- N1 and N2 are fixed.

## Status of each finding in `docs/reviews/RF2_suppl.md`

| RF2 finding | Status | Evidence |
|---|---|---|
| **B1** static SQL gate red | **Fixed, proven in CI** | `paris_season_sell_through.py:19-27`: both queries are constant strings. Optional filters use `(%(x)s is null or …)` with bound parameters. No allow-list entry was added. paris-audit 48709789858 static: `no_sql_built_from_variable_text=PASS`. `test_B1_season_report_sql_is_constant_text` parses the AST and is red on the old code. |
| **B2** Stock Reconciliation crash / wrong count | **Fixed** (unit level) | `supplier_claim.py:56` loads `qty_after_transaction` for SR rows. `lot_ledger.py:411-413` emits `count_to`. `lot_ledger.py:240-250` compares it with the replayed queue: difference 0 means no event, a surplus becomes a COUNT-SURPLUS lot, a shortage becomes shrinkage. Purpose "Opening Stock" creates UNKNOWN opening lots priced at the SLE valuation rate (D-F10), and these are never claimed. Four tests use `actual_qty 0` plus an absolute `qty_after`. Batch/serial SRs are covered in n2. |
| **M1** UOM | **Fixed** (unit level) | `lot_ledger.py:356-361` `_price` = `base_net_rate / conversion_factor`, applied to purchase and sale lines. The loader reads `conversion_factor` on PR, PI, SI, POS and DN lines (`supplier_claim.py:41-46`). Opening Stock Entry uses `basic_rate`, which ERPNext defines per stock UOM, so that is correct. Tests use factor 12 for both purchase and sale. |
| **M2** `is_opening` Select | **Fixed** | `_yes()` at `lot_ledger.py:364` is true only for 1, True, "1" and "Yes". `test_M2_is_opening_no_is_not_opening` covers "No" and "Yes". |
| **M2** branch on purpose | **Fixed** | `t = purpose or se_type`. `TRANSFER_PURPOSES` is at `:352`. The loader reads `purpose` (`supplier_claim.py:47`). Tested with the custom type "Branch Transfer". |
| **M2** internal DN/SI target leg | **Fixed for the forward sale; broken for the return (N1)** | A positive non-return sales row is linked to its source sale (`sales` dict), which then moves the lots to `to_wh`. The internal PR's from-warehouse leg is skipped (`:379`). Its receipt leg moves the lots from the transit warehouse (`:110-118`) without doubling them. Two tests cover this. |
| **M2** return without a line link | **Fixed** | `_on_sale_return` falls back to voucher + item, oldest sold first (`:181-200`). A return with no link at all is listed as "return beyond sold". Tested. |
| **M2** silently dropped movements | **Fixed** | Unknown voucher types and purposes become `unsupported` events, which are added to `Ledger.problems`. The Owner and Price drops views show a count note (`paris_supplier_claim.py:44`). See n3 and n4 for wording and the Supplier view. |
| **M3** runtime proof of access | **OPEN** | `f2_runtime_attacks.py` has never run and is not called from any workflow. The unit files are still not in the CI pytest line, because the push token lacks `workflows` permission; the status records this correctly. The script also has defects, listed as N2 below. |
| m1 unrecorded test edit | **Fixed** | The reason is recorded in `docs/AGENT_STATUS.md` (XF2_1): no slot merging, and the new assertion is stronger. I agree. |
| m2 dead assertion | **Withdrawn: the RF2 finding was wrong** | `git show 68545d0:tests/paris/test_supplier_claim_logic.py` lines 213-215 contain one statement only. There was never a second statement. The author's "nothing to change" is correct. |
| m3 "owner AND PUR-VIEW" | **Fixed** (comment) | `paris_supplier_claim.py:39-40`. The gate is unchanged and is not weakened. |
| m4 Price drops ignores Season | **Fixed** | `paris_supplier_claim.py:47-48`. Each drop dict carries `season` (`lot_ledger.py:139`), so the filter cannot raise KeyError. The test only greps source text (see n5). |
| m5 compensation record | Open, listed as left | It must exist before any supplier version is sent. |
| m6 PR number shown as invoice | Open, listed as left | — |
| m7 scale | Open, listed as left | — |
| m8 Item season audit | **Fixed** | `season.py:71`: `add_comment("Info", …)` names the voucher and the user. |
| m9 census output | Open | The paris-audit integration job had not finished when this review was written, so there is no census line to quote. |

## New findings

### BLOCKER
None.

### MAJOR

**N1: an internal Delivery Note / Sales Invoice return doubles stock in the target warehouse and loses it at the source.**
- File: `apps/paris_erp/paris_erp/lot_ledger.py:385-386`. Every `is_return` sales row becomes `sale_return` with `qty=abs(q)`, and `_on_sale_return` pushes the lots into `e["wh"]` (`:207`).
- Evidence: ERPNext `selling_controller.update_stock_ledger` writes two SLEs for an internal return with `target_warehouse`:
  - the target leg, **negative**, in the branch;
  - the source leg, positive, at Main.
  
  The loader turns both into returns. Probe P1 runs PI 5 → internal DN 3 Main→BR1 → its return DN-R. Result: Main `[('PI-A', 2)]`, BR1 `[('PI-A', 3), ('PI-A', 3)]`, problems `[('return beyond sold','l1',3)]`. The books say Main 5, BR1 0. The ledger keeps 6 phantom pieces in BR1 and is 3 short at Main. Later sales at Main of those pieces then become "negative stock" rows with no lot, and their claims are lost (listed, but not computed). `abs(q)` hides the sign, which is the only signal that this is the target leg.
- Fix:
  - For an `is_return` row with `q < 0` on an internal customer, emit a transfer from that warehouse (the target leg). Alternatively, have the return take its lots from the warehouse recorded in `sale_target` instead of `cons`.
  - Never use `abs()` on SLE quantities. Reject or list an unexpected sign.
  - Add a test with both legs in ERPNext order (target leg first on a return).

**N2: the F2 runtime attack script would crash, and its desk and export checks are vacuous. This is part of M3.**
- File: `tests/paris/f2_runtime_attacks.py:65,71`. `from paris_erp.report.paris_supplier_claim import …` does not resolve. The module "PARIS ERP" lives at `paris_erp/paris_erp/`, so the path is `paris_erp.paris_erp.report.paris_supplier_claim.paris_supplier_claim`. On a bench this raises `ModuleNotFoundError` after the first user's four CHECK lines. The `finally` then deletes the users, and no owner check runs.
- File: `tests/paris/f2_runtime_attacks.py:29-35` (`_refused`). Any call that returns an empty result counts as "refused":
  - `_run(view, supplier="SUP-X")` uses a supplier that does not exist, so the Supplier and Price drops views return no rows **even if access is granted**.
  - On a site with no claim data, the Owner view is empty too.
  - `frappe.desk.query_report.export_query` returns `None` (it writes to `frappe.response`), so `_export` is **always** PASS.
  
  These checks cannot fail. That is the vacuous-test pattern that RF1 M2 and RF2 M3 rejected. Only `*_execute_raises_PermissionError` is a real check.
- Fix:
  - Correct the import.
  - Make `_refused` require a `PermissionError` (as `_raises_perm` already does). "No rows" must not count as refused.
  - Seed fake PI → SI documents first, so that an unguarded call would return rows. Add a positive control showing that the owner gets rows for the same filters.
  - For export, assert the `PermissionError` and check that `frappe.response` holds no file content.
  - Then run the script in CI. That still needs Michael or a token with `workflows` permission (M3).

### MINOR

**n1: the "unclassified movements" note counts every problem, not just unclassified movements.** `paris_supplier_claim.py:44` uses `len(led.problems)`. That list also holds "negative stock", "return beyond sold", "count shortage beyond stock" and others (Probe P2: a sale with no lot gives `problems [('negative stock', …)]`). The note text says "could not be classified". Fix: count only `unsupported movement`, and show the other kinds separately, or word the note generically ("N ledger problems; see …").

**n2: batch- or serial-tracked Stock Reconciliation converts the whole supplier stock to COUNT-SURPLUS.** For bundle items, ERPNext writes two SR legs with non-zero `actual_qty`. `count_to` on each leg turns all supplier lots into shrinkage, then creates a new surplus lot. Probe P4: PI 10, SR legs −10 / +9, sale 2 → stock `[('COUNT-SURPLUS', 7)]`, shrinkage `[('PI-A', 10)]`, claims `[]`. Fashion variants are normally not batch-tracked, so the impact is low. Fix: group SR legs by (voucher, item, warehouse) and apply only the net difference to the last `qty_after`. Alternatively, refuse batch items explicitly in `problems`.

**n3: the Supplier view gives the owner no warning about problems.** `paris_supplier_claim.py:54` adds only the convention line and the repost note. Not putting the internal note into the supplier document is right. But the owner who prints the Supplier version gets no warning that figures may be incomplete. Fix: show it to the owner through `frappe.msgprint` (not in the exported data), or refuse the Supplier view while unsupported movements exist for that supplier's items.

**n4: positive non-return sales rows with no matching source sale are listed as "unsupported"** (`lot_ledger.py:388-392`). This is correct and not silent. I note it because a different SLE order (same `creation`, target leg first) would produce this result. The loader orders by `posting_date, posting_time, creation`, and ERPNext writes the source leg first on submit, so the case should not happen. A bench run should confirm it.

**n5: the m4 test is a text search.** `test_m4_drops_view_filters_by_season` checks that `filters.get("season")` appears in a slice of the source. The code is correct, as I checked by reading it. A behavioural test would call the report's filter on two drops from different seasons. The risk is low.

## Checks that passed

- **ERPNext / Frappe core untouched.** `git diff --name-only a4b806c..HEAD` lists only `apps/paris_erp/**`, `tests/paris/**` and `docs/AGENT_STATUS.md`. No workflow file was changed.
- **Nothing weakened (D-072).**
  - No old test file was modified in this round (`git diff --stat a4b806c..HEAD -- tests/paris/test_supplier_claim_logic.py tests/paris/test_season*.py` is empty).
  - The one in-round correction was to a new test (`test_M1_sale_by_the_dozen_prices_per_piece`). It was made before any green run and is recorded in the status.
  - The owner gate `is_owner() and sees_cost()` is unchanged.
  - The season report's roles and its `branch.is_restricted()` refusal are unchanged.
- **Cost visibility.**
  - The season report still reads `stock_value` for every user, now in constant SQL. For users without PUR-VIEW it drops the value in Python before `build_report` (`:28-30`), and the existing row-level removal is still in place. No cost column reaches a non-PUR-VIEW user.
  - The new opening and surplus lot prices (valuation or basic rate) appear only in the owner-only claim report.
  - The Supplier view keeps exactly the 12 keys (`claim_rows("supplier")` is unchanged).
- **Branch and role scope.** No new whitelisted method. `lot_ledger` and `supplier_claim` remain internal. The supplier claim report is still owner-only and chain-wide.
- **Tests are real.** Every new pure test asserts concrete figures (shrinkage `[("PI-A", 3)]`, price 100 per piece, claim 360, `[("PI-A", 3)]` in BR1 with nothing left in Transit, and so on), and was red before the fix.
- **Fake data and secrets.** None in the diff. The runtime script creates TEST users at `example.com` with random passwords and never prints them.

## Required before F2 counts as proven
1. **M3 and N2:** fix the runtime script (import path, strict refusal, seeded data, owner positive control, export check). Michael, or a token with `workflows` permission, then adds the four unit files to the pytest line and calls `f1_runtime_attacks.py` and `f2_runtime_attacks.py` from the paris-erp integration job. Quote the `CHECK paris_f1` and `CHECK paris_f2` lines.
2. **N1:** handle internal sales returns, with a two-leg test.
3. **m9:** quote the census line from paris-audit 48709789858 (or a later run) once its integration job finishes.
4. **m5:** a compensation record must exist before any Supplier version is sent to a real supplier. n1–n5, m6 and m7 can follow.

## Appendix: probe (fake data, pure Python, `python3 -I probe.py apps/paris_erp`)
```python
import sys; sys.path.insert(0, sys.argv[1])
from paris_erp import lot_ledger as LL
def pi(seq,no,qty,rate): return dict(voucher_type="Purchase Invoice",seq=seq,voucher_no=no,detail="d"+no,item="M1",wh="Main",qty=qty,net_rate=rate,conversion_factor=1,supplier="SUP-A",season="S27",posting_date="2027-03-01",is_return=0,internal_supplier=0)
dn=lambda seq,no,wh,q,ret=0,det="l1",ra=None,ad=None: dict(voucher_type="Delivery Note",seq=seq,voucher_no=no,detail=det,item="M1",wh=wh,qty=q,net_rate=150,conversion_factor=1,customer="BR",is_return=ret,internal_customer=1,return_against=ra,against_detail=ad)
# P1 internal DN Main->BR1 then its return (ERPNext: target leg -3 at BR1 first, then +3 at Main)
rows=[pi(1,"PI-A",5,200),dn(2,"DN-1","Main",-3),dn(3,"DN-1","BR1",3),dn(4,"DN-R","BR1",-3,1,"l2","DN-1","l1"),dn(5,"DN-R","Main",3,1,"l2","DN-1","l1")]
#  -> Main [('PI-A', 2)]  BR1 [('PI-A', 3), ('PI-A', 3)]  problems [('return beyond sold', 'l1', 3)]
# P2 sale with no lot, then SR to 5 -> Main 5, problems [('negative stock', 's1', 2)]
# P4 batch-style SR legs (-10 qty_after 0, +9 qty_after 9), then sale 2
#  -> stock [('COUNT-SURPLUS', 7)], claims [], shrinkage [('PI-A', 10)]
```
