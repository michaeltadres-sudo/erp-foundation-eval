# RF2r1r2: independent re-review (D-072), round 2, of the F2 SUP-PL supplier claim report and the RF2r1 fixes on `paris-f-seasons`

- Reviewer: PARIS ERP agent, task RF2r1r2 (D-076). I did not write F2 or any of its fixes. **No code was changed by this review.**
- Scope: the commits after the round-1 re-review `ad40895`:
  - `e2949ce`: tests first (red).
  - `ecdab51`: fixes and status.
  - Diff: `git diff ad40895..ecdab51`. It touches 5 files: `lot_ledger.py`, `paris_supplier_claim.py`, `f2_runtime_attacks.py`, `test_supplier_claim_rf2.py` and `docs/AGENT_STATUS.md`.
- Decisions checked (origin/main `docs/PARIS_MASTER_PLAN.md`):
  - **D-072**: (3) required tests pass and no gate is bypassed; (6) no attack test is weakened, and every change to an old test records its reason.
  - **D-078** (2): SUP-PL with FIFO lot cost.
  - **D-079**: season mandatory; FIFO from day one.
  - **D-095** (2): purchase cost and profit stay closed to every branch manager.
- Previous reviews: `docs/reviews/RF2_suppl.md` (round 0) and `docs/reviews/RF2_suppl_r1.md` (round 1).

## CI on `ecdab51` (all `workflow_dispatch`)

| Run | Workflow | Result | Evidence |
|---|---|---|---|
| 48733421143 | paris-erp | **success** | `RESULT erpnext pass=13 fail=0`, `RESULT erpnext pass=31 fail=0 not_tested=3`, `RESULT paris pass=22 fail=0 not_tested=1`, `RESULT paris_cc pass=9 fail=0`. The `F_*=FAIL` lines are the feature-off negative control (`feature_off_F_check_fails=PASS`). No `CHECK paris_f2` line: the F2 runtime script is not called by any workflow. |
| 48733424882 | paris-pos-api | **success** | `RESULT erpnext pass=13 fail=0`, `RESULT paris_pos pass=55 fail=0` |
| 48733416744 | paris-audit | **static: success**; integration: **still running** (more than 3 h when this review was written) | `CHECK paris_audit_static ruff=PASS`, `unit_tests=PASS`, `no_allow_guest=PASS`, `no_sql_built_from_variable_text=PASS expected=[] actual=[]`, `every_whitelisted_method_has_a_permission_gate=PASS`, `no_exact_comparison_with_the_owner_account=PASS`, `ti1_selftest_planted_failure_fails_the_step=PASS` |

- The previous paris-audit run, 48709789858, ended **cancelled** in its integration job. So there is still no census line to quote (m9).
- The CI pytest line still runs only `test_cash_logic.py test_runtime_scripts.py` (`.github/workflows/paris-erp.yml:52`). **The F2 unit tests do not run in CI.**

## Local runs

- `pytest test_season_logic.py test_season_fixes_rf1.py test_supplier_claim_logic.py test_supplier_claim_rf2.py test_cash_logic.py test_runtime_scripts.py` gives **119 passed**. This matches the status.
- Tests first, checked in a temporary worktree at the red commit `e2949ce`: `test_supplier_claim_rf2.py` gives **6 failed, 16 passed**. Each new test fails for the right reason:
  - N1 target leg first: `2 == 5`.
  - N1 source leg first: BR1 still holds `[('PI-A', 3)]`.
  - N1 lone negative leg: no unsupported event.
  - n1: `problem_summary` is missing.
  - n2: shrinkage `[('PI-A', 10)] == [('PI-A', 1)]`.
  - N2: wrong import path still in the script.
- Probes: pure Python on fake rows shaped like ERPNext SLEs (`python3 -I probe.py apps/paris_erp`). See the Appendix.

## Verdict: **PASS WITH FIXES**

The ledger fixes from round 1 are correct and properly tested:
- N1: internal return.
- n1: problem note.
- n2: batch SR legs.
- n3: Supplier-view warning.

N2 is only partly fixed:
- Fixed: the import path, and the strict `_refused`.
- New defect (R2-1, MAJOR): the export check that replaced the old one calls `export_query` with keyword arguments. In Frappe v15 and v16, `export_query()` takes **no** arguments. The script would therefore stop with `TypeError` on the first user, before any execute or owner check runs.

