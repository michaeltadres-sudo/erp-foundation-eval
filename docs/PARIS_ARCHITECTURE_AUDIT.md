# PARIS ERP – Independent Architecture Audit

- Date: 29 Nov 2026. Auditor: independent architect (report only; no code, branch or data was changed).
- Code audited: `michaeltadres-sudo/erp-foundation-eval` at commit **957d525** (`957d525c26761701bd6a5e69eaab452cd7296be4`, branch paris-audit head, 133 commits on top of `origin/main`). Every file:line below is at 957d525 unless it says otherwise.
- Upstream used for comparison (all checked with `git describe`):
  - Frappe **v16.60.2**: `/home/claude/src-ref/frappe` (clean).
  - ERPNext **v16.60.0**: `/home/claude/arch-audit/upstream/erpnext`. This is a fresh shallow clone of the tag. `/home/claude/src-ref/erpnext` does not exist.
  - Upgrade-drift targets: Frappe **v16.61.0** at `/home/claude/arch-audit/upstream/frappe-16.61.0` and ERPNext **v16.61.0** at `/home/claude/arch-audit/upstream/erpnext-16.61.0`. Both are fresh shallow clones.
  - Note: `/home/claude/erpnext-src` describes itself as v16.61.0, but it is a **sparse checkout with only 39 .py files** (the full tag has 2,967). It is **not usable** for comparison. Running the PARIS aggregate scan on it gives a false "smaller" result.
- Method: static reading, AST scans and diffs. My scripts are in `/home/claude/arch-audit/tools/` (`check_targets.py`, `wl.py`, `aos.py`). Scan outputs are `scan60.json`, `scan61.json`, `aos60.json`, `aos61.json` and `wl_*.txt` in `/home/claude/arch-audit/`. **No runtime test was run.** Every runtime consequence below is marked **NOT VERIFIED (runtime)**.

---

## Executive summary

**Verdict on upgradeability: upgradeable with discipline. Conditionally YES for 16.x patch releases, NOT "drop-in".**

- **Good:**
  - Nothing in ERPNext or Frappe is edited. That holds for the repo, for CI and at runtime.
  - CI runs the stock `frappe/erpnext:v16.60.0` image and copies only `apps/paris_erp` in.
  - No `fix_pos.py`, `patch1.py` or `patch2.py` exists anywhere in the tree or in its git history.
  - No upstream module attribute is reassigned and there is no `setattr` on upstream code.
  - All customization goes through supported Frappe hooks, Custom Fields, Property Setters, Custom DocPerms and the app's own 14 doctypes.
- **The cost:** a large guard layer that depends on upstream internals.
  - The hooks contain **43 `override_whitelisted_methods`**, **81 doc_event handlers on 21 doctypes (including `"*"`)**, **19 permission-query hooks**, **18 has_permission hooks**, a global `before_request`, two `after_request` hooks and one `override_doctype_class`.
  - The blind-count / owner-figures rules are a **block-list of upstream method paths and doctypes**. Every upstream release must be re-scanned against it.
  - The standing D-032(1) scan works. Run on 16.61.0, it **already FAILS**: there is 1 new unreviewed balance method and 4 new onload keys. So **16.61.0 cannot be adopted without a review step.**

**Top 5 risks**

1. **The guards run before authentication for API-key, token and OAuth requests (HIGH, security).**
   - Frappe runs `before_request` hooks inside `init_request()` (frappe `app.py:219-220`). That is before `validate_auth()` (`app.py:116`). `validate_auth()` is what sets the user for `Authorization: token|Basic|Bearer` requests (frappe `auth.py:634-657`).
   - So for such requests `frappe.session.user` is `Guest` when `paris_erp.blind.before_request` runs. Everything it enforces only there is skipped:
     - all D-036 owner-only figures (`company_wide_guard`);
     - the NO_READ doctypes (GL Entry, Payment Entry, Journal Entry, Mode of Payment);
     - prints of shift documents;
     - the R8-3 document methods;
     - the Data Import export refusal;
     - the PARIS-limit change refusal;
     - the `/api/v2/mcp` refusal;
     - the owner-account methods (`impersonate`, `reset_otp_secret`).
   - A non-owner System Manager can issue himself API keys (`frappe.core.doctype.user.user.generate_keys`, `frappe.only_for("System Manager")`, user.py:1616-1631). That fully defeats D-036.
   - The blind-count rules that also live in method wrappers, query hooks, doc_events and has_permission still hold.
   - No PARIS test uses token authentication. NOT VERIFIED (runtime).
2. **The block-list security model must follow upstream (HIGH, upgrade).**
   - About 75 upstream dotted method names are hard-coded across `blind.py`, `guarded_methods.py` and `overrides.py`. Six of them already do not exist, or are not whitelisted, at the pinned version (see answer 6).
   - Between 16.60 and 16.61, 7 new ERPNext and 8 new Frappe whitelisted methods appeared, including stock valuation pages, guest "flow" APIs and bulk role assignment.
   - The scan catches money aggregates. It does not catch new routes, new data shapes or stale entries.
3. **`override_whitelisted_methods` is "last app wins" (MEDIUM-HIGH, upgrade and security).**
   - `frappe.override_whitelisted_method` returns `overrides[-1]` (frappe `__init__.py:1581-1584`).
   - Any app installed after paris_erp that overrides one of the 43 methods silently removes the PARIS method-level guard. Common candidates are report and print apps, and ERPNext itself: 16.61 added its own override entry.
   - Nothing checks this at install or migrate.
4. **Logic depends on non-public ERPNext internals and behaviour (MEDIUM, upgrade).**
   - Examples: `get_session_invoices`, `get_change_payment_row`, `get_bank_cash_account`, the commit inside `create_merge_logs`, and the loyalty return path that PARIS suppresses and rewrites with raw SQL in `returns.py`.
   - There are also raw SQL reads and locks on upstream tables (`tabGL Entry`, `tabLoyalty Point Entry`, `tabSales Invoice Item`, `tabPOS Opening/Closing Entry`, `tabCustomer`).
   - The A1 "upgrade watch-list" required by `docs/PARIS_ARCHITECTURE_REQUIREMENTS.md` (main) does not exist, and the A8 compat job does not exist either.
5. **Maintenance load and per-request cost (MEDIUM, maintainability and performance).**
   - 5,823 lines of app Python. About 2,234 of them (38%) are security guards.
   - `api/pos.py` alone is 1,725 lines with 23 endpoints, and the cashier page JS is 2,196 lines.
   - Every request by a branch user runs the global `before_request`. For a blind user, the open-shift SQL (`shift_guard.open_shifts`) runs several times per request and is not memoised.
   - `bootstrap` scans the whole company's `tabGL Entry` grouped by party on every call (`api/pos.py:418-421`).
   - The test suite is 12,853 lines, but integration runs are manual dispatch only.

