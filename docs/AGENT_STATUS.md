# Agent status — F21 customer deposits and reservations (branch paris-f-deposits)

## Done
- PARIS Deposit / PARIS Deposit Item, `deposits.py`, `deposit_logic.py`, `reservations.py` (shared with F27, see docs/features/F21.md).
- Deposit = ERPNext customer advance Payment Entry into the shift's cash; pickup = one desk Sales Invoice with the deposit and the rest
  allocated as advances (native reconciliation, applied once); cancel = refund Payment Entry from an open shift of the branch + kept part
  Journal Entry to the owner's income account, by the owner's refund rule.
- Reservation checked with locks; counter sales refused on reserved pieces; release by own branch or owner only.
- Owner-only refund rule settings (step-up, reason, logged); D-097 actions DEP-*; D-036 route guard; DocShare / Version guards; phone hidden
  and read via contact() with a log; daily overdue alerts and customer reminder queued Pending.
- Tests: 59 pure tests; paris-features runtime 114 checks green (run 49012636632).

## Left (owner decisions)
- The refund rule (Full refund default / keep a percentage / no refund) and the kept-deposits income account.
- Whether large refunds need a manager approval or count against the shift cash-out limit (D-025 #5).

## Not tested
- The desk screens (dialogs, buttons, list view) in a browser; the scheduler actually firing at 08:05 (run_overdue is tested directly).
- Merge with F27 (paris-f-online-orders): the reservation count is shared by design; guards to be unified at merge.
