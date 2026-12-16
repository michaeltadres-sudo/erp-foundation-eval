# R1: independent review (D-072) of D-075 part 1, per-branch stock keeper

- Branch: `paris-d075`. Reviewed range: `bb4e25f..44f74c3` (commits cdde0ba, f7cbc92, 44f74c3). Reviewer: D-076 agent, task R1. I did not write this code and changed no code.
- Sources read: the full diff (`git diff bb4e25f..HEAD`), the D-075 row of `docs/PARIS_MASTER_PLAN.md` on origin/main, `docs/PARIS_D075_STOCK_KEEPER.md`, and the surrounding code that was not changed
  (`branch.is_restricted / manages_branch / has_permission`, `roles._check_cashier_roles` and its callers, `cost_guard` level-2 mechanism, `hooks.doc_events`).
- CI for HEAD 44f74c3 (`gh run list -b paris-d075`):
  - paris-pos-api 48509777665: **failure**. static job: `CHECK paris_pos_static ruff=FAIL`. integration job: `RESULT erpnext pass=13 fail=0`, `RESULT paris_pos pass=55 fail=0`.
  - paris-erp 48509773238: **failure**. static job: `CHECK paris_static ruff=FAIL`. integration job: every RESULT has fail=0 (erpnext 13/0, erpnext 31/0 with 3 not tested, paris 22/0 with 1 not tested, paris_cc 9/0, paris 2/0, paris 3/0).
  - paris-audit 48509768723: static **failure**; integration was still in progress when this review was written.
  - The ruff failure is `apps/paris_erp/paris_erp/cost_guard.py:23:1: E402 Module level import not at top of file`. I reproduced it locally with ruff 0.8.4 and the CI flags.
- Unit tests: `tests/paris/test_stock_keeper_logic.py` gives 33 passed when I run it locally (pytest 8.3.4). **No CI workflow runs this file.** The pytest lines in paris-erp.yml, paris-pos-api.yml and
  paris-audit.yml list only test_pos_logic / test_cash_logic / test_runtime_scripts. No live (REST) attack test for the keeper exists, which the author's own status doc says too.

## Verdict: **FAIL**

There is one BLOCKER: the sending branch can forge the receiving branch's confirmation. On top of that, CI is red, and no D-075 attack test runs against a real site, so "per-branch scope enforced
server-side" has not been shown on a server. Deny-by-default and the D-057 role separation look correct in the code (details below). The fixes are small. After the BLOCKER and the MAJORs are
fixed and a live attack script has run green in CI, part 1 should be re-reviewed.

## Findings

### BLOCKER

**B1: the receipt confirmation fields can be written by anyone who can write the Stock Entry, including the sender.**
- Where: `apps/paris_erp/paris_erp/fixtures/custom_field.json` (from about line 336: `paris_receipt_status`, `paris_received_by`, `paris_received_at`, `paris_receipt_note`,
  `Stock Entry Detail.paris_received_qty`) and `apps/paris_erp/paris_erp/stock_transfer.py:36`.
- Evidence: the fields are only `read_only: 1`. Frappe enforces read_only in the form only. REST `/api/resource`, `/api/v2/document`, `frappe.client.insert/save` and `savedocs` all accept a value
  for a read_only field. The fields stay at permlevel 0, where the keeper has write, and they are not `allow_on_submit`. No server code clears or refuses them: `grep -rn paris_receipt_status` finds
  them only in `stock_transfer.py`.
- Attack: SK1, keeper of BR1, POSTs a Material Transfer BR1 to BR2 with `paris_receipt_status="Received"`, `paris_received_by=<BR2 keeper>`, `paris_received_at=<now>` and every
  `items[].paris_received_qty=qty`, then submits it. `branch.keeper_may` lets this through because every source is BR1. The transfer now shows as received by BR2 without a difference.
  `confirm_receipt` then refuses the real receiver with "already confirmed" (`stock_transfer.py:36`), so the receiving branch cannot record the shortfall. That is the theft path D-075 asks to close
  ("confirmed on receipt by the receiving branch … with any quantity difference recorded").
- Fix: enforce these fields on the server. One option: in `guard_stock_document` (validate) for Stock Entry, refuse any value of `paris_receipt_*` / `paris_received_*` that differs from the stored
  one, or from empty on insert, for every user. `confirm_receipt` already writes them with `frappe.db.set_value`, which skips validate. Another option: move them to a permlevel that no role can
  write. Also set `paris_receipt_status = "Pending"` on submit of an inter-branch transfer. Add a live attack test: forge on insert, forge on save, then confirm by the real receiver and expect a
  recorded difference.

### MAJOR

**M1: the keeper can make any Stock Entry purpose inside his branch, including Material Issue (write-off) and Material Receipt, with nothing logged.**
- Where: `apps/paris_erp/paris_erp/stock_keeper_logic.py:23-33` (`may_write`: anything other than a transfer is allowed when every warehouse is his branch) and `branch.py:242-249`. Only
  `Material Transfer` is looked at. Material Issue, Material Receipt, Repack, Manufacture, Disassemble and Send to Subcontractor all fall into `(sources | targets) == {branch}`.
  `test_SK_B1_receipt_into_own_branch` asserts this on purpose.
