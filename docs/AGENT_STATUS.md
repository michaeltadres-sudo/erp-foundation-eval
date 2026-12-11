# AGENT STATUS (branch paris-f-statements)

## F11 MONTHLY STATEMENT FOR WHOLESALE CUSTOMERS (D-083), built by Claude Duet from paris-audit f157429

Done
- Tests first: `tests/paris/test_statement_logic.py` (red commit a27e805), runtime attacks `tests/paris/f11_runtime_attacks.py` (5cd3217), then
  the code (97a5375). CI paris-features run 48781153485 on f803d35: unit PASS, runtime PASS (107 checks, 0 failed, no traceback).
- `statement_logic.py` (pure rules), `statements.py` (Frappe side), doctypes PARIS Statement Batch and PARIS Customer Statement (read-only for every
  role, written by the server only), PARIS WhatsApp Message fields `paris_statement` / `paris_customer` / `paris_attachment` (read-only), PARIS
  Settings section (owner only, permlevel 1), Customer field `paris_monthly_statement` (owner only), hooks, install defaults, batch form / list
  buttons in Arabic.
- D-097: `permission_rules.py` and the PARIS Permission Rule doctype copied byte-identical from the F10 branch; actions STM-VIEW, STM-GENERATE,
  STM-APPROVE (owner only by default).
- `docs/features/F11.md`.
- Two checks of this feature's own new runtime script corrected after the first CI run (D-072 reasons in commit 842b756). No earlier test touched.

Left
- Michael's choices: the wholesale customer group (none chosen by default); second approved batch for the same period; customers without a
  mobile; customers sold in two branches (see F11.md, open questions).
- A server method for the future WhatsApp sender to mark a statement message Sent (the messages are locked against any other change).
- ERPNext's Process Statement Of Accounts pages: wkhtmltopdf on the test site refuses ERPNext's template, so the PDF holds the PARIS page only.

Not tested
- Arabic glyphs in the PDF (depends on an Arabic font on the server; the PDF is produced and checked as a PDF, not visually).
- The background-job path for more than 25 customers; the real cron firing at 06:00 (run_schedule is tested with a chosen date).
- Multi-company and foreign-currency customers.