M3 (no runtime proof of F2 access control) stays **OPEN**. Nothing leaks today:
- The report is owner-only in `execute()`.
- No whitelisted method was added.
- The static gates are green.

**F2 must not go to the Owner Lab or be shown as proven** until R2-1 is fixed and the script runs in CI with its `CHECK paris_f2` lines quoted.

## Status of each finding in `docs/reviews/RF2_suppl_r1.md` (round 1)

| Round-1 finding | Status | Evidence |
|---|---|---|
| **N1** internal DN/SI return doubles stock in the branch (MAJOR) | **Fixed** | `lot_ledger.py:390-410`. `abs()` is gone. A negative `is_return` row and the positive row with the same (voucher type, voucher, detail, item) are paired in either order into one `transfer` from the branch back to the source. A lone negative leg becomes `unsupported` (listed in `problems`, never pushed as stock). Plain customer returns still produce `sale_return`. Four tests cover both leg orders, the lone leg and the plain return, and all were red before the fix. Probes Q1–Q3 (full, partial, and two return lines interleaved) all balance: Main 5 / BR1 0, Main 3 / BR1 2, Main 4 / BR1 1, with no problems. The remaining side effect is R2-2. |
| **N2** runtime script crashes; vacuous checks (MAJOR, part of M3) | **Partly fixed; new defect R2-1** | Fixed: the import is now `paris_erp.paris_erp.report.paris_supplier_claim.paris_supplier_claim` (`f2_runtime_attacks.py:70,76`). `_refused` (`:29-35`) returns True **only** on `PermissionError`, so "no rows" no longer counts as refused. An owner positive control was added (`:78-82`). Not fixed: the export check (`:44-49`) is broken (R2-1). Fake PI→SI data is still not seeded, so the positive control checks only `columns`, not rows (the status says so). `test_N2_runtime_script_is_strict` greps the script text, so it could not catch R2-1. |
| **M3** no runtime proof of access (MAJOR) | **OPEN** | The script is still not called from any workflow, and the unit files are still not in the pytest line. This needs Michael or a token with `workflows` permission. The status records this correctly. |
| **n1** problem note counts every problem | **Fixed** | `lot_ledger.py:447-450` `problem_summary`; `paris_supplier_claim.py:44-47` shows unsupported movements and other ledger problems as two separate sentences. Tested (`test_n1_problem_note_counts_only_unsupported_movements`). |
| **n2** batch/serial SR turns stock into COUNT-SURPLUS | **Fixed** | `lot_ledger.py:374-377,436-437`: only the last leg (by `seq`) of each (SR voucher, item, warehouse) is turned into `count_to`. The round-1 probe P4 now gives Main `[('PI-A', 9)]` and shrinkage `[('PI-A', 1)]`. My probe Q4, with the legs in the opposite order (+9 then −10, last `qty_after` 9), also gives 9 with no problems. Tested. |
| **n3** no owner warning in the Supplier view | **Fixed** (minor remark R2-3) | `paris_supplier_claim.py:56-57`: `frappe.msgprint` with an orange indicator, shown on screen only. The supplier rows and the report message (convention line plus repost note) are unchanged, so nothing is added to the supplier document. |
| **n4** SLE order of the internal sale legs | Open (needs a bench) | It is listed as left in the status. |
| **n5** m4 test is a text search | Open | It is listed as left in the status. Low risk; I read the code again and it is correct (`paris_supplier_claim.py:51`). |

## Status of each finding in `docs/reviews/RF2_suppl.md` (round 0)

None of these code paths changed in this round, apart from the problem note (n1). All 22 RF2 and RF2r1 pure tests pass.

| Round-0 finding | Status now |
|---|---|
| B1 static SQL gate | **Fixed, proven in CI**: `no_sql_built_from_variable_text=PASS` on `ecdab51` (48733416744 static). |
| B2 Stock Reconciliation | **Fixed**. The batch case is now also handled (n2). |
| M1 UOM | **Fixed**. `_price` is unchanged, and the dozen tests pass. |
| M2 `is_opening`, purpose, internal target leg, unlinked returns, dropped movements | **Fixed**. The internal return is now also handled (N1). |
| M3 runtime access proof | **OPEN** (see above and R2-1). |
| m1 unrecorded test edit | Fixed in round 1. Unchanged. |
| m2 dead assertion | Withdrawn in round 1. |
| m3 gate comment | Fixed. The gate `is_owner() and sees_cost()` (`paris_supplier_claim.py:40`) is unchanged. |
| m4 Price drops ignores Season | Fixed (`:51`). |
| m5 compensation record | **Open**: it must exist before any Supplier version goes to a real supplier. |
| m6 PR number shown as invoice | Open. |
| m7 scale | Open. |
| m8 Item season audit comment | Fixed in round 1. |
| m9 census output | **Open**: 48709789858 was cancelled, and 48733416744 integration is still running. |