---

## 1. ERPNext / Frappe used as-is

| Area | Used how | Evidence (957d525) |
|---|---|---|
| **Sales Invoice** (POS mode) | Every sale is a stock `Sales Invoice` with `is_pos=1, is_created_using_pos=1, update_stock=1`. ERPNext computes taxes, discounts, GL, stock and payments. | `api/pos.py:652-671` (`submit_invoice` at 749); `doc.insert()`/`doc.submit()` 675, 706 |
| **POS Settings** | Requires `invoice_type = Sales Invoice` | `api/pos.py:93-96` |
| **POS Profile** (+ POS Profile User, payments, warehouse) | Master of a terminal. `warehouse` is "the branch"; users listed are the branch staff. | `branch.py:1-20, 42-64`; `api/pos.py:87` |
| **POS Opening Entry** | Opened by ERPNext's own whitelisted `erpnext.selling.page.point_of_sale.point_of_sale.create_opening_voucher` called from the PARIS page | `paris_pos.js:13`; upstream `point_of_sale.py:386-407` (unchanged in 16.61) |
| **POS Closing Entry** | Stock doctype and submit/cancel logic. PARIS fills it (`close_shift`), ERPNext validates and submits it. | `api/pos.py:1339-1349` |
| **GL / Journal Entry** | ERPNext posts all invoice GL. PARIS creates stock Journal Entries for gift cards, cash moves and cash differences. | `api/pos.py:1386-1393`; `cash_difference.py:129-168`; `paris_cash_move.py:77-96` |
| **Stock** | Stock moves via `update_stock` on Sales Invoice and returns; stock read from `Bin` | `api/pos.py:230-234` |
| **Returns** | ERPNext `make_sales_return` (whitelisted) builds the return document | `api/pos.py:1025, 1078` |
| **Loyalty Program / Loyalty Point Entry** | Used as-is for earning and redemption (`get_loyalty_details`, `redeem_loyalty_points`) | `api/pos.py:395-401, 676-682`; `returns.py` (return side is changed, see 4) |
| **Customer credit** | `get_credit_limit`, `get_customer_outstanding` | `api/pos.py:432-438, 731-734` |
| **Items / variants / barcodes / Item Price / Price List / Item Group** | Read as-is | `api/pos.py:236-271, 344-371` |
| **Mode of Payment / accounts / accounting dimensions** | `get_bank_cash_account`, `get_accounting_dimensions` | `api/pos.py:191-193`; `cash_difference.py:134,152` |
| **Roles and permissions engine** | Custom DocPerm via `add_permission` / `update_permission_property`; permlevel 1 | `install.py:82-144` |
| **Custom Field / Property Setter** | 23 Custom Fields on 8 doctypes (fixtures); 4 Property Setters (1 `search_index`, 3 `permlevel` on Company) | `fixtures/custom_field.json`; `install.py:46-59, 118-131` |
| **Reports, Report Builder, Data Import, number cards, dashboards** | Used as-is by accountants and the owner; guarded for branch staff and non-owner System Managers | `hooks.py:145-172`; `blind.py` |
| **Version / track_changes** | Still active on Sales Invoice, Item Price, Customer, POS Opening/Closing Entry (upstream `track_changes: 1`) | upstream JSONs |
| **Desk page framework, print (Sales Invoice receipt), scheduler, background jobs** | `frappe.pages["paris-pos"]`, `scheduler_events` cron, `frappe.enqueue` | `paris_pos.js:2193`; `hooks.py:100`; `audit_log.py:52` |
| **Gift-card-like structures** | **Not** used: ERPNext Coupon Code (`coupon_type` "Promotional / Gift Card") is a discount coupon with no balance | `gift_card.py` docstring; upstream `coupon_code.json:43` |
| **ERPNext POS page (`/app/point-of-sale`) and POS Invoice** | Not used for selling. POS Invoice is blocked by `pos_guard` hooks. Only `create_opening_voucher` from it is reused. | `hooks.py:65-71` |

## 2. Modifications of upstream code

**(a) Upstream file edits: NONE found.**
- The repo has no `apps/erpnext` or `apps/frappe` (`git ls-tree -r 957d525`).
- `git log --all --name-only` shows no `fix_pos.py`, `patch1.py`, `patch2.py`, or any path under `apps/erpnext` or `apps/frappe`.
- CI and scripts:
  - Every PARIS workflow pulls the stock image `frappe/erpnext:v16.60.0` (`paris-audit.yml:101`, `paris-pos-api.yml:91`, `paris-pos-ui.yml:69`, `paris-erp.yml:106`, `scripts/demo_up.sh:137`). The only `sed` on upstream material rewrites the image tag in `frappe_docker/pwd.yml`.
  - The app is copied and pip-installed into the running containers by `scripts/app_runtime.sh:51-60`. That script refuses the names `frappe`, `erpnext` and `posawesome` (lines 36-38).
  - All other `sed -i` in CI are **mutation tests on paris_erp's own files** (`paris-audit.yml:76-82`, `paris-pos-api.yml:62-76`, `paris-erp.yml:79-90`).
  - `scripts/apps_txt.sh` edits only `sites/apps.txt`, which is site config.
  - The eta and posawesome workflows build separate images for other evaluations. They do not patch upstream either.

**(b) Runtime monkeypatches: NONE on upstream modules.**
- A grep for module-level `frappe.X = ...` / `erpnext.X = ...` and for `setattr(` returns no hits on upstream attributes.
- Runtime state that is touched (not code, but still internals):
  - `frappe.session.user` is temporarily reassigned while deferred audit rows are written (`audit_log.py:60-69, 72-89`, restored in `finally`).
  - `frappe.local.message_log = []` is cleared before throwing, at 19 sites.
  - App-owned `frappe.local.paris_*` / `frappe.flags.paris_*` keys.
- Import-time behaviour: `hooks.py:170-172` imports `paris_erp.guarded_methods` to generate 23 override entries, and `overrides.py:197-198` generates the wrapper functions into its own module globals. Both are app-local, not patches.

**(c) Supported override mechanisms used (counted from `hooks.py` by importing it):**

