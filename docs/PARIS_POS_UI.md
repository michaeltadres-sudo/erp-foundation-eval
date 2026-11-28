# PARIS cashier screen (`/desk/paris-pos`)

Written by developer C on 28 Nov 2026 for ERPNext 16.60.0 / Frappe 16.60.2. Server contract: `docs/PARIS_POS_API.md`.
TEST data only. No paid service, no external CDN.

## Files
| File | What |
|---|---|
| `apps/paris_erp/paris_erp/paris_erp/page/paris_pos/paris_pos.{json,js,css}` | the desk page (plain JavaScript) |
| `apps/paris_erp/paris_erp/public/js/paris_pos_sw.js` | service worker: keeps the page loadable without internet |
| `apps/paris_erp/paris_erp/sw.py` + `hooks.page_renderer` | serves the worker at `/paris-pos-sw.js` |
| `apps/paris_erp/paris_erp/api/shift.py` | `open_shift`, `shift_summary`, `close_shift` (contract gap, below) |
| `tests/paris/pos_ui_e2e.py`, `tests/paris/pos_ui_setup.py` | Playwright e2e (U01-U19) and its TEST masters |
| `.github/workflows/paris-pos-ui.yml` | `static` on push; `e2e` on manual dispatch |

## VERIFY: Vue 3 or plain JS
Frappe 16.60.2 bundles Vue 3 (`esbuild/esbuild.js` loads `esbuild-plugin-vue3`; `vue ^3.5.13` in `package.json`), so a
`.vue` bundle would work, but only after `bench build --app paris_erp` and copying the built files and a merged
`assets.json` into every container (what `posawesome_runtime.sh` does). A desk page's own `.js`/`.css` are read from the
app folder by `Page.load_assets()` and sent with `getpage` (then kept in `localStorage["_page:paris-pos"]`), so plain
JavaScript needs **no build step and no asset copy**. Chosen: plain JS. `scripts/app_runtime.sh` is unchanged (its
`migrate` syncs the Page).

## Screen
- Scanner: keys less than 60 ms apart, at least 4 characters, ending in Enter = a scan, anywhere on the page (also when
  a text box has focus; the scanned characters are removed from it). Slow typing is never taken as a scan.
- Search by code, name, model or barcode (local cache first, `search_items` online when the cache has nothing).
- Model tiles with picture (or a coloured tile with the model code); tapping opens the colour x size grid from
  `variant_grid` (online) or the cache; a cell with zero stock is disabled.
- Tabs: several open invoices; a new tab parks the current one. Tabs and their lines are kept on the device
  (localStorage at once, IndexedDB shortly after) and survive a reload. Paying closes only the paid tab.
- Number pad: quantity, line discount %, price (turned into a discount; never above the list price), invoice discount
  %. Above `max_discount_percent` the entry is refused with the `DISCOUNT_OVER_LIMIT` message and the old value stays.
- Notes per line and per invoice.
- Customer: search cached customers by name or mobile, or a new one (name + mobile checked against
  `^01[0125][0-9]{8}$`). Balance and credit limit: live from `customer_balance` online; offline the cached values with
  "آخر تحديث".
- Payment: every profile mode except Gift Card, plus gift card (code, balance check, amount) and loyalty points;
  change and the credit remainder are shown. Gift card and loyalty are disabled offline with the reason shown.
- Server refusals are shown in Arabic by code (table `AR` in `paris_pos.js`), with the code and server text in small print.
- Returns (online): by number, or by date (+ mobile); choose quantities per line; refund mode Cash.
- Cash in/out (online) with a reason; the server decides (`REASON_REQUIRED`).
- WhatsApp button on the finished sale calls the stub `queue_whatsapp_invoice` (nothing is sent).
- 80 mm receipt (`@page size 80mm`), with the customer's name and mobile; offline receipts say "غير مُرحّلة".

## Offline
- **Bootstrap cache**: IndexedDB `paris_pos`, store `kv`, key `boot::<site>::<server build _version_number>::<hash of app
  versions>::<schema>::<profile>`. On every start, every other `boot::` key is deleted, so data from an older build,
  another site or another profile is never used (the POS Awesome stale "Not found" case).
- **Queue**: store `queue`, key = the invoice's `client_uuid`. Never deleted while not synced; synced entries without a
  review code are removed after 3 days. Sent with `sync_offline` when back online (on the `online` event, every 20 s while
  something is pending, and with the "مزامنة" button). A lost answer is safe: the server answers `duplicate`.
- Offline the screen applies the server's credit rules itself (name + valid mobile, profile allows credit) and only
  **warns** when cached balance + unsent credit + this sale is over the limit (owner decision 28 Nov).
- Sync panel: pending, review and refused entries with the server's code (e.g. `CREDIT_LIMIT_EXCEEDED`) and Sync Issue.
- **Page reload without internet**: `/paris-pos-sw.js` (scope `/desk/paris-pos` only) keeps the page HTML, `/assets`,
  `/files` and the Page doctype description. Its cache name carries the build version; older caches are deleted on
  activate. Service workers need HTTPS or localhost (the Codespace URL is HTTPS).

## Contract gap: shift
`docs/PARIS_POS_API.md` has no shift methods (bootstrap only reports `open_shift`), and the cashier cannot compute the
expected cash alone (gift-card cash is in `PARIS Gift Card Entry`, readable by Accounts Manager only). `api/shift.py`
adds three thin methods that reuse the contract's checks and `cash_difference._server_numbers`, the same function the
PARIS closing check runs, so the expected amount shown is the one the server accepts:
`open_shift(pos_profile, opening_cash)`, `shift_summary(pos_profile)`, `close_shift(pos_profile, counted)`.
New code `SHIFT_OPEN_ELSEWHERE`. Developer B should review and fold them into the contract. Closing is blocked on the
screen while invoices are waiting to sync.

## Known limits
- The payable total assumes ERPNext's rounded total (whole pounds, banker's rounding on .5), as on the TEST site.
- Returns, cash moves, gift card and loyalty need the internet (no offline queue for them in the contract).
- Offline reload needs one online visit first on that browser, and HTTPS (or localhost).
- Stock shown offline is the last cached value minus this device's own sales.
- Customer list is the whole customer table in the cache (fine for TEST; large real lists need paging).

## Owner trial (Codespace)
Set `trial/TARGET` to `paris` (`trial/EXTRA_APPS` already lists `paris_erp`), Stop and Start the Codespace, wait for
`READY (paris)` in `demo.log`, open port 8080, log in as `cashier@test.example` (password in `DEMO_LOGIN.txt`) and add
`/desk/paris-pos` to the end of the address.
