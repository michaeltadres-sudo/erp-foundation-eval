# AGENT STATUS (branch paris-f-damaged)

## F31 DAMAGED / DEFECTIVE GOODS (D-086), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_damaged_logic.py` and `tests/paris/f31_runtime_attacks.py` (red commit 0f4ce3a), then the code.
  One change to my own new pure test before it was ever green: the gate assertion accepts `has_permission(` (the F17 name that
  audit_static knows) as well as `_gate(`. Two changes to my own new runtime test before it was ever green (D-072, commit d6cc870): the
  direct insert of the setting by a System Manager accepts any PermissionError (the has_permission hook answers before the PARIS code; a
  later check proves nothing was written), and the SQL-reset checks write 0 instead of NULL (NOT NULL columns). No check loosened.
- `damaged_logic.py` (pure), `damaged.py` (record / decide / write_off / list_lots / verify / monthly_report / open_claims /
  set_damaged_warehouse, pure `claims()` for F13 / F14, guards, route guard), doctypes `PARIS Damaged Lot` and `PARIS Damaged Warehouse`,
  PARIS Settings fields `damaged_loss_account`, `damaged_supplier_notice` (permlevel 1, owner only through `limits.py`, step-up, reason,
  logged), desk page `paris-damaged` (Arabic, RTL, phone camera), hooks.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10 (F10); actions DMG-RECORD, DMG-VIEW, DMG-REPORT,
  DMG-DECIDE, DMG-WRITEOFF, DMG-SETTINGS, DMG-NOTIFY. A Grant for write-off / settings does not replace the owner's step-up.
- `docs/features/F31.md`.
- CI paris-features green on d6cc870 (run 48881492681): f31_runtime_attacks 230 checks, 0 failed; unit PASS.

Left
- Open questions for Michael (F31.md): cashier recording; supplier always mandatory; write-off fixed to the owner; a second decision on
  unsold defective stock; turning the supplier notice on.
- F13 / F14 should read `damaged.claims(supplier, company)` when they merge (F31 posts nothing for a claim).

Merge notes (conflicts expected, all additive)
- `hooks.py`: F31 block appends to File / Version permission hooks, File before_insert / before_validate / on_trash, DocShare validate,
  Stock Entry before_cancel / on_trash / before_update_after_submit, POS Profile / Sales Invoice / POS Invoice before_validate,
  before_request, auth_hooks, and inserts `permission_rules.flush_asks` into after_request if absent (F9 / F10 / F11 / F17 / F18 touch
  the same lists: keep every entry).
- `limits.py` (`_owner_changes` loop + `DAMAGED_OWNER_FIELDS`), `install.ensure_settings_default`, `paris_settings.json` (new section
  before `limit_change_reason`), `branch.guard_stock_document` (one call to `damaged.sanctioned` inside the restricted branch).
- `permission_rules.py` / PARIS Permission Rule arrive with the same bytes as F10 / F17.

Not tested
- The desk page by hand on a phone (JS syntax checked with node only).
- The accountant's normal Sales Invoice from the damaged warehouse end to end (the guard is proven not to refuse it).
- A real supplier phone number in the queued notice (the test supplier has none).
