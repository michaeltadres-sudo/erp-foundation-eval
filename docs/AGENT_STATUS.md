# Agent status — F34 fixed obligations reminders (branch paris-f-obligations)

Builder: Claude Duet, from `paris-audit` d51a473. Test site only, fake data only. Merge note: other feature branches also create this file; keep both sections.

## Done
- PARIS Obligation, obligations.py (+ pure rules obligation_logic.py), hooks, owner-only setting `obligation_reminder_days`, daily reminders
  (desk + queued WhatsApp, once per due date), mark paid / renewed / undo / cancel, private documents, phone page `/paris-obligations`, desk
  buttons, F26 `cashflow_items`. permission_rules.py + PARIS Permission Rule copied byte-identical from F10.
- Tests first (a1fafe6), code (15e0d54), two test-setup fixes (7eca1a6: Frappe checks links before before_insert, so the forged-insert
  check uses a real submitted payment; 76fbd8f: the test's own WhatsApp rows have no sales invoice). Details: docs/features/F34.md.

## CI (head 76fbd8f)
- paris-features 49023770385: success, `f34_runtime_attacks=PASS checks=117 failed=0`; pure tests pass.
- paris-erp 49024710549: success (112 PASS; the only FAIL lines are the intended feature-off negative controls).
- paris-pos-api 49024712522: success (131 PASS).

## Left
- Independent review (queue).
- Merge points: F10 (permission_rules files identical; hooks / blind / limits / install one line each), F26 (read `cashflow_items` as outflow).

## Not tested
- The desk form buttons and the phone page in a real browser (the API calls they make are tested).
- Upload of a document from the phone UI (the File insert path is tested).
- The step-up path for the setting with a designated owner's cookie session (console path only).
- The scheduler firing at 07:30 (the function it calls is tested).
- A payment of another company: the test site has no second company with ledgers, so that rule is covered by the pure test only.
