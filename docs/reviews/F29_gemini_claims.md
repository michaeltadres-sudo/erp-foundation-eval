# V29 — Gemini's second-opinion notes on F29 owner approvals inbox (13 Dec 2026, verdict PASS WITH FIXES): each claim proven or disproven by real tests

Branch `paris-f-approvals`. Test file `tests/paris/f29g_runtime_attacks.py` (`CHECK paris_f29g ...`, 57 checks), run by paris-features on a
real ERPNext 16.60.0 / Frappe 16 site with fake data only. Written before any fix (red commit 9889d58).

## How it was tested

- **In process** (bench console, as the user with `frappe.set_user`) and **over real HTTP**: from inside the backend container the script
  talks to the site's own gunicorn at `http://127.0.0.1:8000` (check `setup_real_http_server_reachable`). Each TEST user **logs in with his
  password** (`POST /api/method/login`); `http_*_logged_in_positive_control` proves the session is that user. So every before_request /
  route guard / has_permission hook / permission query condition of a real request runs. The console commits its data before each HTTP call.
- Branches: two TEST POS Profiles, A (warehouse TEST-WH-BR4) listing manager A, B (TEST-WH-BR5) listing manager B
  (`setup_manager_a_works_in_branch_a_only`: manager A is branch-restricted and works in A only).
