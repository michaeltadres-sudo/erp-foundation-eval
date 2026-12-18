# RF2 final: independent review (D-072) of the seasons (F1) + SUP-PL (F2) branch after fix XF2r1r2_3

- Reviewer: PARIS ERP agent, task RXF2r1r2_3 (D-076). I did not write F1, F2 or any of their fixes. **No code was changed by this review.**
- Branch `paris-f-seasons`, head `b70be4a`. The code under review is commit `cf93d82` (`b70be4a` changes only `docs/AGENT_STATUS.md`; `git diff --stat cf93d82 b70be4a` shows 1 file).
- Previous review: `docs/reviews/RF2_suppl_r1_r2.md` (R2-1 MAJOR, M3 OPEN, R2-2..R2-4 MINOR).
- Decisions read on origin/main `docs/PARIS_MASTER_PLAN.md`: D-072, D-088 to D-097. Applied here: D-092 (feature tests found by name), D-093 (severity rule), D-095 (2) (cost and profit closed to branch managers), D-097 (every checked permission configurable per person).

## Verdict: **PASS WITH FIXES**

- **R2-1 is fixed.** The fix matches the Frappe 16.60.2 source. A real site now runs it, and every role gets a refusal.
- **M3 is closed.** The F1 and F2 runtime attacks run in CI on a real ERPNext 16.60.0 site. The run on the code at the branch head is green:
  - 0 FAIL lines
  - 0 tracebacks
  - exit code 0
- **No BLOCKER or MAJOR finding remains.** What is left is MINOR: mostly how visible the evidence is, plus older minors carried over.
- Under D-093, this means one fix task and a Sonnet re-check at the end of the phase. F2 may be shown as proven for access control. Its money figures are still proven only by the pure-Python tests (see F-3).

## 1. The export_query fix, checked against Frappe 16.60.2

I downloaded `frappe/desk/query_report.py` at tag `v16.60.2` from github.com/frappe/frappe. It is byte-identical to `v16.60.0`.

| Point | Frappe 16.60.2 source | `tests/paris/f2_runtime_attacks.py` at `cf93d82` | Result |
|---|---|---|---|
| Signature | `:454-455` `@frappe.whitelist()` / `def export_query():`, which takes no arguments | `:50` `export_query")()`, called with no arguments | correct |
| Input | `:459` `form_params = frappe._dict(frappe.local.form_dict)` | `:49` sets `frappe.local.form_dict = frappe._dict(report_name=…, filters=json.dumps(...), file_format_type="CSV", visible_idx="[]")` | correct |
| `filters` as a JSON string | `:462` `parse_json(form_params)`, then `run(report_name, form_params.filters, …)` | JSON string | correct |
| `visible_idx` as a string | `_export_query` `:513-514` `if isinstance(visible_idx, str): visible_idx = json.loads(visible_idx)` | `"[]"` | correct |
| Gate order | 1. `:464-467` `frappe.permissions.can_export(<ref_doctype>, raise_exception=True)` (`permissions.py:663-671`: System Manager always passes; other roles need `export` on the ref doctype) <br>2. `_export_query` → `run()` → `get_report_doc()` (`:49` `is_permitted`, `:55` ref doctype `report` permission) <br>3. the report's own `execute()` | — | see below |
| Leak signal | `_export_query` fills `frappe.response` (`filecontent`) via `provide_binary_file` and returns None | checks `frappe.response.get("filecontent")` | correct |

**Was the export really exercised, or did it stop early?** The report's ref doctype is `Purchase Invoice` (roles System Manager and Accounts Manager).
- For the `system_manager` user, `can_export` passes because that user holds System Manager. The call therefore reads `report_name` from `form_dict`, enters `run()`, passes `get_report_doc`, and is refused by the report's own gate (`paris_supplier_claim.py` `_deny()`, `PermissionError`).
- If `form_dict` had been read wrongly, the call would have raised `DoesNotExistError`, `TypeError` or something similar. `_refused` turns that into `INFO unexpected …` plus a FAIL.
- So `system_manager_export_refused_no_file_content=PASS` proves the call shape works end to end, up to the report gate.
- For the other roles, the refusal may come earlier, from `can_export`. That is still a refusal with no file.

