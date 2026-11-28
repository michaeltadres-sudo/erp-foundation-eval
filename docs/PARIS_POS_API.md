# PARIS cashier screen: server API (`paris_erp/api/pos.py`)

Written by developer B on 28 Nov 2026 for ERPNext 16.60.0 / Frappe 16.60.2. Part 1 records what was checked in the
source (shallow clones of `frappe/erpnext@v16.60.0` and `frappe/frappe@v16.60.2`). Part 2 is the contract the UI
developer builds against. Part 3 lists the tests (`tests/paris/pos_api_test.py`) and the decisions the owner must take.
TEST data only. No paid service. Nothing here talks to WhatsApp.

## Owner decision, 28 Nov 2026 05:08 (Michael): credit sales are allowed offline
- **Credit sales are allowed while offline.** They still need the customer's name and a valid Egyptian mobile.
- The cashier screen **shows the customer's current balance** (outstanding receivable) and **credit limit**.
  `bootstrap` caches both per customer with a `balance_as_of` time; `customer_balance` returns the live values online.
- Offline, the client shows the cached balance labelled with its "as of" time and **warns, but does not block**, when
  cached balance + the sale exceeds the limit.
- `sync_offline` **posts** an offline credit invoice even if the limit is now exceeded and logs a PARIS Sync Issue of
  type `credit_limit_exceeded` for review. An offline credit invoice already handed to the customer is never dropped or
  refused: if its name/phone is missing or invalid it is kept as a **Draft** with a `Credit` Sync Issue.
- Online credit sales keep the server-side credit limit check (`CREDIT_LIMIT`).
- This replaces open question Q2.

## Part 1. VERIFY findings (ERPNext v16.60.0 source)

