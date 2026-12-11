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

### Fable review of 11 Dec: fixed (tests first: d910389 red, then 758c9be and 427bf26)
- **B1:** one voucher reconciles one statement. A review records the vouchers it reconciled (new doctype PARIS Bank Voucher Claim, server-written,
  owner-read only); a later statement never re-matches them (shown and explained as "already reconciled"); vouchers cleared elsewhere too; an
  overlapping review of the same account is refused ([BANK_PERIOD_OVERLAP]) under a lock on the account row.
- **B2:** the statement's track changes are off; Version rows of the F9 records are hidden by list (Administrator too), by name and on every route.
- **B3:** the statement lines by list follow the statement's rule (q_line).
- **Should-fix:** hand edits counted, shown and logged; rows outside the period and undated rows shown and counted; company currency only;
  clearance flags (two bank / cash accounts, bank date before posting); the ledger re-checked at review and clearance; a granted creator
  interactive only, logged as granted, one draft per line under a lock; an accountant's branch rules in his list; batched ledger read and an
  amount-indexed matcher (2,000 x 2,000 in well under 4 s); a PDF bomb guard and page / text caps.
- **Test gaps:** the identity check renamed and a real control added (D-072); zip download, identical content, PDF bomb tests.
- **New from CI:** Frappe's File.on_trash runs before the PARIS refusal and queues the removal of the file's bytes for after the commit. Run
  48804705792: bytes present right after the refused delete, gone after the next commit (the console rolled back only to a savepoint). Whether a
  real request's full rollback drops the queued removal is not tested. A statement file is now refused for delete on every route (owner and
  Administrator too) before Frappe is reached, and by the File permission.

### Base finding (proven by a real test, reported, not fixed: not F9's code)
- **Version rows of PARIS Settings are readable by a System Manager who is not the owner** (owner designated, D-036): CI run 48803040015 read
  2 of 2 stored rows through `frappe.get_list("Version", filters={"ref_doctype": "PARIS Settings"}, fields=["data"])`. PARIS Cash Move had no
  Version row to read (0 stored), so it is not proven either way. The check is `base_version_rows_readable_info` (never fails CI). F9's own
  Version rows are now hidden (B2); the base doctypes' track changes were not touched.

### Security finding (proven by a real test, reported, not decided)
- On Frappe 16.60 a **DocShare opens a document even when the doctype's has_permission hook refuses it.** CI run 48793248617 proved this: a share
  opened a statement and its file to a cashier.
- For F9 the share itself is now refused ([BANK_NO_SHARE]).
- Other PARIS doctypes guarded only by has_permission hooks (for example F8 PARIS Reconciliation, F10 PARIS Cheque, attachments of other money
  documents) may be open the same way to anyone who can create a share. This is **not tested here**: Michael decides whether the same guard goes
  everywhere.

### Left
- Michael's decisions (also in F9.md): may the same person match and review; a second step for a granted entry creator; clearing transfers
  between two of our accounts (flagged, not cleared, today).
- The base Version finding below (not F9's code): Michael decides whether the same Version guard goes on the base doctypes.
- An "approve" tap for an [ASK_OWNER] request. It comes with the owner permissions screen; today Michael answers by changing the rule.
- Matching of a POS shift's consolidated entry against separate card / InstaPay credits (shown as differences today).

### Not tested
- A real photo through the real Claude API. The AI call is always mocked: no key is read and no external call is made.
- A real bank's Excel layouts beyond the synthetic ones in the tests.
- The browser upload button on a phone. The JS form calls the same tested server methods, but it was not run in a browser.
- The HTTP-level route guard. It is called directly in the console test, as in F15.
- Two people matching the same statement at the same second, and two reviews / entry creations at the same second (the row locks are in the
  code; the console test runs one call at a time).
- A real delete through remove_attach (only the route guard's refusal is tested, called directly; the server-side delete that removes the bytes
  is recorded on a throwaway file).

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