**Before and after on a real site:**
- Run 48771930098 (`ee3d9c0`, before the fix): `TypeError … export_query() got an unexpected keyword argument` and `f2_runtime_attacks=FAIL checks=2`. This is exactly the R2-1 prediction.
- Run 48805594082 (after the fix): 32 checks and no `TypeError`.

## 2. paris-features at the branch head

| Run | Commit | Event | Result |
|---|---|---|---|
| **48805594082** | `cf93d82` (code identical to head `b70be4a`) | workflow_dispatch | **success** (unit success, runtime success) |
| 48771930098 | `ee3d9c0` | push | failure: 4 real F1 FAILs + F2 TypeError (the "first real run") |
| 48766154862 | `0df759d` | push | failure (line-by-line piping; fixed in the workflow by `ee3d9c0`) |

There is no paris-features run on `b70be4a` itself, because the workflow's `paths` filter skips a commit that changes only docs. The code tested is identical, so this is acceptable. Other workflows on `b70be4a`: paris-erp 48806598307 success, paris-pos-api 48806602277 success.

**CHECK lines counted in the 48805594082 log** (`gh run view 48805594082 --log`):

| Suite | `CHECK` lines in the log | `_out` calls the script makes | FAIL | Workflow summary line |
|---|---|---|---|---|
| unit | — | — | — | `199 passed in 0.25s`, `CHECK paris_features unit=PASS` |
| `paris_f1` | **13** (all PASS) | **14** | 0 | `CHECK paris_features f1_runtime_attacks=PASS checks=13 failed=0 tracebacks=0 exit=0` |
| `paris_f2` | **32** (all PASS) | **33** | 0 | `CHECK paris_features f2_runtime_attacks=PASS checks=32 failed=0 tracebacks=0 exit=0` |

How the expected counts are made up:
- **F1:** 2 users × 3 season permissions, plus 1 read, 3 switch checks, 1 item, 1 PUR-VIEW and 2 reports = 14.
- **F2:** 5 users × 5 checks, plus 3 positive controls, 2 owner `execute` runs, 2 Supplier-column checks and 1 missing-supplier check = 33.

The missing line is **the first `_out` of each script**: `cashier_create_season_refused` for F1 and `system_manager_Owner_run_refused` for F2. The earlier run 48771930098 shows the same pattern (F1 `checks=13`). See F-1. That line still cannot hide a failure:
- `nf=$(grep -c "=FAIL" /tmp/rt.log)` is not anchored, so it counts a `=FAIL` anywhere in the console output, including a line with a prompt in front of it. It was 0.
- `tb` counts tracebacks anywhere. It was 0.

So the hidden first check in each script also passed. Both scripts were really executed on the site: 13 + 32 = 45 visible PASS lines, plus 2 enforced but hidden.

All 199 pure tests also pass locally (pytest 8.3.4).

## 3. The rest of fix `cf93d82` (season write, Sell-Through)

- **Tests first.** I put the `cf93d82` test files onto the pre-fix code `ee3d9c0` and ran them in a temporary worktree: **4 failed, 37 passed**. Each failure is for the right reason:
  - System Manager still has write
  - no `STAFF_ROLES` check
  - no `form_dict`
  - the old `"System Manager" in writers`
- **Old test changed, with its reason recorded (D-072 (6)).** In `test_season_logic.py::test_season_doctype_permissions_branch_staff_cannot_edit`, the assertion `"System Manager" in writers` became `"System Manager" not in writers and "PARIS Owner" in writers`. The reason is written in the test. The test is stricter now; the staff-refusal assertions are unchanged.
- **The fix answers real failures, not changed checks.** The 4 FAILs in 48771930098 (`manager_{create,write,delete}_season_refused`, `PARIS_Season_Sell-Through_refused_for_branch_user`) are PASS in 48805594082. `git diff ee3d9c0 cf93d82 -- tests/paris/f1_runtime_attacks.py` is empty, so no F1 check was changed.
- **Season write.**
  - `paris_season.json`: write, create and delete moved from System Manager to `PARIS Owner`. System Manager only reads.
  - `PARIS Owner` is an existing role (`install.py:69`) and is listed in `SENSITIVE_ROLES` (`access_registry.py:39`).
  - This is safe because Frappe does not run `has_permission` hooks for a check without a document.
