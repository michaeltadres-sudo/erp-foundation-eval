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
- After the review: CI paris-features green on d23e72e (run 48892555472): f31_runtime_attacks 302 checks, 0 failed; unit PASS.

Independent review (Fable, 11 Dec): no blocker; six findings and four test gaps fixed, tests first (red commit df99a75), see F31.md
"Stock never leaves..." and Tests. Fixed: stock leaving the damaged warehouse with no lot (DMG_STOCK_HELD / DMG_LOT_SALE); Stock Manager
level-1 read removed; File / Version / PARIS Settings hooks appended; per-branch DMG-VIEW rules in q_lot; POS guard at validate and
before_submit; loss account validated (company, disabled, type) and one per company (PARIS Damaged Loss Account). Test gaps: concurrent
write-off, _SANCTIONED after a failed insert, request-shaped route call, run_doc_method delete (disproved at Frappe level: delete is not
whitelisted; the route guard now covers it as well). No existing check changed. Three of the new checks needed a test-side fix before
going green (form_dict set after set_user, Frappe 16 meta API, the positive sale by a seller with Accounts User + Sales User because an
Accounts Manager alone cannot read Item); reasons in the commits.

Left
- Open questions for Michael (F31.md): cashier recording; supplier always mandatory; write-off fixed to the owner; a second decision on
  unsold defective stock; turning the supplier notice on.
- F13 / F14 should read `damaged.claims(supplier, company)` when they merge (F31 posts nothing for a claim).

Merge notes (conflicts expected, all additive)
- Review fix 3: F31 no longer ASSIGNS has_permission / permission_query_conditions of File and Version or PARIS Settings validate; it
  appends to whatever is there (as DVG and F11 do). When merging with F9 (bank_rec assigns File / Version) make F9 append too, or the
  later plain assignment drops F31's guard; keep `paris_erp.branch.q_file` in the File list. New: custom field Sales Invoice
  Item-paris_damaged_lot, doctype PARIS Damaged Loss Account, guard_stock_source on Stock Entry / Stock Reconciliation / Delivery Note /
  Purchase Receipt / Purchase Invoice (before_validate, validate, before_submit, before_cancel).
- `hooks.py`: F31 block appends to File / Version permission hooks, File before_insert / before_validate / on_trash, DocShare validate,
  Stock Entry before_cancel / on_trash / before_update_after_submit, POS Profile / Sales Invoice / POS Invoice before_validate,
  before_request, auth_hooks, and inserts `permission_rules.flush_asks` into after_request if absent (F9 / F10 / F11 / F17 / F18 touch
  the same lists: keep every entry).
- `limits.py` (`_owner_changes` loop + `DAMAGED_OWNER_FIELDS`), `install.ensure_settings_default`, `paris_settings.json` (new section
  before `limit_change_reason`), `branch.guard_stock_document` (one call to `damaged.sanctioned` inside the restricted branch).
- `permission_rules.py` / PARIS Permission Rule arrive with the same bytes as F10 / F17.

Not tested
- The desk page by hand on a phone (JS syntax checked with node only).
- A Sales Invoice of a defective lot by an Accounts Manager alone: ERPNext refuses it (no Item read); the end-to-end sale is proven with
  Accounts User + Sales User.
- A real supplier phone number in the queued notice (the test supplier has none).