## New findings

### BLOCKER
None.

### MAJOR

**R2-1: the new export check calls `export_query` with arguments it does not accept. The F2 runtime script would stop at the first user. This is part of M3.**
- Files: `tests/paris/f2_runtime_attacks.py:46` (call) and `:69` (use).
- The call is `frappe.get_attr("frappe.desk.query_report.export_query")(filters=…, report_name=REPORT, file_format_type="CSV", visible_idx=[])`.
- Evidence: in Frappe `version-16` (the CI image is `frappe/erpnext:v16.60.0`, `paris-erp.yml:110-112`), `frappe/desk/query_report.py:469-470` reads `@frappe.whitelist()` / `def export_query():`. It takes no parameters and reads `frappe.local.form_dict`. `version-15:412` is the same.
- What happens on a bench:
  1. The call raises `TypeError: export_query() got an unexpected keyword argument 'filters'`.
  2. `_refused` catches only `PermissionError`, so the `TypeError` propagates out of `run()`.
  3. The `finally` deletes the users.
  4. Only the first user's three `run_refused` lines are printed. No `execute_raises_PermissionError` line, no other user and no owner check runs.
- The script cannot pass, so the defect is loud rather than vacuous. But it is the same class of defect as round-1 N2 (the script was never run), and M3 cannot close with it.
- A second, smaller problem: when a leak occurs, `go()` raises `AssertionError`. That also escapes `_refused` and crashes the script instead of printing a FAIL line.
- Fix:
  - Before the call, set `frappe.local.form_dict = frappe._dict(report_name=REPORT, filters=json.dumps(dict(view=view)), file_format_type="CSV", visible_idx="[]")`, then call `export_query()` with no arguments.
  - Have `_refused` (or a dedicated export check) catch any other exception and print `FAIL` with the exception class.
  - Seed fake PI → SI rows so that the owner positive control asserts `result` is non-empty, not only `columns`.
  - Add a real test of the call shape if possible (for example, a stub `frappe` module in pytest that records the call), because the current text-grep test cannot see this.

### MINOR

**R2-2: deliveries to a branch still count as "sold" in the Price drops view, even after the goods come back.** This predates this round (since `68545d0`), but N1 makes it visible.
- Files: `lot_ledger.py:334` (`price_drops`: `sold = [r for r in self.cons if r["lot"] == d["old_lot"] and r["seq"] > d["seq"] and r["qty"] > 0]`, with no `internal` filter) and the N1 pairing (`:390-410`), which does not reduce the internal `cons` rows when the return becomes a transfer.
- Evidence, probe Q6: PI-A 5 @200, then PI-B 1 @150 (a price drop), then an internal DN of 3 Main→BR1, then its full return. Result: `later = {'sold_qty': 3, 'sold_avg_price': 150, 'in_stock': 5}`. The table says 3 pieces were "sold later" at 150, yet all 5 are in stock and none reached a customer. `excluded_rows()` also still lists `('internal customer', 3)`.
- Claim amounts are **not** affected: `claim_rows` drops internal rows through `_reason`. Only the owner-only Price drops view and the excluded list are wrong.
- Fix:
  - Exclude `r["internal"]` rows from `sold` in `price_drops`.
  - When an internal return is paired into a transfer, reduce the matching internal `cons` rows (via `against_detail`).
  - Add a test with a price drop before an internal delivery and its return.

**R2-3: the Supplier-view warning counts chain-wide problems, all kinds together.**
- File: `paris_supplier_claim.py:57` uses `len(led.problems)` for the whole chain.
- Problems on another supplier's items also trigger the warning for this supplier, and the count mixes unsupported movements with other problems.
- The result errs on the side of warning, so it is safe. Fix: use `problem_summary` wording and, where possible, keep only the problems that touch the chosen supplier's lots.

