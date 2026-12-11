# AGENT STATUS (branch paris-f-bank)

## F9 TREASURY vs BANK / INSTAPAY RECONCILIATION (D-083), built by Claude Duet (D-094) from paris-audit f157429

### Done
- **Tests first.**
  - Commit 8a3ba10 holds only the tests (red): `tests/paris/test_bank_rec_logic.py`, 57 pure tests, and `tests/paris/f9_runtime_attacks.py`.
  - The code followed in cd2598e.
  - Every `tests/paris/test_*.py` passes locally, and `tests/paris/audit_static.py` passes.
- **`bank_rec_logic.py` (pure):**
  - reading the files (bank, Arabic and InstaPay columns, signs, opening row, newest-first, flip);
  - deterministic one-to-one matching: reference, then exact amount within the owner's date window, then reversed sign, then an optional fee
    tolerance;
  - duplicates are flagged;
  - the balance check, with the closing difference explained part by part;
  - the clearance plan, the rows of the draft entries, URL normalisation, and an export that cannot contain a formula.
- **`bank_rec.py` (Frappe side):**
  - the PARIS Bank Statement flow: upload, read, mapping, match, report, Excel / PDF;
  - the review lock;
  - ERPNext's clearance_date on the matched vouchers;
  - the owner's DRAFT Journal Entry or Payment Entry from a difference (reason, step-up, once per line, logged).
- **D-097 actions:** BNK-VIEW, BNK-UPLOAD, BNK-REVIEW, BNK-CLEAR, BNK-CREATE-ENTRY. BNK-CREATE-ENTRY is for the owner only by default.
- **Fixed scope rules:**
  - A cashier never has access.
  - D-036 applies, with a route guard for Administrator.
  - A branch manager has access only through Michael's rule, for his own branch's cash account. A rule never opens another branch.
- **The statement file:**
  - stored private under a random name;
  - File permission hook, File list condition (wraps branch.q_file) and route guard on the normalised path;
  - it cannot be made public (checked before File.validate moves it), moved or deleted;
  - no DocShare of a statement or of its file.
- **Settings:** `bank_rec_date_window_days` (3) and `bank_rec_fee_tolerance` (0) are owner-only. A change needs a reason and is logged. The ranges
  are checked.
- **Docs:** `docs/features/F9.md`.

### Security finding (proven by a real test, reported, not decided)
- On Frappe 16.60 a **DocShare opens a document even when the doctype's has_permission hook refuses it.** CI run 48793248617 proved this: a share
  opened a statement and its file to a cashier.
- For F9 the share itself is now refused ([BANK_NO_SHARE]).
- Other PARIS doctypes guarded only by has_permission hooks (for example F8 PARIS Reconciliation, F10 PARIS Cheque, attachments of other money
  documents) may be open the same way to anyone who can create a share. This is **not tested here**: Michael decides whether the same guard goes
  everywhere.

### Left
- An "approve" tap for an [ASK_OWNER] request. It comes with the owner permissions screen; today Michael answers by changing the rule.
- Matching of a POS shift's consolidated entry against separate card / InstaPay credits (shown as differences today).

### Not tested
- A real photo through the real Claude API. The AI call is always mocked: no key is read and no external call is made.
- A real bank's Excel layouts beyond the synthetic ones in the tests.
- The browser upload button on a phone. The JS form calls the same tested server methods, but it was not run in a browser.
- The HTTP-level route guard. It is called directly in the console test, as in F15.
- Two people matching the same statement at the same second.

### Merge notes
- **Byte-identical copies of F8 (paris-f-reconcile):**
  - `apps/paris_erp/paris_erp/reconcile_logic.py` and `apps/paris_erp/paris_erp/reconcile_ai.py`;
  - F8's AI setting hunks: the `reconcile_ai_extraction` field in `paris_settings.json`, the `limits.py` SETTINGS_FIELDS line and the
    `_owner_changes` block, and `blind.SETTINGS_FIELDS`.
- **Byte-identical copies of F10 (paris-f-cheques):** `apps/paris_erp/paris_erp/permission_rules.py` and the doctype
  `paris_erp/doctype/paris_permission_rule/`.
- **Shared hunk:** `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` in hooks.py, the same as in F8 and F10.
- **Expected conflicts:**
  - `limits.py`: SETTINGS_FIELDS gains the F9 fields after the F8 line; `_owner_changes` gains F8's and F9's blocks, and F10's cheque block sits
    in the same place.
  - `hooks.py`: the F9 File / DocShare / before_request lines.
  - `paris_settings.json`: field_order and fields.
  - `blind.SETTINGS_FIELDS`.
  - `install.LIMIT_DEFAULTS`.
  - Keep every side's lines.
- **Replaced hook:** `permission_query_conditions["File"]` is now `paris_erp.bank_rec.q_file`, which wraps `paris_erp.branch.q_file`. Any later
  feature that also wraps File must chain the wrappers.