- Why it matters: before this change, D-025 #1 (the `guard_stock_document` docstring) said stock leaves a branch only through a sale or a return. D-075 authorises the branch's stock documents and
  inter-branch transfers. It does not say a keeper may write stock off. A Material Issue by SK1 removes stock with no sale, no reason, no audit log row and no line in the owner's digest. Shrinkage
  disappears, while the one legitimate path (a transfer shortfall) does need a note and is logged. A Material Receipt creates stock from nothing.
- Fix: allow-list the purposes. Material Transfer goes out of his branch. Material Request covers the requesting branch. Anything else (Issue/Receipt/Repack) is refused, or needs a reason, an
  audit-log row and a digest label, as the owner decides. Add attack tests: Material Issue, Repack and Material Receipt by SK1 in BR1.

**M2: the write check looks only at the new state of the document. A keeper can rewrite another branch's draft he can read.**
- Where: `apps/paris_erp/paris_erp/branch.py:255-263` (`keeper_may(doc, True)` uses `_doc_sources_targets(doc)` of the incoming document), called from `has_permission_by_warehouse`
  (`branch.py:286`) and `guard_stock_document` (`branch.py:328`). Nothing compares against `doc.get_doc_before_save()` or the database row.
- Attack: BR2's keeper saves a draft Material Transfer BR2 to BR1. SK1 (BR1) can read it because it touches BR1. He saves it again with source BR1 and target BR2. Judged on the new state, every
  source is BR1, so the save is allowed. BR2's draft (its owner, its lines) is overwritten by another branch. The same applies to a BR2 Material Request whose `set_from_warehouse` is BR1: it is
  readable by SK1 under `WAREHOUSE_FIELDS` and can be rewritten to his own branch.
- Fix: for write, submit and save on an existing document, also require `may_write` on the stored version, and refuse a change of `from_warehouse`/`to_warehouse`/row warehouses away from
  the stored values unless the stored document was already his. Add a live attack test.

**M3: whether cost reaches the keeper in write responses and prints has not been checked. ERPNext fills `basic_rate`/`valuation_rate` while saving a Stock Entry.**
- Where: `apps/paris_erp/paris_erp/stock_keeper_logic.py:10-15`, `cost_guard.py:23-26`. The level-2 move covers read paths (getdoc, get_list, report view, REST GET). The keeper also gets
  create, write, submit and print on Stock Entry (`install.py:96-100`). A REST v1 POST/PUT returns the saved document, and so does `savedocs` (`frappe.response.docs`). ERPNext computes the
  source warehouse's valuation into `basic_rate`/`valuation_rate`/`amount` during validate. If those responses or the print view do not apply field-level read permissions in Frappe v16.60.2,
  every transfer the keeper sends shows him the buying cost. The author lists this as "verify" in `docs/PARIS_D075_STOCK_KEEPER.md`. It was not verified.
- Fix: a live test as SK1 that runs insert, save and submit through `/api/resource`, `/api/v2/document` and `savedocs`, plus a print of a Stock Entry, and asserts that no `basic_rate`,
  `valuation_rate`, `basic_amount`, `amount`, `total_*_value`, `value_difference` or `incoming_rate` key carries a non-zero value. Strip these keys in a response hook if they leak.

**M4: the keeper gets full read on Project, and ERPNext's Project carries purchase and costing totals.**
- Where: `apps/paris_erp/paris_erp/install.py:99` (`"Project": ("read", "select")`). The same line grants Serial No `read`, which should be checked for a purchase rate field in v16.
- Why it matters: Project has `total_purchase_cost`, `total_costing_amount`, `gross_margin` and similar fields, none of them at level 2. D-075 says "no cost/buying-price visibility unless already
  allowed", and cashiers and managers never had Project read.
- Fix: give `select` only on Project and Serial No (link pickers), or drop them. Add a static test that every KEEPER_PERMS doctype with `read` has no unprotected cost field.

**M5: the D-075 attack tests are pure-function tests, they are not wired into CI, and CI is red.**
- Where: `tests/paris/test_stock_keeper_logic.py` (whole file); `.github/workflows/*.yml` (no reference to it); `cost_guard.py:23` (E402, so the static job of all three workflows fails).
- Evidence: the tests call `stock_keeper_logic.may_read/may_write/may_confirm` with hand-made sets. They show the rules are right, and they are not vacuous: every ATTACK test asserts a refusal
  that the code really gives, and the earlier `or True` assertion was replaced by a real check. But they do not touch `branch.has_permission_by_warehouse`, `q_by_warehouse`,
  `guard_stock_document`, `confirm_receipt`, the hooks wiring or the roles hooks. So none of the commit message's claims ("BR1 reads/creates/submits BR2, confirm into another branch") has been
  tested against a server. D-072 asks for real attack tests.