**R2-4: the N2 test only checks the script text.**
- File: `test_supplier_claim_rf2.py` (`test_N2_runtime_script_is_strict`).
- It checks that strings exist (the import path, `PermissionError`, `positive_control`, `frappe.response`). It passed while R2-1 was present.
- Acceptable as a guard against reverting to the old vacuous `_refused`. It is not proof, and only the bench run is proof.

## Checks that passed

- **ERPNext / Frappe core untouched.** `git diff --name-only ad40895..HEAD` lists only `apps/paris_erp/**`, `tests/paris/**` and `docs/AGENT_STATUS.md`. No workflow file changed.
- **Nothing weakened (D-072).**
  - `git diff ad40895..HEAD -- tests/` only **adds** lines. No old test changed and no assertion was removed.
  - The runtime script's refusal check is now stricter: `ValidationError` and "no rows" no longer count as a refusal.
  - The owner gate `is_owner() and sees_cost()` is unchanged.
- **Branch and role scope.**
  - No new `@frappe.whitelist` method.
  - The report is still owner-only and chain-wide, so a branch manager never sees it. That agrees with D-095 (2).
  - `lot_ledger` and `supplier_claim` stay internal.
- **Cost visibility.**
  - The Supplier view still returns exactly `SUPPLIER_COLS` (12 keys), and `claim_rows("supplier")` is unchanged.
  - The new on-screen warning contains only a problem count, with no cost or margin.
  - The problem note in the Owner and Price drops views contains counts only.
- **Tests are real.** Each new pure test asserts concrete stock figures, problems or shrinkage, and was red before the fix (see Local runs). The exception is R2-4.
- **Fake data and secrets.** No secrets in the diff. The runtime script uses `example.com` TEST users with random passwords and does not print them.

## Required before F2 counts as proven

1. **R2-1 + M3**:
   - Fix the export call (use `form_dict`) and have every unexpected exception print a FAIL line.
   - Seed fake documents so the owner positive control asserts rows.
   - Then Michael, or a token with `workflows` permission, adds the four F1/F2 unit files to the paris-erp pytest line and runs `f1_runtime_attacks.py` and `f2_runtime_attacks.py` in the integration job.
   - Quote the `CHECK paris_f1` and `CHECK paris_f2` lines.
2. **m9**: quote the census line once a paris-audit integration job finishes (48733416744 or later).
3. **m5**: create the compensation record before any Supplier version is sent to a real supplier.
4. R2-2, R2-3, R2-4, n4, n5, m6 and m7 can follow.

## Appendix: probe (fake data, pure Python, `python3 -I probe.py apps/paris_erp`)

```python
import sys; sys.path.insert(0, sys.argv[1])
from paris_erp import lot_ledger as LL
def pi(seq,no,qty,rate): return dict(voucher_type="Purchase Invoice",seq=seq,voucher_no=no,detail="d"+no,item="M1",wh="Main",qty=qty,net_rate=rate,conversion_factor=1,supplier="SUP-A",season="S27",posting_date="2027-03-0%d"%seq,is_return=0,internal_supplier=0)
dn=lambda seq,no,wh,q,ret=0,det="l1",ra=None,ad=None,ic=1: dict(voucher_type="Delivery Note",seq=seq,voucher_no=no,detail=det,item="M1",wh=wh,qty=q,net_rate=150,conversion_factor=1,customer="BR",is_return=ret,internal_customer=ic,return_against=ra,against_detail=ad)
# Q1 full internal return, then a price drop        -> Main 5, BR1 [], problems []
# Q2 partial internal return (1 of 3)               -> Main 3, BR1 [('PI-A', 2)], problems []
# Q3 two return lines, legs interleaved             -> Main 4, BR1 [('PI-A', 1)], problems []
# Q4 batch SR legs +9 then -10, last qty_after 9    -> Main [('PI-A', 9)], problems []
# Q5 plain customer return of an external sale      -> Main 3, 1 claim row
# Q6 PI-A 5@200, PI-B 1@150 (drop), internal DN 3 Main->BR1, full return
#    -> stock 5 at Main, but price drop later = {'sold_qty': 3, 'sold_avg_price': 150, 'in_stock': 5}  (R2-2)
go("Q6", [pi(1,"PI-A",5,200), pi(2,"PI-B",1,150), dn(3,"DN-1","Main",-3), dn(4,"DN-1","BR1",3),
          dn(5,"DN-R","BR1",-3,1,"l2","DN-1","l1"), dn(6,"DN-R","Main",3,1,"l2","DN-1","l1")])
```