| Mechanism | Count | Where |
|---|---|---|
| `override_whitelisted_methods` | **43** (20 written out + 16 balance + 7 creator methods generated) | `hooks.py:145-172`; wrappers `overrides.py:37-198` |
| `override_doctype_class` | 1 (`Company` → `PARISCompany`, overrides `as_dict`) | `hooks.py:143`; `overrides.py:210-216` |
| `doc_events` | 21 doctypes, 68 event slots, **81 handler references**. Includes `"*"`: `onload` (blind.strip_onload) and `before_insert/validate/before_update_after_submit/on_trash` (child_guard.refuse_alone) for **every** doctype. | `hooks.py:28-94, 174-179` |
| `permission_query_conditions` / `has_permission` | 19 / 18 | `hooks.py:108-139` |
| `before_request` / `after_request` | 1 / 2 | `hooks.py:98, 140` |
| `doctype_js` | 2 (POS Closing Entry, Journal Entry: cancel-all ignore list) | `hooks.py:21-24` |
| `page_renderer` | 1 (`/paris-pos-sw.js`) | `hooks.py:134`; `sw.py` |
| `scheduler_events` | 1 cron (`15 0 * * *`) | `hooks.py:100` |
| `fixtures` | Custom Field (module PARIS ERP) | `hooks.py:17` |
| Custom Fields / Property Setters / Custom DocPerm | 23 / 4 / 25 (doctype, role, level) rules | fixtures; `install.py` |
| Patches | 2 (index, setup-mode expiry) | `patches.txt` |

## 3. Built from scratch

- **Cashier screen** `/desk/paris-pos`: a desk Page with 2,196 lines of plain JS, its own CSS (187 lines), an IndexedDB offline store and a service worker (`public/js/paris_pos_sw.js`, 121 lines) served at the site root by a custom page renderer (`sw.py`).
- **Cashier API** `paris_erp.api.pos`: 1,725 lines, **23 whitelisted endpoints**, covering:
  - bootstrap, search and scan;
  - variant grid, loyalty, gift-card and customer balance;
  - submit_invoice and the return flow (find, request, decide, submit);
  - cash moves and their approval or cancel;
  - close_shift and shift_summary;
  - gift card issue, top-up, cancel and reconcile;
  - sync_offline and the WhatsApp queue.
- **14 doctypes**:
  - PARIS Audit Log, PARIS Audit Log Access;
  - PARIS Branch Authority;
  - PARIS Cash Move (submittable), PARIS Cash Move Reason;
  - PARIS Exceptions Digest, PARIS Figures Grant;
  - PARIS Gift Card, PARIS Gift Card Entry (ledger);
  - PARIS Price Change, PARIS Return Approval;
  - PARIS Settings (single), PARIS Sync Issue, PARIS WhatsApp Message.
- **Pure logic modules** (no Frappe, unit tested): `pos_logic.py` (168), `cash_logic.py` (82), `reason_rules.py` (104).
- **Owner tools:** exceptions digest (`exceptions_report.py` 241, with GET_LOCK serialisation), figures grant (D-034), owner-account designation (`owner.py`, `owner_guard.py`), setup-load mode (`limits.py`).
- **Security layer:** blind count (`blind.py` 482), branch isolation (`branch.py` 419), method wrappers (`overrides.py` 216 + `guarded_methods.py` 54), child-row guard, shift-state guard, POS guard, roles allow-list, limits and credit guards, audit-read logging.
- **Aggregate scan tooling:** `tests/paris/scan_aggregates.py`, `aggregate_scan_check.py` and a reviewed baseline.

## 4. Layers on top of ERPNext functions (wrappers, guards, hooks)

| Layer | ERPNext function wrapped | Mechanism | Evidence |
|---|---|---|---|
| POS guard: no POS sale or closing outside the cashier API | Sales Invoice, POS Invoice and POS Closing Entry lifecycle | doc_events + request flag `frappe.flags.paris_pos_api` | `pos_guard.py:27-145`; `hooks.py:30-71` |
| Cash difference posting | POS Closing Entry submit/cancel → JE | doc_events before_submit/on_submit/before_cancel/on_cancel | `cash_difference.py:182-243` |
| Drawer extras: server overwrites expected amounts | POS Closing Entry `payment_reconciliation` | before_submit | `drawer.py:162-188` |
| Shift-state guard: allow-on-submit `status` not typed | POS Opening/Closing Entry, Sales/POS Invoice | before_update_after_submit + a hard-coded list of non-guarded allow-on-submit fields | `shift_guard.py:40-64, 106` |
| Gift card on invoice; JE cancel block | Sales Invoice payments; Journal Entry cancel | doc_events | `gift_card.py:67-94` |
| Loyalty on returns | ERPNext's return loyalty path is **suppressed** (`loyalty_program` cleared in before_submit) and PARIS writes and deletes `Loyalty Point Entry` with raw SQL | doc_events + SQL | `returns.py:21-85` (DELETE at 85) |
| Closing helpers, reports, exports, counts, number cards, charts, balance methods | 43 upstream whitelisted methods | `override_whitelisted_methods` → `_guarded_original` (re-checks whitelist and HTTP verb, calls original) | `overrides.py:37-47` |
| Company figure fields | `Company.as_dict` | `override_doctype_class` | `overrides.py:210-216` |
| Branch isolation | List and single reads of 18 doctypes; 8 stock doctypes blocked for branch staff | permission hooks; doc_events | `branch.py`; `hooks.py:91-131` |
| Roles allow-list / cashier never an accountant | User, Role Profile, Has Role, POS Profile, POS Profile User | doc_events | `roles.py`; `hooks.py:73-89, 179` |
| Owner account protection | User | doc_events + before_request | `owner_guard.py:78-119` |
| Limits / credit | POS Profile, PARIS Settings, Customer | doc_events + permlevel 1 + before_request refusal logging | `limits.py`, `credit_guard.py`, `blind.py:328-385` |
| Price history | Item Price on_update | doc_events | `pricing.py` |
| Child-row guard | Every child doctype | before_request route check + doc_events `"*"` | `child_guard.py:48-69` |
| Money `__onload` stripping | Every form onload | doc_events `"*"` onload | `blind.py:423-436` |
| Closing UI tweak | POS Closing Entry / Journal Entry forms | doctype_js | `public/js/*.js` |

## 5. Duplicated functionality: is it justified?

