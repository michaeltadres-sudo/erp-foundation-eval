# PARIS ERP: mobile follow-up and management version (UI-1), design document

**Status: DESIGN ONLY (D-050).** No code, branch, push, CI run or change to any system was made to write it. Nothing here is implemented before Michael's approval (D-049 (5)).
**Written:** 1 Dec 2026, by a separate read-only designer. Sources read from a local clone only: `origin/main` @ `20d4294`-era docs (master plan D-001..D-050, ledger, IT role design, access implementation plan, architecture audit, Mission 01 plan, roadmap) and `origin/paris-audit` @ `cfb47cf` (apps/paris_erp: blind.py, branch.py, owner.py, access_control.py, stepup.py, exceptions_report.py, api/pos.py, PARIS Figures Grant, docs/PARIS_POS_API.md).
**Convention:** `[ASSUMPTION]` = not verified in code or docs; `[DEPENDS: WPx]` = relies on work package x of the access plan that is not finished or not approved (WP4 onward are "NOT APPROVED" in the ledger).

---

## 0. ملخص للمالك (مايكل)

1. ده تصميم على الورق فقط. مفيش كود ولا تشغيل ولا أي تغيير. لا شيء يبدأ قبل موافقتك.
2. الفكرة: نسخة موبايل للمتابعة والإدارة من أي مكان، مش للبيع. شكلها غير شاشة الكاشير تمامًا، بالعربي من اليمين لليسار، وتتحط أيقونة على شاشة الموبايل (PWA).
3. الأشخاص: أنت، الشركاء والإخوة، مدير النشاط، مسؤول الفرع. كل واحد يشوف حسب صلاحيته هو بالاسم.
4. الصلاحية "إذن متابعة" لكل شخص: أي فروع بالاسم، أي نوع بيانات (مبيعات بدون أرباح، مخزون فقط...)، وأي عمليات مسموحة. أرقام الشركة كلها لك أنت فقط، إلا لو أنت منحت إذنًا صريحًا.
5. القاعدة الأهم: **السيرفر هو اللي يقرر كل شيء في كل طلب**. إخفاء زر أو شاشة مش حماية. الموبايل مجرد عرض لما يرده السيرفر.
6. الموبايل مش طريق بديل: المستخدم بياخد قائمة صغيرة محددة من الطلبات بس (allow-list)، ومش بيقدر يفتح تقارير ERPNext العامة أو أي طريق آخر.
7. العمليات الحساسة (موافقة سحب نقدية، مرتجع بين فروع، خصم استثنائي، تحويل مخزون) تحتاج: كود 2FA طازج + سبب + سجل تدقيق، وأحيانًا شخصين.
8. الإصدار الأول صغير: أنت + مسؤول فرع، قراءة فقط (مبيعات اليوم، حالة الوردية). بعده المخزون والدرج والاستثناءات، ثم الموافقات، ثم التنبيهات والواتساب.
9. التقرير اليومي على الواتساب: أنصح بلا إرسال تلقائي في البداية (زر "شارك" يدويًا)، وبعدين Meta Cloud API الرسمي برسالة مختصرة. محدش اتصل بأي مزوّد.
10. الاعتماد على الأمان: الإصدار الأول لازم ينتظر WP5 و WP7 (القائمة المسموحة) على الأقل. بعض الأجزاء لسه مش معتمدة (WP4–WP7) وكل جزء متأثر موضّح في عمود "Depends on".
11. الجهد التقديري: الإصدار الأول حوالي 18 يوم مطوّر + مراجعتين مستقلتين. كامل المراحل حوالي 60 يوم.
12. محتاج قرارك في 14 نقطة (القسم 12)، أهمها: نوع التقنية (PWA)، هل الشركاء يشوفوا أرقام كل الفروع، والواتساب، والموافقات من الموبايل.
13. خطوات تعملها من الموبايل لما نبدأ: منح الإذن من شاشة الإدارة في المتصفح، مع كود 2FA. هنكتبها خطوة بخطوة.
14. مفيش تأثير على شغل المطور والمراجع: هذا المستند قراءة فقط ومفيش فروع ولا CI.

---

## 1. Scope, hard rules and how to read this document

### 1.1 Purpose (D-048, D-049)
A phone-first follow-up and management app, separate in UX from the desktop cashier screen (`/desk/paris-pos`, unchanged, D-049 (1)). For the owner, partners/brothers, activity managers and branch responsibles. **Follow-up and management from anywhere, not selling.**

### 1.2 Hard rules (apply to every section)
| # | Rule | Source |
|---|---|---|
| H1 | **Server-side decision only** (section 4): every read and every action is decided by the server on every request. The UI never hides something as protection; it only shows what the server returned. | D-042, owner's mandatory point 2 |
| H2 | The mobile version is **never an alternative route**: its users get an explicit allow-list of `paris_erp.api.followup.*` methods and nothing else. | D-049 (4), D-042 |
| H3 | Company-wide figures and company-wide data are **owner-only** unless the owner explicitly grants a specific permission. | D-033, D-036, D-049 (3) |
| H4 | Blind count: while a user has an open shift, no figure that could reveal the expected cash of his drawer is returned to him by any mobile method. | D-032, D-035 |
| H5 | Only the designated owner account grants, changes or revokes mobile permissions, with a reason and a fresh 2FA. Administrator and System Manager cannot. | D-034, D-036, D-047 |
| H6 | No change to ERPNext/Frappe core; everything is in the `paris_erp` app. | P5 |
| H7 | No design depends on WP4–WP7 being finished: each such part is marked and has a stated fallback (section 5.4). | owner's mandatory point 3 |
| H8 | Nothing is done without evidence: every item has a test id and a run number before it counts. | P2, D-040 (6) |

### 1.3 Work discipline for this design (owner's mandatory point 4)
Read-only local clone only. No CI run, push, branch, GitHub Actions, and no touching of `paris-audit`, `paris-review*` or any branch. Nothing in this document asks the developer or reviewer to change their current work. Implementation is a later, separately approved task (section 11).

### 1.4 What exists today (grounding, from `paris-audit` @ cfb47cf)
| Fact | Where |
|---|---|
| A branch = the warehouse of a POS Profile; a user's branches = profiles that list him. Deny by default: every signed-in user is branch-restricted except System Manager / Accounts roles / Administrator. | `branch.py` `user_branches`, `is_restricted` |
| The owner = the single designated account (`PARIS Settings.owner_account`); System Manager or Administrator alone give nothing; impersonation sessions are not the owner. | `owner.py` `is_owner`, `same_user` (R12-1: compare as the database does) |
| Figures grant: one row per user, only the owner creates/removes, bound to `User.creation` (R9-3), own branch only, no effect while the user has an open shift. | `PARIS Figures Grant`, `blind.has_figures_grant`, `sees_branch_figures` |
| Blind user = branch-restricted, not accountant, and (if branch manager) while he has an open shift. | `blind.is_blind`, `sells_now`, `shift_guard.open_shifts` |
| Company-wide counts/aggregates are owner-only, also against a non-owner System Manager and Administrator. | `blind.owner_only_figures`, `VOLUME_DOCTYPES`, D-036 |
| Existing manager actions that mobile can reuse (not re-implement): `return_approvals`, `decide_return_approval`, `approve_cash_move`, `shift_summary`, `close_shift(preview)`, gift-card methods. | `api/pos.py` lines 924, 940, 1243, 1357 |
| Expected drawer amount is shown only to a manager of that branch / accountant / owner and not while he sells. | `api/pos.py` `_sees_expected` |
| Step-up 2FA exists for the owner only (cookie session, 10 min window, single-use ticket, 5-failure lock, purpose `lower_mode` only). | `stepup.py` (WP3b) |
| Daily exceptions digest at 00:15 Cairo, one row per day, readers = System Manager / PARIS Owner today (WP5 narrows to owner + designated accountant). | `exceptions_report.py` |
| A WhatsApp queue doctype exists but requires `sales_invoice`; nothing is sent (D-007, D-009 of Mission 01). | `PARIS WhatsApp Message` (fields: sales_invoice, status, phone, customer_name, message, error) |
| A service worker served from the site root by a page renderer, scoped to `/desk/paris-pos` - a proven pattern for serving our own PWA shell. | `sw.py`, `public/js/paris_pos_sw.js` |
| Roles `PARIS Owner`, `PARIS Cashier`, `PARIS Branch Manager` exist; a cashier combines only with an allow-list of roles. `PARIS Activity Manager` is named in the Mission 01 plan but is not in code. | `roles.py`, `install.py`, MISSION01 plan |

