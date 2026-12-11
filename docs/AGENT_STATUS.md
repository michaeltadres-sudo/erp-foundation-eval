# AGENT STATUS (branch paris-f-overdue)

## F7 OVERDUE RECEIVABLES ALERTS (D-082), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_overdue_logic.py` (red commit f2c57e0, then green). All 145 pure tests of `tests/paris/test_*.py` pass locally;
  `tests/paris/audit_static.py apps/paris_erp` passes (no allow_guest, literal SQL only, every whitelisted method gated, no exact owner comparison).
- `overdue_logic.py` (pure): credit days (customer, else PARIS Settings default, else 30; 0 to 365), due date (posting + days, or ERPNext's due date when
  the invoice has a payment terms template), aging buckets 1-30 / 31-60 / 61-90 / 90+, the list per customer and branch (invoices oldest first, last
  payment), alert schedule (Weekly / Monthly / Every N days; per-customer interval wins; never twice a day), the optional block decision, the owner's
  WhatsApp text (at most 10 customers listed, 1000 characters).
- `overdue.py` (Frappe side):
  - Sales Invoice before_submit fixes `paris_due_date` (read-only, no copy, never editable after submit). Amounts come from ERPNext's own
    `outstanding_amount`, so payments and partial payments are already counted. A credit note keeps its open amount on itself in ERPNext 16
    ('Update Outstanding for Self', ticked by default), so its open credit is taken off the invoice it returns (found by the runtime run).
  - Customer `paris_credit_days` / `paris_overdue_alert_days`: changed only by PARIS Branch Manager / Accounts Manager / System Manager (or
    Administrator), with a fresh reason in the credit-limit reason field, range-checked, logged `credit_terms_change` (sensitive). Same people and
    reason rule as a credit limit (credit_guard).
  - Daily job (cron 08:00): PARIS Overdue Alert rows (read-only doctype: no role writes, creates or deletes; even Administrator is refused by the
    controller), desk notifications to the owner (all) and each branch manager (his branches), and ONE WhatsApp message to the owner QUEUED as
    PARIS WhatsApp Message, status Pending, no sales invoice (so branch staff never see it). Nothing is sent.
  - `overdue_list` (whitelisted, gated by read permission on PARIS Overdue Alert): chain-wide roles see all; a PARIS Branch Manager only invoices of
    his branches (a wholesale invoice without a POS Profile is never a branch's); a cashier is refused. D-036: a non-owner System Manager without an
    accounting role is refused the chain-wide total ([COMPANY_FIGURES]).
  - Optional block of new credit sales above an overdue threshold: PARIS Settings `overdue_block_credit_sales` (default OFF) and
    `overdue_block_threshold`; desk submit refused with [OVERDUE_BLOCK]; cashier API refuses an online credit sale with OVERDUE_BLOCK (documented in
    docs/PARIS_POS_API.md); a sale made offline and synced later is posted (D-008) and logged `overdue_block_offline`. A cash sale is never blocked.
- PARIS Settings (permission level 1, owner only): default credit days (30), alert schedule (Weekly), every N days (7), block on/off, threshold.
  Every change needs the limits reason and is logged with before/after values (limits.py, blind.py lists updated).
- Report PARIS Overdue Receivables (chain-wide roles only; refuses branch-restricted users; D-036 check). `blind.REPORT_ALLOW` stays empty.
- Runtime attacks: `tests/paris/f7_runtime_attacks.py` (suite paris_f7), run by paris-features: due date, amounts and buckets, partial payment and
  credit note counted, the job (rows, notifications, WhatsApp Pending, idempotent), cashier refused everywhere, branch manager only his branch and
  never wholesale rows, report refused to branch staff, alert rows read-only for everyone, credit-days changes (non-manager refused, reason required,
  range), the block (on, threshold, offline, off).

Left / decisions for Michael
- The WhatsApp message to the owner is only queued; sending needs the official WhatsApp channel (separate owner decision).
- Alerts go to the owner and branch managers only. Whether accountants also get desk notifications is not decided; they can read the list and report.
- The block stays OFF until Michael switches it on in PARIS Settings (with a threshold).
- Customers with payment terms templates use ERPNext's due date; the per-customer credit days then do not apply (documented in overdue_logic.due_date).

Not tested
- D-036 refusal on the runtime site runs only when an owner is designated there; otherwise the script prints an INFO line (the unit and static
  tests cover the rule).
- The scheduled 08:00 run itself (the script calls the same function `run_alerts` directly); the alert schedule's Monthly / Every N days over
  several days is unit-tested only.
- Multi-currency customers (all TEST data is EGP).
- An unallocated advance payment or a credit note without a returned invoice is not netted against the customer's overdue invoices (it shows in
  ERPNext's own receivable report); the overdue list counts invoices only.

### Fixes after the independent Fable review (11 Dec, Michael's ask: money and permissions get a Fable check)
Done (each with a runtime check in tests/paris/f7_runtime_attacks.py):
- Money paid on account (a payment or journal entry not yet set against the invoice) now reduces the overdue amount, oldest invoice first; credit notes are netted once (`list_payment_on_account_clears_the_overdue`).
- D-036: once an owner is designated, a System Manager or Administrator who is no accountant sees no alert rows, no chain-wide list and not the owner's WhatsApp summary (`d036_*`, owner designated for that block only, then restored).
- The alert interval of a customer (paris_overdue_alert_days) is changed only by the owner or an Accounts Manager (`non_accountant_cannot_silence_owner_alerts`).
- The overdue settings (default credit days, schedule, block switch and threshold) are owner-only like the other limits (`non_owner_system_manager_cannot_change_overdue_settings`).
- The block message shows the cashier no amount; the detail goes to the audit log (`block_message_shows_the_cashier_no_amount`).
- Managers of a disabled or other-branch profile are not notified; the settings read fails closed instead of falling back to defaults.
Left / open (needs Michael):
- May a branch manager change the credit days of a customer at all? Today the existing credit guard lets a manager role do it with a reason (logged); the review suggests limiting it to accountants. Not changed: a permission decision.
- Instalment schedules (payment terms with several due dates) are treated as one due date; duplicate alerts are possible only if two alert jobs run at the same second; the last payment date shown is chain-wide.
Not tested: instalments; two jobs at once.

### D-097 (Michael, 11 Dec): permissions are the owner's per-person choice
Done
- `permission_rules.py` and the PARIS Permission Rule doctype (byte-identical with `paris-f-cheques`, F10). F7's checks are now actions with
  defaults the owner changes per person (Grant / Ask / Block): `OVD-VIEW` (the read roles of PARIS Overdue Alert), `OVD-TERMS` (a customer's
  credit days: Branch Manager, Accounts Manager, System Manager), `OVD-ALERT-DAYS` (how often the owner is alerted: Accounts Manager; the
  owner always). A refusal keeps the old code `[PERMISSION]` (old attack tests unchanged, D-072); "Ask" refuses with `[ASK_OWNER]` and alerts him.
- Fixed, not configurable: a branch manager sees only his own branches; D-036 company figures; the owner-only overdue settings; logging;
  only the owner writes a rule and nobody gets a rule for himself.
- New runtime checks `d097_*` in `tests/paris/f7_runtime_attacks.py`.
Left
- Merge note: `hooks.py` ends with `after_request.insert(0, "paris_erp.permission_rules.flush_asks")` here and in F8 / F10: keep one copy when merging.
