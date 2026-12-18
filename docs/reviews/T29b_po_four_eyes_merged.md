# T29b — purchase-order four eyes on the MERGED site (Claude Duet, 17–18 Dec 2026)

Branch `paris-integ-t29b` from `paris-integ` 8f4439e. Base evidence: paris-features 50140094899 on 8f4439e,
`CHECK paris_t29 setup_purchase_order=FAIL ... PermissionError: User t29.buyown... does not have doctype access via role permission for
document Item at has_permission < check_doctype_permission < _handle_permission_failure < check_permission`.

## 1. Which check raised, and why only on the merged site

- The setup label "its TEST item could not be made" was the generic label of the whole setup block; the TEST Item itself was already made as
  Administrator (paris-lab merge). The refusal came from the **Purchase Order insert as the buyer**.
- The check is **ERPNext core, not a PARIS hook**: `erpnext/stock/get_item_details.py::_get_item_details` runs
  `item.check_permission()` (read) on every line's Item as the person saving the transaction, even when the PO has `ignore_permissions`
  (only a portal Supplier Quotation is exempt). It is called from the PO's own validate (set_missing_item_details).
  Proven by `t29b_refusal_is_erpnext_get_item_details_not_a_paris_hook` (the stack: `stock/get_item_details.py:_get_item_details <
  model/document.py:check_permission < frappe/permissions.py:check_doctype_permission < frappe/__init__.py:has_permission`, no paris_erp frame).
- ERPNext's standard Item permissions give read to Purchase User, Accounts User, Stock User / Manager, Sales User, ... — **never to Purchase
  Manager or Accounts Manager alone**. The T29 fixture's buyer held only Purchase Manager + Accounts Manager, so ERPNext refused him the Item.
- Only on the merged site because the purchase-order source (`paris_erp.auto_po`, F22) is installed only there: on paris-f-approvals the PO
  checks were skipped ("NOT TESTED"), so the fixture was never exercised. F22's own buyer is Purchase Manager + Purchase User, which works.

## 2. Decision (with proof): the fixture was wrong; no hook is changed

- Decided rules: D-057 RA-15 names Purchase Manager and Purchase User both as office cost readers and keeps them away from PARIS staff
  roles; nothing in D-032 / D-057 / D-097 refuses an office buyer Item read, and ERPNext needs it to put an item on a PO. No rule gives a
  buyer Item CREATE (ERPNext: Item Manager only).
- So the office buyer of the test is the standard ERPNext buyer: **Purchase Manager + Purchase User** (+ Accounts Manager as before); both
  delegates the same roles (D-072 reason written in the test). No permission was added to anybody (no Custom DocPerm, no hook change): the
  stricter behaviour is kept — a person with Purchase Manager alone still cannot make a PO line (proven, `t29b_po_without_item_read_refused_by_erpnext`).
- Proof checks (runtime, `tests/paris/t29_runtime_attacks.py`, suite paris_t29), each with a positive control:

| Check | Meaning |
|---|---|
| `t29b_item_read_rights_positive_control` | buyer (with Purchase User) reads Item; the old fixture buyer (Purchase Manager + Accounts Manager) does not |
| `t29b_po_without_item_read_refused_by_erpnext` | the old fixture buyer is refused the PO insert with the Item PermissionError (the base failure reproduced) |
| `t29b_refusal_is_erpnext_get_item_details_not_a_paris_hook` | the refusing stack is ERPNext's `_get_item_details`, no paris_erp frame |
| `t29b_buyer_with_purchase_user_makes_the_same_po_positive_control` | the same PO, inserted by the buyer with Purchase User, works (rolled back) |
| `t29b_buyer_has_no_item_create_right` | the buyer has no Item create permission |
| `t29b_buyer_cannot_create_an_item_over_http` | POST /api/resource/Item as the buyer: 403, no Item |
| `t29b_item_manager_may_create_an_item_over_http_positive_control` | the same request by an Item Manager: 200, Item exists |

## 3. Finding once the setup worked: a buyer approved his own PARIS purchase order (PROVEN)

