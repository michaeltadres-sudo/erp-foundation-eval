# AGENT STATUS (branch paris-f-cash-handover)

## F25 CASH HANDOVER FROM BRANCHES TO THE MAIN TREASURY (D-085), built by Claude Duet from paris-audit d51a473

Done
- Tests first: `tests/paris/test_handover_logic.py` and `tests/paris/f25_runtime_attacks.py` (red commit 534eb09), then the code (6a992cc).
- `handover_logic.py` (pure), `cash_handover.py` (send / confirm / reject / cancel / my_list / pending_list / options, morning alert, guards,
  route guard), doctype `PARIS Cash Handover` (not submittable, track_changes 0, read-only fields, written only by the module), PARIS
  Settings fields `handover_treasury_account`, `handover_owner_account`, `handover_transit_account`, `handover_late_hours` (permlevel 1,
  owner only through `limits.HANDOVER_OWNER_FIELDS`, reason, logged; default 24 h at install), desk page `paris-cash-handover` (Arabic, RTL),
  hooks (appended, never replacing other features' hooks), blind MONEY_DOCTYPES.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from paris-f-cheques; actions HO-VIEW, HO-SEND, HO-RECEIVE,
  HO-CANCEL.
- `docs/features/F25.md`.
- CI paris-features green on 55429ba (run 48979990720): f25_runtime_attacks 110 checks, 0 failed, 0 tracebacks; unit PASS
  (147 pure tests). The first run (48979042461, 6a992cc) had one failed check, fixed in the test as below.
- One change to my own new runtime test before it was ever green (D-072): `receiver_confirm_attempt_logged` sets `frappe.flags.in_test` and
  flushes the deferred audit row by hand, as F10 does (in bench console there is no request, so `audit_log.defer` hands the row to a worker).
  The code was right; no check loosened.

Left
- Owner decision: where a confirmed difference (shortage / excess) is booked; today the ledger posts only what arrived and the shortage stays in
  the branch cash account (tied to the accountant's opinion D-014, pending).
- Owner setup before use: the three accounts in PARIS Settings (main treasury, owner cash, cash in transit).
- Independent review (D-085 asks one per feature).

Not tested
- The desk page in a browser (static check only: method names, RTL).
- The 09:00 scheduler job itself (run_alerts is tested directly).
- Real HTTP requests through before_request / after_auth (the route guard is tested by calling refuse_request).
- Concurrent double confirmation from two sessions (guarded by a row lock; tested sequentially only).