| PARIS | ERPNext / Frappe equivalent | Justified? |
|---|---|---|
| Own cashier screen `/desk/paris-pos` | ERPNext POS page | **Yes, with a cost.** D-006/D-022 require offline selling, which the v16 POS page does not provide. It reuses Sales Invoice, POS Profile and Opening/Closing, so it is a UI and API duplicate, not a data duplicate. Cost: about 3,900 lines (JS + API) to maintain alone. |
| PARIS Gift Card + Entry ledger | Coupon Code "Gift Card" (no balance), Loyalty Program | **Yes.** ERPNext has no stored-value card. Money is still booked through stock JE and payment rows. Accounting treatment pending (D-014). |
| PARIS Cash Move (submittable, JE per move) | Payment Entry "Internal Transfer" / Journal Entry; legacy "Cashier Closing" doctype (unused) | **Mostly yes.** ERPNext has no POS pay-in/out tied to a shift with caps and approvals. It still posts through stock JE, so the ledger is not duplicated. |
| `close_shift` builds the POS Closing Entry itself | `make_closing_entry_from_opening` + desk closing | **Partly.** It reuses the POS Closing Entry doctype but **re-implements the expected-amount calculation** (`api/pos.py:1280-1296`, `drawer.trusted_payments`), and pos_guard blocks the desk path. That is justified by the blind count, but it is a copy of ERPNext logic that must track upstream changes (A1 says "no copied ERPNext code"). |
| PARIS Audit Log + Access log | Version (track_changes), Activity Log, Access Log | **Yes for refusals and reasons** (Version records only saved changes, not refused attempts or the "why"). Overlaps Version for successful field changes. Acceptable. |
| PARIS Price Change | Version on Item Price (`track_changes: 1` upstream) | **Weak.** Version already holds rate history; PARIS keeps a simpler queryable table for `price_at`. Small and low-risk; keep, but it is a duplicate. |
| PARIS Exceptions Digest (stored JSON) | Auto Email Report / Notification / Report | **Yes.** It is in-app only by owner decision and built from a PARIS-only source. |
| Branch isolation by permission hooks | User Permissions (Warehouse / POS Profile) | **Partly.** Documented reason: User Permissions would block ERPNext's `make_sales_return` on cross-branch approved returns (`branch.py:16-20`). PARIS also keeps User Permissions in step for 4 doctypes, so both mechanisms run. |
| Return loyalty handling | ERPNext's return loyalty path | **Justified by a real ERPNext behaviour** (all redeemed points returned or the return refused, `returns.py` docstring), but it is the most fragile overlap: it disables an upstream path and writes the upstream table with raw SQL. |
| Company figures hidden twice | permlevel Property Setter (D-033) **and** `PARISCompany.as_dict` (D-036) | **Not needed twice.** See answer 8. |

## 6. Upgrade-safety: dependencies on upstream internals

### 6.1 `override_whitelisted_methods` targets checked against the pinned versions
Run with `tools/check_targets.py`: AST lookup of each dotted path, its decorator and its arguments, in frappe v16.60.2 and erpnext v16.60.0. Of the 43 targets, **41 exist and are whitelisted**. Two problems:

- `erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log.get_pos_invoices` **does not exist** in v16.60.0 (no `def get_pos_invoices` anywhere in ERPNext). This is a dead override at `hooks.py:149`. A call reaches `frappe.get_attr` in the wrapper and errors.
- `erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening` exists (upstream `pos_closing_entry.py:408`) but is **not whitelisted** and takes a document object. The override at `hooks.py:147` is dead: the wrapper's `frappe.is_whitelisted(fn)` refuses it. It is harmless but misleading.

Stale names in the `blind.py` block-lists (they do not exist or are not whitelisted at v16.60.x):
- `frappe.desk.reportview.get_group_by_count`, `erpnext.accounts.report.pos_register.pos_register.get_pos_invoices` and `frappe.desk.query_report.background_enqueue_run` do not exist (`blind.py:43-44, 67`).
- `frappe.desk.query_report.get_prepared_report_result` is not whitelisted (`blind.py:68`).

These are harmless today, but they show that **nothing detects stale guard entries**. The scan reports only guarded methods "no longer found" among its own hits.

All other guarded names exist, including the print methods, `download_template`, `reset_otp_secret`, `impersonate`, and the two document methods `AccountsController.set_advances` and `SalesInvoice.add_timesheet_data`.

### 6.2 Other dependencies on upstream internals
| Kind | Dependency | Evidence |
|---|---|---|
| Private / non-whitelisted helpers | `pos_closing_entry.get_session_invoices`, `get_change_payment_row`; `sales_invoice.get_bank_cash_account`; `accounting_dimension.get_accounting_dimensions`; `loyalty_program.get_loyalty_details`, `get_loyalty_program_details_with_points`; `customer.get_credit_limit`, `get_customer_outstanding`; `frappe.desk.notifications.get_filters_for`; `frappe.modules.utils.load_doctype_module` | `api/pos.py:191,395,432,1281`; `drawer.py`; `cash_difference.py:134`; `returns.py`; `overrides.py:149`; `blind.py:223` |
| Upstream behaviour relied on | `create_merge_logs` commits in `finally`, which is why the cash-difference JE is posted in `before_submit`. ERPNext's return loyalty path. Frappe runs doc_events after the controller method. A parent save does not run `"*"` hooks for its child rows. `User.validate` clears `new_password`. | `cash_difference.py` docstring; `returns.py` docstring; `child_guard.py:16-18`; `owner_guard.py:78-80` |
| Request lifecycle | `before_request` sees `frappe.local.form_dict` (made at frappe `app.py:214`) **but not the token-authenticated user** (`app.py:116` runs after `app.py:219-220`) | see Risk 1 |
| `form_dict` / `cmd` handling | `blind.method_of` reads `form_dict.cmd` (legacy route; deprecated for v17 in frappe `app.py:120-127`). `_aggregate` inspects `fields`, `fieldname`, `pluck`, `group_by`, `aggregate_on_field`, `aggregate_function`, `distinct` and Frappe 16's dict field spec. | `blind.py:212-230, 262-292` |
| Request path parsing | Hard-coded prefixes `/api/resource/`, `/api/v1/resource/`, `/api/v2/document/`, `/api/v2/doctype/`, `/api/method/`, `/api/v1/method/`, `/api/v2/method/`, `/api/v2/method/<doctype>/<method>`, `/api/v2/document/<dt>/<name>/method/<m>`, `/printview`, `/api/v2/mcp` | `blind.py:74, 208-252, 467`; `child_guard.py:28` |
| SQL on upstream tables | `tabGL Entry` (whole company grouped by party), `tabCustomer Credit Limit`, `tabLoyalty Point Entry` (sum, FOR UPDATE, **DELETE**), `tabSales Invoice Item`, `tabSales Invoice` FOR UPDATE, `tabCustomer` FOR UPDATE, `tabPOS Opening Entry` / `tabPOS Closing Entry` (incl. FOR UPDATE), `tabSingles`; qb joins on `Sales Invoice Payment` and `POS Opening Entry Detail` | `api/pos.py:317, 418-426, 503-505, 763, 1033, 1113`; `returns.py:35-37, 85`; `shift_guard.py:83-89`; `cash_difference.py:28, 125, 174`; `drawer.py:30-39, 62-66` |
| Allow-on-submit assumptions | `shift_guard.LISTED_NOT_GUARDED` lists the allow-on-submit fields that are deliberately not guarded. POS Opening Entry `status`/`pos_closing_entry` and POS Closing Entry `status` are assumed to be the only state fields. Direct `db.set_value` on submitted Journal Entries (`paris_pos_closing_entry`, `paris_gift_card_entry`, not allow-on-submit). | `shift_guard.py:40-64`; `api/pos.py:1396`; `cash_difference.py:165` |
| Upstream JS / desk internals used by the page | `create_opening_voucher` (ERPNext POS page). `frappe.client.get_list`, `frappe.pages[...]`, `frappe.boot.*`, `frappe.csrf_token`. The service worker caches `/api/method/frappe.desk.form.load.getdoctype?doctype=Page` and `/assets/*`, so offline start depends on how the desk loads pages. | `paris_pos.js:13, 513, 1711, 2030, 2193`; `paris_pos_sw.js:28-30` |
| Class override | `erpnext.setup.doctype.company.company.Company` subclassed | `overrides.py:204-216` |
| Version pin | `pyproject.toml` accepts any `frappe/erpnext >=16,<17`. Nothing at runtime checks that the installed versions match the reviewed baseline. | `apps/paris_erp/pyproject.toml` |

