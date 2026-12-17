# X28 — campaign code discount dropped by F37's plan (merge defect, money)

Branch `paris-integ-x28` (from `paris-integ` 07506a9). Not merged into paris-integ by this worker.

## Defect (PROVEN)
In `api/pos.py::_build_and_submit` on the merged branch, F37's discount plan (`discounts.evaluate` -> `discount_logic.plan`) was computed from
`data["discount_percentage"]` (0 for a code sale) BEFORE the F28 campaign-code block set `inv_disc = camp["percent"]`. Since F37 the invoice no
longer uses ERPNext's `additional_discount_percentage` (the plan folds the invoice discount into each line's net price), so `inv_disc` was read by
nothing that changes money: a valid campaign code was accepted, its use was recorded, and **no discount was given**.

Proof: paris-features 49825992268 and 49840846835 on paris-integ, and the tests-first run 49848643767 on this branch:
`[CREDIT_LIMIT] customer TEST F28 C2 ...: no credit limit (limit 0, would owe 110)` for a 100 sale with a valid 10 % code paid 90 (the customer was
charged 100; the 10 left unpaid went to credit). Two more effects of the same defect, found while writing the tests:
- a typed invoice discount **amount** plus a code was not refused (the code's check only looked at the typed %), so the code "accepted" and the
  amount was given (x28_typed_amount_plus_code_refused, red);
- the redemption row recorded `invoice.discount_amount`, which is always 0 since F37 (x28_code_redemption_records_the_given_discount, red).

## Fix (apps/paris_erp only)
- `api/pos.py`: for a sale with `campaign_code`, the customer is resolved and the code is checked (`campaigns.check_code_for_sale`) BEFORE the plan.
  The code's floor check gets each line's net price after the line discounts only (`discount_logic.plan(plan_in)`). A typed invoice % OR amount
  refuses the code (`CODE_WITH_OTHER_DISCOUNT`). The plan then runs on `dict(data, discount_percentage=<code %>, discount_amount=0)`, so the code's
  percent reaches the invoice and passes **the same caps, price floor, D-097 give rule and approval (PIN / request) as a typed invoice discount of the
  same percent**. Sales without a code keep the old order (customer resolved after the stock check).
- `campaigns.record_use(..., amount=None)`: the cashier API passes the plan's invoice discount; the redemption row and the audit log record it.

## Checks (tests/paris/f28_runtime_attacks.py, suite paris_f28; pure tests/paris/test_x28_campaign_code_plan.py)
Red = run 49848643767 (tests only, 19bff1c). Green = run 49858423098 (fix, ff2c6ef).

| check | red | green |
|---|---|---|
| code_gives_the_approved_discount (changed, D-072 reason in the test) | FAIL | PASS |
| code_use_recorded / code_second_use_by_same_customer_refused / code_total_limit_refused / redemption_row_locked / report_reached_vs_bought (old, unchanged) | FAIL (follow-on) | PASS |
| x28_fixture_recipients | PASS | PASS |
| (a) x28_code_percent_reaches_the_invoice | FAIL | PASS |
| (a) x28_code_redemption_records_the_given_discount | FAIL | PASS |
| (a) x28_code_short_payment_owes_the_discounted_rest | FAIL | PASS |
| (b) x28_manual_percent_above_cashier_cap_refused_control | PASS | PASS |
| (b) x28_code_above_cashier_cap_takes_the_stricter_path | FAIL | PASS |
| (b) x28_code_above_cap_reason_text_does_not_lift_it | FAIL | PASS |
| (b) x28_code_above_cap_never_used_up_by_a_refusal | PASS | PASS |
| (b) x28_code_above_cap_with_manager_pin_applied_positive | FAIL | PASS |
| (b) x28_code_within_cap_no_approval_positive | FAIL | PASS |
| x28_code_offline_refused | PASS | PASS |
| (c) x28_typed_percent_plus_code_refused | PASS | PASS |
| (c) x28_typed_amount_plus_code_refused | FAIL | PASS |
| (c) x28_line_discount_plus_code_capped_by_the_plan | FAIL | PASS |
| (c) x28_line_discount_plus_code_within_the_plan_positive | FAIL | PASS |
| (d) x28_unknown_code_no_discount_no_leak | PASS | PASS |
| (d) x28_other_branch_campaign_code_no_discount_no_leak | PASS | PASS |
| (d) x28_expired_code_no_discount_no_leak | PASS | PASS |
| (d) x28_other_branch_campaign_control_its_recipient_gets_it | FAIL | PASS |
| pure test_x28_campaign_code_plan.py (4 tests) | 4 FAIL (local, before the fix; commit fb27966) | 4 PASS (unit job) |

`code_gives_the_approved_discount` changed (D-072 reason recorded in the test): its second condition `additional_discount_percentage == 10` can
never hold after F37 (F37's own check `invoice_discount_is_no_erpnext_document_discount` asserts it is 0); it now proves the same in F37's form
(grand total 90, outstanding 0, line share 10, line rate 90), and a refused sale no longer crashes the script (the crash had hidden every later check).

Whole suite on the fix head: f28 115/115 PASS, f37 + f37b 207/207 PASS, 0 tracebacks; unit PASS; paris-erp 49858427814 success (the only FAIL
lines are the NEGCTL negative controls); paris-pos-api 49858433953 success (132 PASS, 0 FAIL).

## Other checks that differed from the base run (not caused by X28)
- `paris_f14 generate_writes_no_gl_stock_payment_journal_or_message` failed once (49858423098 attempt 1): one more PARIS WhatsApp Message
  appeared during the pack generation (222 -> 223), queued by a scheduled job running in the background (e.g. the emergency-access tick,
  every 5 minutes). It passed on the rerun (attempt 2) and in 49879366100. f14 does not call the cashier API or campaigns.
- `paris_f37b bo_floor_refusal_shows_no_cost` failed in 3 of 4 runs on this branch (it passed in every paris-integ run seen). Proven in run
  49879366100 with a diagnostic detail: the "95" the check looks for was inside Frappe's random error id
  (`"__frappe_exc_id":"84e798a2a5a857685995e1bb..."`), a 56-character hex string that contains "95" in about one run in five. The test now
  removes that id before searching (D-072 reason in the test); the message text is still searched for the cost, so the check is not weakened.

## Owner decision D-122 (16 Dec 2026 18:43 Cairo, option A) — rework on this branch
Michael decided the open question: a valid campaign code gives the owner-approved campaign percent at the till **even above the cashier's own
cap** (F37). Kept, all server-side: only a customer the campaign reached, within its dates and limits, never with another invoice discount, never
below the price floor, never offline, the sale logged with the campaign (redemption row + `campaign_code_used`). Any OTHER discount on the same
sale keeps every F37 cap.

What changed (apps/paris_erp only, commit 921a8ca):
- `discount_logic.capped_part(lines, p, campaign_pct)` (pure): with a code, the caps measure the sale WITHOUT the code's percent (the line
  discounts only, exactly as without a code); without a code, the whole plan.
- `discounts.evaluate(..., campaign_pct=0)`: the seller's caps, the cashier caps (D-029 #1 reason rule and the exceptional-discount log) and the
  approving manager's own caps (`_approver_check`, PIN and request) measure `capped_part`; the price floor is still checked on the whole plan
  (the code's percent included). It refuses (BAD_PAYLOAD) a data whose invoice discount is not exactly the code's percent, so nothing else can
  ride on the exemption. DISC-GIVE Block / Ask still apply to a code sale (not changed: see the open questions).
- `api/pos.py` passes `campaign_pct=camp["percent"]` (0 without a code). The F28 floor check (`CODE_BELOW_FLOOR`, before the plan) is unchanged.
- No change to the approval REQUEST path, the campaign checks or the redemption record.

Checks (suite paris_f28; pure tests/paris/test_x28_campaign_code_plan.py). Red = paris-features 49936848002 (tests only, f1dea5a).
Green = paris-features 49944939121, paris-erp 49944942170, paris-pos-api 49944945555 (code, 921a8ca).

| check | red | green |
|---|---|---|
| x28_code_above_cashier_cap_accepted_by_owner_campaign (new, replaces x28_code_above_cashier_cap_takes_the_stricter_path) | FAIL (DISCOUNT_OVER_LIMIT: invoice discount 20 % above the 15 % limit) | PASS (grand 80, outstanding 0, no approval, redemption XB 20) |
| x28_code_plus_extra_line_discount_above_cap_needs_approval (new) | FAIL (refused, but the message also measured the code's 20 %) | PASS (refused for the 16 % line discount only; a reason text does not lift it) |
| x28_code_plus_extra_line_discount_with_manager_pin_positive (new, replaces x28_code_above_cap_with_manager_pin_applied_positive) | FAIL (APPROVER_CAP: total 32.8 % above the manager's 25 %) | PASS (grand 67.2, approved by the manager, redemption 16.8) |
| x28_code_plus_line_discount_within_cap_not_blocked_by_the_code (new) | FAIL (DISCOUNT_OVER_LIMIT) | PASS (10 % line + 20 % code = 28 %, grand 72, no approval) |
| x28_code_below_price_floor_refused (new) | PASS | PASS (CODE_BELOW_FLOOR, no invoice, the code not used up, no cost in the message) |
| x28_code_below_floor_manager_pin_does_not_lift_it (new) | PASS | PASS |
| x28_floor_item_without_code_sells_positive (new control) | PASS | PASS |
| x28_code_above_cap_never_used_up_by_a_refusal (fixture changed: the refused code + 16 % line sales) | PASS | PASS |
| x28_line_discount_plus_code_capped_by_the_plan (fixture changed: 16 % line + 10 % code) | PASS | PASS |
| x28_code_above_cap_reason_text_does_not_lift_it (removed: a code no longer needs a reason; the reason-text attack now sits in x28_code_plus_extra_line_discount_above_cap_needs_approval) | - | - |
| every other x28_* check (manual % control, offline, typed % / amount + code, unknown / other branch / expired, within-cap, short payment, redemption amount) | PASS | PASS |
| pure test_d122_* (6 new; 5 red: `capped_part` / `campaign_pct` missing, the floor guard passed) | 5 FAIL (unit job of 49936848002) | PASS (unit job of 49944939121) |

D-072 reasons are written in the test: the replaced / changed checks encoded the stricter path X28 kept while the owner had not decided; D-122
decided it. Nothing else was weakened: each refusal keeps a positive control.

Whole suite on 921a8ca: f28 119/119 PASS, f37 136/136 + f37b 71/71 PASS, 0 tracebacks in those suites; unit PASS. FAIL set of paris-features =
h2 x5 (+ suite line) and t29 setup_purchase_order (+ suite line), exactly the base FAILs of 49840846835 minus f28 script_completed (fixed by X28);
no check that PASSed in the base run fails. paris-erp: the same 113 check lines as the base head 1262ee4 (49889890202; the 3 FAIL lines are the
feature-off negative controls). paris-pos-api: 132 PASS, 0 FAIL.

## Open questions for Michael (NOT decided here)
- A seller whom the owner set to DISC-GIVE **Ask** (every discount needs an approval) or **Block** (no discount at all): does a campaign code still
  need the approval / stay refused for him? Kept as before D-122: yes (Ask needs a manager's approval, Block refuses), because D-122 speaks of the
  cap, not of these per-person rules.
- Observation (no change made): a code works for any customer the campaign reached, at any branch's till (codes are per customer, not per till).

## Left / not tested
- The approval REQUEST path is not code-aware: a code sale whose extra line discount is above the cap can be approved by the manager's PIN
  (tested); a request made without the code has another fingerprint (the plan's invoice discount = the code's %), so its use is refused
  (APPROVAL_MISMATCH, fails safe). Making the request carry the code needs the customer at request time. Not tested with a request.
- The F28 floor check refuses a code below the floor outright (CODE_BELOW_FLOOR); there is no owner-approval path for a code below the floor (the
  owner would have to sell without the code). D-122 says "an approval is still needed there": refusing is the stricter reading.
- The cashier screen (paris_pos.js) still has no code field (unchanged).
- Concurrency of two tills on the last use of a code was already F28's (locking reads); the order change keeps the lock in the same transaction
  (taken earlier now, before the plan). Not re-tested with two sessions here.