- Fix: (a) move the import in cost_guard.py above the first statement, or add `# noqa: E402` with a reason; (b) add `tests/paris/test_stock_keeper_logic.py` to the static pytest step and emit
  CHECK lines for it; (c) write the live REST attack script (SK1 vs BR2: read, list, create, save, submit, cancel and delete of Stock Entry and Material Request; confirm into BR2; confirm own
  shipment; add a second role through User, Has Role, Role Profile and POS Profile; keeper with no PARIS Stock Keeper row; M1 to M3 above) and run it in paris-erp integration.

### MINOR

- **m1** `stock_transfer.py:36-68`: no row lock, so two concurrent `confirm_receipt` calls can both pass the "already confirmed" check, and the second one overwrites the first. Fix: read the
  status with `for_update=True` (or `SELECT … FOR UPDATE`) before checking.
- **m2** `stock_transfer.py:42`: `0 + r.get("received")` raises TypeError for a string (including `"3"`), which gives a 500 instead of `[RECEIPT_REFUSED]`. Fix: `flt()` / validate before summing.
- **m3** `stock_transfer.py:45`: received quantities are compared with `qty` (transaction UOM), not `transfer_qty` (stock UOM). Note whether the count is in the line UOM.
- **m4** `branch.py:286` / `install.py:99`: the keeper has a Bin DocPerm, but `has_permission_by_warehouse` and `q_by_warehouse` deny Bin to him (`1=0`). This is safe (deny), but the
  KEEPER_PERMS comment promises Bin. Either scope Bin to his branch or drop the DocPerm.
- **m5** `branch.py:222-233`: the docstring says None is returned for "a disabled user, or a group warehouse", but neither is checked there. Group is checked only when the PARIS Stock Keeper row
  is saved, so a warehouse later turned into a group keeps the assignment. Check `is_group` in `keeper_branch`.
- **m6** The receiving branch manager cannot list or read the incoming transfer (`has_permission_by_warehouse` needs every warehouse to be his, and the manager has no Stock Entry DocPerm). This
  is safe (deny), but the D-075 workflow is incomplete for managers. The author lists it as left.
- **m7** Process: the change to `test_SK_D4` in f7cbc92 (a vacuous `or True` assert replaced by a real check, `test_SK_D5`) is a strengthening, but the commit message gives no reason, which the
  "every old-test change records its reason" rule requires. The commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`, not the required
  `Co-Authored-By: Claude <noreply@anthropic.com>`.
- **m8** `stock_transfer.confirm_receipt` is a new whitelisted method. Confirm that the A2_I09 census and the guarded-method lists accept it, which the author also flagged. This could not be
  checked here because the paris-audit integration job was still running.

## Checks that hold (in the code; not yet proven live)

- **Deny-by-default kept.** The keeper role is not in `CHAIN_WIDE_ROLES` (`branch.py:28`; `test_SK_D5`). `is_restricted` is unchanged. A keeper without a PARIS Stock Keeper row has
  `keeper_branch = None`, so `has_permission` returns False and the list query is `1=0`. Every doctype other than Stock Entry and Material Request returns False / `1=0` for a keeper, including
  Stock Reconciliation and Stock Ledger Entry. Cancel, delete and amend are refused (`branch.py:286`, and the `before_cancel`/`on_trash` path in `guard_stock_document`). Material Request reads are now
  scoped by warehouse for every restricted user, which tightens access.
- **Per-branch scope.** The read rule (it touches his branch) and the list query (`branch.py:295-303`) match. Write needs every source to be his branch for a transfer, and every warehouse to be his
  branch otherwise. The exceptions are M1 and M2.
- **D-057 kept.** `_check_keeper_roles` is an allow-list ({keeper, All, Guest, Desk User}). It runs from `_check_cashier_roles`, which covers User, Has Role, POS Profile, POS Profile User and the
  Role Profile after-roles of every user, and from Role Profile validate. The PARIS Stock Keeper doctype re-checks the roles. The keeper is in `cost_guard.STAFF_ROLES`, so `sees_cost` is False
  even if a cost-reader role slipped through.
- **Owner-only assignment.** `PARIS Stock Keeper` is registered as `AC-STOCK-KEEPER` (all events, `access_change`), is in `ENFORCED` and is in `PROTECTED_DOCTYPES`.
- **Receipt by the receiving branch only (logic).** `confirm_receipt` needs exactly one target, which must be the caller's keeper branch or a branch he manages (`manages_branch` needs PARIS Branch
  Manager plus a POS Profile of that branch). The target may not also be a source. Quantities above the sent amount and negative quantities are refused. A difference needs a note and is logged as
  `stock_receipt_difference` with a digest label. B1 makes all of this bypassable.
- **Nothing weakened.** No existing attack or test file was modified. The only test edit replaced a vacuous assertion with a real one. The Material Request scoping and the added cost fields tighten
  existing rules.
