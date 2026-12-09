# PARIS ERP: OFF-1 evidence, OFF-1 test plan and the independent offline security review scope

Status: **study / test plan only (D-069 C7).** No code, no CI run, no test was added or run for this document.
Code read at `origin/paris-audit` @ `65ad347` (ERPNext 16.60.0 / Frappe 16.60.2, app `apps/paris_erp`).
Prepared 9 Dec 2026. Every remediation in section 4 is an **option**; the security decision belongs to Michael (D-064 #7).

---

## ملخص بالعربي (بالمصري)

**إيه المشكلة (OFF-1)؟**
لما الكاشير يفتح شاشة البيع، السيرفر بيبعت للجهاز **قايمة كل عملاء الشركة** عشان الشاشة تشتغل من غير إنترنت.
كل عميل بيتبعت باسمه، ورقم موبايله، ورصيد المديونية بتاعه، وحد الائتمان، ونقط الولاء.
القايمة دي بتتخزن جوه المتصفح على جهاز الكاشير (IndexedDB) **ومالهاش مدة انتهاء** و**مابتتمسحش لما الكاشير يعمل تسجيل خروج**.
ده عكس قرارك D-029: "مفيش تنزيل كامل لقايمة العملاء من غير ضوابط".

**إيه اللي اتأكد فعلاً؟**
- من قراءة الكود (مؤكد بالسطر): السيرفر بيبعت **كل** العملاء الشغالين، من غير حد أقصى ولا تقسيم حسب الفرع، والجهاز بيبعت الطلب كامل كل مرة (مابيستخدمش `since`).
- من اختبار قديم في CI (التشغيلة 46311895928 يوم 30 نوفمبر، والكود ده نفسه ماتغيرش من ساعتها): كاشير فرع BR5 شاف عملاء فرع BR4 وأرصدتهم وحد الائتمان بتاعهم. ده **إثبات جزئي** بس.
- **لسه مش متأكد بالاختبار:** العدد الكامل، إن البيانات بتفضل بعد تسجيل الخروج، إن أي حد يفتح المتصفح يقدر يقراها من غير ما يدخل بحسابه، وإن مجموع الأرصدة بيكشف حجم ديون الشركة كلها (وده ممنوع لغيرك حسب D-036).

**إحنا عايزين نعمل إيه؟**
1. اختبار حقيقي في CI على موقع تجريبي ببيانات وهمية في فرعين، **يثبت أو ينفي** المشكلة بالأرقام (القسم 2).
2. مراجعة أمان مستقلة لكل حتة في الشغل من غير إنترنت: التلاعب في الفواتير المتخزنة، تكرار الفواتير، تغيير ساعة الجهاز، البيع الآجل من غير إنترنت، الجهاز المسروق أو المشترك، إلخ (القسم 3).
3. حلول **مقترحة بس** بمميزاتها وعيوبها (القسم 4). **القرار ليك أنت**، ومفيش أي تعديل هيحصل في الكود قبل موافقتك.

**ملاحظة مهمة:** حتى لو صلحنا الـ bootstrap لوحده، الكاشير لسه ممكن يقرا قايمة العملاء من طرق تانية (زي `/api/resource/Customer`). عشان كده الاختبار بيقيس الطرق دي كمان، عشان أي حل يبقى حقيقي مش شكلي.

---

## 0. Confirmed vs unconfirmed (one table)

| # | Fact | Status | Evidence |
|---|------|--------|----------|
| C1 | `bootstrap()` returns every Customer with `disabled = 0`, no row limit, no branch filter | **Confirmed by code** | `api/pos.py:313-316` |
| C2 | Each row carries id, name, mobile, loyalty program, loyalty points, outstanding, credit limit, `balance_as_of` | **Confirmed by code** | `api/pos.py:336-339` |
| C3 | Outstanding, credit limits and loyalty points are computed for the **whole company**, not for the branch | **Confirmed by code** | `api/pos.py:317-321`, `418-427` |
| C4 | `frappe.get_all` and `frappe.db.sql` are used, so no permission query applies; Customer has no `permission_query_conditions` in `hooks.py:117-139` anyway | **Confirmed by code** | `api/pos.py:316`, `hooks.py:117-139` |
| C5 | The only gate is `_profile()`: the caller must be a cashier of the POS Profile asked for (or System Manager / Administrator) | **Confirmed by code**; also tested (G05, G06 in run 46311895928) | `api/pos.py:80-90` |
| C6 | `since` is an optional, client-supplied filter, not a limit. The screen never sends it, so every load is a full download | **Confirmed by code** | `api/pos.py:296,314-315`; `paris_pos.js:475` sends only `pos_profile` |
| C7 | The whole response is stored in IndexedDB `paris_pos` / store `kv` under `boot::<site>::<build>::<apps>::<schema>::<profile>`: the key has **no user** | **Confirmed by code** | `paris_pos.js:142-155, 436-443, 487, 469` |
| C8 | No expiry: offline start uses the cached copy whatever its age (`saved_at` is only shown) | **Confirmed by code** | `paris_pos.js:489-494` |
| C9 | No wipe on logout or user change; the cache is deleted only when an ONLINE bootstrap answers `PERMISSION` / `BAD_PAYLOAD`, or when the build/apps/profile key changes | **Confirmed by code** (Frappe's own logout behaviour on IndexedDB: **not verified**) | `paris_pos.js:444-452, 476-481` |
| C10 | The whole state, customers included, is exposed as `window.parisPOS.state` | **Confirmed by code** | `paris_pos.js:2145-2153` |
| C11 | A BR5 cashier's bootstrap contains BR4 customers, and he reads a BR4 customer's loyalty balance and credit limit | **Confirmed by an earlier CI run (partial)**: `G07_customer_data_is_chain_wide_observed=PASS actual=(True, 'ok', 500.0)` in run 46311895928 at `c3da39c` | `api/pos.py`, `paris_pos.js` and `paris_pos_sw.js` are byte-identical between `c3da39c` and `65ad347` (`git diff --stat` empty). Guards outside these files changed since, so it must be re-run |
| C12 | The bulk-list limit was knowingly not implemented | **Confirmed by test log and docs** | `E07b_customer_bulk_list_limits=NOT TESTED` (run 46311895928); `docs/PARIS_POS_API.md:471, 608, 805` |
| U1 | Exact row count delivered = all enabled customers of the site | **Unconfirmed** (needs OFF1_P01) | — |
| U2 | Data remains readable after logout, from the login page, without a session | **Unconfirmed** (needs OFF1_B02) | — |
| U3 | A second user of the same browser loads the first user's cached list offline | **Unconfirmed** (needs OFF1_B03) | — |
| U4 | Sum of `outstanding` equals the company's customer receivable total, and the loyalty sum is company-wide (a D-036 aggregate given to a non-owner) | **Unconfirmed** (needs OFF1_P05) | — |
| U5 | The same list is also reachable by the cashier via REST / search routes, so a bootstrap-only fix would be cosmetic | **Unconfirmed** (needs OFF1_P09) | `install.py:87` gives the cashier Customer read/select |
| U6 | The service worker's cached desk page keeps the previous user's boot data after logout | **Unconfirmed** (needs SW-03) | `paris_pos_sw.js:11, 76-90` |

---

## 1. OFF-1: code evidence and what can be extracted

### 1.1 Server: `bootstrap()` (`apps/paris_erp/paris_erp/api/pos.py`)

```python
295 @frappe.whitelist(methods=["POST", "GET"])
296 def bootstrap(pos_profile: str, since: str | None = None):
298     profile = _profile(pos_profile)
...
313     cfilters = {"disabled": 0}
314     if since:
315         cfilters["modified"] = [">", since]
316     customers = frappe.get_all("Customer", filters=cfilters, fields=["name", "customer_name", "paris_mobile", "loyalty_program"])
317     points = dict(frappe.db.sql("""select customer, sum(loyalty_points) from `tabLoyalty Point Entry`
318                                    where company=%s and expiry_date >= %s group by customer""", (profile.company, today())))
320     outstanding = _outstanding_all(profile.company)
321     limits = _limits_all(profile.company)
...
336         "customers": [{"customer": c.name, "customer_name": c.customer_name, "mobile": c.paris_mobile,
337                        "loyalty_program": c.loyalty_program, "loyalty_points": cint(points.get(c.name) or 0),
338                        "outstanding": flt(outstanding.get(c.name), 2), "credit_limit": flt(limits.get(c.name), 2),
339                        "balance_as_of": as_of} for c in customers],
```

- `_outstanding_all` (`418-421`): `sum(debit - credit)` from `tabGL Entry` per customer for the whole company.
- `_limits_all` (`424-426`): every `Customer Credit Limit` row of the company.
- `frappe.get_all` ignores permissions; there is no `limit`, so Frappe returns every row.
- Access gate `_profile()` (`80-90`): POS Profile exists, caller is listed in `POS Profile User` (or is Administrator / System Manager), profile not disabled. Nothing else.

### 1.2 Client: storage (`paris_erp/page/paris_pos/paris_pos.js`)

| Line(s) | What it does |
|---|---|
| 142-155 | IndexedDB `paris_pos` v1, stores `kv` and `queue` (keyPath `client_uuid`) |
| 380 | carts key `carts::<site>::<user>` (localStorage + IndexedDB): parked carts hold customer name and phone |
| 436-443 | bootstrap cache key `boot::<site>::<build>::<apps hash>::<schema>::<profile>`: **no user** |
| 444-452 | on start, every other `boot::` key is deleted (only one cache kept) |
| 460, 464-470 | `S.customers` Map from `b.customers`; written back to IndexedDB after each change |
| 472-499 | `loadBootstrap`: online = full download (no `since`) and overwrite; offline = cached copy, **any age** |
| 476-481 | cache deleted only on an online `PERMISSION` / `BAD_PAYLOAD` answer |
| 1034-1127 | customer search runs over the whole local list; shows name, mobile, balance, limit |
| 1387-1403 | offline sale stored in `queue` with `meta.customer_name`, `meta.customer_phone` |
| 2007-2012 | synced queue entries kept 3 days; refused / review entries kept **forever** |
| 2145-2153 | `window.parisPOS = { state: S, queueAll, markPendingForRetry, syncNow, ... }` |

### 1.3 What a cashier, or anyone with the cashier's browser or session, can extract

| Who | How | What (from code) | Proof status |
|---|---|---|---|
| Any user listed on **any** POS Profile | `GET/POST /api/method/paris_erp.api.pos.bootstrap?pos_profile=<his profile>` (one call, scriptable) | Every enabled customer of the site: id, name, mobile, loyalty program; for the profile's company: points, outstanding, credit limit | C1-C5 code; C11 partial CI |
| Same | `since=1900-01-01 00:00:00` or no `since` | Same full set; `since` only filters, it never pages | C6 code |
| Anyone at the device after the cashier logged out | DevTools on any page of the origin (the login page too) → `indexedDB.open("paris_pos")` → store `kv` | The last cached list, with balances as of the last load | U2 to prove |
| Another employee using the same browser profile | open `/desk/paris-pos` offline, or read IndexedDB | The previous user's list (key has no user) | U3 to prove |
| Someone who copies the disk / browser profile of a shared or stolen PC | read the LevelDB files of IndexedDB | Same list, unencrypted | to prove (B07) |
| Any script running on the origin (an XSS anywhere in the desk, a malicious browser extension) | `window.parisPOS.state.customers` or IndexedDB | Same list; also the queue | design fact (C10); XSS presence to test |
| Holder of a copied `sid` cookie of a cashier | the bootstrap call | Same as the cashier (cookie-copy class already found for the owner in A2N1) | to test |

**Other branches' customers:** included. Customers have no branch field and no permission query (C4). D-026 #4 makes customers shared across the chain *by design*, so seeing another branch's customer is not by itself a violation; the open point is the **bulk** copy and its controls (D-029 #2: minimum data, permission scope, secure storage, expiry, preventing extraction).

**Does `since` limit it?** No. It is optional, chosen by the caller, and the shipped screen never sends it (C6).

**Row count:** all customers with `disabled = 0`, including walk-in and customers who only ever bought at another branch, and customers that only deal with another company of the group (their name and phone are sent; their balance is 0 because balances are per company). With D-067 / D-069 (several legal entities), this crosses entity boundaries too. Exact numbers: to be measured by OFF1_P01 and OFF1_P07.

### 1.4 Related exposures

| Exposure | Why it matters | Decision touched | Status |
|---|---|---|---|
| Per-customer **outstanding of the whole company** for every customer | `sum(outstanding)` over the list ≈ the company's customer receivables, an aggregate of the company's credit activity | D-036 (aggregates owner-only), D-033 #1 | Code confirmed; equality to be proven (OFF1_P05) |
| Per-customer **credit limit** of every customer | The company's whole credit policy per customer | D-025 #2 / D-026 #4 "controls on balances" | Code confirmed |
| **Loyalty points** of every customer, company-wide | Points accrue with purchases: the sum and distribution reveal sales volume; `Loyalty Point Entry` is in `blind.VOLUME_DOCTYPES` (`blind.py:122`), i.e. aggregates over it are already owner-only on every other route | D-036 | Code confirmed; to prove (OFF1_P05) |
| Inconsistency with existing protections | Customer Overview / Customer `dashboard_info` "unpaid" are already stripped or refused for a blind cashier (`guarded_methods.py` R8-3, `blind.strip_onload`), but the same figures for **all** customers come in one bootstrap call | D-033 ("Customer Overview explicitly protected") | Code confirmed |
| `customer_balance(customer, pos_profile)` / `loyalty_balance(customer)` | Per-customer live balance for **any** customer id, no rate limit; enumerable with the ids from bootstrap | D-026 #4 controls | G07 partial (BR5 cashier read a BR4 customer) |
| Offline queue / Sync Issue payloads | Customer name + phone in IndexedDB queue (kept forever if refused) and in `PARIS Sync Issue.payload` on the server | D-029 #2 | Code confirmed (`pos.py:1540-1553`) |
| Parked carts | Customer name + phone in localStorage `carts::site::user` | D-029 #2 | Code confirmed |

---

## 2. Red/green test plan that PROVES or DISPROVES OFF-1 in CI

Written for the developer to implement later, **tests first**. Nothing here is implemented yet.

### 2.1 Where and how

- **Server tests:** a new block `OFF1_*` in `tests/paris/audit_pos.py` (it already has the two-branch fixtures `P1`/`P2`, `W`/`W2`, cashiers `C1` (BR4) and `C2` (BR5), manager `M1`, accountant `ACCS`, owner `OWN`, `Guest`, helpers `api()`, `rest()`, `get_list_as()`, `take()`, `sale()`, `offline()`). Workflow `paris-audit.yml`. Alternatively a separate `tests/paris/off1_probe.py` run as an extra step of the same job.
- **Browser tests:** a new block in `tests/paris/pos_ui_e2e.py` (Playwright; it already reads the queue from IndexedDB in `queue(pg)`). Workflow `paris-pos-ui.yml`.
- **Reporting:** two kinds of checks, kept apart on purpose.
  - **Proof checks** (`OFF1_P*`, `OFF1_B*`): print `CHECK ... =PROVEN` / `=NOT-PROVEN` with the measured evidence (the style of `poc_a2new.py`). They never "pass" or "fail" a policy; they settle the facts. Today the expected outcome is PROVEN for most of them.
  - **Acceptance checks** (`OFF1_A*`): written against D-029 #2's five controls, parameterised by Michael's later decision (e.g. `MAX_ROWS`, `ALLOWED_FIELDS`, `TTL_HOURS`). **Red today; green only after a fix he approves.** They must not be weakened to turn green (D-064 #3).
- **Data:** fake only. All names start with `TEST OFF1`, phones in a reserved fake range (e.g. `0105550xxxx`). Nothing from production.
- **Every check prints:** name, PROVEN/NOT-PROVEN or PASS/FAIL/NOT TESTED, environment (run id, commit, site), evidence (counts, key sets, byte size, sample of **fake** rows), and what was not tested.

### 2.2 Setup (fixture `off1_setup()`)

1. Customers (as the fixture owner session):
   - `N4 = 40` customers that buy only at BR4 (one paid sale each through `C1`), 10 of them with an open credit balance (credit limit set by `M1`), 10 in loyalty program `TEST Loyalty` with points.
   - `N5 = 40` customers that buy only at BR5 (through `C2`), same mix.
   - `NN = 20` customers that never bought anywhere.
   - `ND = 5` disabled customers (control: must not appear).
   - `NX = 5` customers that only deal with a second test company `TEST OFF1 CO2` (if the CI site has one; else `NOT TESTED` with the reason). Needed for D-069 multi-entity.
   - One customer whose name is an XSS probe: `TEST OFF1 <img src=x onerror=window.__off1=1>` (used in section 3, harmless).
2. Baseline as Administrator (ground truth): `ENABLED = count(Customer, disabled=0)`, `RECV = sum(debit-credit)` from GL for party_type Customer and the BR company, `POINTS = sum(loyalty_points)` unexpired for the company.
3. Open shifts on `P1` (C1) and `P2` (C2) as the existing suites do.

### 2.3 Roles exercised

| Session | Role(s) | Expected today (code) |
|---|---|---|
| `C1` | PARIS Cashier on P1 (BR4) | full list |
| `C2` | PARIS Cashier on P2 (BR5) | full list |
| `C1x` | cashier removed from P1 after the first load | `PERMISSION` online; cache still on device (browser test) |
| `M1` | PARIS Branch Manager (BR4) | full list if listed on P1 |
| `SM2` | System Manager, not the owner | full list for **any** profile (`_profile` lets System Manager in) |
| `ACCS` | Accounts User | `PERMISSION` (G06) |
| `OWN` | designated owner | full list (G06 `owner_bootstrap_other_branch=ok`) |
| `Guest` | none | refused (G06) |

### 2.4 Proof tests (server)

| Test | Steps | Assertion printed (PROVEN when ...) |
|---|---|---|
| `OFF1_P01_bootstrap_returns_every_enabled_customer` | `C1` bootstrap P1 | `len(customers) == ENABLED` and `ND` disabled ids absent. Prints count, response bytes, time |
| `OFF1_P02_fields_per_row` | same | `set(keys of each row) == {customer, customer_name, mobile, loyalty_program, loyalty_points, outstanding, credit_limit, balance_as_of}` |
| `OFF1_P03_other_branch_customers_with_balances` | `C1` bootstrap P1 | all `N5` (BR5-only) ids present; their `outstanding` equals the GL ground truth per customer; their `credit_limit` equals the limit set by BR5's manager |
| `OFF1_P04_since_is_not_a_limit` | `C1` bootstrap with: no `since`; `since=""`; `since="1900-01-01 00:00:00"`; `since=<now + 1 day>` | first three return `ENABLED` rows; the last returns 0 rows: the caller controls the filter. Also asserts the shipped screen sends no `since` (static check of `paris_pos.js` request body in the browser test) |
| `OFF1_P05_company_aggregates_reach_a_non_owner` | `C1` bootstrap | `abs(sum(outstanding) - RECV) < 0.01` and `sum(loyalty_points) == POINTS` → PROVEN that a company-wide D-036 aggregate is derivable by a cashier. Repeat for `SM2` (non-owner System Manager) |
| `OFF1_P06_same_list_for_every_profile_member` | `C2`, `M1`, `SM2`, `OWN` bootstrap | same id set as `C1` (no scoping by branch, role or profile) |
| `OFF1_P07_other_company_customers` | `C1` bootstrap | the `NX` CO2-only customers are present (name + phone) with 0 balance |
| `OFF1_P08_blind_shift_has_no_effect` | `C1` with an open shift (blind per D-035) | balances still present (records whether the blind rule covers bootstrap; today it does not by code) |
| `OFF1_P09_alternative_routes` | as `C1`: `GET /api/resource/Customer?fields=["name","customer_name","paris_mobile","mobile_no"]&limit_page_length=0`; `/api/v2/document/Customer`; `frappe.client.get_list`; `frappe.desk.search.search_link` (Customer, txt=`TEST OFF1`, page_length 1000); `frappe.desk.reportview.get` / `export_query` | per route: rows returned / refused. PROVEN "bootstrap is not the only bulk route" if any returns `>= ENABLED - 1` rows. A fix must close these too, or it is cosmetic |
| `OFF1_P10_per_customer_enumeration` | as `C2`: `customer_balance` and `loyalty_balance` for every id from P01, timed | number of answers, any refusal / rate limit, total time |
| `OFF1_P11_session_cookie_copy` | copy `C1`'s `sid` to a fresh client (other User-Agent) and call bootstrap | answered → PROVEN that a copied cashier cookie downloads the base |
| `OFF1_P12_get_method_and_cors` | `GET` bootstrap with `Origin: https://evil.example` and the cookie | records `Access-Control-Allow-*` headers; PROVEN only if a cross-origin read would be allowed |
| `OFF1_P13_audit_trail` | after P01-P11 | count of `PARIS Audit Log` / access-log rows that recorded a bulk customer download. Today expected: none (PROVEN "no trace of extraction") |

### 2.5 Proof tests (browser, Playwright)

| Test | Steps | PROVEN when ... |
|---|---|---|
| `OFF1_B01_cache_holds_full_list` | `C1` logs in, opens `/desk/paris-pos`, waits `data-ready=1`; read `kv` key starting `boot::` | `data.customers.length == ENABLED`; key contains no user id |
| `OFF1_B02_cache_survives_logout_and_is_readable_without_session` | then desk logout; on `/login` run `indexedDB.open("paris_pos")` → read `kv` | the list is still readable with no session cookie. Also reads `localStorage` carts and `queue` |
| `OFF1_B03_second_user_same_browser` | same context: `C3` (cashier of P1) logs in with the network cut before bootstrap returns (Playwright `context.set_offline(True)` after login) | the screen shows `C1`'s cached list and balances (`S.bootFrom` starts with `cache`) |
| `OFF1_B04_no_expiry` | set `saved_at` of the cache to 30 days ago via IndexedDB, go offline, reload | screen loads and offers the 30-day-old balances for credit decisions |
| `OFF1_B05_revoked_cashier_offline` | remove `C1x` from P1 (owner fixture), keep the device offline, reload | cached list still used offline; then online → `PERMISSION` and the key deleted (control) |
| `OFF1_B06_global_object` | `page.evaluate(() => window.parisPOS.state.customers.size)` | equals `ENABLED` |
| `OFF1_B07_on_disk_unencrypted` | after B01, grep the Chromium profile's `IndexedDB/*.leveldb` files for a fake phone `0105550....` | phone found in clear text |

### 2.6 Decision rule

- **OFF-1 PROVEN** if P01, P03 and P04 are PROVEN (full chain-wide list to a cashier, not limited by `since`) **and** B01 + (B02 or B03 or B04) are PROVEN (it persists on the device without the D-029 controls).
- **OFF-1 DISPROVEN** if P01 shows fewer rows than `ENABLED` for a cashier by design (e.g. a scope filter exists that code reading missed) or B01 shows no customer list in storage.
- Partial results are reported as such (e.g. "bulk download PROVEN, persistence after logout NOT-PROVEN"). No severity rating is decided in the test; the reviewer proposes one, Michael decides.

### 2.7 Acceptance tests for a future fix (red today, never weakened)

Parameterised by Michael's decision; all names fixed now so the fix is judged against them.

| Test | D-029 control | Assertion (fill the parameter from the decision) |
|---|---|---|
| `OFF1_A01_rows_within_scope` | permission scope | cashier bootstrap rows `<= MAX_ROWS` and only customers inside the decided scope (e.g. served at this branch in the last `D` days) |
| `OFF1_A02_minimum_fields` | minimum data | row keys `⊆ ALLOWED_FIELDS`; no company-wide `outstanding` / `credit_limit` / `loyalty_points` unless decided |
| `OFF1_A03_no_company_aggregate` | D-036 | `sum` of any returned money field cannot equal the company total (no full set of balances) |
| `OFF1_A04_alternative_routes_closed` | preventing extraction | every route of P09 returns `<= MAX_ROWS` or is refused for the cashier |
| `OFF1_A05_expiry_enforced` | expiry | offline use of a cache older than `TTL` is refused by the screen (B04 turns into a refusal) |
| `OFF1_A06_wiped_on_logout_and_user_change` | secure storage | B02 and B03 find nothing |
| `OFF1_A07_extraction_is_logged_and_rate_limited` | preventing extraction | each bootstrap is logged with user, profile, rows; more than `R` per `T` minutes refused and alerted |
| `OFF1_A08_offline_flows_still_work` | non-regression | existing P27-P30, P36, P37, P43, P44, U17, U18 still green: offline sale, offline credit with its warning (D-008), sync, review drafts |

---

## 3. Scope of the INDEPENDENT offline security review

The reviewer is not the developer (D-025, D-062). Each item: what to look at, and a test idea. Existing tests that already cover part of it are named so they are re-run, not repeated.

| ID | Area | What to check (code pointer) | Test idea |
|---|---|---|---|
| OR-01 | **Customer base extraction** | OFF-1 above | Section 2 |
| OR-02 | **Offline queue tampering** | Queue entries are plain objects in IndexedDB (`paris_pos.js:1387-1403`), editable in DevTools. Server re-checks prices (`_price_at`), discount cap and reason, stock, payment modes; it **accepts any customer id** (`pos.py:448-451`), free `customer_name`/`customer_phone` (creates customers), `send_whatsapp` to any phone, `note` | Edit a queued entry: 100% discount, unknown item, price 1, other customer id, gift card / points added, payment mode of another profile, 200 lines, huge strings; sync; assert each is refused or sent to review and nothing posts with the forged values. Re-run F03, F04, P30 |
| OR-03 | **Online use of the offline path** | `sync_offline` posts an over-limit or no-limit credit sale and only logs it (`pos.py:695-702`); nothing checks the device was really offline | Online cashier sends `sync_offline` with an unpaid sale to a customer over his limit → today `created` + `credit_limit_exceeded` issue. Decide (Michael) whether that is acceptable; measure how many such sales one shift can post |
| OR-04 | **Replay / duplicate invoices** | `client_uuid` dedupe (`_existing`, unique field), per-(uuid, type) Sync Issue | Replay the same batch twice, in parallel, across profiles, after the review draft was deleted, with uuid case/whitespace variants and 64/65 chars. Re-run P07, P28, P43, F02 |
| OR-05 | **Device clock tampering** | `offline_created_at` comes from the device (`paris_pos.js:1332`); accepted up to 5 min in the future, same day, after shift start (`pos_logic.py:105-127`); price taken at that time | Set the device clock earlier inside the shift to get a lower old price after a price change; later day / earlier day → draft with that **posting date** (`pos.py:1612`); check a manager cannot submit a back-dated draft into a closed period. Re-run F01 |
| OR-06 | **Review drafts** | `_review_draft` keeps the client's discount and payments unchecked (`pos.py:1579-1628`) | Manager submits a draft with 90% discount: is it blocked or at least flagged with the original code? Re-run F04, G03 |
| OR-07 | **Offline credit-limit warning** (D-008) | Client checks only `allow_credit` and name/phone (`localChecks`, `paris_pos.js:1336-1365`); the shown balance is the cached one | Stale `balance_as_of`; two branches offline selling on credit to the same shared customer at the same time (D-026 #4) → combined over limit; assert both are logged for review. Re-run P36, P37, U18 |
| OR-08 | **Loyalty / gift card offline block** | Client and server refuse redemption offline (`pos.py:534-537`); points are earned on sync | Forge `redeem_loyalty_points` / `gift_card` in a queued entry → review, not posted. Offline sale then return online: points reversed correctly. Re-run P27 |
| OR-09 | **Data left on a shared or stolen device** | IndexedDB `kv` (customers, items, stock, prices), `queue` (customer phones; refused entries kept forever), localStorage carts, SW cache | Inventory of everything readable after logout and after browser restart (B02, B07); a "wipe device" path exists and is tested |
| OR-10 | **Logout / expiry of cached data** | No TTL, no logout wipe, key without user (C7-C9) | B02-B05; revoke a cashier while his device is offline; disable the user; change password; check what still works offline |
| OR-11 | **Shared device, mixed users** | Queue is not per user; carts are | User B syncs user A's pending sales → `OTHER_USER` → drafts created under B's session: check who is recorded as creator and whether A's sales are attributed to B. Re-run P44 |
| OR-12 | **Sync after the shift closed** | Closing is online and cannot know the device's unsent sales (A13.6 not designed) | Close the shift with 3 sales still queued; sync after → drafts (P44); check the drawer count / cash difference posting and the owner's report show them |
| OR-13 | **Service worker cache poisoning / stale shell** | `paris_pos_sw.js`: cache-first for `/assets/` and `/files/` (`:26-31, 93`), network-first for the desk page (`:76-90`), precache list sent by any page on the origin (`:97-121`) | Deploy a new build: old caches purged (version in the URL); a redirect to `/login` is never cached; a user-uploaded public file under `/files/` cannot be served as part of the screen; a page outside the scope cannot add URLs that change the screen's code |
| OR-14 | **Cached desk page** | The desk page HTML is cached under one key for all users | SW-03: after logout, offline, open `/desk/paris-pos`: does the cached HTML carry the previous user's boot (user, roles, CSRF token)? |
| OR-15 | **XSS reaching IndexedDB** | Rendering uses `esc()` (`paris_pos.js:336, 1087`, ...); any XSS on the origin reads `paris_pos` and `window.parisPOS` | Customer / item / note / reason names with HTML and attribute-breaking payloads through every dialog, the receipt print and the sync panel; check CSP headers; check `window.__off1` stays unset |
| OR-16 | **Cross-profile data** | Cache key per profile but customers global; only one `boot::` key kept; carts per user not per profile | Cashier on two profiles switches: no profile's items/prices leak into the other's sale; queued sale of profile A synced while on B is judged by A's rules. Re-run F02, G05 |
| OR-17 | **Device identity** | No device binding for cashiers (owner only, D-065) | Any browser with a cashier password downloads the base; consider whether cashier devices must be registered (decision for Michael) |
| OR-18 | **Server-side copies** | `PARIS Sync Issue.payload` stores the full entry (`pos.py:1549`) | Who can read it (branch query `q_sync_issue`), retention, export routes. Re-run G03 |
| OR-19 | **Volume / denial of service** | Bootstrap size grows with customers and items; batch up to 200 entries | Measure bootstrap time and bytes at 10k / 50k fake customers; 200-entry batch with 200 lines each; no 5xx |
| OR-20 | **Multi-entity (D-067 / D-069)** | Customers global; balances per company | Customers of entity B visible to a cashier of entity A (P07); loyalty program of another company not applied (`pos.py:626-628`) |
| OR-21 | **WhatsApp from offline payloads** | `send_whatsapp` with a forged phone queues a message (stub today) | Before the real API is linked: who can trigger messages to arbitrary numbers, and how many |
| OR-22 | **Restore and corruption** | F05 not tested | IndexedDB cleared / corrupted with sales still queued; browser profile reset; quota exceeded; the queue is never silently lost |

Rules for the review: tests against the server directly, not only through the UI (D-063); report per test: scenario, actual result, evidence, not yet tested, new vulnerabilities; no fix outside scope without approval; a newly found security issue is proven or disproven by a test before Michael decides.

---

## 4. Candidate remediation options for OFF-1 (options only, no decision)

Any option must also close the alternative routes found by OFF1_P09, or it only hides the problem. Options can be combined.

| Option | What it is | Advantages | Disadvantages / limits |
|---|---|---|---|
| **R1. Branch-scoped minimal list** | Bootstrap sends only customers served at this profile/branch in the last D days (or a manager-curated list), with minimal fields (id, display name, masked phone `010*****123`), no company-wide balances | Big reduction of exposure; simple; offline search still works for regulars | Customers are shared across the chain (D-026 #4): a customer from another branch is unknown offline; masking reduces usefulness for the cashier; still a list per branch |
| **R2. Phone-hash lookup** | Device stores `HMAC(key, phone) → id, short name`; cashier must type the full phone to find a customer | No readable list of phones on the device | **Weak if the key is on the device:** Egyptian mobiles are ~4×10^8 values (`01[0125]` + 8 digits), brute-forced in minutes to hours. Only meaningful with a key the device cannot read offline, which defeats offline lookup |
| **R3. Online lookup + small recent cache** | Online: server search by phone/name returning one customer (rate-limited, logged). Offline: only a small cache of recently served customers (e.g. last N of this device); a new phone offline is sent as name+phone and resolved by the server on sync (`_resolve_customer` already does this) | Matches how most sales happen (online); exposure bounded to N; server sees and logs every lookup | Offline, an older customer is not found → his credit and points are not shown; risk of duplicate customers if the cashier types a new name for an existing phone (server resolves by phone, so limited) |
| **R4. No balances in bootstrap** | Remove `outstanding`, `credit_limit`, `loyalty_points` for all customers; online uses `customer_balance` live; offline credit only for cached recent customers with a short-lived, server-signed limit snapshot | Removes the D-036 aggregate exposure directly; balances are fresher | Offline credit for other customers becomes "no information" → either refuse or allow blind (Michael's decision under D-008) |
| **R5. Encryption at rest** | Encrypt the cache with a WebCrypto non-extractable key, possibly wrapped by a per-session secret from the server | Protects against copying the disk / profile files | **Does not protect against the logged-in cashier, any script on the origin, or the browser itself.** If the wrapping secret is needed after a restart without internet, offline start breaks; if it is stored locally, protection is weak. Honest limit: defence against casual disk theft only |
| **R6. Expiry (TTL) and wipe** | `expires_at` in the bootstrap; the screen refuses customer data after TTL (e.g. end of shift / 24 h); wipe `kv`, queue-synced entries and carts on logout and on user change; user in the cache key | Cheap; closes "stolen / shared device days later" | Frappe logout hook needs to run in the page (a closed tab or a killed browser does not run it); TTL too short hurts long outages |
| **R7. Detection and deterrence** | Log every bootstrap (user, device, rows, bytes); rate-limit; alert on repeated or off-hours downloads; canary (fake) customers to trace a leaked list | Visible extraction, evidence for HR / legal | Does not prevent; canaries must be hidden from normal reports |
| **R8. Close the parallel routes** | `permission_query_conditions` / allow-list for Customer reads by cashiers (REST, v2, search_link, reportview, export) | Without it, R1-R7 can be bypassed | Must keep the cashier's legitimate needs (create a customer, see the one in the sale) and ERPNext's own validation reads working; needs full regression |

Trade-offs to present to Michael with the test results: offline usefulness (credit, points) vs exposure; how long a branch is expected to be offline; whether cashier devices should be registered (OR-17).

---

## 5. Next steps (within D-069 C7, no code change approved)

1. Developer implements the OFF1_P* / OFF1_B* proof tests on a test branch (test code only) and runs them on the CI test site; the reviewer checks the evidence.
2. Independent offline review OR-01..OR-22 runs, re-using the existing suites named above.
3. Results + the options of section 4 go to Michael for a decision. Then, only with his approval, the OFF1_A* acceptance tests are set to his parameters and the fix is developed tests-first.