| # | Question | Finding (file) | Consequence for PARIS |
|---|---|---|---|
| V1 | POS Invoice or Sales Invoice? | `POS Settings.invoice_type` is a Select `Sales Invoice` / `POS Invoice`, **default `Sales Invoice`** (`accounts/doctype/pos_settings/pos_settings.json`). It can only change while no POS Opening Entry is open, and only to Sales Invoice once every POS Invoice is consolidated (`pos_settings.py validate_invoice_type`). With `POS Invoice` selected, a non-return Sales Invoice with `is_created_using_pos=1` is refused ("Transactions using Sales Invoice in POS are disabled", `sales_invoice.py validate_created_using_pos`). | The API writes **Sales Invoice** (`is_pos=1`, `is_created_using_pos=1`, `update_stock=1`). Stock and ledger post at once; no consolidation at closing. `bootstrap` refuses with `POS_SETTINGS_INVOICE_TYPE` if the site is set to POS Invoice. |
| V2 | Session rule | `validate_pos_opening_entry`: exactly one **Open** POS Opening Entry for the profile, and its `period_start_date` must be **today**; otherwise "Outdated POS Opening Entry". The closing collects invoices by `owner == user`, `is_pos=1`, `pos_profile` and time window (`pos_closing_entry.py build_invoice_query`). | Every sale/return is posted by the cashier's own login inside the open shift. An offline invoice that syncs after its shift closed (or the next day) cannot be posted as a POS sale: it goes to the review log (see `sync_offline`). |
| V3 | Loyalty Program | Built in. `Loyalty Program` (single/multi tier, `collection_rules` with `collection_factor`, `conversion_factor`, `expiry_duration`, `expense_account`, `cost_center`, `auto_opt_in`). **Earning:** `SalesInvoice.on_submit -> make_loyalty_point_entry()` only when the invoice has `loyalty_program` set (not a return, not consolidated, not `dont_create_loyalty_points`); points = `(grand_total - loyalty_amount - returned) / collection_factor`. A return re-computes the original's points. **Redeeming:** `redeem_loyalty_points=1`, `loyalty_points=N`; `validate_loyalty_points()` checks the live balance ("You don't have enough Loyalty Points to redeem") and that the value is not above the total; `loyalty_amount` counts as paid (`taxes_and_totals.calculate_paid_amount`) and posts Dr `loyalty_redemption_account` (`make_loyalty_point_redemption_gle`). The server does **not** fill `loyalty_program` on the invoice from the customer; the desk JS does. | Use it as is. The API copies `Customer.loyalty_program` onto the invoice (earning works online and on sync). Redeeming goes through ERPNext's own validation, called only online (rule below). |
| V4 | Gift cards | **No prepaid gift card.** `Coupon Code.coupon_type` has `Promotional` / `Gift Card`, but a "Gift Card" coupon is only a coupon bound to one customer (`pricing_rule/utils.py validate_coupon_code`: "This Gift Card cannot be used by this customer") that applies a **Pricing Rule discount**; it has no stored balance, no top-up, no partial use. | Minimal custom design (below): doctype **PARIS Gift Card** (unique `card_code`, `balance`) + ledger **PARIS Gift Card Entry**; Mode of Payment **Gift Card** whose account is a liability-side account; issue/top-up post a Journal Entry Dr cash, Cr gift card liability. |
| V5 | Mode of Payment account | `ModeOfPayment.validate_accounts`: the default account must be a ledger of type **Bank, Cash or Receivable**. | The gift card account is `TEST Gift Card Liability` under Current Liabilities with `account_type = Bank` (a clearing account). The accountant should confirm the account (owner question Q5). |
| V6 | Credit sale on POS (`is_pos` with an unpaid part) | `validate_full_payment`: if paid + write-off < total, the submit is refused ("Partial Payment in POS Transactions are not allowed.") **unless `POS Profile.allow_partial_payment = 1`**. The rest is posted to the customer's receivable (`outstanding_amount`). | The PARIS profile must set `allow_partial_payment=1`. The API adds the PARIS rules on top (name + Egyptian mobile, credit limit) because ERPNext checks neither. |
| V7 | Customer credit limit | `Customer.credit_limits` (child `Customer Credit Limit`: company, credit_limit, bypass). `SalesInvoice.on_submit -> check_credit_limit` (non-returns) throws "Credit limit has been crossed" unless the user has the `Accounts Settings.credit_controller` role; **a limit of 0 means no limit** (`customer.py check_credit_limit: if not credit_limit: return`). | The API checks before inserting: outstanding (ERPNext `get_customer_outstanding`) + this unpaid amount must be ≤ limit. A customer with **no limit (0) gets no credit** in PARIS (safer reading; owner question Q1). For an offline credit sale posted above the limit at sync (owner decision), ERPNext's own check is skipped for that one document only (instance attribute) and a `credit_limit_exceeded` Sync Issue is logged. |
| V8 | Discount limit | `POS Profile` has **no maximum-discount field** in v16.60.0, only `allow_discount_change` / `allow_rate_change`, and these are enforced **only in the browser** (no server code reads them). `Item.max_discount` exists and is checked server-side per line (`selling_controller.validate_max_discount`). | New custom field `POS Profile.paris_max_discount_percent`. The API enforces it on every line, on the invoice discount, and on the effective total discount. Prices come from the server's Item Price, never from the client. |
| V9 | Cash in/out during a shift | **Not built in.** POS Opening Entry has only opening balances; POS Closing Entry expected = opening + invoice payments − change (`pos_closing_entry.py get_payments`). | Custom doctype **PARIS Cash Move** (In/Out, amount, reason required) posting a Journal Entry; the PARIS closing check (`cash_difference._server_numbers`) adds the shift's cash moves and gift-card cash to the expected amount, so a cash move is not booked as a shortage. |
| V10 | Item image | `Item.image` (Attach Image). Variants have their own `image`; when empty the template's image is the fallback. | `bootstrap`/`search`/`variant_grid` return `image` (variant, else template) as a site-relative URL. |
| V11 | `make_sales_return` | `erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return(source_name)` (and the POS Invoice twin) → `make_return_doc`; negative qty, `return_against`, `is_return=1`. `validate_returned_items` refuses more than returnable ("Cannot return more than {1} for Item {2}", `StockOverReturnError`). POS returns need negative payments (`verify_payment_amount_is_negative`). | `submit_return` builds on it, keeps only the chosen lines/qty, checks returnable qty first with a clear error, then lets ERPNext validate again. |
| V12 | Unique custom field | Frappe stores an empty value of a `unique` field as NULL (`document.py`), so ordinary invoices without a UUID do not collide. A collision raises `frappe.UniqueValidationError`. | `Sales Invoice.paris_client_uuid` (Data, unique, no_copy) carries idempotency; a concurrent duplicate is caught and answered with the existing invoice. |
| V13 | Whitelisted API typing | Frappe 16 validates annotated argument types of whitelisted methods in requests (`utils/typing_validations.py`). | All API arguments are annotated as `str` (JSON strings for structured input). |