Tests-first run paris-features **50174652206** on 84fd85f: every t29b proof PASS; setup PASS; then
- `delegate_cannot_approve_his_own_purchase_order=FAIL` — HTTP 200, `{"result":{"docstatus":1,"name":"PUR-ORD-2026-00007"}}`: the buyer
  who made the PARIS draft, holding the owner's APO-APPROVE grant, approved (submitted) it himself through the inbox;
- `own_purchase_order_left_unchanged_after_the_refusal=FAIL` (submitted, one inbox decision row);
- `other_delegate_may_approve_purchase_order=FAIL` (nothing left to approve: NOT_FOUND).
This is the gap the T29 code reading predicted (`auto_po.before_submit_purchase_order` checked APO-APPROVE only).

## 4. Fix (in the source's own method, never in the inbox)

`apps/paris_erp/paris_erp/auto_po.py::before_submit_purchase_order`, after the D-097 APO-APPROVE check (whose NOT_ALLOWED / ASK_OWNER
codes F22 tests stay first): the person who made the PARIS draft (its stored `owner`, the inbox's "who asked", compared with `same_user`)
is refused with `[FOUR_EYES]` (PermissionError, logged `permission_refused` after the refusal). The owner approves every draft, his own
included, and Administrator only while no owner is designated — the same exemption as `expenses.approve`. Scheduler drafts are made by
Administrator, so any granted person approves them. It covers every route to the submit (inbox, desk, REST), because it is the submit hook.
Plain (unmarked) purchase orders are ERPNext's own and unchanged. Pure test `test_t29b_purchase_order_approval_has_its_own_four_eyes`
(red locally and in unit of 50174652206 before the fix).

## 5. Before / after (paris_t29)

| Check | Base 50140094899 | Red 50174652206 (tests first) | After: 50183716594 (f909d8d) |
|---|---|---|---|
| setup_purchase_order | FAIL | gone (setup works) | gone |
| t29b_* (7 checks) | — | PASS | PASS |
| setup_purchase_order_made_by_delegate_one | — | PASS | PASS |
| delegate_sees_his_own_purchase_order_in_the_inbox_positive_control | — | PASS | PASS |
| delegate_cannot_approve_his_own_purchase_order | — | **FAIL** (approved his own) | PASS (403 [FOUR_EYES]) |
| own_purchase_order_left_unchanged_after_the_refusal | — | **FAIL** | PASS |
| other_delegate_may_approve_purchase_order | — | **FAIL** | PASS (approved by D2) |
| expense: 5 checks | PASS (first run ever: NOT TESTED on paris-f-approvals) | PASS | PASS |
| discount: 5 checks | PASS (first run ever: NOT TESTED on paris-f-approvals) | PASS | PASS |

## Runs on the fix head f909d8d
- paris-features **50183716594**: t29 41/41 PASS (0 tracebacks), f22 113/113, unit PASS. FAIL set = the base's 8 paris_fdel proof checks +
  fdel_runtime_attacks only (open finding, untouched); base FAILs gone: setup_purchase_order, t29_runtime_attacks; no base PASS fails.
- paris-erp **50183719772** success (static + integration, 110 checks PASS, 0 FAIL); paris-pos-api **50183722977** success (132 PASS, 0 FAIL).
  Every check that PASSed in the base runs 50140094950 / 50140095864 PASSes here.

## Open for Michael (not decided here)
- Is four eyes his rule for PARIS purchase-order approval (T29 asked it)? Kept the stricter behaviour: the maker of a draft never approves it,
  the owner excepted. If he wants a buyer to approve his own drafts, it is a one-line change, decided by him.
- Should a person with Purchase Manager only (no Purchase User) be able to make purchase orders? Today ERPNext refuses him (no Item read); no
  grant was added.

## Limits / not tested
- The reject path of a PO (the inbox has none for this source). A person who EDITS a draft made by someone else, then approves it, is allowed
  (four eyes is on the maker, as the inbox's "who asked"). The owner-designated Administrator path is covered by D-036, not re-tested here.