`[ASSUMPTION A1]` "Activity" = ERPNext **Company** (retail shops vs factory; G8 "company structure" is still undecided in the master plan). `[ASSUMPTION A2]` "Branch" = warehouse of a POS Profile (D10 of Mission 01: one POS Profile and one cost center per branch). `[ASSUMPTION A3]` Frappe 16.60.2 offers `frappe.rate_limiter`, page renderers and `override_whitelisted_methods` as used by existing code; rate-limiter details need a spike.

---

## 2. Users and use cases per persona

| Persona | Who | Scope (default) | Typical grant |
|---|---|---|---|
| **Owner** | Michael (designated account) | Everything, company-wide, all admin of grants | implicit, is_owner; never inherited by impersonation |
| **Partner / brother** | e.g. Beshoy (OD-16 second trusted person: naming grants nothing, D-044) and partners | Only what Michael grants; **not** company-wide by default | named branches, chosen categories, usually read-only |
| **Activity manager** | head of an activity (e.g. retail, factory) | the branches of his activity that are named | sales + stock + exceptions of those branches, approvals optional |
| **Branch responsible** | e.g. Ebram for Paris; the Mall Paris manager | his own named branch(es) | sales summary, stock, shift results, exceptions, approvals of his branch |

### 2.1 Top 10 daily questions per persona (each maps to a screen and a category; see section 5)
**Owner**
1. How much did each branch sell today so far, and vs yesterday/last week? (Home)
2. Is every branch open (a shift is open) and when was the last sale? (Home, Shifts)
3. Any drawer shortage or surplus from yesterday's closings, and which cashier? (Cash)
4. What exceptions happened (discount above cap, refund mode override, cross-branch return, limit change)? (Exceptions)
5. What is waiting for my approval? (Approvals)
6. Which items are about to run out in which branch, and what is idle? (Stock)
7. Who was granted or removed access, and did anyone try to bypass? (Access digest, owner only)
8. Any credit customer over the limit? (Alerts)
9. Returns rate and discount rate per branch today. (Branch)
10. Did the nightly report run and is the system healthy (sync issues open)? (Alerts)

**Partner / brother** (within granted branches and categories)
1. Today's net sales and invoice count of my branches. 2. Are my branches open now? 3. Returns today. 4. Top 5 items today. 5. Stock of a model by size/colour in my branch. 6. Items low in my branch. 7. Yesterday's closing result: shortage or not. 8. Any exception in my branches. 9. Anything waiting for me. 10. My daily summary (what the WhatsApp message would say).

**Activity manager**
1. Sales per branch of my activity today. 2. Branch ranking by net sales. 3. Stock-outs of best sellers. 4. Transfer needs between my branches (read: who has stock). 5. Discount and return rate per branch. 6. Drawer differences this week. 7. Exceptions needing a reason. 8. Open sync issues per branch. 9. Pending approvals in my branches. 10. Weekly trend per branch.

**Branch responsible**
1. Is my shift/branch open, who is on it? 2. Sales so far today (only when no own open shift, H4). 3. Pending cash-out and return approvals in my branch. 4. Low stock in my branch. 5. Yesterday's closing difference. 6. Sync issues to review today (D-011 (2)). 7. Exceptions about my branch. 8. Alerts addressed to me. 9. Stock of an item in other branches (only if granted). 10. My daily summary.

---

## 3. Screens (390 px wide, Arabic RTL)

General layout rules: base width 390 px, single column, touch targets >= 44 px, bottom tab bar (5 tabs max), RTL mirrored (tab order and back arrow right-to-left), Cairo time, Gregorian dates, numerals configurable (section 12). Figures are tap-to-reveal when "privacy mode" is on (section 8). Every figure screen shows `as of HH:MM` from the server. ASCII below is drawn LTR for readability; the real UI is mirrored.

### 3.1 Screen map
```
 Login / unlock ──► Home ──► Branch ──► Sales (day, items, invoices)
                      │          ├──► Stock (levels, low stock, item grid)
                      │          └──► Cash & shifts (shift status, closing results, shortages)
                      ├──► Approvals inbox ──► Approval detail (decide)         [phase 2]
                      ├──► Exceptions (day list)
                      ├──► Alerts                                               [phase 3]
                      ├──► My daily summary (preview / share)
                      └──► Settings (language, privacy, devices, logout)
 Owner only: People & access (grants, devices, access digest)                    [phase 2+]
```

### 3.2 Home summary
```
┌──────────────────────────────┐ 390px
│ PARIS            ⟳ 14:32  ● │  status: ● online / ○ offline (as of)
│ الثلاثاء 1 ديسمبر            │
├──────────────────────────────┤
│ ┌──────────────────────────┐ │
│ │ Paris            ● open  │ │  tile per ALLOWED branch only
│ │ Net sales   12,450 EGP   │ │  (category sales_summary)
│ │ Invoices 31 · Returns 2  │ │
│ │ last sale 14:29        > │ │
│ └──────────────────────────┘ │
│ ┌──────────────────────────┐ │
│ │ Mall Paris       ○ closed│ │
│ │ Net sales   ▒▒▒▒ hidden  │ │  D-035: your own open shift → hidden, with a reason line
│ └──────────────────────────┘ │
│ Waiting for you: 3 approvals │  only if category approvals
│ Exceptions today: 2          │
├──────────────────────────────┤
│ Home  Sales  Stock  Cash  ⋯  │
└──────────────────────────────┘
```
Rules: no "total" row unless the server returns it (section 5.3, set-total rule). A tile for a branch the person has no category for is simply not returned.

### 3.3 Per-branch view
Header (branch, open/closed, who is on shift), three cards (Sales today, Stock alerts, Cash and shift), each only if returned by `branch_overview`. A day picker limited to the grant's history window (default 31 days).

### 3.4 Sales
```
 Today | Yesterday | Week              <- segmented, server-validated ranges
 Net sales 12,450   Returns 2 (-380)   Discounts 640
 ── hourly bars (14 bars, text-only fallback on slow link) ──
 Top items (qty, net)   1 Model X ... 
 Invoices (50/page, newest first)  #INV-1234  14:29  420  Cash  [>] (category sales_detail)
```
No cost, margin or profit anywhere (category `profit` is not in phases 1-2). Customer phone is masked (`01*****123`) unless category `customers_pii`.