## Part 2. API contract

All methods: `POST /api/method/paris_erp.api.pos.<method>` (form fields or JSON body), logged-in user (session or
token). The caller must be listed in the POS Profile's `applicable_for_users` (or be a System Manager), otherwise
`PERMISSION`. Money is in the profile currency (EGP), rounded to 2 decimals.

### Errors
A refusal is an HTTP 417 with `exc_type = "PARISPOSError"` and a message that **starts with `[CODE]`**, e.g.
`[CREDIT_PHONE_REQUIRED] A credit sale needs the customer's name and mobile number.` The UI reads the code between
the brackets. Codes:

| Code | When |
|---|---|
| `PERMISSION` | user not on the POS Profile |
| `POS_SETTINGS_INVOICE_TYPE` | POS Settings uses POS Invoice (PARIS needs Sales Invoice) |
| `NO_OPEN_SHIFT` | no Open POS Opening Entry for the profile and user, or it is not from today |
| `BAD_PAYLOAD` | missing/invalid field (message names it) |
| `UNKNOWN_ITEM` / `ITEM_NOT_FOUND` | item code or barcode unknown |
| `NO_PRICE` | item has no price in the profile's price list |
| `DISCOUNT_OVER_LIMIT` | a line, invoice or total discount above `paris_max_discount_percent` |
| `CREDIT_NOT_ALLOWED` | unpaid amount > 0 but the profile does not allow partial payment |
| `CREDIT_PHONE_REQUIRED` | credit sale without customer name or mobile |
| `BAD_PHONE` | mobile does not match `^01[0125][0-9]{8}$` (any sale where a phone is given) |
| `CREDIT_LIMIT` | outstanding + unpaid > the customer's credit limit, or the customer has no limit |
| `PAYMENT_TOO_LOW` / `PAYMENT_TOO_HIGH` | cash-sale payments below the total; non-cash payments above the total (change is cash only) |
| `INSUFFICIENT_STOCK` | qty > on-hand in the profile warehouse |
| `LOYALTY_OFFLINE` / `GIFT_CARD_OFFLINE` | redemption sent with `offline: 1` or inside `sync_offline` |
| `LOYALTY_BALANCE` | not enough live points, or no loyalty program |
| `GIFT_CARD_UNKNOWN` / `GIFT_CARD_BALANCE` / `GIFT_CARD_EXISTS` | card not found or disabled / overspend / issuing an existing code |
| `RETURN_QTY` | returning more than sold minus already returned |
| `REASON_REQUIRED` | cash move without a reason |

### `bootstrap(pos_profile, since=None)` → offline cache
```json
{"server_time": "2026-11-28 10:00:00", "invoice_doctype": "Sales Invoice",
 "profile": {"name": "...", "company": "...", "warehouse": "...", "price_list": "...", "currency": "EGP",
             "max_discount_percent": 15, "allow_credit": 1, "default_customer": "TEST Walk-in Customer",
             "loyalty_enabled": 1},
 "open_shift": {"name": "POS-OPE-...", "period_start_date": "..."} | null,
 "payment_modes": [{"mode_of_payment": "Cash", "type": "Cash", "default": 1}, {"mode_of_payment": "Gift Card", "type": "General", "default": 0}],
 "items": [{"item_code": "TEST-M01-BLK-M", "item_name": "...", "template": "TEST-M01", "attributes": {"TEST Color": "BLK", "TEST Size": "M"},
            "barcodes": ["2901..."], "price": 220.0, "stock": 4, "image": "/files/x.jpg" | null}],
 "templates": [{"template": "TEST-M01", "item_name": "...", "image": null, "colors": ["BLK", ...], "sizes": ["S", ...]}],
 "customers": [{"customer": "...", "customer_name": "...", "mobile": "01012345678", "loyalty_points": 120, "loyalty_program": "...",
                "outstanding": 350.0, "credit_limit": 1000.0, "balance_as_of": "2026-11-28 10:00:00"}]}
```
`since` (datetime) limits `items`/`customers` to rows modified after it (delta refresh); stock and price are always
current values. Gift-card balances are **not** cached (online only).