### 6.3 What already changed between 16.60.0/16.60.2 and 16.61.0 (measured)
Changed-line counts are from `diff -u` of the touched files.

- **Unchanged:**
  - ERPNext `pos_closing_entry.py`, `loyalty_program.py`, `customer.py`, `company.py`, `pos_opening_entry.py`, `pos_profile.py`, `point_of_sale.py`, `pos_invoice_merge_log.py`.
  - The JSON schemas of Sales Invoice, POS Profile and POS Opening/Closing Entry.
  - Frappe `notifications.py`, `query_report.py`, `listview.py`, `client.py`, `permissions.py`, `number_card.py`, `dashboard_chart.py`, `data_import.py`, `goal.py`, `api/v1.py`.
  - The v2 API route table (same 19 rules).
  - The allow-on-submit fields of the 4 money doctypes and their 6 child tables with such fields (64 fields; `aos60.json` = `aos61.json`).
- **Changed and relevant:**
  1. **Aggregate scan (D-032(1)) FAILS on 16.61.0.**
     - New unreviewed balance method `erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_valuation_steps`, plus `get_stock_breakdown` and `repost_from_entry` on the same new page.
     - Its `check_access` only checks doctype-level Stock Ledger Entry read and Item/Warehouse read. PARIS's has_permission on Stock Ledger Entry is a per-document hook. Exposure to branch staff is NOT VERIFIED.
     - 4 new onload keys (`batch_based_operations`, `allow_delivery_of_overproduced_qty`, `unreserved_qty`, `has_rejected_qty_to_return`). They look like quantity flags, not money, but they need a written review entry.
     - On 16.60.x the scan passes cleanly.
  2. **ERPNext now uses `override_whitelisted_methods` itself** (`get_dimensions` → `get_dimensions_for_user`, erpnext 16.61 `hooks.py:95-98`). There is no collision with PARIS today, but this confirms the last-app-wins risk.
  3. **Frappe `Document.submit/cancel`** now also checks `frappe.has_permission(doctype, permtype, doc_before_save)`, and `db_set`/`set_value` paths check `has_permission(..., self.name)` unless `ignore_permissions` (frappe `model/document.py` +21 lines). PARIS `has_permission` hooks will now run on more paths: cashier `close_shift` submit and cancel flows. Re-test needed; NOT VERIFIED.
  4. **Frappe `handler.run_doc_method` and `api/v2` document methods** changed their permission call (`has_permission(doctype, "read", name)` instead of `doc.check_permission`). The PARIS R8-3 guard matches by method name in before_request, so it is unaffected. The branch `has_permission` hook now runs here too.
  5. **New Frappe whitelisted methods** `user.bulk_add_roles` / `bulk_remove_roles`. These go through `User.save`, so `roles.validate_user` and `owner_guard.validate_user` still apply. For more than 20 users they run as a background job, where `owner_guard._console()` is False, so refusals take the queued-log path. NOT VERIFIED.
  6. Other new surface: `frappe.flow.api.guest.*` (guest endpoints, which the blind guard skips for Guest) and `SellingController.process_item_selection` (a new document method).
  7. ERPNext `controllers/sales_and_purchase_return.py` (+180 lines). The new warehouse-stock check applies to Purchase Receipt and Purchase Invoice only, so it does not touch PARIS Sales Invoice returns. `sales_invoice.py`: `is_consolidated` can only be set via flags. `pos_invoice.py`: item query permission changes. `accounts_controller.py`: `update_bin_on_delete` signature change, which PARIS does not call.
  8. `frappe.model.db_query.DatabaseQuery` is deprecated for v17. PARIS does not use it directly, but permission-query hooks will have to work with `qb_query` in v17.
- **Standing requirement:** D-032(1) requires the aggregate scan on every update. It exists (`paris-audit.yml:161-162`) but runs only in the manual-dispatch integration job, and it does not cover: stale names, `override_whitelisted_methods` collisions with other apps, new non-aggregate routes, or token-auth paths.

## 7. Dependency map

| PARIS part | Depends on upstream (what) | Depends on PARIS customization (what) | Upgrade sensitivity |
|---|---|---|---|
| Sale (`submit_invoice`) | Sales Invoice controller (GL, stock, loyalty earning, payments, change); POS Profile; Bin; Item Price | pos_guard flag, custom fields (uuid, name/phone/note), gift_card, credit guard, discount caps, audit log | Medium |
| Return (`submit_return`) | `make_sales_return`, return validation, Sales Invoice FOR UPDATE | returns.py loyalty rewrite (raw SQL on Loyalty Point Entry), approvals, branch read grant | **High** |
| Shift open | `create_opening_voucher` (ERPNext POS page) | shift_guard, blind | Low-Medium |
| Shift close (`close_shift`) | POS Closing Entry doctype and submit; `get_session_invoices`; merge-log commit behaviour | drawer, cash_difference (JE), pos_guard, shift_guard, index patch | **High** |
| Cash moves | Journal Entry, `get_bank_cash_account` | PARIS Cash Move doctype, caps, approvals | Low-Medium |
| Gift cards | Journal Entry, Mode of Payment account, Sales Invoice payment rows | PARIS Gift Card / Entry, JE link fields, cancel blocks | Medium |
| Customer balance on screen | Raw SQL on `tabGL Entry`, `tabCustomer Credit Limit`, `get_credit_limit` / `get_customer_outstanding` | custom fields | Medium |
| Branch isolation | Permission engine semantics (query conditions, has_permission), POS Profile User table | branch.py, User Permissions sync | Medium |
| Blind count / owner figures | ~75 upstream method names, request paths, form_dict keys, request lifecycle, onload keys | blind.py, overrides.py, guarded_methods.py, scan baseline | **Very high** |
| Owner account / roles | User controller internals (`new_password` handling), Has Role, Role Profile, impersonate, 2FA | owner_guard, roles | Medium-High |
| Offline page | Desk page loading, `/api/method/*` contract, boot | sw.py, IndexedDB schema | Medium |
| Digest / audit | None beyond ORM and scheduler | PARIS doctypes | Low |
| Install / uninstall | `create_custom_fields`, `make_property_setter`, `add_permission`, Installed Applications | install.py | Low |

