# T23 — F23 size-split approval WITH D-075 installed, end to end (paris-integ, Claude round 3)

Branch `paris-integ-t23` (from `paris-integ` at d3c5f5a). Worker: Claude Duet, 16 Dec 2026. Fake data only.

## The gap
On the merged site D-075 (`stock_transfer.make_draft_transfer`) is installed. The F23 runtime test only checked the refusal `[SZC_SOURCE]`
for a receipt landed in a central warehouse (not a branch). The approval that really makes D-075 drafts (a receipt landed in a BRANCH) had no
real-site test.

## What was added
`tests/paris/f23_runtime_attacks.py`: a `t23(...)` block run at the very end of the script (after the D-036 block), so no earlier check sees
its data. Nothing above it was changed (only `import threading`, a docstring paragraph and a one-line pointer comment were added; D-072).
Fixtures follow the merged site's rules: the existing F23 branches W1 / W2 / W3 (warehouses of enabled POS Profiles), D-075 keepers
(`PARIS Stock Keeper` rows: W1 sends, W2 receives), a W3 keeper holding the owner's `PARIS Stock Chain Grant` (D-075 part 2), and a Purchase
Receipt of S / M / L of the F23 model landed in W1. On CI no owner is designated, so the owner is Administrator (D-033).

## Each check, what it proves, before / after
Before = run 49908504807 on 9d8da08 (tests first, no code change). After = run 49918289531 on 3847adc (the fix).