### `customer_balance(customer, pos_profile=None)` → live balance (online)
`{"customer", "company", "outstanding", "credit_limit", "available_credit", "balance_as_of"}`. `outstanding` is
ERPNext's `get_customer_outstanding` (ledger-based); `credit_limit` 0 means the customer has no credit.

### `search_items(pos_profile, query, limit=20)` → `{"items": [<item rows as in bootstrap>]}`
Matches item code, item name, template and barcode (LIKE `%query%`), variants only, enabled items only.

### `scan_barcode(pos_profile, barcode)` → `{"item": <item row>}` or `ITEM_NOT_FOUND`.

### `variant_grid(pos_profile, template)` → colour × size grid with stock
```json
{"template": "TEST-M01", "colors": ["BLK","WHT"], "sizes": ["S","M"],
 "cells": [{"color": "BLK", "size": "M", "item_code": "TEST-M01-BLK-M", "price": 220.0, "stock": 4, "image": null}]}
```
The colour attribute is the one whose name contains "Color"/"Colour", the size attribute the one containing "Size"
(configurable later in PARIS Settings).

### `submit_invoice(payload)` → the sale (online)
`payload` (JSON):
```json
{"client_uuid": "6f1c...-uuid4", "pos_profile": "TEST POS API", "offline": 0,
 "customer": "optional existing Customer id", "customer_name": "optional", "customer_phone": "optional 01xxxxxxxxx",
 "items": [{"item_code": "TEST-M01-BLK-M", "qty": 1, "discount_percentage": 0, "note": "optional line note"}],
 "discount_percentage": 0, "note": "optional invoice note",
 "payments": [{"mode_of_payment": "Cash", "amount": 300}],
 "redeem_loyalty_points": 0, "gift_card": {"card_code": "GC-...", "amount": 100} | null,
 "send_whatsapp": 0}
```
Rules, in the order the server checks them (all before anything is written):
1. **Idempotency.** A `client_uuid` already stored on a Sales Invoice → return that invoice with `"status": "duplicate"`
   (no second invoice, no second stock move). A concurrent duplicate that hits the unique key is answered the same way.
2. Shift open for the profile and user (V2), Sales Invoice mode (V1).
3. **Customer.** `customer_phone`, when given, must match `^01[0125][0-9]{8}$` (`BAD_PHONE`). If `customer` is given it
   is used; else a phone finds the Customer whose `paris_mobile` equals it, or creates one (`customer_name` required,
   group/territory from the default customer, credit limit from `PARIS Settings.default_credit_limit`); else the
   profile's default customer (walk-in). The name and phone are stored on the invoice (`paris_customer_name`,
   `paris_customer_phone`) and printed.
4. **Prices** from the profile's price list on the server (`NO_PRICE`); client prices are ignored.
5. **Discounts.** Each line `discount_percentage`, the invoice `discount_percentage`, and the effective total
   discount ((price-list total − grand total) / price-list total) must each be ≤ `paris_max_discount_percent`
   (`DISCOUNT_OVER_LIMIT`). A profile without the field set allows 0 %.
6. **Stock.** Each item's total qty ≤ on-hand in the profile warehouse (`INSUFFICIENT_STOCK`); ERPNext's negative-stock
   check stays as the final guard.
7. **Redemptions** (online only; `offline: 1` → `LOYALTY_OFFLINE`/`GIFT_CARD_OFFLINE`). Loyalty: the live points are
   checked by ERPNext's `validate_loyalty_points` (`LOYALTY_BALANCE`). Gift card: the card row is locked
   (`SELECT … FOR UPDATE`) and `amount ≤ balance` (`GIFT_CARD_BALANCE`); it becomes a payment row with mode
   `Gift Card`, and a ledger entry −amount is written in the same transaction.
