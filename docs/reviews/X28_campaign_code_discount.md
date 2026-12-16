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

## Open question for Michael (NOT decided here)
Does a campaign code count against the cashier's discount cap? (asked 16 Dec.) Until he answers, the stricter path stays: a code above the
cashier's cap is refused like a typed discount of the same percent and needs a manager's PIN (or an approved request); a code within the cap needs
nothing. If he says codes are outside the cap, the change is one place (the plan's caps for the code's share), and x28_code_above_cashier_cap_* would
be rewritten with a D-072 reason.

Also for him (observation, no change made): a code works for any customer the campaign reached, at any branch's till (a campaign segmented on
branch B reaches B's customers; such a customer can use the code at branch A). Codes are per customer, not per till, as F28 was specified.

## Left / not tested
- The approval REQUEST path is not code-aware: `request_discount_approval` with `campaign_code` and no typed % answers NO_APPROVAL_NEEDED, and the
  submit is then refused (fails safe). A cashier can request the same % typed by hand and submit with the code (the fingerprints match). The PIN path
  is tested. Making the request carry the code needs the customer at request time.
- The cashier screen (paris_pos.js) still has no code field (unchanged).
- Concurrency of two tills on the last use of a code was already F28's (locking reads); the order change keeps the lock in the same transaction
  (taken earlier now, before the plan). Not re-tested with two sessions here.