| Check | Proves | Before | After |
|---|---|---|---|
| t23_d075_installed_on_this_site | the merged site has D-075 `make_draft_transfer` | PASS | PASS |
| t23_split_of_a_branch_receipt_leaves_the_branch_in_several_sizes | the plan of a branch receipt: every transfer from W1, `source_is_branch` true, no SZC_SOURCE_NOT_BRANCH note, 3 sizes (S, M, L), approval available | PASS | PASS |
| t23_split_keeps_the_receipt_branch_share | W1's own share stays in W1; the planned transfers are exactly the other branches' allocations | PASS | PASS |
| t23_other_branch_manager_refused | W2's manager cannot approve ([NOT_ALLOWED]) | PASS | PASS |
| t23_other_branch_manager_made_nothing | ... and no Stock Entry, draft, approval row or stock change | PASS | PASS |
| t23_other_branch_manager_with_owner_grant_still_refused | even with the owner's SZC-APPROVE Grant, a branch-scoped manager is refused (chain only) | PASS | PASS |
| t23_receipt_branch_manager_refused_chain_only | W1's own manager is refused too (the approval is chain-wide by D-085 design) | PASS | PASS |
| t23_keeper_of_the_receipt_branch_refused | W1's keeper is refused | PASS | PASS |
| t23_refusals_made_nothing | nothing made by those refusals | PASS | PASS |
| t23_plan_changed_positive_control | the plan really changed (W2 excluded after the owner looked): the hash moved | PASS | PASS |
| t23_stale_plan_hash_refused | approving the hash of the plan as shown, after it changed: [SZC_STALE] | PASS | PASS |
| t23_stale_plan_hash_made_nothing | nothing made | PASS | PASS |
| t23_forged_plan_hash_refused | a well-formed but forged hash: [SZC_STALE] | PASS | PASS |
| t23_forged_plan_hash_made_nothing | nothing made | PASS | PASS |
| t23_same_plan_same_hash_again | the restored settings give the same plan and hash (determinism; the owner's approval below uses the hash he saw) | PASS | PASS |
| t23_owner_approval_makes_one_draft_per_branch | positive control of every refusal: the owner's approval makes one D-075 draft per target branch | PASS | PASS |
| t23_drafts_have_the_planned_items_qtys_source_target | the drafts' rows are exactly the plan's (item, W1, target, qty); docstatus 0, Material Transfer, W1 to a branch | PASS | PASS |
| t23_drafts_carry_each_size_share_of_the_plan | per size and target branch the drafts carry the plan's allocation (S 4, M 2, L 5 to W2 on CI) | PASS | PASS |
| t23_approval_logged_once | one `size_split_approved` audit row | PASS | PASS |
| t23_no_cost_or_price_in_the_approval | the answer has no cost / price / value key (D-095 (2)) | PASS | PASS |
| t23_drafts_not_pending_before_submit | the drafts carry no receipt status before the submit | PASS | PASS |
| t23_nothing_moves_before_the_sender_submits | Bin of every item in W1 / W2 / W3 and the Stock Ledger row count unchanged after the approval | PASS | PASS |
| t23_second_approval_same_hash_refused | approving again with the same hash: [SZC_DONE] | PASS | PASS |
| t23_second_approval_fresh_hash_refused | approving again with a fresh hash: [SZC_DONE] | PASS | PASS |
| t23_second_approval_made_no_second_set | still one set of drafts, one audit row | PASS | PASS |
| t23_receiving_keeper_cannot_submit | the receiving (W2) keeper cannot submit the draft (D-075) | PASS | PASS |
| t23_receipt_branch_manager_cannot_submit | W1's manager cannot submit it (branch staff make no Stock Entry) | PASS | PASS |
| t23_refused_submits_moved_nothing | still docstatus 0, no stock moved | PASS | PASS |
| t23_sending_keeper_submits_and_receipt_is_pending | positive control: W1's keeper submits; receipt status Pending | PASS | PASS |
| t23_stock_moves_as_planned_after_the_submit | Bin of W1 down and of the target up by exactly the plan; 2 ledger rows per draft row | PASS | PASS |
| t23_receiving_branch_confirms | W2's manager confirms receipt (D-075 confirm_receipt): Received | PASS | PASS |
| t23_approval_after_the_submit_still_refused | after the submit: [SZC_DONE] | PASS | PASS |
| t23_no_new_drafts_after_the_submit | still one set of drafts | PASS | PASS |
| **t23_two_approvals_at_once_make_one_set** | two approvals of one new branch receipt at the same moment (two database connections, threading.Barrier, each having read before the race as a request does): exactly one set of drafts and one audit row | **FAIL** (`[('ok', 1), ('ok', 1)] drafts 2 approvals 2`) | PASS |
| t23_concurrent_loser_refused_cleanly | (new after the red run) the loser gets the clean [SZC_DONE], not a 500 | not in that run | PASS |
| t23_chain_grant_holder_approval_makes_the_drafts | an allowed approver other than the owner (the chain-wide stock grant holder) makes the drafts as planned | PASS | PASS |
| t23_holder_cannot_submit_another_branch_transfer | that holder still cannot submit the W1 draft (D-075 part 2 is read-only) | PASS | PASS |

Fix run 49918289531: f23 139 checks, 0 failed, 0 tracebacks (all 37 t23 checks PASS; the race now ends `[('ok', 1), ('refused',
'[SZC_DONE] ...')] drafts 1 approvals 1`). Its FAIL set is identical to the base run's (49840846835 on 07506a9, the last paris-integ run whose
runtime started; 49897027406 on d3c5f5a stopped at the Docker Hub pull): f28 script_completed, h2 (5 checks), t29 setup_purchase_order and
their three suite lines. No CHECK that passed in the base fails here (differences are only per-run names and f32's time-of-day check).

## Defect proven and fixed
**Double approval under concurrency (money/stock integrity).** `size_curve.approve_split` locks the Purchase Receipt row (`select ... for
update`) and then checked "approved already?" with `frappe.db.exists("PARIS Audit Log", ...)`, a plain (consistent) read. Frappe sets no
isolation level, so MariaDB's REPEATABLE READ applies: the second request waits for the lock, but its plain read still answers from the
snapshot it took before the wait and does not see the approval the first request has just committed. Result on the real site: two
`size_split_approved` rows and two full sets of D-075 drafts for one receipt (each draft, if submitted by the keeper, moves the stock again).
Fix (`apps/paris_erp/paris_erp/size_curve.py`, `_approved_already`): the check is a locking read (`select ... for update` on the audit log by
`reference_name`, which is indexed), which reads the latest committed row; on MariaDB 11.6+ with snapshot isolation the same read fails as a
conflict (Frappe raises `QueryDeadlockError`), which is refused as `[SZC_DONE]` too. No check was weakened.

## Not tested / left
- Real HTTP: the F23 runtime file runs in `bench console` (as before); the approval route itself (`/api/method/...approve_split`, POST only)
  is not called over HTTP here. The POST-only rule is checked by `approve_is_post_only` (unchanged).
- The lock footprint of the locking read: it takes next-key locks on the audit log's `reference_name` index around the receipt's name for the
  approval's few seconds; another audit row whose reference name falls in that gap waits until the approval commits. Not load-tested.
- Free stock for the approval (`SZC_STOCK`) counts the Bin only, not other open D-075 drafts leaving the same branch (F18 counts them). Two
  approvals of different receipts could plan the same pieces; the keeper's submit then fails on negative stock (nothing corrupts). Not tested.
- Only one target branch received a share on CI (W3 had no demand for the category); a split to two target branches at once is covered by
  the pure tests only.
- The receiving branch's confirmation with a difference, and a cancel of a submitted split transfer, are D-075's own tests (not repeated).

## Open questions for the owner (not decided here)
1. The task text speaks of "that branch's allowed approver". On the site, approving a split is chain-wide only (D-085): the owner, or a person
   he allows for every branch (a chain-wide stock grant holder, or, by the code, a person who is not branch-scoped and holds his SZC-APPROVE Grant; not run here). The receipt branch's own
   manager is refused even with the owner's Grant (checked). Should a branch manager ever approve the split of a receipt landed in HIS branch?
2. Should the approval refuse (or warn) when other open D-075 drafts already take the same pieces out of the branch (see "Not tested")?