8. **Payments / change / credit.** `paid = Σ payments + gift card + loyalty amount`. Change = paid − total, only if
   the excess ≤ the Cash payments (`PAYMENT_TOO_HIGH` otherwise). If paid < total it is a **credit sale**: profile must
   allow partial payment (`CREDIT_NOT_ALLOWED`), name **and** a valid mobile are required (`CREDIT_PHONE_REQUIRED`,
   `BAD_PHONE`), the walk-in customer is never used for credit, and outstanding + unpaid ≤ the customer's limit
   (`CREDIT_LIMIT`).
9. Insert + submit the Sales Invoice (one DB transaction). Notes → `paris_invoice_note` / item `paris_line_note`.
   Loyalty program copied from the customer (earning). If `send_whatsapp` and a phone → `queue_whatsapp_invoice`.

Response:
```json
{"status": "created" | "duplicate", "invoice": "ACC-SINV-2026-00001", "docstatus": 1, "customer": "...",
 "customer_name": "...", "customer_phone": "...", "grand_total": 500.0, "paid_amount": 600.0, "change_amount": 100.0,
 "outstanding_amount": 0.0, "loyalty_points_redeemed": 0, "gift_card_balance": null, "whatsapp_message": null}
```

### `find_invoice_for_return(pos_profile, invoice=None, date=None, phone=None)`
By number (exact) or by posting date (and optional phone). Returns up to 50 submitted non-return invoices of the
profile:
`{"invoices": [{"invoice", "posting_date", "customer_name", "customer_phone", "grand_total", "lines": [{"row": "<Sales Invoice Item name>", "item_code", "qty", "returned_qty", "returnable_qty", "rate", "image"}]}]}`

### `submit_return(payload)`
```json
{"client_uuid": "...", "pos_profile": "...", "original_invoice": "ACC-SINV-...",
 "lines": [{"row": "<Sales Invoice Item name>", "qty": 1}], "refund_mode": "Cash", "note": "optional"}
```
Checks qty ≤ returnable per row (`RETURN_QTY`), then `make_sales_return`, keeps only the chosen rows with qty −n,
refund = the return total in `refund_mode` (default Cash), submits. Idempotent by `client_uuid`. Response:
`{"status": "created"|"duplicate", "return_invoice", "return_against", "grand_total" (negative), "refund": {"mode", "amount"}}`.
Loyalty points of the original are recomputed by ERPNext (V3). Refund to a gift card is not offered in v1.

### `cash_move(pos_profile, direction, amount, reason, client_uuid=None)`
`direction` is `in` or `out`; `amount` > 0; `reason` non-empty after trimming (`REASON_REQUIRED`). Creates and submits a
**PARIS Cash Move** linked to the open shift and a Journal Entry: out = Dr `Company.paris_cash_move_account`, Cr the
profile's Cash account; in = the reverse. Idempotent by `client_uuid`. Response: `{"status", "cash_move", "journal_entry", "drawer_effect": ±amount}`.
The PARIS closing check includes these moves in the expected cash.

### Loyalty
- Earning: automatic on every submitted invoice whose customer has a loyalty program (online and in `sync_offline`).
- `loyalty_balance(customer)` → `{"customer", "loyalty_program", "points", "conversion_factor", "value"}` (live).
- Redeeming: `submit_invoice` with `redeem_loyalty_points: N` (online only, live check).

### Gift card
- `gift_card_issue(pos_profile, card_code, amount, mode_of_payment="Cash", customer=None, client_uuid=None)` → new card,
  ledger +amount, JE Dr payment account / Cr gift card liability, inside the open shift. `GIFT_CARD_EXISTS` if the code exists.
- `gift_card_topup(pos_profile, card_code, amount, mode_of_payment="Cash", client_uuid=None)` → ledger +amount, same JE.
- `gift_card_balance(card_code)` → `{"card_code", "balance", "status"}` (live).
- Redeem: `submit_invoice` with `gift_card: {card_code, amount}` (online only). Cancelling the invoice writes a
  reversing ledger entry. A Sales Invoice with a `Gift Card` payment that did not come through this API is refused on
  submit (hook), so the balance cannot be bypassed.

