# PILOT-GATE — verified gap assessment for Branch 1 (21 Dec 2026)

Inputs: `docs/briefs/GEMINI_review3_reply.md` (reviewer A) and `docs/briefs/PILOT_GATE_external_review.md` (reviewer B). Both are review
findings, not owner decisions. Owner answers: D-134 (21 Dec). Feature freeze D-128 kept: the changes below are corrections of confirmed
defects plus the D-134 (3) opt-in rule the owner ordered; no new feature.
Branch: `paris-integ-pilotgate` (base `paris-integ` 91103ab). Fake data and test branches only. **Branch 1 is NOT declared ready**
(see `docs/PILOT_EVIDENCE.md`: every go-live item is NOT TESTED).

Method: every finding was confirmed or rejected by reading the code at the location given and, where it is a defect, by a test written
FIRST that failed on the unfixed code (pure: `tests/paris/test_pg_*.py`, 28 tests, all failed before; runtime:
`tests/paris/pilotgate_runtime_attacks.py`, suite `paris_pilotgate`, lab evidence before/after in `docs/lab/pilotgate_checks.txt`).

Status words: **confirmed** (true as stated), **partial** (true in part, or true but smaller/larger than stated), **not confirmed**.
"Blocks B1": whether Branch 1 may open with it unresolved.

## Summary

