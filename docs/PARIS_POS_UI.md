# PARIS cashier screen (`/desk/paris-pos`)

Written by developer C on 28 Nov 2026 for ERPNext 16.60.0 / Frappe 16.60.2. Server contract: `docs/PARIS_POS_API.md`.
TEST data only. No paid service, no external CDN.

## Files
| File | What |
|---|---|
| `apps/paris_erp/paris_erp/paris_erp/page/paris_pos/paris_pos.{json,js,css}` | the desk page (plain JavaScript) |
| `apps/paris_erp/paris_erp/public/js/paris_pos_sw.js` | service worker: keeps the page loadable without internet |
| `apps/paris_erp/paris_erp/sw.py` + `hooks.page_renderer` | serves the worker at `/paris-pos-sw.js` |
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
  %. Above the caller's cap (`max_discount_percent_for_me`: cashier or PARIS Branch Manager) the entry is refused with
  the `DISCOUNT_OVER_LIMIT` message and the old value stays.
- Notes per line and per invoice.
- Customer: search cached customers by name or mobile, or a new one (name + mobile checked against
  `^01[0125][0-9]{8}$`). Balance and credit limit: live from `customer_balance` online; offline the cached values with
  "آخر تحديث". A new customer has no credit until a manager sets a limit (owner decision 1): the screen warns, the
  server refuses online (`CREDIT_LIMIT`), and an offline credit sale is kept and logged at sync.
- Payment: every profile mode except Gift Card, plus gift card (code, balance check, amount) and loyalty points;
  change and the credit remainder are shown. Gift card and loyalty are disabled offline with the reason shown.
- Server refusals are shown in Arabic by code (table `AR` in `paris_pos.js`), with the code and server text in small print.
- Returns (online): by number, or by date (+ mobile); choose quantities per line; refund mode Cash.
- Cash in/out (online): reason from the fixed list `PARIS Cash Move Reason` for that direction (read with
  `frappe.client.get_list`), free note; the server decides (`REASON_REQUIRED`, `REASON_UNKNOWN`). Above
  `cash_move_cap` the move waits for a manager (shown as such); a waiting move blocks the closing.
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
- **Page reload without internet**: the Page is a `system_page`, so Frappe 16 keeps its URL bare (`/desk/paris-pos`;
  otherwise the desk writes the module shell into it, `/desk/paris-erp/paris-pos`, outside the worker's scope; seen in
  run 46108624125). `/paris-pos-sw.js` (scope `/desk/paris-pos` only) keeps the page HTML, `/assets`,
  `/files` and the Page doctype description. Its cache name carries the build version; older caches are deleted on
  activate. Service workers need HTTPS or localhost (the Codespace URL is HTTPS).

## Shift
- Open (SHIFT-1, owner decision D-132, 20 Dec 2026): the screen calls the contract's `open_shift(pos_profile, opening_cash)`
  with the counted cash for the cash mode and 0 for the others. The cashier holds no Sales Manager role; the server checks him,
  locks, and makes the shift itself (docs/features/SHIFT1.md); any other route he takes meets the same checks. The screen refuses
  to open when bootstrap shows another open shift; the server refuses it too (SHIFT_OPEN_ELSEWHERE / SHIFT_ALREADY_OPEN).
- Close: the contract's `close_shift(preview=1)` shows opening, sales, drawer moves and the expected amount per mode;
  the cashier types the counted cash; `close_shift(counted)` closes. The screen blocks the closing while invoices wait
  to sync or a cash move waits for approval.

## Owner decisions D-025 on the screen
- **Return**: refund "same as the original payment" by default; another method needs the branch manager's approval
  ("طلب موافقة لطريقة رد أخرى", then the approval number). A sale of another branch is not found by number: the screen
  offers "طلب موافقة مدير الفرع" with a reason; after the manager approves (API `decide_return_approval`), the cashier
  types the approval number and presses "تحميل بالموافقة" to see that one sale's lines and return them.
- **Closing (blind count)**: the cashier sees no expected amount; he types the counted cash first. After the closing the
  screen shows, per mode, the expected amount (`#pp-close-expected-<mode>`), the counted amount and the difference
  (`#pp-close-diff-<mode>`). A branch manager on his own shift still sees the expected column before counting.
- **Cash out**: the dialog states the per-move cap and the shift limit; a move above the shift limit shows that it waits
  for the manager because of the shift total.

## Known limits
- The payable total assumes ERPNext's rounded total (whole pounds, banker's rounding on .5), as on the TEST site.
- Returns, cash moves, gift card and loyalty need the internet (no offline queue for them in the contract).
- Selling gift cards and approving cash moves are API-only (no screen in v1).
- Server defect found by U15b (run 46109518716): a return of a sale whose earned loyalty points were later redeemed is
  still refused by ERPNext ("Loyalty Points earned has been redeemed"), although the contract says the PARIS return
  path handles it. The screen shows the reason in Arabic (`LOYALTY_POINTS_USED`). For developer B.
- Offline reload needs one online visit first on that browser, and HTTPS (or localhost).
- Stock shown offline is the last cached value minus this device's own sales.
- Customer list is the whole customer table in the cache (fine for TEST; large real lists need paging).

## Owner trial (Codespace)
Set `trial/TARGET` to `paris` (`trial/EXTRA_APPS` already lists `paris_erp`), Stop and Start the Codespace, wait for
`READY (paris)` in `demo.log`, open port 8080, log in as `cashier@test.example` (password in `DEMO_LOGIN.txt`) and add
`/desk/paris-pos` to the end of the address.