### 3.5 Stock
Search box (item code/name only, server-side `LIKE` on a fixed field set), list: item, qty in each allowed branch, low badge. Item detail: colour x size grid (reuses the logic of `variant_grid`). No stock value (cost) in phases 1-2.

### 3.6 Cash, drawer and shortages
Three layers with different categories:
- `shifts`: who opened, when, status, count of invoices; **no money**.
- `drawer_result`: after a closing exists: counted / expected / difference per mode, shortage or surplus, who closed, who approved (the closing is final, so it cannot reveal a live drawer).
- `drawer_live`: expected balance of an **open** shift (D-030 P2). Highest sensitivity. Off by default; never returned to the shift's own cashier or to a manager who is selling (D-032 (3), D-035).
Cash moves list (in/out, reason, approval state) under `cash_moves`.

### 3.7 Exceptions
List of the day's PARIS Audit Log rows of the allowed branches, from the same events as the daily digest (`pos_exception`, `exceptional_discount`, `refund_mode_override`, `return_approval(_used)`, `cross_branch_approval`, `cash_limit_approval`, `gift_card_cancel`, `cash_move_cancel`, `credit_limit_change`). Each row: employee, branch, transaction, action, before/after, reason, time (the digest's own columns). **Never returned to non-owners:** access/security rows (`access_*`, `credential_*`, `control_change_refused`, `figures_grant` of other people, grants of this feature); digest section "Access and security" is owner-only (WP9).

### 3.8 Approvals inbox
Pending items the person may decide (return approvals, cash moves above limit; later discount, stock transfer, closing review). Item card: what, amount, branch, requester, reason, age. Decision sheet: Approve / Reject, **reason (required for reject and for amounts above threshold)**, then the extra controls of section 6 (fresh 2FA code box appears only if the server answered `[STEP_UP_REQUIRED]`). After a decision the card shows the server's result, never an optimistic result.

### 3.9 Alerts (phase 3, depends on Mission 01)
Chronological list with severity, status (New, Reviewed, Approved, In Progress, Resolved/Dismissed per Mission 01), responsible person, and the evidence reference. Acknowledge / comment are operations (section 6). "Nobody sees alerts about himself" (D5 of Mission 01) is enforced server-side.