## 8. What would have been better as customization, standard hooks or extensions

1. **Use `extend_doctype_class` instead of `override_doctype_class` for Company.**
   - Frappe v16 supports mixins (frappe `model/document.py:218`). A mixin composes with other apps; an override replaces the class and conflicts with any other app overriding Company.
   - Better still, drop the class override entirely. The D-033 Property Setter already puts the 3 figure fields at permlevel 1 (`install.py:102-131`). Give level-1 read only to the `PARIS Owner` role and make `owner_guard` ensure that role sits only on the designated account. Today System Manager also gets level-1 read (`COMPANY_FIGURE_READERS`, `install.py:103`), which is why the class override was needed.
2. **Re-run the guards in an `auth_hooks` entry, not only in `before_request`.** `auth_hooks` run inside `validate_auth()` after the token, key or OAuth user is set (frappe `auth.py:641-657, 755-757`). Alternatively refuse token auth for branch-restricted users and non-owner System Managers. This is a standard hook and fixes Risk 1.
3. **Use Role Permissions for reports and money doctypes instead of method name lists where possible.**
   - Money reports: the "Report" doctype's own Roles table (Customize > Report roles) can stop branch roles from running Accounts/Selling reports at the source.
   - GL Entry, Payment Entry, Journal Entry, Payment Ledger Entry: the PARIS Cashier role has no DocPerm on them, so `NO_READ_DOCTYPES` is only a second layer. Keep it, but treat Role Permissions as the primary control and test that they stay least-privilege after upgrade.
4. **Treat the blind-count block-list as data owned by the scan.** Generate `guarded_methods.py` from the reviewed scan baseline and fail CI on: (a) stale names, (b) any of the 43 overrides being shadowed by another app (`frappe.get_hooks("override_whitelisted_methods")[m][-1] != paris wrapper`), (c) installed versions differing from the baseline. This is a process extension, not a framework change.
5. **Stock documents for branch staff:** blocking 8 stock doctypes with doc_events (`hooks.py:91-93`) duplicates what Role Permissions plus Warehouse User Permissions give natively. The hook is a reasonable defence-in-depth layer for deny-by-default, but plain role permissions should be the primary control.
6. **Approvals (cash move above cap, cross-branch return)** are built as custom states and endpoints. A Frappe **Workflow** on PARIS Cash Move and PARIS Return Approval would give standard approval UI, transitions, role checks and Version history. The custom checks (two-person rule, branch authority) could stay as workflow-transition conditions or hooks. This one is an option, not a must: the API-driven offline flow is a valid reason for custom endpoints.
7. **Loyalty on returns:** instead of clearing `loyalty_program` in before_submit and DELETE/INSERT on `tabLoyalty Point Entry` with raw SQL, write PARIS's corrective entries through the `Loyalty Point Entry` doctype (ORM, permission-free but logged), or take a small upstream contribution or issue on ERPNext's partial-return loyalty behaviour.
8. **Direct `frappe.db.set_value` on submitted Journal Entries** (`api/pos.py:1396`, `cash_difference.py:165`): set the link before submit, or mark the custom field `allow_on_submit` and use `db_set`. That stays inside the document model.
9. **PARIS Price Change** could be dropped in favour of reading Version rows of Item Price (`track_changes=1` upstream), but the gain is small. Low priority.

## 9. Architectural and technical risks

**Size and complexity (measured):**
- App Python is 5,823 lines in modules and 6,245 lines with doctype controllers; 5,020 of them are non-blank and non-comment. JS and CSS are 2,542 lines. Doctype JSON is 1,689 lines.
- Largest modules: `api/pos.py` 1,725; `blind.py` 482; `branch.py` 419; `cash_difference.py` 261; `exceptions_report.py` 241; `overrides.py` 216; `limits.py` 216; `roles.py` 194; `install.py` 189; `drawer.py` 188; `hooks.py` 179.
- Security-guard modules total about 2,234 lines (38%).
- Whitelisted functions: 23 in `api/pos.py`, 6 other PARIS endpoints, and 43 override wrappers.
- Hooks: 81 doc_event handler references on 21 doctypes, 19 query hooks, 18 has_permission hooks, 1 before_request, 2 after_request, 1 class override, 2 doctype_js, 1 page renderer, 1 cron.
- Tests: 12,853 lines under `tests/paris` (`audit_pos.py` alone 4,516), about 320 test functions or blocks. Integration and E2E workflows are `workflow_dispatch` only.

**Security**
- S1 (HIGH): before_request guard placement versus token, key and OAuth auth. See Risk 1. Evidence: frappe `app.py:110-117, 189-220`; `auth.py:634-657`; `blind.py:439-482` (the docstring at 440 claims "after the session is known", which is false for token auth). NOT VERIFIED (runtime).
- S2 (MEDIUM): the blind count and owner figures are a **block-list**.
  - Deny-by-default exists for branch isolation (`branch.is_restricted`, `branch.py:86-94`) and for roles (allow-list, D-032(2)).
  - It does **not** exist for "which upstream methods may reveal money": any new whitelisted method that sums money is open until the scan and a human add it.
  - 16.61 already adds one (`valuation_rate_breakdown.get_valuation_steps`).
- S3 (MEDIUM): `override_whitelisted_methods` is last app wins (frappe `__init__.py:1581-1584`), with no shadowing check.
- S4 (LOW-MEDIUM): path parsing.
  - `method_of` / `_doctype_of` cover the known v1/v2 routes. Werkzeug decodes the path once and PARIS unquotes again, which fails safe.
  - Inconsistency: `/api/v2/doctype/<money doctype>/count` is **not** refused by `company_wide_guard` (`cmd` is empty, there is no aggregate field spec, and v2 `count()` calls `reportview.get_count` directly, so no override applies). `frappe.client.get_count` and `frappe.desk.reportview.get_count` are refused. The D-036 test list (`tests/paris/audit_pos.py:4409-4431`) has no v2 count case. The impact is low, because a non-owner System Manager can still list and count documents himself, but the rule is not consistent "on every route".
  - For blind cashiers the v2 count is branch-limited and was deliberately excluded (`review5_attacks.py:193, 199-200`).
- S5 (LOW): dead or stale entries (6.1) give false assurance.
- S6 (INFO): `PRINT_METHODS` includes `download_pdf`, which is `allow_guest=True` upstream (frappe `print_format.py:403`). PARIS skips Guest, so upstream's own permission check is the only control for guests. That is upstream behaviour, not a PARIS regression.

