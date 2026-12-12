# AGENT STATUS (branch paris-f-online-orders)

## F27 ONLINE ORDERS + COURIER COD RECONCILIATION (D-085), built by Claude Duet from paris-audit d51a473

Done
- Tests first: `tests/paris/test_online_logic.py` (100 pure tests) and `tests/paris/f27_runtime_attacks.py` (red commit 6db5968, then code).
- `online_logic.py` (pure: flow, reasons, phone, governorates, reservation sums, sheet parsing, deterministic matching, journal lines, reports,
  customer message), `online_orders.py` (Frappe side), doctypes PARIS Online Order (+ Item), PARIS COD Settlement (+ Line), desk JS in Arabic
  (register dialog, status buttons, contact read, sheet upload / post / discard, two reports).
- PARIS Settings owner-only fields (permlevel 1, `limits.ONLINE_OWNER_FIELDS`): online_order_customer, cod_receipt_account, cod_fee_account.
- Hooks: query conditions and has_permission for the four doctypes, counter-sale reservation guard ([RESERVED]), ledger guards on the order's
  Sales Invoice and the settlement's Journal Entry ([OO_LEDGER]), DocShare refusal, Version guard, D-036 route guard.
- D-097: `permission_rules.py` and the PARIS Permission Rule doctype (byte-identical copies from F10's branch); every F27 action is a per-person
  owner choice, roles are only defaults.
- `docs/features/F27.md`.
- CI fixes: delivering makes the sale under the person's own ERPNext permissions (ERPNext's get_party_account checks Account select whatever the
  flags), so OO-DELIVER defaults to the branch manager and a person without selling permissions gets [OO_SETUP] before anything is written.

Left
- Owner decisions listed below; an approve tap for [ASK_OWNER] (today the owner answers by changing the rule).
- Stock transfers / stock entries do not respect reservations (only sales do).

Open questions for Michael
- Delivered orders are invoiced to ONE customer he chooses (the buyer's name stays on the order). Per-buyer Customer records would put
  phones in the Customer list; per-courier customers would make the courier the debtor in the books.
- The optional shipping notice (off by default) puts the buyer's phone on a queued PARIS WhatsApp Message (needed to send it); that queue is
  read by System Manager, Accounts Manager and Sales Manager (existing design, not branch-scoped for messages without an invoice). Keep the
  notice, or leave it off until the sending design (D-007) is decided.

Not tested
- Two people reserving the last piece at the same second (rows locked FOR UPDATE, no concurrent test); the real phone UI (JS not exercised by
  CI); Administrator's HTTP route guard only through a direct call of the guard function; partial deliveries; a real courier's sheet layout.