- **Sell-Through.** It now refuses any user holding a staff role (`cost_guard.STAFF_ROLES`: PARIS Cashier, PARIS Branch Manager), even with Accounts User. This matches D-095 (2).
- **Boundaries kept.**
  - ERPNext and Frappe core are untouched: only `apps/paris_erp/**`, `tests/paris/**`, `docs/**` and `.github/workflows/paris-features.yml` changed. The workflow was changed by Claude under D-092, not by the feature agent.
  - No new `@frappe.whitelist` method.
  - The F2 owner gate `is_owner() and sees_cost()` is unchanged.
  - The Supplier view still has exactly 12 columns, proven on the site (`owner_supplier_view_has_exactly_12_columns=PASS`).

## Findings

### BLOCKER
None.

### MAJOR
None. R2-1 and M3 are closed (sections 1 and 2).

### MINOR

**F-1: the first CHECK line of each runtime script is not shown in the CI log.**
- Where: `paris-features.yml`, step "Run every runtime test script": `grep -E "^CHECK |Traceback|Error"` and `n=$(grep -c "^CHECK " …)`.
- What happens: the first printed line of each script does not start with `CHECK` (most likely the IPython console prompt is written in front of it). It is therefore neither shown nor counted.
- Why it is not hiding failures: FAIL and traceback detection are not anchored, so the hidden line is still enforced. The evidence shown is just incomplete.
- Status claim is wrong: `docs/AGENT_STATUS.md` (XF2r1r2_3) says "F1 13/13, F2 32/32". The fixer noticed this for F2 only, and wrote "the other 31 do", but 32 lines do show.
- Fix (workflow owner, D-092):
  - grep `CHECK ` without the `^` anchor, or strip the prompt before counting;
  - or have each script print a first `INFO start` line;
  - better still, check the count against an expected number printed by the script (`INFO expected_checks=N`), so a silently skipped check fails the job.
- Also print the `INFO unexpected <Class>` lines, so a FAIL caused by an unexpected exception shows its cause.

**F-2: export has no owner positive control.** The script proves that 5 roles are refused export. It never proves that the owner can export.
- With the system_manager path this is enough for the call shape (section 1).
- A one-line owner export check would close it for good: `filecontent` present and the Supplier CSV header equal to the 12 keys. That would also prove that export cannot add columns.

**F-3: the F2 positive controls still check only `columns`, not rows (carried from RF2r1 N2).**
- No fake PI → SI → return → transfer data is seeded.
- So on a site, the claim figures and the "Supplier view rows only have the 12 keys" check (`all(...)` over an empty list) are vacuous.
- The money logic is covered only by the pure tests.
- Seed fake data, then assert at least one row and compare one row with a figure computed by hand.

**F-4: D-097 follow-up.** Season write (`PARIS Owner` role) and the F2 owner-only gate are fixed role rules, not capability ids read through one check (`capabilities.py`). That module does not exist on main yet: the grant store comes with the owner permissions screen.
- When it lands, F1 and F2 must name their actions (for example season edit, SUP-PL view, SUP-PL export) and read them through it.
- D-095 (2) (cost and profit closed per manager, opened by the owner per manager) is one of these, so it must become configurable per person, not stay owner-only by code.
- The owner-protecting guards (D-097: owner/Administrator, branch isolation, logging) stay fixed.
- The fixer already flagged this in the status. It is not a defect of this round.

**Carried, unchanged (minor):**
- R2-2: Price drops "sold later" counts internal deliveries (`lot_ledger.py:334`).
- R2-3: the Supplier-view warning counts problems across the whole chain.
- R2-4: the N2 test only checks the script text. The new `test_R2_f2_export_uses_form_dict_and_no_keyword_call` is also a text check; the bench run is the real proof, and it now exists.
- n4, n5.
- m5: a compensation record must exist before any Supplier version goes to a real supplier.
- m6, m7.
- m9: census line from paris-audit.

## What must happen next (D-093)
1. One fix task for F-1 to F-3. F-1 needs the workflow owner (agent tokens cannot edit workflows).
2. A Sonnet re-check at the end of the phase.
3. F-4 when `capabilities.py` exists.
4. m5 before any real supplier sees a Supplier version.
5. The full paris-audit regression before merge into paris-lab (D-093 (1)).
