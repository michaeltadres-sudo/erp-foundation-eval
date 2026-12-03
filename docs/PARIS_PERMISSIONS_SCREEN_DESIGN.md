# PARIS: owner permissions screen ("صلاحيات الأشخاص") — design and governance

Status: DESIGN for Michael's review (requested 3 Dec 2026). Nothing implemented. Builds on D-034 (figures grant), D-035 (blind rule), D-049/D-050 (mobile follow-up), D-054/D-056 (PERM-1 capabilities), D-059 (Administrator trusted, Michael only).

## 0. ملخص لمايكل

- **شاشة واحدة بس** تتحكم منها في صلاحيات كل الناس. النهارده عندنا 3 أنظمة منفصلة لنفس الفكرة: منح رؤية الأرقام، وصلاحيات المشتريات والمخازن، وصلاحيات الموبايل. هنوحّدهم في نظام واحد علشان ما يبقاش فيه مكان منسي.
- **الشاشة شغّالة على الموبايل** لأنك بتشتغل من الموبايل.
- **قوالب جاهزة** (كاشير، مدير فرع، محاسب، شريك). تختار القالب وبعدين تعدّل على الشخص.
- **قبل الحفظ بتشوف ملخص «قبل/بعد»** بالعربي، وتحفظ بكودك وبصمتك.
- **«يشوف إيه فعلاً»:** زرار يوريك بالظبط الشخص ده هيشوف إيه ويعمل إيه.
- **مراجعة شهرية:** بيوصلك كل شهر تقرير «مين معاه إيه»، والصلاحيات الحساسة بتنتهي لوحدها لو ما جددتهاش.

## 1. Governance principles (fixed, not configurable)

| # | Rule |
|---|------|
| G1 | Default is nothing. A person has only what Michael ticked. |
| G2 | Only the designated owner grants, changes, renews or revokes; every save needs a fresh code + device proof (passkey, D-058). |
| G3 | Enforcement is on the server for every path (desk, API v1/v2, reports, exports, mobile, jobs). The screen is only an editor; hiding a button is never the protection. |
| G4 | Never-list: PARIS IT, cashier-role users for management capabilities, and any non-owner System Manager cannot receive the sensitive capabilities (figures, purchase/stock share/export, cashier management). The screen does not show them as tickable. |
| G5 | Separation of duties (warn or block, section 4): e.g. accountants never get cashier management (D-056); a person cannot approve his own cash-out. |
| G6 | Scope is explicit: activity + named branches. "All branches" for figures needs a separate "company-wide" tick with a reason (D-036 rule). New branches never join an existing grant automatically. |
| G7 | Revocation is immediate (open sessions, shares, pending exports and mobile tokens re-checked on the next request). |
| G8 | No delegation: a person can never pass on or re-share a permission he holds, except read-only shares where the share capability itself was granted (PUR-SHARE / STK-SHARE). |
| G9 | Every change is an audit row (who, for whom, before → after, reason, time), sealed in the chain; no edit or delete of history. |
| G10 | Michael chooses the duration of each permission himself when granting it (one week, one month, three months, a chosen end date, or no end date), for any permission. When a duration is set, the permission switches off by itself at the end and Michael is reminded 14 days before; renewal only by Michael. (Michael, 3 Dec 2026) |
| G11 | D-035 blind rule always wins: during a person's own open shift, money figures are hidden whatever he was granted. |
| G12 | One source of truth: the catalogue of permissions lives in code (registry); a CI test fails if the screen, the registry and the server checks disagree. |

## 2. What the screen manages (catalogue)

Each line is one independent permission (capability). "Sensitive" = expires (G10) and alerts on first use.

