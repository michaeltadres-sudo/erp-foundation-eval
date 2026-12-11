# AGENT STATUS (branch paris-f-reconcile)

## F8 STATEMENT RECONCILIATION (D-082), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_reconcile_logic.py` (red commit 018fdbf, then green). All pure tests of `tests/paris/test_*.py` pass locally;
  `tests/paris/audit_static.py apps/paris_erp` passes.
- `reconcile_logic.py` (pure, standard library only): reading Excel (.xlsx, no DOCTYPE / entities, size and zip-bomb limits), CSV (any of , ; tab |,
  UTF-8 or Windows Arabic), PDF text; Arabic and English column names guessed (date, reference, description, debit, credit, amount, balance),
  Arabic digits, (1,234.50) and trailing minus, day-first dates and Excel serial dates; the sign of every line from the counterparty's books
  (customer: credit - debit; supplier: debit - credit) or from our books, or flipped by hand; a line whose sign cannot be read is marked
  "Needs check". Matching: first by document number (our invoice number, the supplier's bill number, the cheque / reference number of a payment,
  or a trailing number unique among ours), then by date and amount within the tolerances (default 3 days, 1 EGP), one to one, closest first,
  always the same result. Result: matched, amount differences, only in their statement, only in our books, returns missing on either side, and
  the difference between the two closing balances explained part by part (opening, only ours, only theirs, amount differences, rounding, the
  statement's own arithmetic) with any unexplained rest shown.
- Export: Excel and PDF / screen HTML; every cell that would start a spreadsheet formula is neutralised; all statement text is HTML-escaped.
- `reconcile_ai.py` (pure): a photo or scanned PDF is sent to the Claude API ONLY to transcribe its lines (date, reference, description, debit,
  credit, balance); the matching is never done by the model; the document's text is not instructions; the key only in the `x-api-key` header and
  never in an error text.
- `reconcile.py` (Frappe side) and the doctypes PARIS Reconciliation / PARIS Reconciliation Line:
  - Who: the owner and the accountants (Accounts Manager, Accounts User). Refused: PARIS Cashier, PARIS Branch Manager, and a System Manager or
    Administrator who is neither the owner nor an accountant (D-036). Supplier side needs PUR-VIEW; exporting a supplier reconciliation needs
    PUR-EXPORT (the owner). Lists filtered the same way; no delete for anyone (kept as a record).
  - Only a private statement file uploaded to a reconciliation is read: every File row of that path must be a private upload to a reconciliation
    this user may read, by someone who may reconcile that party. A file of another kind of record (customer, HR, purchase), a file of branch staff
    or a public file is refused [FILE_NOT_ATTACHED]; the same statement on two reconciliations still reads.
  - Printing through Frappe's print view is off for every role: the PDF goes only through Download PDF (gated, PUR-EXPORT for suppliers, logged).
  - Result fields (status, counts, balances, result) are written by the server only [RECONCILE_SERVER_FIELD]; changing the file, the period, the
    tolerances or a line clears the result. Lines marked "Needs check" stop the matching [LINES_TO_CHECK].
  - Our side: the party's GL entries of the company (cancelled left out), one line per voucher, with the supplier's bill number and the payment's
    reference number as extra references; our opening balance = the GL before the period. Lines outside the period are set aside.
  - Every read, match and export is logged (PARIS Audit Log: reconciliation_extract / _mapping / _match / _export).
- PARIS Settings `reconcile_ai_extraction` (permission level 1, default OFF): switched on by the owner only [OWNER_ONLY], with a reason, logged
  (limits.py, blind.py lists updated). The site config also needs `paris_ai_api_key` and `paris_ai_model`; none is set here and none is in the code.
- Form: Read statement, a column-mapping dialog when the columns cannot be guessed, Match with our books, the report on screen, Download Excel / PDF.
- Runtime attacks: `tests/paris/f8_runtime_attacks.py` (suite paris_f8), run by paris-features: the whole flow as an accountant (counts, explained
  difference, escaped screen report, Excel with no live formula, logs), staff and a non-accountant System Manager refused one by one, file swap and a
  staff file refused, server fields refused on update and create, no delete, unchecked signs stop the match, supplier export refused without
  PUR-EXPORT, AI off by default, a non-owner cannot switch it on, refused without a key, and with a MOCKED API (no network, no cost) the key goes only
  in its header and is never stored or logged.

Independent review with Fable (Michael's ask, 11 Dec: money and permissions get a Fable check) and fixes in this branch
- An .xlsx cell far to the right (ZZZZZZ1) could exhaust memory: columns beyond 64 are ignored and rows stop at the limit while reading.
- UTF-16 workbook XML (could hide a DTD) is refused.
- "Flip the signs" now flips the printed balances too (opening, closing and the difference were wrong).
- A bare trailing number (their own serial or a date) pairs with our document only when the amount agrees; otherwise date + amount decides.
- Lines read by the AI wait for a person ("Needs check") unless the printed running balance proves each amount; the first line always waits
  when the statement prints no opening. A misread or injected amount cannot reach the match silently.
- The first PDF line with no opening line also waits for a person.
- Their opening / closing balance: an "is stated" tick (a blank Currency field is stored as 0, which read as a real zero balance); a new file
  replaces the previous file's balances; a balance typed by the accountant ticks it.
- Public statement files are refused; Frappe's print view is off (it bypassed PUR-EXPORT and the log); amount tolerance capped at 1,000.
- A failed AI call is logged (the file was already sent).
- Formula neutralising also covers a space or line break before =, +, -, @.

Left / decisions for Michael
- Switching the AI reading on sends the statement's content to the Claude API (cost per statement) and needs an API key in the site config: his
  switch at go-live (D-082, D-072).
- Unallocated advances and journal entries are matched like any other voucher of ours; a reconciliation does not post anything (no correction
  entries are made from it).

Not tested
- pypdf has no time limit of its own on a hostile PDF (size is capped at 10 MB); a slow PDF ties up one worker until the request times out.
- Statement lines outside the period that also break the statement's arithmetic are shown together under "statement arithmetic".
- The supplier side WITHOUT PUR-VIEW: every role that may reconcile holds PUR-VIEW today, so the refusal has no user to run on (the rule is in
  `reconcile.allowed`).
- A real call to the Claude API (only mocked) and real statements (fake data only).
- PDF statements on the runtime site (unit-tested with generated PDFs; pypdf is tried first when the site has it).
- Multi-currency parties (all TEST data is EGP).

### CI note after the Fable fixes (11 Dec)
- The test's loose cashier file had the same bytes as the accountant's statement. Frappe keeps one path for identical content, so the cashier's File row
  joined the statement's path and the reader refused the statement itself. That refusal is the safe side (a file someone without the right uploaded
  is never read), so the code stays; the test now gives the cashier's file its own bytes. Known limit: if branch staff upload a byte-identical copy of a
  statement, the accountant must re-upload it (any change to the bytes, e.g. re-export) before it reads.
- The next run reached the end: 53 of 54 checks passed. `client_write_status_refused` wrote status "Matched", the value it already had, so nothing
  changed and the code rightly had nothing to refuse. The test now writes "Draft", a real change (D-072, reason in the test). No code change.

### D-097 (Michael, 11 Dec): permissions are the owner's per-person choice
Done
- `permission_rules.py` and the PARIS Permission Rule doctype (byte-identical with `paris-f-cheques`, F10). Reconciling is the action `REC-USE`,
  accountants by default; the owner changes it per person (Grant / Ask / Block). A refusal keeps `[PERMISSION]` (D-072); "Ask" refuses with
  `[ASK_OWNER]` and alerts him. The PARIS check now runs before Frappe's own check in each action, so the person gets the rule's message.
- Fixed, not configurable (flag for Michael): branch staff never reconcile, even with a Grant, because a reconciliation shows a party's whole
  account across every branch and a rule never opens another branch; D-036 company figures; the supplier side still needs PUR-VIEW and the
  export PUR-EXPORT (the owner's existing capability grants); the owner-only AI switch; logging.
- New runtime checks `d097_*` in `tests/paris/f8_runtime_attacks.py`.
Left
- A Grant to someone with no accounting role does not open the doctype yet (its role table refuses first; fails closed).
- Merge note: `hooks.py` ends with `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` here and in F7 / F10: keep one copy.