### 3.10 Settings
Language (AR default, EN), digits, privacy mode (hide figures until tap, auto-hide 30 s), app lock (PIN, section 8), notification choices (only what the grant allows), my devices/sessions with "sign out everywhere", my consent for the daily summary (section 9), "What can I see?" (renders the server's `me()` answer so the person understands his scope).

### 3.11 Offline and poor-network behaviour
| Situation | Behaviour |
|---|---|
| Fully offline | The installed shell opens. Last successful answers of screens (max 12 h old, section 8) show with a red banner "offline, as of HH:MM". No action button is active. |
| Slow/flaky link | Each screen is one request <= ~15 KB gzipped; skeleton first; 15 s timeout, retry with backoff (3), then keep the old data with the banner. Text-only mode if the effective type is 2g. |
| Approval on a bad link | Never queued offline. A decision sends a client uuid; the server treats a repeated uuid as the same decision (as `sync_offline` does for sales). The UI shows "pending, check inbox" until the server answers. |
| Session expired / grant revoked | Server answers `[NOT_ALLOWED]` or 401; the app purges its cache for that user and shows login. |
| Different user on same phone | Cache is keyed by user id and purged on logout and on user change. |
Offline is **read-only by design**; this is a deliberate difference from the cashier screen (D-006, D-022 apply to selling, not follow-up).

---

## 4. Permissions decided by the server only (owner's mandatory point 2)

**Hard rule H1.** The server decides, per request, for every read and every action, using only: the authenticated session user (cookie session, not request parameters), the Follow-up Grant row read from the database at that moment, the shift state at that moment, and a server-side whitelist of parameter values. The UI is a mirror. Test (section 10): with every button and screen forced visible by DevTools, each call must still be refused; with the UI deleted entirely, direct calls must behave identically.

### 4.1 Decision pipeline (identical for every follow-up method)
```
request ─► [R] request layer: allow-list (D-042): is this method on MY list? cookie session? POST? CSRF? rate limit?
        ─► [S] session: not impersonated, user enabled, not Administrator/System Manager non-owner, grant active and bound to User.creation
        ─► [C] category check: does a scope row of the grant contain (category, branch)? (branch always from the SERVER set, client value is only a selector validated against it)
        ─► [B] blind/shift check: sells_now(user) for that branch? then money categories blinded (D-035)
        ─► [P] parameter whitelist: ranges, page sizes, enumerated fields; no doctype/fields/filters/order_by/group_by accepted at all
        ─► [Q] scoped query built by the server (branch IN server_set) ─► minimised response
        ─► [A] audit (denials always; operations always; sensitive reads each time; others summarised)
```
Any failure ends the request with one refusal code (new `[FOLLOWUP_*]` family, same style as `[BLIND_COUNT]`), HTTP 403, and an audit row for denials. Refusals reveal nothing about other branches (same text whether the branch exists or not).

### 4.2 Each screen's data and each action mapped to a server check
| Screen / action | Method (section 7) | Category / operation | Server checks beyond [R][S] | Depends on |
|---|---|---|---|---|
| Capabilities (drives the UI) | `me` | none | returns only the effective scope; never a list of all branches | WP7 (allow-list entry) |
| Home tiles | `home_summary` | `sales_summary`, `shifts`, `approvals`, `exceptions` (counts) | per-branch category check; D-035 blinding per branch; no cross-branch total unless set-total rule passes | WP5, WP7 |
| Branch overview | `branch_overview` | any of the above for that branch | branch in set for each card; else card omitted | WP7 |
| Sales by day / items | `sales_by_day`, `sales_top_items` | `sales_summary` | date window <= grant window and <= 92 days | WP7 |
| Invoice list / detail | `sales_invoices`, `sales_invoice` | `sales_detail` (+ `customers_pii`) | invoice's `pos_profile` branch re-read from DB and tested against the set (IDOR guard) | WP7 |
| Stock list / item | `stock_levels`, `stock_item` | `stock_levels` | warehouse in set; no valuation fields | WP7 |
| Shift status | `shifts_status` | `shifts` | no amounts | WP7 |
| Closing result | `drawer_results` | `drawer_result` | closing is submitted (final); branch in set | WP7 |
| Live expected cash | `drawer_live` | `drawer_live` | refused if caller sells now, or is the cashier of that shift, or grant lacks it; owner step-up optional | WP7, D-030 design |
| Cash moves | `cash_moves` | `cash_moves` | branch in set | WP7 |
| Exceptions | `exceptions_day` | `exceptions` | filter by branch set; event-type allow-list excludes access/security rows | WP5 (reader rules), WP9 |
| Approvals list | `approvals_inbox` | `approvals` | branch in set; excludes items requested by the caller himself | WP7 |
| Decide approval | `approval_decide` | operation `approve_return` / `approve_cash_move` / ... | same business function as the desk path, plus section 6 controls | WP3b generalisation, WP7 |
| Alerts | `alerts_list`, `alert_ack` | `alerts` / `ack_alert` | Mission 01 scoping; no alerts about himself | Mission 01 |
| Daily summary preview | `digest_preview` | `daily_summary` | uses the same builder as the sender | WP7 |
| Own settings | `settings_get/set` | none | only own record | WP7 |
| Grants admin | `grants_*` | owner only | `is_owner`, fresh 2FA, reason | WP3b, WP5 |

### 4.3 Things the UI must never do
Never compute permissions client-side, never receive "all branches" and filter, never receive a field "to hide it", never include hidden elements in the DOM, never accept a branch from local storage as truth. The `me` answer is only a convenience for layout; every later call is decided again.

---

## 5. Permission model: the "PARIS Follow-up Grant" (adjustable)

### 5.1 Structure (person x activity x branch set x categories x operations)
New doctype **PARIS Follow-up Grant** (name = user, like PARIS Figures Grant: `autoname field:user`, unique):
| Field | Rule |
|---|---|
| `user` | enabled user; not Administrator; not holding System Manager / PARIS IT / Script Manager / Website Manager (technicians never become figure readers: `[ADMIN_NOT_FOLLOWUP]`, same idea as the planned `[ADMIN_NOT_ACCOUNTANT]`); not holding PARIS Cashier (a cashier's roles combine only with an allow-list, `roles.py`) |
| `user_creation` | server sets `User.creation`; the grant counts only for that record (R9-3 pattern, rename/re-create never inherits) |
| `status` | Active / Suspended / Revoked (revocation is also a delete in audit) |
| `review_by` | date, default +90 days; overdue grants are listed in the owner's digest, not auto-removed |
| `reason` | >= 10 chars |
| `granted_by`, `granted_on` | server only; owner only |
| `scopes` (child, <= 20 rows) | **activity** (Company link), **branch** (Link, named; or **branch group** = new doctype `PARIS Branch Group`, a named list of branches), **category checkboxes** (section 5.2), **operation checkboxes** (section 5.2), `company_wide` (checkbox, see 5.3), `history_days` (default 31, max 92) |
No wildcard: "all branches" cannot be typed; a new branch never enters an existing grant automatically. A category list lives in code (`followup_registry.py`); a test fails if the registry and the checkbox fields differ.

**Effective permission** for (category, branch) = any active scope row that names the branch (directly or via a group) with that category ticked, intersected with the checks of section 4.1.

### 5.2 Categories and operations (flexible, per scope row)
| Category | Content | Default | Notes |
|---|---|---|---|
| `sales_summary` | counts, net sales, returns, discounts, ticket size, hourly | off | **no cost, no profit** |
| `sales_detail` | invoice list and detail | off | customer fields masked |
| `customers_pii` | full customer name and phone | off | rarely needed |
| `payments_mix` | totals by payment mode | off | blinded under D-035 |
| `profit` | cost, margin | **not built in phases 1-2** | needs valuation review; owner only |
| `stock_levels` | quantities per branch, low stock | off | |
| `stock_value` | cost value | **not built** | owner only |
| `shifts` | who/when/status, no money | off | |
| `drawer_result` | closed-shift counted/expected/difference | off | |
| `drawer_live` | expected cash of an open shift (D-030 P2) | off | highest sensitivity |
| `cash_moves` | cash in/out list | off | |
| `exceptions` | branch exceptions list | off | no security rows |
| `alerts` | alert list | off | Mission 01 |
| `approvals` | see the inbox | off | |
| `daily_summary` | WhatsApp/in-app daily summary | off | needs consent (section 9) |
| Operations | `approve_return`, `approve_cash_move`, `approve_discount`, `approve_stock_transfer`, `review_closing`, `ack_alert` | all off | each with the controls of section 6; never user/role/limit/grant administration |

### 5.3 Mapping onto and extending the PARIS Figures Grant (D-034)
| Question | Design |
|---|---|
| Does the Follow-up Grant replace the Figures Grant? | **No (recommended).** The Figures Grant keeps its meaning: *desk/cashier-side* blind-count exception, own branch, no effect while a shift is open. It is not touched by this feature. The Follow-up Grant governs only `paris_erp.api.followup.*`. Reason: avoids weakening the reviewed D-034/D-035 code and tests. Alternative (merge them) is listed as decision 5. |
| Can a Follow-up Grant widen desk routes? | **No.** It adds no DocPerm, no User Permission, no `permission_query_conditions` entry. Desk routes keep today's branch scoping and the allow-list. |
| Same safety properties | owner-only create/change/delete on every route incl. Data Import; `user_creation` binding; audit rows `followup_grant` (granted/changed/removed/refused) shown in the owner's digest; a refused attempt is logged. |
| Relation to D-035 | per branch: if the caller has an open shift (`shift_guard.open_shifts`) on a branch, then for that branch the money categories (`sales_summary` money fields, `payments_mix`, `drawer_*`, `cash_moves` amounts) are blinded and **no set total is returned** (otherwise subtraction reveals the figure). After a genuine closing only still-authorised visibility returns; a revoke during the shift stays in force. |
| Set-total rule | A total across several branches is returned only if (a) every branch is allowed for that category, (b) none is blinded, (c) the set is not all active branches of the activity unless the scope row has `company_wide` ticked. |
| Company-wide rule (R-ALL) | If a scope row's effective branch set covers all active branches of an activity (or of the chain) for any category, the grant is refused at save with `[GRANT_ALL_BRANCHES]` unless `company_wide` is ticked by the owner with a reason; such rows appear in the digest under their own heading. Rationale: per-branch figures of every branch reveal the company's volume (D-036). `profit` and `drawer_live` can never be `company_wide` (decision 2). |
| Owner | `is_owner` (not impersonated) gets the full scope without a grant row. Administrator and non-owner System Manager get **nothing** from mobile (H3, D-036). |
| Branch managers / cashiers | A PARIS Branch Manager may hold a grant (his branch responsibility). A grant to other branches than his own is an explicit cross-branch authority, logged like a PARIS Branch Authority (D-025 #3). A cashier cannot hold one. |
| Accountants | Out of mobile scope in v1 (decision 10); designated accountants (WP5) keep the desk. |

### 5.4 Adjustable model and dependencies on unfinished work (owner's mandatory point 3)
The model above is deliberately **configuration, not code**: categories and operations are registry entries, scope rows are data, thresholds are PARIS Settings. If a decision changes (e.g. partners get company-wide `sales_summary`), it is a grant row or a registry line, not a redesign.

| Component | Depends on | State today | Fallback until it is done |
|---|---|---|---|
| Method allow-list entries for follow-up methods; Follow-up users as allow-list subjects | **WP7** (D-042 (2); enforcement; log mode then enforce) | not approved | Phase 1 may be built and tested on the test site with the allow-list in `log` mode **only with zero DocPerms and the method-level check**; it is **not released to a real person until WP7 is enforce-proven** |
| Designated-accountant concept and `owner_only_figures` redesign; digest readers (owner + designated accountant) | **WP5** | not approved | grants refuse any user who is System Manager or accountant until WP5 defines the pattern; digest "follow-up" section visible to the owner only |
| PARIS IT role (technician has no read of figures or of the new doctypes) | **WP4** | not approved | new doctypes carry no DocPerm for anyone except the owner path; registry rule `AC-FOLLOWUP-*` added to the guard so non-owner System Manager is refused even without WP4 |
| Settings, template, Notification preview, manual/Query report guards (could leak figures to a non-owner and could expose our digest text) | **WP6** | not approved | the daily summary text is never stored in Notification/Email Template; summaries are built in code only |
| Fixture migration and enforce in CI | **WP10** | not approved | mobile tests run in the same CI mode as the other suites once WP10 exists |
| Fresh 2FA for owner (step-up) | **WP3b** | committed on paris-audit (cfb47cf), Review A pending | needs a **generalisation** (section 6.3) for non-owner approvers |
| Digest "Access and security" section, off-box daily head | WP9 | not approved | follow-up grant events still land in PARIS Audit Log and the existing exceptions digest event list |
| Audit log fields, hash chain | WP1/WP2 | done on paris-audit | - |
| Alerts screen | Mission 01 (R-20, D-018 execution not approved) | not approved | exceptions screen only |
| WhatsApp | provider and cost approval (P7, D9) | not decided | in-app summary and manual share |

---

## 6. Management actions, not only reports (owner's mandatory point 1)

### 6.1 Vision
The phone is a **control room**: see an exception, understand it, and decide it on the spot within the permission that Michael gave that person. All actions reuse the existing server business functions (same checks as the desk, same audit), so mobile never adds a second implementation of a financial rule.

### 6.2 Actions by phase, with extra controls
Legend: **2FA** = fresh step-up code (<= 10 min, per session, section 6.3); **Reason** = typed reason (not a filler, `reason_rules.py`); **Audit** = PARIS Audit Log row with `channel = mobile`, device id, before/after; **2P** = two-person rule (executor is not approver); **Th** = only above a PARIS Settings threshold.

| Action | Existing server function | Phase | 2FA | Reason | Audit | 2P / other controls |
|---|---|---|---|---|---|---|
| Acknowledge / comment on an alert or exception | new (Mission 01 lifecycle) | 3 | no | optional (comment) | yes | nobody acts on alerts about himself |
| Approve / reject **cash-out above limit** | `approve_cash_move` | 2 | Th (always above the shift limit 1,500 EGP, D-026) | on reject, and above threshold | yes | approver is not the requester; branch-bound (D-025 #3) |
| Approve / reject **cross-branch return** | `decide_return_approval` | 2 | yes | yes | yes | **2P** (D-027): approver is not the executor; receiving branch manager or owner (D-026 #3) |
| Approve **exceptional discount** (above cashier cap, manager cap) | existing discount reason flow (D-029) | 3 | Th | yes (mandatory reason) | yes | recorded in the exceptions log; cannot raise the cap |
| **Closing review** (approve a closing with a difference above the 50 EGP limit) | D-030 P5 design (not implemented) | 3 | yes | yes | yes | **2P**: whoever closed cannot approve (D-030 (5)); the shortage entry is automatic and cannot be stopped |
| **Stock transfer** request approval | needs design (inter-branch reservation R-13 is "partial") | 4 | yes | yes | yes | **2P** (requester != approver); both branches in the approver's scope |
| Gift card issue/top-up/cancel | `gift_card_*` | 4 | yes for cancel/reconcile | yes | yes | limit 5,000 EGP central setting |
| Price change approval | `PARIS Price Change` doctype | 4 | yes | yes | yes | **2P** |
| Request a limit change | **never executed on mobile**: becomes a request to the owner (OD-14 screen) | 4 | - | yes | yes | limits stay owner-only (D-025 #5, D-026 #1) |
| **Never on mobile** | users, roles, passwords, grants of others, system settings, deleting/cancelling invoices, editing history, stock adjustments, data export | - | - | - | - | refused by the allow-list and by the guards (WP3) |

### 6.3 Extra controls: how they work
- **Fresh 2FA.** `stepup.py` today verifies only the owner and only for purpose `lower_mode`. Mobile approvals need `stepup.verify(purpose, user)` for any user with a follow-up operation, new purposes (`mobile_decide`, `grant_admin`), the same properties (per session, bound to client fingerprint, 600 s, replay-proof, 5-failure lock). `[DEPENDS: WP3b generalisation, about 1.5 developer-days]`. Prerequisite: the approver has his own Frappe OTP secret; the grant is refused otherwise. `[ASSUMPTION A4]` 2FA is globally enabled on the target site (verify on paris-test).
- **Reason.** Required text goes through the existing reason rules (filler detection, Arabic included, D-029).
- **Audit row.** Written in the **same transaction** as the action (as existing exceptions), with real actor, `channel=mobile`, device id, IP, before/after and the grant row used. Not editable (WP1/WP2).
- **Two-person.** Enforced inside the business function, not in the app (executor != approver; owner exception explicit and recorded).
- **Limits.** Per-person daily cap of mobile decisions (default 30) to limit the damage of a stolen session; exceeding it requires the owner.

---

## 7. API surface (new whitelisted read and action methods)

All methods in a new module `paris_erp/api/followup.py`, all `@frappe.whitelist(methods=["POST"])`, all start with `ctx = followup_scope.require(category, branch=..., operation=...)`. Common input rules: no `doctype`, `fields`, `filters`, `order_by`, `group_by`, `cmd`; ids are validated against the server's own set; dates in Cairo day boundaries (`reason_rules.day_bounds`); `limit <= 50`; response keys fixed (no `*`). Aggregates are computed by dedicated PARIS code with parameterised SQL over `branch IN (server_set)`; **never** `reportview`, `get_list` with client fields, `query_report`, number cards or charts.

| Method | Inputs | Output (minimised) | Permission check | Phase | Reconciles to |
|---|---|---|---|---|---|
| `me()` | - | name, language, scopes (branches with labels, categories, ops), flags (blinded branches, privacy hints), server time | any active grant or owner | 1 | - |
| `home_summary(day?)` | day | per allowed branch: open/closed, net sales, invoice count, returns count, last sale time; counts for approvals/exceptions | `sales_summary`/`shifts` per branch, D-035 blinding | 1 | POS Register, Sales Register (as Mission 01 M1, M5) |
| `branch_overview(branch, day?)` | branch id, day | cards available to the caller | per card | 1 | same |
| `sales_by_day(branch, from, to)` | <= 92 days | rows per day | `sales_summary` | 1 | POS Register |
| `sales_top_items(branch, day, limit<=20)` | | item, qty, net | `sales_summary` | 1 | Sales Invoice Item |
| `sales_invoices(branch, day, cursor)` | | masked list | `sales_detail` | 2 | Sales Invoice |
| `sales_invoice(name)` | | detail without cost | `sales_detail`, branch re-read | 2 | |
| `shifts_status()` | | per branch: shift id, user display name, opened at, status | `shifts` | 1 | POS Opening/Closing Entry |
| `stock_levels(branch, q?, group?, cursor)` | q: text up to 40 chars | item, qty, low flag | `stock_levels` | 2 | Bin |
| `stock_item(item, branches?)` | | colour x size grid | `stock_levels` | 2 | |
| `drawer_results(branch, from, to)` | | per closing: modes, counted, expected, difference, closed by | `drawer_result` | 2 | POS Closing Entry, cash-difference JE |
| `drawer_live(branch)` | | expected per mode of the open shift | `drawer_live`, not selling, not that shift's cashier | 3 | `_shift_numbers` |
| `cash_moves(branch, day)` | | list | `cash_moves` | 2 | PARIS Cash Move |
| `exceptions_day(day, branch?)` | | digest rows (event allow-list) | `exceptions` | 2 | PARIS Audit Log |
| `approvals_inbox()` | | pending items in scope | `approvals` | 2 | PARIS Return Approval / Cash Move |
| `approval_decide(kind, name, decision, reason, uuid, otp_ticket?)` | | server result | operation + section 6 | 2 | reuses `decide_return_approval` / `approve_cash_move` |
| `alerts_list(cursor)`, `alert_ack(name, note)` | | | `alerts` | 3 | PARIS Alert |
| `digest_preview()`, `consent_set(channel, on)` | | the exact text | `daily_summary` | 3 | digest builder |
| `settings_get/set()` | | own prefs | own record | 1 | |
| `push_register(sub)` | | | any | 3 | |
| Owner only: `grants_list`, `grant_save`, `grant_revoke`, `devices_list`, `device_revoke`, `access_digest` | | | `is_owner` + fresh 2FA + reason | 2 | PARIS Audit Log |

### 7.1 Limits
| Limit | Value (proposal, tuned in a spike) |
|---|---|
| Rate | 60 requests/min/user; heavy aggregates 20/min; 3,000/day; decisions 30/day; excess -> `[RATE_LIMIT]` + digest counter `[ASSUMPTION A3]` |
| Query | date range <= 92 days; page <= 50; text search <= 40 chars; max scope rows 20; DB statement timeout 5 s |
| Payload | home <= 15 KB gz; no images |
| Cache | **none across requests** in v1 (D-039 (4): per-request cache in `frappe.local` only); speed from indexed queries and, when needed, a server-written daily snapshot table (data, not cache). A short-TTL branch-level cache is decision 12. |
| Response headers | `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, strict CSP on the app pages |

### 7.2 How they join the allow-list and the upgrade watch-list
1. **Allow-list (D-042, `allowlist.py`):** one `method` entry per method above, roles = holders of an active grant (resolved at check time) and PARIS Branch Manager where he holds a grant, verb POST, **no argument constraints needed because none takes a doctype** (design principle), `source=` pointing to the mobile JS file and line. `guest` entries: none. Paths: `/m`, `/m/sw.js`, `/m/manifest.webmanifest`, `/assets/paris_erp/m/*`. Never listed: everything in Appendix A "never listed" of the access plan. `[DEPENDS: WP7]`.
2. **Gate (`allowlist_gate.py`):** every entry resolves, is whitelisted, has a source; the whitelist baseline is unchanged. A new follow-up method fails the gate until the reviewer reads it.
3. **Upgrade watch-list (D-039 (3)):** a section "follow-up dependencies" lists the ERPNext/Frappe internals the SQL relies on (Sales Invoice `pos_profile`, `docstatus`, `is_return`, `base_net_total`, `posting_date`; Bin; POS Opening/Closing Entry; Item variants; `frappe.rate_limiter`; `frappe.twofactor`; session functions). Any change blocks the upgrade gate until the follow-up reconciliation tests pass on the new version.
4. **Guard registry:** `PARIS Follow-up Grant` and `PARIS Branch Group` registered in `access_registry.py` as owner-only on every document event, like PARIS Figures Grant.

---

## 8. Mobile-specific security threats and controls

| Threat | Control |
|---|---|
| **Lost or stolen phone** | App lock (PIN, 2 min idle, client-side, derives the key for the local cache); server session lifetime for follow-up users shortened to 24 h idle `[ASSUMPTION A5: can be set per user class without core change; spike]`; owner can end all sessions of a person from "People & access" and revoke a device; revoking a grant takes effect on the next request; offline cache is encrypted with the PIN-derived key (WebCrypto) and expires after 12 h; cache wiped after 5 wrong PINs. |
| **Shared phone / family member** | Privacy mode (figures hidden until tap, auto-hide 30 s), no auto-fill of the PIN, per-user cache key, logout purges the cache and service-worker caches, new-device login alert to the owner. |
| **Screenshots / screen recording** | Cannot be prevented in a PWA (honest limit). Mitigations: watermark with user name + time on every figure screen, minimisation (only granted categories), tap-to-reveal, audit of sensitive reads, and the human control: the owner chooses whom to trust. Native Android `FLAG_SECURE` exists only in a native wrapper (decision 1). |
| **Session theft (cookie, XSS, malware)** | Frappe session cookie `HttpOnly`, `Secure`, `SameSite`; follow-up methods accept **cookie sessions only** (no API key/token/OAuth, like step-up) so a leaked key cannot read figures; POST + CSRF; strict CSP without inline script and no third-party scripts on the app pages; step-up bound to client fingerprint (existing design); sensitive actions need a fresh code that a stolen cookie does not have (OWN-SU-04 pattern). |
| **Push notification content** | Lock-screen content is **generic only**: "You have 3 items waiting" / "daily summary ready". Never an amount, a branch figure, a customer, an employee or a shortage. Web push needs iOS 16.4+ and a home-screen install `[ASSUMPTION A6]`. |
| **WhatsApp content** | Section 9. |
| **Network (public Wi-Fi, MITM, phishing page)** | HTTPS only with HSTS; the installed icon opens the right origin; the login page shows "last sign-in" info; no figure is ever sent over SMS. |
| **SIM swap** | 2FA is TOTP (authenticator app), not SMS. WhatsApp number is never a login factor. |
| **Over-broad grant / insider** | per-person category and branch lists; `review_by` dates; owner digest of grants and of mobile decisions; per-person daily decision cap; two-person rule on money-moving approvals. |
| **Subtraction attacks** (sum of allowed minus visible total) | no set total when any branch is blinded or a category differs (5.3). |
| **Enumeration** (guess other branch ids, invoice names) | refusals identical for "not allowed" and "does not exist"; invoice detail re-checks branch from the database. |
| **Backups of the phone** | no figures in `localStorage`; encrypted IndexedDB only; cache excluded from cloud backup where the platform allows `[ASSUMPTION]`. |

Audit policy for reads (to avoid flooding the sealed log): denials and all operations are logged each time; `drawer_live`, `customers_pii`, access digest each time; other reads as one summary row per user/day/category/branch written by the nightly job.

---

## 9. WhatsApp daily summaries (study only; no provider was contacted)

### 9.1 Options
| Option | Security | Cost | Maintenance | Verdict |
|---|---|---|---|---|
| **A. None; in-app summary + "share to WhatsApp" button** (the person taps and sends himself) | nothing leaves the server automatically; the person chooses what to forward | 0 | none | **Phase 1-2 recommended** |
| **B. WhatsApp Business Platform, Meta Cloud API direct** (official; business-initiated daily messages must use an approved template) | official, but message text passes through Meta; a verified business number is needed | per-message fee by category and country, no monthly BSP fee `[unverified, get a written quote]` | webhook, template approval, number verification | **Phase 3 recommended** after approval |
| **C. A business solution provider on top of Meta** (Twilio, 360dialog and similar) | adds a second processor | per-message + provider markup/subscription | less setup | alternative if B is too heavy |
| **D. Unofficial gateways (e.g. Green-API, which Michael considered)** | automated web-session protocol, ToS and number-ban risk, extra third party sees all text | low | fragile | **not recommended** for figures |
| **E. SMS / email** | SMS weak; email possible | low | | not for figures |
P7: no paid service without Michael's approval; the existing queue sends nothing today (D-007).

### 9.2 Rules for any automatic summary
- **Per person, within his scope only.** Built by the same server function as `digest_preview`, evaluated at send time with the grant as it is then. Grant revoked or suspended = nothing is sent. Blind rule applies (a person with an open shift gets no money line for that branch).
- **Consent.** A record `PARIS Follow-up Consent` (user, channel, phone number verified by a code sent to it, given on, withdrawn on); sending only while consent is active; one tap to stop; separate from marketing consent (R-18).
- **Two tiers:** *Link-only* (safest): "Your PARIS daily summary for 1 Dec is ready" + link; *Figures*: a few lines within granted categories, enabled per person by the owner.
- **Must never be sent:** company-wide figures to anyone but the owner; any figure of a branch outside the scope; profit or cost; drawer expected amounts; customer names or phones; employee names tied to shortages or exceptions (counts only); security or access events; anything from the access digest; set totals when a branch is blinded.
- **Minimisation:** at most 8 lines, numbers rounded as in the app, no invoice numbers.
- **Delivery proof:** each message is a row (extended `PARIS WhatsApp Message`: `sales_invoice` made optional, plus type, recipient user, scope hash, dedup key) so a message is never sent twice and the owner can see what was sent.
- **Cost notes:** volume is small (about one message per person per day; for 6 people about 180 a month) so cost is dominated by setup and the verified number; obtain quotes before approval. `[ASSUMPTION A7]` the Mission 01 queue schema change is reused.
- **Recommendation:** Phase 1-2 option A; Phase 3 pilot of option B with link-only tier for partners and figures tier for the owner only; figures tier for others after one month of clean audit.

---

## 10. Architecture options

| | **A. Responsive Frappe desk page** | **B. PWA served by paris_erp** (recommended) | **C. Separate mobile web app + narrow API** | **D. Native app** |
|---|---|---|---|---|
| What | a desk Page like `paris-pos` | own HTML/JS shell at `/m`, installed to home screen, calls only `paris_erp.api.followup.*`, same origin | separate site/stack, tokens | iOS/Android apps |
| Security | desk shell loads many methods and doctype metadata the user would need on the allow-list; bigger surface; user lands in the generic desk | **small surface**: only our methods; cookie session + CSRF same origin, no CORS; CSP we control | token auth = the class of bugs fixed in R10-3/ARCH-1; CORS; second auth surface | secure storage, biometrics, FLAG_SECURE possible; token handling on device |
| Offline | desk service worker is fragile (`getdoctype` caching, `paris_pos_sw.js` note) | own service worker, explicit read-only cache policy | own | strongest |
| Cost | lowest | low-medium (we own a small frontend) | medium-high, second hosting | high: developer accounts, store review, two platforms (owner has only a phone, iOS needs a Mac for builds) |
| Maintenance | Frappe UI changes on upgrade | own code, small, no desk dependency | two systems | two platforms |
| Upgrade safety (D-039) | exposed to desk internals | depends only on our methods + watch-list | depends on the API | same as C |
| Installable icon | partially | yes (manifest + SW) | yes | store app |
| Push | limited | web push on iOS 16.4+ installed PWA | yes | yes |
**Recommendation: B**, served by the app via a page renderer (the pattern of `sw.py`), no external CDN, no desk bundle, small framework or plain JS, Arabic RTL first. Re-evaluate a thin native wrapper (Capacitor/TWA) only if push or screenshot blocking becomes a hard requirement (decision 1). Pros of B/cons accepted: we maintain a frontend; push is weaker on iOS.

---

## 11. Phasing, dependencies and effort

Effort unit = one developer-day as in the access plan (one Sonnet developer session incl. red/green). Reviews ~1.5 days each. Estimates, not commitments.

| Phase | Content | Must be done first | Dev days |
|---|---|---|---|
| **0 Approval and spike** | Michael approves this design; spikes on paris-test: Website User vs System User for partners, session lifetime, rate limiter, iOS install | review A, D-049 (5) approval | 2 |
| **1 First release (small): owner + branch responsible, read-only** | Follow-up Grant + Branch Group doctypes and guard; resolver; `me`, `home_summary`, `branch_overview`, `sales_by_day`, `sales_top_items`, `shifts_status`, `settings`; PWA shell, Home/Branch/Sales/Settings, manifest, app lock, offline read cache; owner manages grants in the desk form on his phone with step-up; tests | **WP3b done, WP5, WP6/WP10 (enforce in CI), WP7 enforce-proven**; WP4 recommended | ~18 + 2 reviews |
| **2 Management view** | stock, drawer results, cash moves, exceptions, sales detail, approvals inbox and decisions (return, cash-out) with generalised step-up; owner "People & access" screen; device list; access digest | Phase 1 verified; WP9; step-up generalisation | ~14 + 1 review |
| **3 Alerts and messaging** | alerts and acknowledgement, discount/closing-review approvals, `drawer_live`, daily summary with consent, WhatsApp pilot (B), web push (generic) | Mission 01 approved and built; provider decision; WP8 recommended | ~14 + 1 review |
| **4 Later** | stock-transfer approval, gift card, price change approval, thin native wrapper if needed | reservation design (R-13), D-030 implementation | ~12 |
| **Total** | | | **~60 dev days incl. reviews ~ 7** |

**Why WP5 and WP7 first.** The Follow-up Grant extends the owner-only-figures rules WP5 redefines, and a real person must not get an account before the allow-list proves the account has no other door. WP8 (recovery) is not a hard blocker but more people with accounts raises the value of the owner's recovery path. If WP4-WP7 change, section 5.4 shows which component moves.

Phase 1 acceptance in one line: Michael and one branch responsible read live sales and shift state on a 390 px Arabic screen, each only what the grant gives, with all section-13 tests green.

---

## 12. Open decisions for Michael (each with pros/cons and a recommendation)

1. **Technology.** *B PWA* (rec.) vs desk page vs separate web app vs native. Pros of B: smallest surface, one deployment, installable. Cons: weaker iOS push, no screenshot blocking. **Rec: B.**
2. **Can partners see company-wide figures?** (a) never (b) per-person `company_wide` flag on selected categories (c) by default. Pros of (b): flexible, explicit, logged. Cons: one flag reveals the company's volume to that person; easy to over-grant. **Rec: (b), only for `sales_summary` and `stock_levels`, never `profit` or `drawer_live`; partners start with named branches.**
3. **Profit/margin on mobile.** Build later vs now. Pro of later: valuation/cost correctness is not reviewed; fewer leaks. Con: partners ask for it. **Rec: not before Phase 4, owner only first.**
4. **Partner account type.** System User with zero DocPerms vs Website User (no desk) `[to verify in spike]`. Pro of Website User: no desk at all. Con: unknown behaviour with 2FA, sessions and roles. **Rec: spike, prefer Website User if it passes.**
5. **Merge or keep Figures Grant and Follow-up Grant.** Keep separate: safe, no change to reviewed code, two places to look. Merge: one concept, but touches D-034/D-035 tests. **Rec: keep separate; show both in one owner screen.**
6. **Meaning of "activity".** Company (A1) vs a new Activity dimension. Pro of Company: exists, G8 pending anyway. Con: factory vs retail inside one company would not separate. **Rec: Company until G8 is decided.**
7. **Branch group.** Named groups (new doctype) vs only named branches. Pro: easy to grant "Paris + Mall Paris". Con: groups hide membership changes. **Rec: groups allowed, membership changes logged, new member not auto-added to existing grants.**
8. **Mobile approvals.** Allow from Phase 2 vs read-only until Phase 3. Pros: real control from anywhere. Cons: stolen-session risk; step-up needed. **Rec: allow cash-out and cross-branch return approvals in Phase 2 with fresh 2FA, reason and the daily cap; discount/closing/transfer later.**
9. **Session and device policy.** App lock PIN + 24 h idle + device list vs plain Frappe login. Pros: lost-phone safety. Cons: friction. **Rec: PIN + device list.**
10. **Accountant on mobile.** Include (designated accountant) vs not. **Rec: not in v1; revisit after WP5.**
11. **Offline cache of figures.** None vs 12 h encrypted. Pro of cache: useful in poor network. Con: figures on the phone. **Rec: 12 h encrypted by PIN, per user; owner can choose none per person.**
12. **Short-TTL (30-60 s) branch-level aggregate cache** against D-039 (4) (per-request only). Pro: speed under load. Con: new cross-request cache near permission code. **Rec: not in v1; add only if measurements require, keyed with no user data and applied after the grant check.**
13. **WhatsApp.** None / manual share / Meta Cloud API / BSP / unofficial. **Rec: manual share now, Meta Cloud API link-only pilot in Phase 3, figures tier later; no unofficial gateway.**
14. **Grant review period** default 90 days with a digest reminder vs no expiry. Pro: forgotten grants surface. Con: admin work. **Rec: 90 days, reminder only, never auto-delete.** (Also: customer phone masked by default; Arabic-Indic vs Western digits to be chosen by the owner after seeing both.)

---

## 13. Test plan and acceptance criteria

Conventions as the existing suites: each check prints `CHECK followup <id>=PASS|FAIL|NOT TESTED`; tests are written first and shown red on the previous commit; earlier suites rerun (P3); CI only after separate approval; distinct **canary numbers per branch** that must not appear anywhere in a response to a person not allowed to see that branch (full JSON search, as Mission 01).

### 13.1 Functional
Totals per branch equal POS Register / Sales Register within 0.01 (home, branch, sales, top items); returns, discounts and net sales identities; Cairo day boundary; shift state; last sale time; closing results equal the closing entry; pagination without duplicates; date-range limits; masks; empty branches; timezone; Arabic text and numerals; idempotent decisions (same uuid twice = one decision).

### 13.2 Permission matrix (positive and negative)
Rows: owner, partner (2 named branches, sales without profit), partner (stock only), activity manager (3 branches), branch responsible (1 branch), branch responsible with an open shift (D-035), user without a grant, user with a suspended/revoked/expired grant, renamed user, re-created user with the same id, non-owner System Manager, Administrator, PARIS IT (WP4), cashier, designated accountant (WP5).
Columns: every category x {own branch, other branch, all branches} x every method. Expected: allowed exactly as granted; everything else `[FOLLOWUP_*]` 403 with no data and an audit row. Extra negatives: set total absent when a branch is blinded; `[GRANT_ALL_BRANCHES]`; `profit` cannot be `company_wide`; a cashier cannot be granted; a technician cannot be granted.

### 13.3 Bypass attempts (with a follow-up user's session, and with a stolen session)
- Direct desk/API routes: `/api/resource`, `/api/v1`, `/api/v2/document|doctype|method`, `frappe.client.get_list/get_count/get_value`, `reportview.get/get_stats/export_query`, `query_report.run`, Prepared Report, number card, dashboard chart, `run_doc_method`, `savedocs`, `search_link`, global search, print/PDF, Data Export, Flow/MCP, `cmd=` route, case/space variants, alias module names (all must hit the allow-list or zero DocPerms).
- Auth variants: API key/secret, `Authorization: token`, OAuth bearer, Basic, impersonation (follow-up methods refuse non-cookie and impersonated sessions), `Guest`.
- Parameter attacks on every follow-up method: foreign branch id, branch of another activity, invoice name from another branch (IDOR), negative/huge page and range, SQL metacharacters, JSON where text expected, duplicate keys, unicode lookalikes, unknown extra keys ignored or refused.
- Grant administration: System Manager, Administrator, PARIS IT, the grantee himself, Data Import, REST PUT/PATCH/DELETE, rename, bulk update; each refused and logged; owner without fresh 2FA refused (OWN-SU pattern).
- Timing: revoke mid-session (next request refused), shift opened mid-session (money fields disappear on the next call), user disabled, role removed, grant `review_by` passed (still valid, digest only).
- Subtraction: set total vs per-branch values.
- Rate limit and daily caps; repeated refusals appear in the digest.
- Notifications: push and WhatsApp builders called for a revoked or non-consenting user send nothing; contents scanned for forbidden classes (company totals, names, phones, drawer figures).

### 13.4 Offline and network
Service worker serves the shell offline; cached answers carry "as of" and expire; cache encrypted; wrong PIN x5 wipes; logout and user switch purge caches; no write is possible offline; flaky link: duplicated decision uuid yields one decision; slow 3G budget (home <= 15 KB, first meaningful paint target < 3 s `[to be measured]`).

### 13.5 UI e2e at 390 px RTL
Playwright (Chromium mobile emulation, 390x844, `dir=rtl`, locale ar-EG): every screen renders without horizontal scroll, touch targets >= 44 px, mirrored layout, Arabic text not truncated, tab order, tap-to-reveal and auto-hide, app lock, banners, install manifest valid, screenshots saved as evidence. Plus **UI-forced-visible test**: DevTools-style forcing every hidden control visible changes nothing server-side (section 4 rule). Plus real-phone check by Michael (D-047 practice: mobile test on a real phone before any production).

### 13.6 Acceptance criteria
1. 0 canary leaks across the whole matrix and bypass list. 2. Every follow-up method has an allow-list entry with `source`, resolves, and the gate is green; a log-mode run shows no would-refuse for the app's own journeys. 3. No ERPNext/Frappe core change; the follow-up section of the upgrade watch-list exists and the gate fails on a planted change. 4. All earlier suites (D-033..D-036, WP1..WP3b) unchanged and green (no assertion weakened). 5. Reconciliation to POS Register within 0.01 for 3 test days. 6. Every operation produces exactly one audit row with real actor and `channel=mobile`; step-up and two-person rules proven red then green. 7. Independent review (not the developer) READY, with the reviewer re-running the attacks. 8. Michael's own hands-on test on his phone. 9. No production touched.

---

## 14. Appendix: summary of the owner's four mandatory points and where they are
| Point | Section |
|---|---|
| 1 Vision beyond reports: alerts, approvals, management actions by phase with extra controls | 6 (and 3.8, 3.9) |
| 2 Server-side decision only, hard rule, mapping of every screen and action to a server check | 1.2 H1, 4 |
| 3 Do not assume the permission system is finished; adjustable model; "Depends on" per component | 5.4, 4.2 (Depends on column), 7.2, 11 |
| 4 No impact on priority work: read-only, no CI/push/branches | 1.3 |