**Performance**
- P1: `before_request` runs on **every** request, including desk asset-less API calls. For a blind user it calls `is_blind` → `sells_now` → `shift_guard.open_shifts`, a SQL query with a NOT EXISTS subquery (`shift_guard.py:73-84`). That happens 2-3 times per request (`check_method`, `before_request`, `sees_branch_figures`), plus once per permission-checked query on a money doctype (`guard_aggregate_query`) and once per form onload (`strip_onload`). It is not memoised per request. `has_figures_grant` adds `table_exists` and 2 `get_value`. Cheap per call, but it multiplies under load. Fix: cache in `frappe.local`.
- P2: `bootstrap` runs `_outstanding_all`: `SELECT party, SUM(debit-credit) FROM tabGL Entry WHERE company=... GROUP BY party` over the whole ledger, plus all Customer Credit Limits and all Loyalty Point Entries grouped by customer, on **every** bootstrap including incremental `since` calls (`api/pos.py:316-321, 418-426`). This grows with history. It should be incremental or precomputed.
- P3: locks.
  - FOR UPDATE on `tabCustomer` and the customer's Loyalty Point Entries on redemption (`api/pos.py:500-506`).
  - On the original Sales Invoice for returns (1033).
  - On POS Opening Entry, POS Closing Entry and the PARIS Cash Move sum (`drawer.py:84-103`, `cash_difference.py:122-180, 248`).
  - On the gift card row (`gift_card.py:30-41`).
  - The digest uses `GET_LOCK` with up to 5 retries (`exceptions_report.py:189-219`).
  - These are correct for consistency. Watch the loyalty range lock (gap locks under REPEATABLE READ) and the per-shift serialisation of cash moves at peak.
- P4: the digest reads the whole day's audit log with `limit_page_length=0` and stores the JSON in a text field. That is fine at chain scale.

**Maintenance**
- M1: one 1,725-line API module and a 2,196-line single-file page. High change risk and hard review.
- M2: the logic is spread across many hook points. 81 handlers and 5 wildcard `"*"` handlers run on every document of every app, so behaviour is hard to predict for future apps (Mission 01, WhatsApp, a website).
- M3: the requirements say "no copied ERPNext code", but `close_shift` / `drawer.trusted_payments` re-implement the closing's expected amounts, and `returns.py` re-implements return loyalty.
- M4: the A1 watch-list file and the A8 compat job do not exist.
- M5: the production install method is a runtime copy into containers (`scripts/app_runtime.sh`), not a pinned image (A1 requires an image before the pilot). `apps.txt` self-heal is a known fragility (`scripts/apps_txt.sh` header).

**Future upgrades**
- U1: every 16.x patch needs, at minimum: the aggregate scan, the stale-name and override-shadow checks, a re-run of the allow-on-submit scan, a diff of the touched files in 6.2, and the full integration suite. 16.61.0 already needs review of 1 method, 4 onload keys and the Document permission changes.
- U2: v17 removes the legacy `cmd` route and moves to `qb_query`. Path and form_dict parsing and query hooks must be revisited.
- U3: `pyproject` allows any 16.x and nothing blocks running on an unreviewed version.

---

## Prioritised recommendations

| # | Priority | Recommendation | Why | Effort | Risk of doing it | Risk of not doing it |
|---|---|---|---|---|---|---|
| 1 | P0 | Enforce the `before_request` rules again after authentication: add an `auth_hooks` entry that runs `blind.before_request` logic when `frappe.session.user` changed from Guest. Or refuse API-key, token and OAuth auth for branch-restricted users and non-owner System Managers. Add token-auth cases to the attack suites. | S1: D-036 and parts of the blind count can be bypassed with API keys, which a System Manager can issue to himself | S | Low (same rules, one more hook point; double-run is idempotent) | High: an owner decision (D-036) is not enforced; possible blind-count leak via integration accounts |
| 2 | P0 | Add an "upgrade gate" CI job (A8 compat), run on every push to the integration branch and on every version bump. It should: run the aggregate scan on the target version; fail on stale guard names (6.1); fail if any of the 43 overrides is shadowed by another installed app; check that `frappe`/`erpnext` versions equal the reviewed baseline. | Risks 2 and 3; 16.61 already fails the scan | M | Low | High: a silent security regression on the first upgrade |
| 3 | P1 | Remove the dead and stale entries (`hooks.py:147, 149`; `blind.py:43-44, 67-68`) and write the A1 watch-list file from section 6.2 of this report. | False assurance; required by A1 | S | Very low | Medium |
| 4 | P1 | Memoise per request in `frappe.local`: `is_blind`, `sells_now`/`open_shifts`, `has_figures_grant`, `owner_only_figures`. | P1 performance | S | Low (must stay per request, never cross-request) | Medium under load |
| 5 | P1 | Make `bootstrap` customer balances incremental (only customers changed since `since`, or a cached per-company snapshot). | P2: full GL scan per bootstrap | M | Medium (offline cache semantics) | Medium-High as the ledger grows |
| 6 | P1 | Replace `override_doctype_class` Company with the permlevel/role approach (or `extend_doctype_class` if a class hook is still needed). | Conflicts with other apps; double mechanism | S | Low-Medium (re-test D-036 cases) | Medium |
| 7 | P1 | Review 16.61.0 before adopting it: add baseline entries (with reasons) for `get_valuation_steps`, `get_stock_breakdown` and the 4 onload keys; decide whether branch staff may use the valuation page; re-run the whole suite because of the Document submit/cancel permission change. | 6.3 | M | Low | High if 16.61 is adopted without it |
| 8 | P2 | Close the `/api/v2/doctype/<money>/count` inconsistency in `company_wide_guard` (treat `/count` as an aggregate route) and add it to the D-036 test list. | S4 | S | Low | Low |
| 9 | P2 | Split `api/pos.py` into sale, return, shift, cash, gift and sync modules; split `paris_pos.js` into modules. | M1 | M | Low-Medium (refactor; needs the full E2E) | Medium (slower, riskier changes) |
| 10 | P2 | Move return-loyalty writes from raw SQL DELETE/INSERT to the Loyalty Point Entry doctype, and file an ERPNext issue for the partial-return behaviour. Set JE link fields before submit instead of `db.set_value` afterwards. | M3; staying inside the document model | M | Medium (money path) | Medium on upgrade |
| 11 | P2 | Make Role Permissions (Report roles, DocPerms) the primary control for money reports and stock doctypes, and keep the PARIS guards as a second layer. | Defence that survives upgrades | M | Low | Low-Medium |
| 12 | P3 | Consider a Frappe Workflow for PARIS Cash Move and Return Approval states. | Standard approvals UI and history | M | Medium (offline API flow) | Low |
| 13 | P3 | Build a pinned production image (A1) instead of the runtime copy into containers. | M5 | M | Low | Medium before the pilot |