- Concurrency: two HTTP sessions of the same owner, released together by a `threading.Barrier`.
- Every refusal has a positive control (the same act on the person's own item, or by the owner, succeeds or reaches the document).
- A call that is wrongly NOT refused is committed by the test (as a real request would), so the "unchanged / not logged" checks after it see
  what it did.

## Evidence runs

| Run | Head | Result |
|---|---|---|
| paris-features 49162452595 | 9889d58 (tests only, no fix) | claim 1: every check PASS; claims 2, 3 (permission requests) and 4: **16 FAIL** -> PROVEN |
| paris-features 49163314522 | cab583c (fix) | **green**: f29 70/70, f29g 57/57, unit PASS |
| paris-erp 49163969570 | cab583c | **green** (dispatched after the green paris-features run) |
| paris-pos-api 49163971519 | cab583c | **green** |

## Claim 1 (possible SECURITY defect): a delegated manager of branch A approves an item of branch B of a source with no branch field — **DISPROVEN**

Tested with real items of the sources live on this base, for a manager of branch A holding **APR-VIEW + APR-DECIDE** (granted by the owner;
`c1_manager_a_is_a_granted_viewer_and_decider`):
- a **PARIS Cash Move of branch B** (no branch field: its branch is the warehouse of its POS Profile), Draft / Pending, 902;
- a **PARIS Cash Move with no POS Profile at all** (no branch);
- a **PARIS Return Approval of branch B** (a doctype the manager's role cannot read).

Results, before any change (run 49162452595) and after (49163314522):
- the inbox never lists them, in process and over HTTP: `c1_manager_a_inbox_never_shows_the_branch_b_cash_move`,
  `c1_manager_a_inbox_never_shows_a_cash_move_without_branch`, `c1_manager_a_inbox_never_shows_the_branch_b_refund`,
  `c1_manager_a_badge_counts_only_what_he_sees`, `c1_http_manager_a_inbox_never_shows_branch_b_or_no_branch_items`;
- decide is refused by the inbox itself with `[NOT_FOUND]` (approve and reject), before the document's method runs:
  `c1_manager_a_approve_branch_b_cash_move_refused_by_the_inbox`, `c1_manager_a_reject_branch_b_cash_move_refused_by_the_inbox`,
  `c1_manager_a_approve_cash_move_without_branch_refused_by_the_inbox`, `c1_manager_a_reject_cash_move_without_branch_refused_by_the_inbox`,
  `c1_http_manager_a_approve_branch_b_cash_move_refused_by_the_inbox` (HTTP 403), `c1_http_manager_a_reject_cash_move_without_branch_refused_by_the_inbox`;
  the branch B refund is refused (no read permission on the doctype): `c1_manager_a_approve_branch_b_refund_refused`, `c1_http_manager_a_approve_branch_b_refund_refused`;
- nothing changed or logged: `c1_branch_b_cash_move_unchanged`, `c1_cash_move_without_branch_unchanged`, `c1_branch_b_refund_unchanged`,
  `c1_no_inbox_decision_logged_for_branch_b`, `c1_http_branch_b_items_unchanged`;
- positive controls: the owner lists all three (`c1_owner_lists_every_cash_move_positive_control`, `c1_owner_lists_the_branch_b_refund_positive_control`);
  manager A's own branch A cash move IS listed with its branch (`c1_manager_a_inbox_lists_his_own_branch_cash_move_positive_control`, HTTP too)
  and his decide on it passes the inbox and reaches the cash move's own method (refused there by the document's own rule, `[REASON_REQUIRED]`
  of the cash move, nothing changed): `c1_manager_a_own_branch_cash_move_reaches_the_documents_own_method_positive_control`,
  `c1_http_..._positive_control`, `c1_own_branch_cash_move_unchanged_after_the_documents_refusal`.

Why: `frappe.get_list` / `frappe.has_permission` as the manager apply `branch.q_cash_move` (POS Profile in his profiles; a NULL profile is
never "in" the list) and the has_permission hook; the refund doctype gives his role no read at all. The ToDo case (isolation by
allocated_to) was already covered by the F29 test (`granted_manager_refused_another_managers_item`).
Fixed: nothing (no change needed). Limit: sources NOT installed on this base (expenses, cheques, discounts, stocktake, transfers, purchase
orders, advances) rely the same way on their own doctype's rules; run this test again with each feature merged (see Not tested).

## Claim 2: an Ask approval creates a Grant rule for a branch the person does not work in — **PROVEN and fixed**

Before the fix (run 49162452595) the owner's approve of manager A's Ask for branch B created a **Grant rule for branch B**
(`c2_no_grant_rule_for_a_branch_he_does_not_work_in` FAIL: `[{'branch': 'TEST-WH-BR5 - TPG', 'decision': 'Grant'}, ...]`).
After the fix: `c2_ask_for_a_branch_he_does_not_work_in_not_approved` (`[NOT_HIS_BRANCH]`), `c2_no_grant_rule_for_a_branch_he_does_not_work_in`,
`c2_the_refused_ask_stays_open_for_the_owner`, `c2_ask_for_a_branch_he_does_not_work_in_can_still_be_rejected`; controls:
`c2_asks_listed_for_the_owner_positive_control`, `c2_ask_for_his_own_branch_approved_positive_control` (Grant for branch A today),
`c2_chain_wide_person_ask_for_any_branch_approved_control` (an Accounts User is chain-wide: approved for branch B as before).

Fix (commit cab583c, `approvals._decide_ask`): when the person is branch-restricted (`branch.is_restricted`) and the asked branch is not one
of his branches (`branch.user_branches`: the warehouses of his POS Profiles), the approval is refused `NOT_HIS_BRANCH`; the request stays open
so the owner can reject it. **Visible to Michael**: approving such a request from the inbox now shows that message instead of granting.
A PARIS Branch Authority (cross-branch authority) is not counted here.
Old test changed (commit 86c3878, D-072): `f29_runtime_attacks.py` now lists its manager on a TEST POS Profile of branch A before his
requests, because he was on no profile (worked in no branch); no check removed or loosened, expected values unchanged.

## Claim 3: double tap creates two Permission Rules or two answered events — **PROVEN (permission requests) and fixed; DISPROVEN for a real document source (refund)**

Two owner HTTP sessions, same call, same instant (barrier), 3 rounds for approve:
- before the fix: `c3_double_tap_approve_one_grant_rule_one_answered_event` FAIL `[('PAL-000092', [200, 200], 2, 2), ...]` (both taps
  accepted, **2 Grant rules, 2 answered events** each round); `c3_double_tap_reject_one_answered_event` FAIL `[200, 200] answered=2`.
- after the fix: one 200 and one 417 `[ALREADY_ANSWERED]` each round, 1 rule, 1 answered event (`c3_double_tap_approve_one_grant_rule_one_answered_event`,
  `c3_double_tap_reject_one_answered_event`); controls `c3_double_tap_approve_the_grant_works_positive_control`, `c3_double_tap_reject_leaves_no_rule`.
- a real refund (PARIS Return Approval, owner approves twice at once): one decision and one inbox log row **already before the fix**
  (`c3_double_tap_on_a_real_refund_one_decision_one_inbox_log` PASS in 49162452595: `[200, 417]`, the refund's own locking read refused the
  second with `already Approved`), and after it (`[417, 200]`, the inbox's own lock answers `NOT_WAITING`).

Fix (commit cab583c): `_decide_ask` locks the request rows (`select ... for update`, in key order) and reads their answers again with a
locking read (latest committed rows, not the request's snapshot); `decide` re-reads a document item with a locking read
(`frappe.db.get_value(..., for_update=True)`) so the second tap waits and then finds it no longer waiting, whatever the document's own
method does.

## Claim 4: a name with trailing spaces matches the real document while the audit log records another reference — **PROVEN and fixed**

Before the fix (run 49162452595, owner, fake ToDo source and a real refund over HTTP): `'X '` and `'x'` (other letter case) decided the
real item and the audit row recorded `'ig2vu5ljcb '` / `'IG285K9VQU'` (`c4_name_with_trailing_space_refused`, `c4_item_unchanged_after_the_trailing_space_name`,
`c4_no_decision_logged_under_a_padded_reference`, `c4_name_in_another_letter_case_refused`, `c4_item_unchanged_after_the_other_case_name`,
`c4_no_decision_logged_under_another_case_reference` FAIL; over HTTP `c4_http_padded_refund_name_refused` FAIL: the refund `PRA-00071` was
approved and logged as `'PRA-00071 '`).
After the fix: all PASS: refused `[BAD_PAYLOAD] Unknown item.`, item unchanged, no row under another reference; controls
`c4_exact_name_decided_positive_control`, `c4_exact_name_logged_as_stored_positive_control`, `c4_http_exact_refund_name_decided_positive_control`,
`c4_name_with_leading_space_never_decided`.

Fix (commit cab583c, `decide`): a name with surrounding spaces is refused; a document item is decided only when its stored name equals the
name asked for exactly (the locking read above returns the stored name); a permission request likewise.

## Note 3 of Gemini ("docs/features/F29.md missing")
DISPROVEN by Claude before this task (the review pack held only apps and tests); the file exists on the branch.

## Not tested
- Claim 1 for the sources not installed on this base (expenses, cheques, discounts, stocktake, transfer suggestions, purchase-order drafts,
  advances): their branch isolation is their own doctype's rules. In particular the purchase-order source uses ERPNext's Purchase Order,
  which has no PARIS branch query condition here; if a delegated manager's roles could read Purchase Orders, the inbox would show him every
  branch's drafts. Run `f29g_runtime_attacks.py` again with each feature merged.
- A cash move approved for real through the inbox (needs an open POS shift); here it is refused by the document's own rule after the inbox let it through.
- More than two simultaneous taps; a deadlock between answers to two DIFFERENT requests at the same instant (gap locks of the locking read;
  the worst case is a deadlock error and a retry, nothing double).
- Administrator over HTTP; the inbox page in a browser.
