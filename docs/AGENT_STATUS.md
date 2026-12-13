# AGENT STATUS (branch paris-f-stocktake)

## F4 MONTHLY STOCKTAKE PER BRANCH (D-079, D-075, D-097, D-036, FIFO O-8 / D-F6), built by Claude Duet (D-094) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_stocktake_logic.py` (red commit 3b5a084) and `tests/paris/f4_runtime_attacks.py` (red commit 93df0b4),
  then the code (71473ae). One change to my own new runtime check before it was ever green (D-072, reason in its commit): a non-owner's
  save of the settings doc passes when refused OR the stored value is unchanged (Frappe resets a permlevel-1 field silently); the same
  check was added for a System Manager. No existing test changed.
- `stocktake_logic.py` (pure), `stocktake.py` (open_count, add_count, void_count, count_items, submit, set_reason, approve, reject,
  cancel, get_stocktake, list_stocktakes, shrinkage_report, set_limits; guards, route guard), doctypes PARIS Stocktake / Stocktake Count /
  Stocktake Line (read-only, untracked, written by the module only), PARIS Settings `stocktake_small_max_pieces` (3) and
  `stocktake_small_max_percent` (1) at permlevel 1, owner only, reason, logged, step-up.
- Posting: Material Issue (shortages) / Material Receipt (surpluses), never a Stock Reconciliation; `branch.guard_stock_document` lets
  only that sanctioned object through (`stocktake.sanctioned`).
- Blind counting: no system quantity before submission on any route; a named counter of an open count is refused stock routes /
  reports / Bin / SLE (`[STK_BLIND]`); the cashier screen hides the stock column and the on-hand figure of an "insufficient stock"
  refusal from him (`api/pos.py`).
- Every difference reaches the owner: desk notification + WhatsApp queued (Pending) at submission and at approval / rejection, whoever
  approves; shrinkage report by reason / season / branch with every line and its approver.
- D-097: `permission_rules.py` and PARIS Permission Rule copied byte-identical from w10; actions STK-OPEN, STK-COUNT, STK-SUBMIT,
  STK-VIEW, STK-REVIEW, STK-REPORT, STK-APPROVE-SMALL, STK-APPROVE-LARGE.
- `docs/features/F4.md`.
- CI paris-features on 71473ae (run 48976006874): f4_runtime_attacks 171 checks, 1 failed (the test issue above), unit PASS.
- CI paris-features GREEN on 7f6db73 (run 48976545732): f4_runtime_attacks 172 checks, 0 failed, 0 tracebacks; unit PASS.

Left
- Open for Michael (F4.md "Known limits"): selling by a named counter during an open count; four-eyes on a manager's own SMALL count;
  surplus valuation rate; desk page for the phone.
- Season buckets need F1 (`Item.paris_season`); keeper path needs D-075 (paris-d075) merged.

Merge notes (additive)
- `hooks.py`: F4 block appends to DocShare validate, Version permission hooks, Stock Entry before_cancel / on_trash /
  before_update_after_submit, PARIS Settings validate, before_request, auth_hooks; inserts `permission_rules.flush_asks` if absent.
- `branch.guard_stock_document` (one call to `stocktake.sanctioned`, next to F31's `damaged.sanctioned`), `api/pos.py` (`_item_rows`
  stock column, INSUFFICIENT_STOCK text), `install.ensure_settings_default`, `paris_settings.json` (new section).

Not tested
- The D-075 keeper path (doctype not on paris-audit); `Item.paris_season` buckets (F1 not merged); the INSUFFICIENT_STOCK text of a
  real sale by a counter (code path only); API-key requests through `after_auth` (same guard as before_request, tested directly).

## V4 — Gemini's second opinion on F4 (13 Dec), proven or disproven by real tests (docs/reviews/V4_gemini_claims.md)

Done
- Checks first (red ea0e61b; setup-only fixes of the new file d27353a, 980662d, D-072): `tests/paris/f4g_runtime_attacks.py` (63 checks,
  real HTTP for the routes, two DB connections for the race) and `test_v4_*` pure tests in `tests/paris/test_stocktake_logic.py`.
- Claim 1 (recount grid beyond 50 items) PROVEN, fixed in 794c68a. Claim 2 (STK_BLIND routes) DISPROVEN (every route 403 [STK_BLIND]).
  Claim 3 (JSON true / false) PROVEN, fixed in 794c68a. Claim 4 (concurrent duplicate permission rules) PROVEN, fixed in 6404782
  (`permission_rules:`; shared files permission_rules.py AND the PARIS Permission Rule controller). Claim 5 (missing runtime tests)
  added: keeper scope, 1 % cap LARGE, recount grid.
- Red evidence run 49163340578; green paris-features 49164247522 (f4 172/172, f4g 63/63, unit PASS); paris-erp 49164929484 green and
  paris-pos-api 49164931691 green (both on 794c68a).

Left
- Other feature branches must copy BOTH shared files of 6404782 to get the claim 4 fix.

Not tested
- The D-075 `PARIS Stock Keeper` row path (paris-d075 not merged); claim 4 over the owner's HTTP sessions (password unknown on CI); stock
  figures copied onto other documents (sales invoice line "Available Qty", Stock Entry Detail) read by a counting manager.