---

## Evidence appendix

**E1. Request order in Frappe v16.60.2 (unchanged in 16.61.0).**
- `frappe/app.py:114` `init_request(request)`, then `:116` `validate_auth()`.
- Inside `init_request`: `:214` `make_form_dict(request)`, then `:219-220` `for before_request_task in frappe.get_hooks("before_request"): frappe.call(before_request_task)`.
- `frappe/auth.py:634-657` `validate_auth()`: `validate_oauth`, then `validate_auth_via_api_keys`, then `validate_auth_via_hooks()`.
- `validate_api_key_secret` calls `frappe.set_user(user)`.
- `frappe/auth.py:755-757` runs `auth_hooks`.
- `frappe/core/doctype/user/user.py:1616-1631`: `generate_keys` with `frappe.only_for("System Manager")`.

**E2. Override resolution.** `frappe/__init__.py:1581-1584` (same lines in v16.60.2 and v16.61.0): `overrides = frappe.get_hooks("override_whitelisted_methods", {}).get(original_method, []); return overrides[-1] if overrides else original_method`. It is used by `handler.py:70`, `api/v2.py:38` and `api/discovery.py:71`.

**E3. Target check output** (`tools/check_targets.py`, excerpt):
```
erpnext...pos_closing_entry.make_closing_entry_from_opening -> OK pos_closing_entry.py:408 whitelisted=False args=['opening_entry']
erpnext...pos_invoice_merge_log.get_pos_invoices -> MISSING-def in erpnext/accounts/doctype/pos_invoice_merge_log/pos_invoice_merge_log.py
frappe.desk.query_report.background_enqueue_run -> MISSING-def
frappe.desk.query_report.get_prepared_report_result -> OK query_report.py:411 whitelisted=False
frappe.desk.reportview.get_group_by_count -> MISSING-def
erpnext.accounts.report.pos_register.pos_register.get_pos_invoices -> MISSING-def
TOTAL 43   (41 OK + whitelisted)
```

**E4. Aggregate scan** (`tests/paris/scan_aggregates.py` + `aggregate_scan_check.py`, run read-only against the source trees):
- 16.60.2/16.60.0: all checks PASS.
- 16.61.0/16.61.0:
```
CHECK paris_scan no_unreviewed_balance_hit=FAIL actual=['erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_valuation_steps']
CHECK paris_scan no_unreviewed_onload_hit=FAIL actual=['erpnext.manufacturing.doctype.bom.bom:batch_based_operations', 'erpnext.subcontracting.doctype.subcontracting_inward_order.subcontracting_inward_order:allow_delivery_of_overproduced_qty', 'erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order:unreserved_qty', 'erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt:has_rejected_qty_to_return']
```

**E5. Whitelisted-method delta** (`tools/wl.py`): ERPNext 837 → 843, Frappe 712 → 720.
- New in ERPNext:
  - `accounting_dimension.get_dimensions_for_user`
  - `SellingController.process_item_selection`
  - `bom.get_secondary_item_valuation_rate`
  - `job_card.make_stock_return_entry`
  - `valuation_rate_breakdown.get_stock_breakdown`, `get_valuation_steps`, `repost_from_entry`
- Removed from ERPNext: `accounting_dimension.get_dimensions` (now reached through ERPNext's own override).
- New in Frappe:
  - `user.bulk_add_roles`, `bulk_remove_roles`
  - `flow.api.guest.can_stream`, `entries`, `send`, `start`
  - `flow.api.setup.use_site_key`
  - `frappe_providers.frappecloud_billing.consulting_request`

**E6. Upstream diff line counts, 16.60 → 16.61** (lines added or removed):
- ERPNext: `sales_invoice.py` 11, `pos_invoice.py` 32, `accounts_controller.py` 48, `sales_and_purchase_return.py` 180, `journal_entry.py` 11, `journal_entry.js` 10, `accounting_dimension.py` 12. `pos_closing_entry.py/.js/.json`, `loyalty_program.py`, `customer.py`, `company.py`, `pos_opening_entry.*`, `pos_profile.*`, `pos_invoice_merge_log.py`, `point_of_sale.py`: 0.
- Frappe: `handler.py` 6, `api/v2.py` 13, `app.py` 2, `model/document.py` 21, `core/doctype/user/user.py` 81, `www/printview.py` 88, `utils/print_format.py` 6, `desk/reportview.py` 3, `model/db_query.py` 7, `prepared_report.py` 7, `hooks.py` 2, `twofactor.py` 3. `query_report.py`, `notifications.py`, `listview.py`, `client.py`, `permissions.py`, `number_card.py`, `dashboard_chart.py`, `data_import.py`, `goal.py`, `api/v1.py`: 0.

**E7. Hooks count** (by importing `paris_erp.hooks` outside Frappe): doc_events 21 doctypes, 68 event slots, 81 handler refs; wildcard `*` = onload, before_insert, validate, before_update_after_submit, on_trash; permission_query_conditions 19; has_permission 18; override_whitelisted_methods 43; override_doctype_class {Company}; before_request 1; after_request 2; scheduler 1 cron; doctype_js 2; page_renderer 1; fixtures Custom Field.

**E8. Monkeypatch grep** (whole app): no `setattr(`; no assignment to `frappe.<module attr>` or `erpnext.<attr>` other than `frappe.session.user` (`audit_log.py:64, 69, 81, 85`, restored), `frappe.local.*` (32 assignments, app-owned keys and `message_log`) and `frappe.flags.paris_*`.

**E9. CI install path:** `scripts/app_runtime.sh:48-91` (tar the app, copy into each service container, `pip install -e`, `install-app`, `migrate`, restart, guards). Image tag `frappe/erpnext:v16.60.0` with Frappe v16.60.2 (frappe_docker commit `cf568a829790ef658d232daa75457dadf4e1ecc9`, `scripts/demo_up.sh:132`).

**E10. Not verified / limits of this audit**
- No runtime execution. Every exploitability claim (S1, S4, the 16.61 permission changes, the bulk-role background path, valuation-page exposure) is static analysis: **NOT VERIFIED (runtime)**. The reason is report-only scope; no test environment was started.
- `docs/PARIS_ARCHITECTURE_REQUIREMENTS.md` and `docs/PARIS_CHANGE_LEDGER.md` exist on `origin/main` only, not at 957d525. They were read from `origin/main`.
- The POS Awesome trial target (`trial/EXTRA_APPS`) overrides `POS Invoice` and `POS Invoice Merge Log` classes. It is a separate demo target from `paris` (`scripts/demo_up.sh:29`) and was not audited together with paris_erp.