| Group | Permission | Scope | Sensitive | Maps to |
|---|---|---|---|---|
| البيع | يبيع من شاشة الكاشير | branch / POS profile | no | PARIS Cashier role + POS Profile user (existing) |
| البيع | مرتجع من نفس الفرع | branch | no | existing D-025 rules |
| البيع | خصم حتى (٪ أو مبلغ) | per person number, ≤ profile cap | no | new per-person limit (OQ-1 noted it needs this concept) |
| البيع | صرف من الدرج حتى (مبلغ/وردية) | per person, ≤ 1,500 global (D-026) | no | new per-person limit |
| البيع | موافقة على صرف/مرتجع لغيره | branch | yes | manager approval (existing, scoped) |
| الأرقام | مبيعات فرعه وإجمالياته | branch | yes | PARIS Figures Grant (D-034) |
| الأرقام | تفاصيل الفواتير | branch | yes | mobile `sales_detail` |
| الأرقام | أرقام الشركة كلها | company-wide + reason | yes | D-036 owner decision |
| المشتريات | يشوف / يشارك / ينزّل (كل واحدة لوحدها) | activity (central, D-056) | view no; share/export yes | PUR-VIEW / PUR-SHARE / PUR-EXPORT |
| المخازن | يشوف / يشارك / ينزّل | branch | view no; share/export yes | STK-VIEW / STK-SHARE / STK-EXPORT |
| التكلفة | يشوف أسعار الشراء والتكلفة | activity | yes | RA-15 cost fields (permlevel) |
| إدارة الكاشير | يضيف / يربط بفرع / ينقل / يوقف / يعدّل بياناته الأساسية | branch / POS profile | yes | CASH-ADD / LINK / MOVE / TOGGLE / EDIT |
| الموبايل | متابعة من الموبايل (الفئات المختارة) | branch | depends on category | UI-1 follow-up categories |

Not on the screen (owner-only forever, by design): changing roles directly, User Permissions, settings, scripts and code documents, Administrator, branch authority (RA-14: owner-only, 7 days).

## 3. Screen flow (mobile-first)

1. List of people: name, job, branches, number of permissions, nearest expiry, red mark for anything sensitive.
2. Person page: template selector; branch chips; permission groups as switches; numeric limits inline; expiry per sensitive row.
3. "يشوف إيه فعلاً": computed from the server (same code as enforcement), shows exactly what this person can see and do per branch.
4. Save → summary in Arabic of before → after → reason (required for sensitive) → code + passkey → sealed audit row → immediate effect.
5. Quick actions: "إيقاف كل صلاحياته" (employee leaves / suspected misuse), "تجديد" for expiring rows.
6. Monthly access review: a digest "مين معاه إيه" + expiring in 14 days; Michael confirms or revokes from the same list.

## 4. Separation-of-duties checks

| Combination | Action |
|---|---|
| Accountant + any cashier-management permission | Blocked (D-056) |
| Cashier role + any management or company figures | Blocked |
| PARIS IT + figures / purchase / stock / cashier management | Blocked |
| Same person: cash-out limit + approval of his own cash-out | Blocked at use time (existing two-person rule) |
| Manager with cashier management + figures of the same branch | Allowed with warning (he could add a cashier and watch the money) |
| Company-wide figures for anyone but the owner | Allowed only with reason, appears on top of every monthly review |

## 5. Position and templates (starting points, not live links)

Each person has a recorded position (job) chosen by Michael; the position selects a template, then Michael picks each permission, limit and duration individually (D-061).


Cashier, Branch manager, Accountant, Partner. Applying a template fills the switches; Michael adjusts and saves. Editing a template later never changes existing people silently: the screen lists who differs and Michael applies per person.

## 6. Data model (apps/paris_erp only, no core change)

- `PARIS Access Grant` (one per person): subject user, status, created/modified by owner only.
- Child rows: capability id (from the registry), scope (activity, branch or branch group, POS profile), numeric limit, valid_until, reason.
- Migration: existing `PARIS Figures Grant` rows and any PERM-1 grants are converted 1:1; old doctypes become read-only, then removed after a verified release.
- Derived roles (PARIS Purchase Reader etc., D-056) are assigned and removed by the system only.

## 7. Delivery and tests

- Phase 1: model, registry, server checks, owner screen (mobile), audit and digest, sales + figures + cashier management.
- Phase 2: purchase, stock, cost, sharing/export ledger.
- Phase 3: mobile follow-up categories (UI-1).
- Every permission has an automated on/off test on every route; SoD rules tested; revocation during an open session tested; expiry tested; migration and rollback tested; independent review before any use.
- Estimate: phase 1 about 3–5 days including review; phases 2–3 follow the pilot.

## 8. Open questions for Michael (short)

1. ANSWERED (3 Dec 2026): Michael picks the duration per permission himself, including no end date.
2. ANSWERED (3 Dec 2026): every person gets a position (job: cashier, branch manager, accountant, partner, ...) and individually chosen permissions and limits; per-person discount and cash-out limits in phase 1.
3. ANSWERED (3 Dec 2026): monthly "who has what" review on the 1st of each month.
