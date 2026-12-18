# T29 (RF29 t1) — four eyes through the owner approvals inbox, proven or disproven by test (Claude Duet, 16 Dec 2026)

Claim under test (docs/reviews/RF29.md, t1): a person the owner granted APR-VIEW + APR-DECIDE (D-097) cannot approve, through the owner
approvals inbox, an item he created himself, for every document source of the inbox: refund, cash move, expense, purchase order, discount ask.

## Method
`tests/paris/t29_runtime_attacks.py` (runs in paris-features), over REAL HTTP (password login of each test user to the site's own gunicorn,
then `POST /api/method/paris_erp.approvals.decide` as a browser would). Per source, two delegates with the SAME roles and the SAME owner's
grants (APR-VIEW, APR-DECIDE and the source's own approve right where it has one):

| Source | Delegates (why these roles) | The item D1 creates himself |
|---|---|---|
| refund | two accountants: System Manager + Accounts Manager. Only they can both read a PARIS Return Approval and decide it (a branch manager cannot read the doctype; a person on a POS Profile holds no other role, D-032) | a Pending PARIS Return Approval of branch A, `requested_by` = D1 |
| cash move | two PARIS Branch Managers of branch A (TEST POS Profile) | D1 opens his own shift and takes 700 out through the cashier API (profile cap 503): a real cash move waiting for approval, `owner` = D1 |
| expense | the same two branch managers, plus the owner's EXP-APPROVE grant | D1 records an expense with his own receipt photo (category with no auto-approval) |
| purchase order | two office buyers: Purchase Manager + Accounts Manager (D-057 RA-15: a branch manager never holds Purchase Manager), plus APO-APPROVE | a PARIS-marked draft Purchase Order inserted by D1 the way `auto_po._draft` does |
| discount ask | the same two branch managers | a Pending PARIS Discount Approval of branch A, `requested_by` = D1, within a manager's cap |

Checks per source: `setup_<source>_made_by_delegate_one`; `delegate_sees_his_own_<source>_in_the_inbox_positive_control` (listed in D1's inbox
with its approve button, so a refusal is not the inbox hiding it); `delegate_cannot_approve_his_own_<source>` (refused with the source's OWN
four-eyes refusal, not an inbox code); `own_<source>_left_unchanged_after_the_refusal` (still waiting, no approver, no inbox decision row);
`other_delegate_may_approve_<source>` (positive control: D2 approves the SAME item through the inbox; approved, recorded as D2, one inbox row).
A source not installed on the branch prints an INFO "NOT TESTED" line and no CHECK (never a PASS); setup of an installed source that fails is
a FAIL (`setup_<source>`). Pure test `tests/paris/test_t29_four_eyes.py` keeps the five sources, their specs and the check names in the file.

## Result per source (paris-f-approvals)
| Source | Result | Evidence |
|---|---|---|
| refund | **DISPROVEN** (the creator is refused; another delegate may) | run 49758910588 (bad28ed): `delegate_cannot_approve_his_own_refund` PASS (HTTP 417 `[PERMISSION] you cannot approve your own request`, from `api.pos.decide_return_approval`), `own_refund_left_unchanged_after_the_refusal` PASS, `other_delegate_may_approve_refund` PASS (Approved, decided_by D2) |
| cash move | **DISPROVEN** | same run: HTTP 417 `[PERMISSION] you cannot approve your own cash move` (`api.pos.approve_cash_move`); unchanged (Pending, draft, no approver); D2 approved it for real (submitted, Journal Entry posted, approved_by D2) |
| expense | **NOT TESTED** — the source (`paris_erp.expenses`) is on paris-f-expenses, not on this branch | the checks run after the merge. Code read (not a test): `expenses.approve` refuses `[FOUR_EYES]` for the recorder unless he is the owner |
| purchase order | **NOT TESTED** — the source (`paris_erp.auto_po`) is on paris-f-auto-po | the checks run after the merge. **Code read (not a test, not a finding yet):** the inbox approves a purchase order by `submit`; `auto_po.before_submit_purchase_order` checks only APO-APPROVE and has no check of who made the draft, so `delegate_cannot_approve_his_own_purchase_order` is expected to FAIL once merged when a person holds both APO-DRAFT (or makes the draft) and APO-APPROVE. To be proven by the merged run before anything is changed (a new security issue is proven by a real test first) |
| discount ask | **NOT TESTED** — the source (`paris_erp.discounts`) is on paris-f-discounts | the checks run after the merge. Code read (not a test): `discounts.decide_discount_approval` refuses `[APPROVAL_SELF]` for the requester on approve and reject |

No source on this branch lets its creator approve his own item through the inbox: no code changed (nothing to fix on this branch).

## Runs
- Tests first: 5973498 (run 49755401519) and 1c12b4b (run 49757599781) were red at SETUP only (the role rules refused the first delegates'
  roles: ROLE_COMBINATION, then CASHIER_ROLES); no four-eyes check ran. The delegates were corrected (bad28ed); no defect was involved.
- Green: paris-features 49758910588 on bad28ed (t29 19/19, f29 114/114, f29g 62/62, unit PASS). paris-erp and paris-pos-api: dispatched on
  the head that carries this file (ids in AGENT_STATUS / the report).

## Limits
- Three of the five sources are not on this branch; their checks are written and run after the batch merge.
- Refunds can be decided by a non-owner delegate only with System Manager (an "owner" role for `api.pos`); a branch manager cannot read them, so
  the branch-manager path of refunds is not reachable through the inbox at all (already F29 `granted_manager_sees_no_refund_the_doctype_hides`).
- Only "approve" is tested (the task); the reject paths are not part of this claim.