| # | Finding (source) | Status | Result | Blocks B1 |
|---|---|---|---|---|
| 1 | F12 expense posts to the drawer cash account, no shift link (A1.1, B2.1) | confirmed | **fixed** (petty cash only) | was yes; fixed, needs petty accounts set |
| 2 | F12 double recording through Cash Move (A1.1, B2.1) | partial | SOP rule | no (rule) |
| 3 | F23 transfer source must be a POS branch (A1.2, B2.2) | confirmed | deferred (D-134 (4)) | no |
| 4 | EXCH-1 offline exchange uses the cached list price (A1.3, B2.8) | confirmed | **fixed** (paid-price basis) | was yes (D-134 (1)); fixed |
| 5 | NEW: the cashier page calls the exchange methods on the wrong module | confirmed | **fixed** | was yes; fixed |
| 6 | F13 no close-out for replacement goods (A1.4, B2.4) | confirmed | **fixed** | no (operational) |
| 7 | F10 uncleared cheque lowers debt before it clears (A1.5, B2.5) | confirmed | **fixed** | was yes for credit customers; fixed |
| 8 | F10 no split allocation of one cheque (A1.5, B2.5) | partial | SOP (Payment Reconciliation) | no |
| 9 | F17 closed-month lock blocks payment reconciliation (A1.6, B2.6) | confirmed (code reading) | design only, lock kept | no (SOP) |
| 10 | Cross-branch exchange blocked (A1.7) | confirmed (by design, D-025 #2) | SOP | no |
| 11 | F14 no settlement state for SUP-PL claims K (A2, B2.3) | confirmed | **fixed** | no for day one; fixed |
| 12 | F12 duplicate paper receipts (A2, B2.9) | confirmed | design proposal, STOP | no (SOP) |
| 13 | F21 refunds outside the shift cash-out cap (A2, B2.7) | confirmed | **fixed** | was yes (D-134 (2)); fixed |
| 14 | F21 pickup not in the shift's list (A2, B2.7) | partial | **fixed** (listed, linked) | was yes (D-134 (2)); fixed |
| 15 | D-110 opt-out vs PDPL 151/2020 (A2, B) | confirmed | **opt-in implemented** (D-134 (3)) | campaigns stay off real customers until legal review |
| 16 | D-035 blind count pushes shared logins (A2, B3) | partial (behavioural risk) | SOP, D-035 kept | no (rule) |
| 17 | B4 replicates only MariaDB (A2) | partial (not re-tested) | deferred (D-134 (5)) | no; restore drill is an evidence item |
| 18 | Defer B4 (A3.1, B3) | owner decided D-134 (5) | unchanged | — |
| 19 | Simplify owner recovery (A3.2) | not adopted | STOP for owner | no; lost-phone drill is an evidence item |
| 20 | Drop R10–R13 route guards (A3.3) | not adopted | STOP for owner | no |
| 21 | Keep D-128 freeze (A3.4) | agreed | kept | — |
| 22 | Go-live verifications G10/G11/G14/G17/B1-B3/H2/B6/D-065/066 (A4, B5) | open | `docs/PILOT_EVIDENCE.md` | **yes, all NOT TESTED** |

Counts (22 findings): confirmed 12 (1, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 15), partial 5 (2, 8, 14, 16, 17), not confirmed 0,
owner-level proposals 3 (18–20), agreed 1 (21), open evidence list 1 (22). Fixed with a failing-first test: 8 defects (1, 4, 5, 6, 7, 11, 13, 14) plus the D-134 (3)
opt-in rule (15).

## Details

### 1. F12 expense credits the drawer — confirmed, fixed
- Where: `apps/paris_erp/paris_erp/expenses.py` `branch_accounts` (was: POS Profile `account_for_change_amount`), `_journal`, `_post`;
  expected drawer cash `drawer.py` `drawer_extras` (cash moves, gift cards, deposits only); docs `docs/features/F12.md`.
- Proof before the fix (lab): `f12_expense_on_the_drawer_account_refused=FAIL not refused`; the posted entry credited `Cash - TPG` (the till's
  drawer) while the shift's expected cash did not move. Impact: a false shortage on the closing (F15 `cash_diff_repeat` alerts) and, with
  the cash-difference posting, the same cash credited twice.
- Fix: an expense is paid from `POS Profile.paris_petty_cash_account` (new custom field, permlevel 1), never from any till's drawer account
  (`expense_logic.cash_account_problem` -> `[DRAWER_ACCOUNT]` at record and again at posting). A pending expense recorded before the fix
  on a drawer account is refused at posting (withdraw and record again).
- Tests: `test_pg_f12_petty_cash.py` (5), runtime `f12_*` (3 PASS after). Old suites f12, f12g, t29: setup only (the profile gets a petty
  account; D-072 notes), no check changed; lab f12 141/141.
- Operation: each Branch 1 till needs its petty cash ledger account set before opening (evidence item E-02). Not logged with a reason like
  the caps (limits.PROFILE_FIELDS not touched): residual, owner may ask for it.

### 2. Double recording through Cash Move — partial, rule
A cash move out with an expense reason and an F12 expense for the same bill cannot be told apart by code (different paper, same amount
is legal). Rule in `docs/OPS3_pilot_rules.md` §1: drawer money for petty cash goes out ONLY as a cash move "تزويد العهدة", the bill
is recorded ONLY as an F12 expense. Missing test: none possible beyond the review list.

### 3. F23 central warehouse — confirmed, deferred
`stock_transfer.py` `make_draft_transfer` lines ~104–106 require both warehouses to be enabled POS branches. D-134 (4): goods arrive at the
branch; deferred, no change.

### 4. EXCH-1 offline price basis — confirmed, fixed
- Where: `paris_pos.js` offline "add" (was `piece: Number(it.price || 0)`, the cached list price); server `exchange.py` `_do` values
  the return at the paid price at sync (`exchange_logic.piece_paid`), so a discounted piece made the till ask too little cash (the
  sale then stayed unpaid and was only flagged at sync) or refuse a valid exchange.
- Fix: `exchange.exchange_basis` (GET, the caller's own branch only, past days of the window only: today's sales are the open shift's,
  D-035) returns the paid piece price per returnable line; the page keeps it per till and values an offline return from it, with the
  line's row; an invoice the till does not know is refused offline (`EXCHANGE_OFFLINE_UNKNOWN`, online only). Pure: `X.offline_basis`,
  `X.offline_piece`. Runtime: `exch_basis_*` (5 PASS). Untested: the page itself in a browser offline (static tests only).

### 5. NEW — cashier page calls `paris_erp.api.pos.<exchange method>` — confirmed, fixed
`paris_pos.js` called `pos("exchange_lookup")`, `pos("submit_exchange")`, `pos("request_exchange_cash_approval")` = `paris_erp.api.pos.*`,
which do not exist (the methods are in `paris_erp.exchange`; `frappe.get_attr` fails, runtime check `exch_page_routes_are_the_exchange_module`).
Every online exchange from the screen failed; the EXCH-1 suites call the server functions directly and the UI e2e has no exchange, so CI
never saw it. Fixed (`exch()` helper). Missing test: a browser e2e of the exchange dialog (evidence item E-07).

### 6. F13 replacement goods — confirmed, fixed
`supplier_watch.py` `match_credit_note` accepted only a debit note or a journal entry. Now also an unbilled `Purchase Receipt` of the same
supplier and company dated on/after the return (`supplier_watch_logic.replacement_amount`); one receipt clears one return; if it is billed
later the return awaits again (`_drop_dead_claims`). Runtime `f13_*` 3 PASS.

### 7. F10 uncleared cheques and the credit limit — confirmed, fixed
`cheques.py` confirm (In Hand) posts the Payment Entry at once; ERPNext's credit check reads the ledger. Lab before:
`f10_uncleared_cheque_counts_against_the_credit_limit=FAIL not refused`. Fix: `cheques.credit_exposure_check` (called from
`overdue.before_submit_invoice`, Sales Invoice before_submit) adds back received cheques In Hand / Deposited; refuses
`[CREDIT_LIMIT_UNCLEARED]`; an offline sale synced later is posted and logged (D-008); bypass on the customer respected. Not covered: the
POS API's own pre-check message (the refusal comes at submit), Sales Orders.

### 8. F10 split allocation — partial, rule
A cheque's Payment Entry is unallocated (advance); ERPNext's Payment Reconciliation allocates it over several invoices. Blocked only for
invoices of a closed month (finding 9). Rule: reconcile cheques before the month is closed.

### 9. F17 closed-month lock vs reconciliation — confirmed by reading, design only
`month_close_logic.LOCK_EVENTS` includes `before_update_after_submit`; `hooks.py` ~L466. Not runtime-tested here. The lock is NOT weakened.
Proposal for the owner and the accountant (not built): a reconciliation of a closed month's invoice is posted in the OPEN month (the
payment's date), with the closed invoice's outstanding changed only through ERPNext's Payment Ledger rows dated in the open month, through
one whitelisted owner-step-up method that checks: same party, allocation only, no GL row dated in the closed month, logged. Until then:
SOP §6 (reconcile before closing; the owner reopens with his passkey if needed).

### 10. Cross-branch exchange — confirmed (design)
`exchange.py` `_original` refuses `EXCHANGE_OTHER_BRANCH` (D-025 #2). Kept. SOP §4: return at the selling branch, or cross-branch return
with the receiving manager's approval, then a normal sale.

### 11. F14 claim settlement state — confirmed, fixed
`season_pack_logic.settlement_controls` said it itself: "nothing records a SUP-PL claim as settled". Fix: claim lines in APPROVED packs of the
same supplier/season/company are settled (`settled_claims_index`); a new pack deducts only the open part and lists the settled part with the
pack names (`apply_settled_claims`; `claims.settled_lines`, `settled_total`, `gross_total`). Runtime `f14_*` PASS (reader), pure 4.
Not covered: a full pack computed twice on a real season in the lab (pure tests only).

### 12. F12 duplicate paper receipts — confirmed, STOP (design)
`expenses.py` `_check_receipt` refuses only the same file (`RECEIPT_USED`). Proposal (needs new fields = owner): the receipt's number,
the seller, the date and the amount typed with the photo; an expense with the same (seller, number) or the same (seller, date, amount)
in the branch within 90 days waits for the owner with both photos side by side, whatever the auto-approve limit. Image similarity alone is
never treated as proof. Until then SOP §1.

### 13–14. F21 refund cap and pickup in the shift — confirmed / partial, fixed
`drawer.shift_cash_out` counted only cash moves; lab before: a 500 refund left the shift's cash out at 0 and a cashier's 200 refund over a
300 cap went through. Fix: refunds counted (locking read); a refund above the cap is the branch's own manager's or the owner's
(`deposits._refund_cap`, logged `cash_limit_approval`). Pickup: its cash was already counted (pickup Payment Entry) but a pickup with nothing
left to pay had no shift link and no line; now always linked and listed (`pickup_sale` in the closing summary). The pickup invoice stays a
desk Sales Invoice (is_pos 0, the deposit's advances): branch sales reports read it by warehouse; NOT verified for every report.

### 15. Campaigns opt-in — fixed per D-134 (3)
`campaign_logic.segment(require_consent=True)`, re-read at queueing, a campaign message of a customer without consent can never be set
Pending/Sent; consent fields `Customer.paris_marketing_consent` / `paris_consent_on`; `campaigns.set_consent` (CAMP-CONSENT, default the staff
who may tick an opt-out; withdrawing = anybody who may tick an opt-out, withdraws pending messages). Opt-out still wins. f28 setup adds
consent (D-072). D-110's other conditions stand: no real customer until a legal review and a reader for «وقف» replies.

### 16. D-035 working managers — partial (behaviour), kept
SOP §7: never share logins; the manager covers with his own account and shift; his figures return when his shift closes.

### 17–21. Architecture and owner-level items
- B4 only MariaDB: taken from the reviewer and the B4 docs, not re-tested here. D-134 (5): deferred until B1–B3 + H2 pass a real encrypted
  restore drill on a fresh server with a measured RTO (app and Redis included). RPO is not availability.
- Owner recovery (D-058/062/065/066/073) and R10–R13 / System Manager guards (D-041/D-059): unchanged. Proposals only, see the report.

## Regression
Pure: `python3 -m pytest -q -p no:cacheprovider tests/paris/test_*.py` 2810 passed, 1 skipped (after the fixes; ruff: one old finding in tests/paris/poc_a2new.py, unchanged from the base). Lab and CI: see
`docs/AGENT_STATUS.md` (PILOT-GATE).