### `sync_offline(batch)`
`batch` = JSON list of `submit_invoice` payloads made offline, each with `client_uuid` and `offline_created_at`.
Each entry is processed independently (one bad entry never blocks the rest) and returns one result:
| Case | Result | Stored |
|---|---|---|
| UUID already synced and submitted | `duplicate` + invoice | nothing new |
| UUID already synced as a Draft under review | `review` + the same draft invoice + code of its open issue | nothing new |
| Loyalty or gift-card redemption in the batch | `refused`, code `LOYALTY_OFFLINE`/`GIFT_CARD_OFFLINE` | PARIS Sync Issue (`Offline Redemption`) with the payload |
| Stock now short in the branch | `review`, invoice saved as **Draft** with the UUID | PARIS Sync Issue (`Stock`) with item, needed, on hand |
| Price changed since the cache | `created` at the **offline price** (what the customer paid) | PARIS Sync Issue (`Price`) with old/new price |
| Credit sale, limit now exceeded (owner decision) | `created` (posted), code `CREDIT_LIMIT_EXCEEDED` | PARIS Sync Issue (`credit_limit_exceeded`) with limit, outstanding before, unpaid, over-by |
| Credit sale without name / valid mobile, or profile without credit | `review`, invoice kept as **Draft** | PARIS Sync Issue (`Credit`) |
| No shift open / other validation error | `refused` | PARIS Sync Issue (`Session` / `Error`) with the full payload |
| Otherwise | `created` | invoice |
Response: `{"results": [{"client_uuid", "status": "created"|"duplicate"|"review"|"refused", "invoice", "code", "issue"}]}`.
A retried batch returns the same invoices and does not create a second Sync Issue for the same UUID and type.

### `queue_whatsapp_invoice(invoice)` (stub)
Creates (once per invoice) a **PARIS WhatsApp Message** with `status = Pending`, the phone from the invoice and a
plain-text summary. **No message is sent**: no external service is connected; choosing and paying for one needs the
owner's approval. Response `{"message": "<name>", "status": "Pending", "created": true|false}`; `BAD_PAYLOAD` when the
invoice has no phone.

### New data (all module "PARIS ERP")
- Custom fields: `Sales Invoice.paris_client_uuid` (unique, no_copy), `paris_customer_name`, `paris_customer_phone`,
  `paris_invoice_note`, `paris_offline_created_at`; `Sales Invoice Item.paris_line_note`; `Customer.paris_mobile`
  (unique); `POS Profile.paris_max_discount_percent`; `Company.paris_cash_move_account`.
- Doctypes: `PARIS Sync Issue`, `PARIS Cash Move` (submittable), `PARIS Gift Card`, `PARIS Gift Card Entry`,
  `PARIS WhatsApp Message`. `PARIS Settings` gains `default_credit_limit`.

## Part 3. Tests and open questions
Tests: `tests/paris/pos_api_test.py` (REST, TEST data, branch `TEST-WH-BR4`, profile `TEST POS API`), run by
`.github/workflows/paris-pos-api.yml`. Each prints `CHECK paris_pos <name>=PASS|FAIL|NOT TESTED expected=… actual=…`.
Pure rules (phone, discount, payment/change maths) are unit-tested in `tests/paris/test_pos_logic.py`.

Open questions for the owner:
- Q1 Credit limit for new customers: PARIS gives no credit to a customer with no limit. What default limit?
- Q2 (answered 28 Nov: offline credit allowed, posted at sync, over-limit logged.)
- Q3 Offline sale that syncs after the shift is closed: kept as a Draft + review item. Who reviews, and how fast?
- Q4 Discount limit: one percentage per POS Profile (current), or per role (cashier vs branch manager)?
- Q5 Gift card accounting: liability clearing account (Bank type, V5); confirm with the accountant. Expiry? Refund of a return to a gift card?
- Q6 Cash move reasons: free text to one account (current) or a fixed list mapped to accounts (e.g. expenses, owner withdrawal)?
- Q7 WhatsApp provider (Green-API or other): cost and approval before anything is connected.
