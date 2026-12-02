# PARIS ERP: permission matrix design PERM-1 (D-054): owner-granted capabilities for POS cashier management and purchase / stock documents

**Status: DESIGN ONLY (D-054: "first design the permission matrix and present it for review").** Nothing here is implemented. No code, branch, push, CI run or change to any system was made to write it.
**Written:** 2 Dec 2026, by a separate read-only security designer.
**Sources read (local clone only, `/home/claude/perm1/repo`):** `origin/main` @ `1de662f` (master plan D-033..D-054, change ledger RA-10 / RA-11 / PERM-1, `PARIS_IT_ROLE_DESIGN.md`, `PARIS_ACCESS_IMPLEMENTATION_PLAN.md`, `PARIS_MOBILE_FOLLOWUP_DESIGN.md`); `origin/paris-audit` @ `5e78ddf` (`apps/paris_erp`: `access_control.py`, `access_registry.py`, `owner.py`, `stepup.py`, `branch.py`, `roles.py`, `blind.py`, `overrides.py`, `hooks.py`, `limits.py`, `settings_read.py`, the `PARIS Figures Grant` and `PARIS Branch Authority` doctypes, `docs/PARIS_REPAIR_ROUND_A.md`). Frappe `v16.60.2` and ERPNext `v16.60.0` source were also read from public tags (to check the sharing, export and print routes); nothing was run.
**Conventions:** `[ASSUMPTION]` = not verified in code or docs. `[SRC]` = verified by reading the source named. `[DEPENDS: x]` = relies on work that is not finished or not approved. `OQ-n` = open question for the owner (section 9). Line numbers are those of `paris-audit` @ `5e78ddf`.

---

## 0. ملخص للمالك (مايكل)

1. ده تصميم على الورق فقط. مفيش كود ولا تشغيل ولا أي تغيير. مفيش حاجة تبدأ قبل موافقتك.
2. أنت الوحيد اللي تمنح أو تفتح أو تقفل أي صلاحية. بكود 2FA طازج وسبب مكتوب. مفيش مدير ولا محاسب ولا IT يقدر يمنح نفسه أو غيره.
3. فيه 11 صلاحية منفصلة. خمسة لإدارة الكاشير: إضافة، ربط بنقطة بيع، نقل بين نقاط البيع، تعطيل/تفعيل، تعديل بيانات الكاشير. وستة للفواتير الشرائية والمخزن: عرض، مشاركة للقراءة فقط، تنزيل/تصدير، لكل نوع لوحده.
4. كل صلاحية مستقلة. تشغّلها أو توقفها لوحدها، لشخص بالاسم أو لدور. وتحدد النشاط (الشركة) والفروع ونقاط البيع ونوع المستندات والمدة.
5. الافتراضي: ولا حد معاه أي صلاحية غيرك. حتى المحاسب هيحتاج منحة صريحة. هنبدأ بفترة "تسجيل بدون منع" عشان نعرف مين بيستخدم إيه، وبعدها نفعّل المنع.
6. المشاركة للقراءة فقط: لا تعديل ولا حذف ولا اعتماد، ومش بتدّي المستلم حق الطباعة أو التنزيل. اللينكات العامة (بدون تسجيل دخول) لهذه المستندات تتقفل تمامًا.
7. السحب فوري. أول طلب بعد السحب يترفض. كل مشاركة عملها الشخص دي تتلغي في نفس اللحظة. وأي تصدير معلّق يتوقف.
8. كل منح وسحب ومشاركة وتصدير وإجراء على كاشير بيتسجل في سجل التدقيق ويظهر في تقرير اليوم.
9. نقطة خطيرة لازم تعرفها: في النظام العادي أي حد "يشوف" مستند يقدر كمان يطبعه ويحمّله PDF. التصميم بيقفل ده من السيرفر في كل الطرق. ومع كده مفيش نظام يمنع حد من تصوير الشاشة بموبايله. هنقولها بصراحة.
10. ممنوع نهائيًا تمنح أي صلاحية من دول لـ: PARIS IT، الكاشير، Administrator، أو أي System Manager غيرك.
11. إدارة الكاشير: المدير يشتغل على فروعه ونقاط بيعه بس. ما يقدرش يخلّي حد دوره غير "كاشير". وما يقدرش يغيّر حدود الخصم أو النقدية.
12. متوافق مع تصميم "إذن المتابعة" للموبايل: نفس الفكرة (شخص + نشاط + فروع + حدود + مراجعة) ونفس شاشة الإدارة. مفيش نموذجين متعارضين.
13. من الموبايل: المنح والسحب من شاشة الإدارة في المتصفح مع كود 2FA. وفيه زر "اسحب كل صلاحيات فلان" بلمسة واحدة.
14. محتاج قرارك في 22 سؤال (القسم 9)، كل سؤال معاه توصيتي ومميزاته وعيوبه. أهم 6 أسئلة (OQ-1 إلى OQ-6) لازم قبل أي تنفيذ.
15. بعد موافقتك: التنفيذ داخل جولة الإصلاح A، في بيئة الاختبار فقط، بمراجعة مستقلة. لا دمج ولا إنتاج بدون موافقتك.

---

## 1. What this document decides, and what it found

### 1.1 Purpose and hard rules (from D-054, D-033..D-052)

| # | Rule | Source |
|---|---|---|
| P1 | The designated owner account is the only one who grants, changes, suspends or revokes a capability, with a fresh step-up (WP3b) and a written reason. Administrator, every non-owner System Manager, PARIS IT, the chief accountant and every holder of a capability are refused, on every route. | D-054, D-033, D-036, D-047 |
| P2 | Default is none. A fresh install, a new user, a new role, a new branch, a new doctype never receives a capability by itself. | D-054 ("No broad permissions by default") |
| P3 | Each capability is independent: switching one on or off changes no other. View is separate from share and from download / export. | D-054 (C) |
| P4 | Scope is by activity, branch (and POS Profile for cashier management) and document type. No wildcard: "all branches", "all companies", "all document types" cannot be typed. | D-054 (C), D-049 (3), mobile design 5.1 |
| P5 | A read-only share never allows edit, delete, submit, cancel, amend or re-share. | D-054 (C) |
| P6 | A holder cannot grant himself, cannot widen his scope, cannot delegate the right to grant. | D-054 (C) |
| P7 | Revocation is immediate, including existing share rows (DocShare), share keys, pending exports and delegations. | D-054 (C), D-052 (2) |
| P8 | Every grant, change, revocation, share and use is a PARIS Audit Log row that appears in the daily digest. | D-054 (C), D-041 |
| P9 | Server-side only. A button hidden in a screen is not a control. No ERPNext / Frappe core change: everything inside `apps/paris_erp`. | D-042, D-051 (4) |
| P10 | Fail closed: any error in a capability check refuses (in enforce mode) and leaves a row. | D-051 (6) |

### 1.2 What exists today (grounding)

| Fact | Where |
|---|---|
| The owner is one designated account; Administrator and System Manager give nothing; impersonation is not the owner. | `owner.py` `is_owner`, `same_user` |
| Owner-only security changes run through one guard on the document events of a registry of doctypes; ENFORCED rules refuse a non-owner and demand a step-up code of the owner. | `access_control.py:30` `ENFORCED`, `:356` `decide`, `access_registry.py:43` `_ACCESS` |
| Step-up: a TOTP code valid 10 minutes per session, bound to the client fingerprint; only the owner can verify; single-use tickets exist for one purpose (`lower_mode`). | `stepup.py:84` `fresh`, `:89` `needed`, `:166` `verify` |
| Derived system flows (`branch_sync`, `role_profile_cascade`, `recovery`) let PARIS code write security rows. RA-11 plans that a flow needs an allowed cause. | `access_control.py:198` `system_flow`, `access_registry.py:86` |
| A grant doctype pattern that already works: `PARIS Figures Grant` (name = user, owner-only on every route, bound to `User.creation`, reason, audit row `figures_grant`, shown in the digest). | `paris_figures_grant.py`, `blind.py:231` `has_figures_grant` |
| Branch = warehouse of a POS Profile; a user's branches = profiles that list him; every signed-in user is branch-restricted unless System Manager / Accounts roles / Administrator. | `branch.py:86` `is_restricted`, `user_branches` |
| Branch-restricted staff cannot create / change / submit / cancel / delete Stock Entry, Delivery Note, Sales Order, Stock Reconciliation, Purchase Receipt, Material Request, Pricing Rule, Pick List. They read Stock Entry, Delivery Note, Sales Order, Stock Reconciliation only for their warehouses. **Purchase Invoice and Purchase Order have no PARIS rule at all.** | `branch.py:158` `WAREHOUSE_FIELDS`, `:204` `guard_stock_document`, `hooks.py` doc_events and permission hooks |
| The PARIS Cashier role is least-privilege: no Purchase, Stock or Accounts permission. A cashier combines only with an allow-list of roles; a cashier is never an accountant. | `install.py` `CASHIER_PERMS`, `roles.py` |
| POS Profile access fields (`applicable_for_users`, `warehouse`, `company`) are rule AC-POS-PROFILE-ACCESS, **audit-only today** (RA-11). PARIS limit fields are level 1, owner (System Manager) only, with a reason. | `access_registry.py:64`, `limits.py:151` |
| Sensitive-share list is 14 doctype names; Purchase Invoice is not on it (RA-10). Shares are rule AC-DOCSHARE (enforced, owner + step-up) only for that list or when write / share / submit / everyone is set. | `access_registry.py:40`, `access_control.py:324` |
| Print / report / export routes are already known by function identity and guarded for non-owner System Manager and for the blind cashier. | `blind.py:159` `PRINT_LAYER_METHODS`, `:196` `company_wide_guard`, `overrides.py:39` `_guarded_original` |
| The method allow-list (D-042, WP7) for cashier and branch manager is designed but not built. The mobile Follow-up Grant (UI-1, D-049) is designed, parked, not built. | `PARIS_ACCESS_IMPLEMENTATION_PLAN.md` WP7, `PARIS_MOBILE_FOLLOWUP_DESIGN.md` |
| Roles in code: `PARIS Owner`, `PARIS Cashier`, `PARIS Branch Manager`. **Not in code:** `PARIS Activity Manager` (named in the Mission 01 plan), a partner role, `PARIS IT` (WP4, not approved), the chief / designated accountant (WP5, not approved). | `install.py`, access plan |

`[ASSUMPTION A1]` Activity = ERPNext **Company** (same as the mobile design A1; G8 company structure is still undecided). `[ASSUMPTION A2]` Branch = the warehouse of a POS Profile (same as mobile A2). `[ASSUMPTION A3]` The roles "partner" and "activity manager" will exist as `PARIS Partner` and `PARIS Activity Manager`; "chief accountant" = Accounts Manager with the WP5 designation; "accountant" = Accounts User. `[ASSUMPTION A4]` RA-1..RA-9 of Repair Round A are implemented as planned (the branch `paris-audit` @ `5e78ddf` already holds RA-1, RA-2, RA-3, RA-4, RA-9); RA-10 and RA-11 are not yet, and PERM-1 is implemented inside them (section 6.9).

### 1.3 Findings that shape the design (each verified in Frappe 16.60.2 / ERPNext 16.60.0 source unless marked)

| # | Finding | Consequence for the design |
|---|---|---|
| F1 | **A share beats a `has_permission` hook.** `get_doc_permissions` runs the controller hook first (`permissions.py:239`), but `has_permission` then asks `false_if_not_shared()` when the role check fails (`permissions.py:179-211`). A DocShare row therefore grants read (and print / email, which map to read) even where an app hook denies. The list query ORs the share condition outside the hook conditions (`db_query.py:1100-1111`). | A hook / query condition can never be the control for a share. The controls are (a) creation of DocShare rows, (b) voiding them on revocation, (c) a sweep, (d) optionally a runtime filter of `frappe.share.get_shared` (section 6.5, OQ-20). The download gate must sit on the **route**, not in the hook. |
| F2 | **Read implies print and PDF.** `validate_print_permission` accepts read OR print OR a share key (`printview.py:544-560`), and `download_pdf` is `allow_guest=True` (`print_format.py:401`). | "View separate from download" is impossible with Frappe's own permissions. It needs route-level gating of every print / PDF / export route (section 6.4). |
| F3 | **Document Share Key** is an anonymous public print link: `printview.py:555` accepts `?key=` with no login. Keys are made by `Document.get_document_share_key` (`document.py:2097`), which the e-mail composer calls when it attaches a view link (`communication/mixins.py:177`). The registry rule AC-SHARE-KEY is audit-only. | Public links bypass every capability and cannot be tied to a person. For covered doctypes they are refused for everybody and existing keys are purged (OQ-9). |
| F4 | `frappe.share.add` is not the only creator of DocShare rows. **Assigning a document** (`assign_to.py:133`) shares it with the assignee through `add_docshare`; `User` creation shares the user with himself (`user.py:479`). | Control must be on the DocShare document events (all routes end there), not on `frappe.share.add`. |
| F5 | `frappe.permissions.can_export` returns True for any System Manager (`permissions.py:663-664`). Purchase Invoice has **no** role with the `export` right, Stock Entry only Stock Manager. | Export rights in DocPerm are not a usable control. The export gate is PARIS's own. |
| F6 | Administrator passes `has_permission` before any hook (`permissions.py:108`). Query conditions still apply to Administrator on list calls (`db_query.py` `get_permission_query_conditions` has no user exception). | Document-level routes need the request layer for Administrator, as `blind.company_wide_guard` already does ("Administrator included"). |
| F7 | Report-builder export can run in the background and e-mail the file (`reportview.py:469-486`, job `run_report_view_export_job`). | A file e-mailed out cannot be revoked. Background / e-mailed export is refused for covered doctypes; every job re-checks at run time (RA-5 pattern). |
| F8 | Branch scoping in `branch.py` has no rule for Purchase Invoice or Purchase Order (no warehouse mapping) and none for Purchase Receipt or Material Request reads (only their creation is blocked). | Capability scope needs its own document-to-branch resolver (section 6.3) and extends `WAREHOUSE_FIELDS`. |
| F9 | `PARIS Branch Authority` (a branch manager acting for another branch) has DocPerm create / write for **System Manager** and is not in the access registry (`paris_branch_authority.json`, `branch.py` docstring "System Manager only"). A non-owner System Manager can therefore widen a manager's scope today. | Outside PERM-1 but the same class as "a manager cannot widen his scope". Recommend a separate ledger item: owner-only + step-up (OQ-18). |
| F10 | Purchase prices also surface outside Purchase Invoice: `Item.last_purchase_rate`, buying `Item Price`, Supplier dashboard totals (`__onload`), Purchase Register / Accounts Payable reports, Bin valuation. | PUR-VIEW covers the documents and a listed set of reports; the others are named side channels (section 6.2, OQ-19). |

---

## 2. The capability catalogue

### 2.1 Overview (11 capabilities, two groups)

| Id | Arabic name | English name | Group | Sensitivity | Grant-time step-up | Use-time step-up (v1) |
|---|---|---|---|---|---|---|
| `CASH-ADD` | إضافة كاشير | Add a cashier | A | High | owner, window | none; reason required |
| `CASH-LINK` | ربط كاشير بنقطة بيع | Link a cashier to a POS Profile | A | High | owner, window | none; reason required |
| `CASH-MOVE` | نقل كاشير بين نقاط البيع | Move a cashier between POS Profiles | A | Medium | owner, window | none; reason required |
| `CASH-TOGGLE` | تعطيل / تفعيل كاشير | Disable / enable a cashier | A | Medium | owner, window | none; reason required |
| `CASH-EDIT` | تعديل بيانات وصلاحيات الكاشير | Edit cashier account details (narrow, OQ-1) | A | Medium | owner, window | none; reason required |
| `PUR-VIEW` | عرض الفواتير الشرائية | View purchase invoices (and the chosen purchase documents) | B | High | owner, window | none |
| `PUR-SHARE` | مشاركة الفواتير الشرائية للقراءة فقط | Share purchase documents read-only | B | High | owner, window | none; reason on each share |
| `PUR-EXPORT` | تنزيل / تصدير الفواتير الشرائية | Download / export purchase documents | B | Critical | owner, **single-use ticket** (OQ-12) | optional fresh 2FA (OQ-12) |
| `STK-VIEW` | عرض مستندات المخزن | View stock documents | B | Medium | owner, window | none |
| `STK-SHARE` | مشاركة مستندات المخزن للقراءة فقط | Share stock documents read-only | B | Medium | owner, window | none; reason on each share |
| `STK-EXPORT` | تنزيل / تصدير مستندات المخزن | Download / export stock documents | B | High | owner, single-use ticket (OQ-12) | optional fresh 2FA (OQ-12) |

Ids are registry entries in code (`capability_registry.py`, pure data like `access_registry.py`); a test fails if the registry and the Select options of the grant doctype differ. A new capability is a code change with review, never a data row.

### 2.2 Rules common to group A (cashier management)

**Mechanism.** A new whitelisted module `paris_erp/api/cashier_admin.py` with one method per capability (`add_cashier`, `link_cashier`, `move_cashier`, `set_cashier_enabled`, `edit_cashier`), each `@frappe.whitelist(methods=["POST"])`, each beginning with `decision = capability.require(<id>, ...)`. The five methods are the **only** door. The direct routes (REST, desk form, `frappe.client.*`, Data Import, bench excepted) for User, Has Role, POS Profile, User Permission stay owner-only: AC-USER, AC-USER-ROLES, AC-USER-PERMISSION are ENFORCED today and AC-POS-PROFILE-ACCESS becomes ENFORCED in RA-11. This is a narrow wrapper plus a derived flow, not a loosening of those rules (section 6.1).
**Subject of a target.** A "cashier" is a User whose enabled roles are within `roles.CASHIER_ALLOWED_ROLES` and who holds `PARIS Cashier` and no other role than the allow-list (`roles.py`). Any other account (manager, accountant, owner, Administrator, technician) is never a valid target: refused `[CASHIER_TARGET]`.
**Never, for any A capability:** set or change roles, Role Profile, Module Profile, user type, API keys, 2FA, a password directly, User Permissions directly, a figures grant, a PARIS Branch Authority, POS Profile limit fields, `warehouse`, `company`, `payments`, discount / write-off flags, any other POS Profile field; act on himself; act on a cashier who is also listed outside his profile set; act across activities (a profile whose `company` is not in the grant's activities).
**Scope (per grant):** activity (Company, at least one), branch set (warehouses), POS Profile set (explicit, each profile's `warehouse` must be in the branch set and its `company` in the activities, evaluated at every call, so changing a profile's warehouse later cannot widen the grant), `daily_limit` (default 5 uses per capability per day).
**Audit:** one row per use, in the same transaction as the change: events `cashier_add`, `cashier_link`, `cashier_move`, `cashier_toggle`, `cashier_edit`, fields actor, grant id, target user, profiles before / after, reason, route. Refused attempts: `capability_denied`.
**Common checks (in this order):** [R] request layer: cookie session, POST, not impersonated, not Administrator, user enabled and bound to `user_creation`; [C] capability: effective Allow grant, no Deny, validity, scope (section 5.4); [T] target rule (above); [B] business guards (open shift, roles allow-list, cashier-is-never-accountant); [W] the write inside `system_flow("cashier_admin", cause=<decision>)`; [A] audit.

### 2.3 Capabilities of group A

**`CASH-ADD` (إضافة كاشير)**
- Allows: create one User (`enabled`, System User, `PARIS Cashier` role only, name / mobile / language) through `add_cashier`. If a `pos_profile` argument is given the caller must also hold `CASH-LINK` for it; without it the cashier is created **unlinked** (no branch, reads nothing, cannot sell) and only the owner can link him.
- Credentials: no password is typed by the caller. A password-reset link goes to the cashier's own e-mail / the owner's chosen channel (OQ-21). The caller never learns a password.
- Never: a role other than PARIS Cashier; a name that exists in another case (R12-1 `same_user`); a user id that equals the owner or Administrator; more than `daily_limit` per day; an e-mail on a blocked domain list of the owner (optional).
- Prerequisites: none (independent of LINK).
- Server check: `capability.require("CASH-ADD", activity=...)`; flow `cashier_admin` writes `User` and its `Has Role` row only.

**`CASH-LINK` (ربط كاشير بنقطة بيع)**
- Allows: add the target as a row of `POS Profile.applicable_for_users` of one profile in the grant's POS Profile set. The save fires the existing validators (`roles.validate_pos_profile`, `limits.validate_pos_profile`) and `branch.on_pos_profile_change`, whose `branch_sync` flow now carries the capability decision as its allowed cause (RA-11 (b)).
- Never: link a non-cashier; link a cashier already listed on a profile outside the actor's set; change any other field of the profile; link into a disabled profile; link when the profile's company differs from the cashier's other profiles.
- Prerequisites: none, but the target must exist (created by ADD or by the owner).

**`CASH-MOVE` (نقل كاشير بين نقاط البيع)**
- Allows: remove the target's row from profile P1 and add a row to P2 in one transaction; both profiles in the grant's set, same company. Optional `to = None` removes the target from P1 (an "unlink"; OQ-2 sub-question).
- Never: move while the cashier has an open shift or an unclosed closing on P1 (`shift_guard.open_shifts`); move a cashier whose other profiles are outside the set; move into a profile of another activity.
- Prerequisites: both profiles in scope. Effect on data: `branch_sync` recomputes User Permissions; past invoices keep their original `pos_profile`.

**`CASH-TOGGLE` (تعطيل / تفعيل كاشير)**
- Allows: `User.enabled` 0 / 1 of a target whose profiles are all inside the actor's set (a target with no profile: owner only). Disabling also ends the target's sessions (`frappe.sessions.clear_sessions`). Reason mandatory (reason rules apply, Arabic filler detection included).
- Never: disable while the target has an open shift (the manager closes it first, D-030 closing rules); enable a user whose roles are now outside the allow-list; touch any other user field.
- Prerequisites: none.

**`CASH-EDIT` (تعديل بيانات الكاشير) [meaning to be confirmed, OQ-1]**
- Allows (v1, closed whitelist): full name, mobile number, language; "send a password-reset link to the cashier's own channel"; "sign the cashier out everywhere".
- Never (kept owner-only forever, listed so a reviewer can test them): roles and role profiles, `enabled` (that is TOGGLE), user id / e-mail, password, API keys, 2FA reset, User Permissions, figures grant, discount / return / cash limits (POS Profile level 1 and PARIS Settings), manager promotion. "Edit permissions" in the sense of widening what a cashier may do is **not** a capability: it stays with the owner.
- Prerequisites: jurisdiction as TOGGLE.

### 2.4 Rules common to group B (purchase and stock documents)

**Document families (to confirm, OQ-3, OQ-4).**

| Family | Core (offered by default in the grant form) | Selectable per grant | Not covered by this matrix |
|---|---|---|---|
| PUR | Purchase Invoice | Purchase Order, Supplier Quotation, Request for Quotation | Payment Entry, Journal Entry, GL Entry, Sales Invoice (sensitive-share list and RA-10, owner / accounting roles) |
| STK | Stock Entry, Stock Reconciliation, Material Request, Delivery Note | Purchase Receipt (dual: Stock module, carries supplier prices; OQ-4), Pick List, Landed Cost Voucher (dual) | Sales Order (a selling document, stays under its existing branch rule and RA-10), Stock Ledger Entry and Bin (derived quantities, belong to the mobile `stock_levels` category), Item Price, Item |

A grant lists the exact doctypes it covers (a subset of its family). A doctype that is not listed in any family is not covered by PERM-1; RA-10's module rule still decides its shares (owner only).

**Meaning of the three operations (and why they are three).**
- **VIEW** = read the document on screen: form load (`getdoc`, `frappe.client.get`, `/api/resource`), lists, link search, the on-screen report grids of a covered report, and the child tables through the parent.
- **SHARE** = create, change or remove a DocShare row for a covered document. Read-only, one named recipient, expiry (section 6.5).
- **EXPORT** (download) = every way to take a copy out of the system: print preview and PDF, report-builder / report / Data Export / grid export (CSV, XLSX), file attachments' content, e-mail of the document with print or attachment, prepared reports. Frappe treats several of these as part of read (F2); PERM-1 separates them.

**Never, for any B capability:** write, create, submit, cancel, amend, delete, rename, import of a covered document (those keep their existing DocPerm and PARIS rules; PERM-1 only adds a gate); share with write / submit / share / everyone; a public key link (F3); change a grant; see audit rows; see data of another activity or branch outside the scope; reach the money documents of the "not covered" column.

**Prerequisites (checked at grant save and again at every use):** SHARE needs an effective VIEW covering at least the same scope; EXPORT needs an effective VIEW covering at least the same scope. If VIEW is revoked or narrowed, SHARE and EXPORT become ineffective at once for the part no longer covered, and the shares made under them are voided (section 6.6). VIEW needs nothing.

**Carrier roles.** Frappe's DocPerm is the base layer and a hook can only deny. So the grant is only useful if the subject also holds a role with the base right. `PARIS Purchase Reader` and `PARIS Stock Reader` are two new roles created by the app with Custom DocPerm at level 0 of only `read, select, report, print, email, share, export` on their families (no write, create, submit, delete, cancel, amend, import) (OQ-6). The grant system keeps the assignment in step with the grants through a derived flow (`capability_role_sync`): a user holds a carrier role exactly while he has at least one effective Allow line of that family. Assignment is the owner's act through his grant save; nobody else can add the role (AC-USER-ROLES). If OQ-6 is answered "assign standard roles by hand", the gate still works: hook denies without grant, DocPerm still needed.

### 2.5 Capabilities of group B

**`PUR-VIEW` (عرض الفواتير الشرائية)**
- Allows: read of the covered PUR doctypes inside the scope: forms, lists, counts only through the scoped query, link search names, child rows, the covered reports of section 6.2 (Purchase Register and companions), attachments' **metadata** (name, size), not content.
- Never: print / PDF / export (EXPORT), share (SHARE), any write; Supplier dashboard totals and Item last purchase rate (named side channels, OQ-19) unless the owner decides they are covered; documents of another activity or of a branch outside the set.
- Prerequisites: none. Sensitivity High: purchase prices and supplier terms are the business's cost structure.

**`PUR-SHARE` (مشاركة الفواتير الشرائية للقراءة فقط)**
- Allows: create a DocShare (`read=1`, all other rights 0, `everyone=0`) on a covered, in-scope document for one named recipient; remove a share he made; the share expires (default 30 days, maximum 90, set in the grant). Each share carries a reason.
- Never: write / submit / share / everyone; a recipient outside the grant's recipient scope or in the never-list (section 3.2); re-share; create public key links; give the recipient print / PDF / export (the recipient needs his own EXPORT); change or delete a share made by someone else.
- Prerequisites: effective PUR-VIEW (same scope). Sensitivity High.

**`PUR-EXPORT` (تنزيل / تصدير الفواتير الشرائية)**
- Allows: print preview, PDF (single and multi), report-builder export (CSV / XLSX) of covered doctypes, covered-report export, Data Export with data, grid export, attachment content download, e-mail of the document with print or attachment (to internal recipients only, OQ-10), within scope; each export is one audit row with doctype, filters hash, row count, format.
- Never: background / "e-mail me the file" export (F7); export outside scope; export for a user without VIEW; a public key link.
- Prerequisites: effective PUR-VIEW (same scope). Sensitivity Critical: it is the one capability that moves the whole purchase ledger out of the system in one click.

**`STK-VIEW`, `STK-SHARE`, `STK-EXPORT`:** same definitions over the STK family. Differences: sensitivity one level lower; branch scope uses `branch.warehouses_of_doc` (all warehouses of a document must be inside the branch set, as `has_permission_by_warehouse` already requires); a transfer between a branch in scope and one outside is hidden (conservative, OQ-5). A branch manager who holds STK-VIEW for his own branch keeps the existing rule that he creates no stock document (`guard_stock_document`); PERM-1 never changes that.

---

## 3. The matrix

### 3.1 Roles used (A3)

Owner = designated account. Partner = `PARIS Partner` (partners and brothers; naming a person grants nothing, D-044). Activity manager = `PARIS Activity Manager`. Branch manager = `PARIS Branch Manager`. Chief accountant = Accounts Manager with the WP5 designation. Accountant = Accounts User. PARIS IT = technician role (WP4). Cashier = `PARIS Cashier`.

### 3.2 Default holders and grantability

Legend: **OWN** the owner has it implicitly (never needs a grant, step-up still applies to his security acts); **-** no default; **MAY** may be granted by the owner (scoped, step-up, reason); **MAY*** may be granted, with a note below; **NEVER** the grant is refused at save and ignored at use even if a row exists (bench-forced); the reason is in the notes.

| Capability | Owner | Partner | Activity manager | Branch manager | Chief accountant | Accountant | PARIS IT | Cashier |
|---|---|---|---|---|---|---|---|---|
| `CASH-ADD` | OWN | MAY | MAY | MAY | NEVER (N1) | NEVER (N1) | NEVER (N2) | NEVER (N3) |
| `CASH-LINK` | OWN | MAY | MAY | MAY | NEVER (N1) | NEVER (N1) | NEVER (N2) | NEVER (N3) |
| `CASH-MOVE` | OWN | MAY | MAY | MAY | NEVER (N1) | NEVER (N1) | NEVER (N2) | NEVER (N3) |
| `CASH-TOGGLE` | OWN | MAY | MAY | MAY | NEVER (N1) | NEVER (N1) | NEVER (N2) | NEVER (N3) |
| `CASH-EDIT` | OWN | MAY | MAY | MAY | NEVER (N1) | NEVER (N1) | NEVER (N2) | NEVER (N3) |
| `PUR-VIEW` | OWN | MAY | MAY (own activity) | MAY* (N4) | MAY | MAY | NEVER (N2) | NEVER (N3) |
| `PUR-SHARE` | OWN | MAY | MAY | MAY* (N4) | MAY | MAY* (N5) | NEVER (N2) | NEVER (N3) |
| `PUR-EXPORT` | OWN | MAY | MAY* (N5) | NEVER (N6) | MAY | MAY* (N5) | NEVER (N2) | NEVER (N3) |
| `STK-VIEW` | OWN | MAY | MAY | MAY | MAY | MAY | NEVER (N2) | NEVER (N3) |
| `STK-SHARE` | OWN | MAY | MAY | MAY | MAY | MAY | NEVER (N2) | NEVER (N3) |
| `STK-EXPORT` | OWN | MAY | MAY | MAY* (N5) | MAY | MAY | NEVER (N2) | NEVER (N3) |

Default holders: **every cell other than Owner is "-" at install** (P2). A column "recommended first grants" is deliberately not in the table; it is a decision for the owner after the audit period (OQ-16).

Notes:
- **N1** Separation of duties: accountants verify closings and cash differences (D-026 #5: a cashier is never an accountant). Letting the same person create cashiers and approve their money is the pattern the rule exists to prevent. Recommendation, not a technical limit (OQ-2).
- **N2** PARIS IT never holds any of these: the technician has no read of financial, stock or sales data and no user / role / permission power (D-041, IT design B.3 items 1-3 and 7). Refused at grant save and by the use-time never-list (section 5.5).
- **N3** A cashier never holds any capability: a cashier granting or managing cashiers is self-escalation; PARIS Cashier combines only with an allow-list of roles (`roles.py`) which has no room for it.
- **N4** A branch manager is branch-restricted. His purchase documents are only those whose warehouses are all in his branch set (or unbranched documents when `include_unbranched` is ticked, which the form warns against for him). Normally purchasing is central (OQ-5).
- **N5** SHARE / EXPORT of purchase data to an accountant or an activity manager is allowed but each is a Critical / High use; the owner should prefer VIEW only and keep EXPORT for the chief accountant and partners.
- **N6** A branch manager sells on the cashier screen and is blind during his own shift (D-032 (3), D-035). Giving him the means to take the purchase ledger out is not recommended; the registry marks it NEVER by default and a later owner decision can change the registry (a reviewed code change, never a data row).
- **Never-list for every capability and every route (any holder, any role grant):** Administrator, any non-owner System Manager, PARIS IT, Script Manager, Workspace Manager, Website Manager, Guest, and the pseudo-roles `All` and `Desk User` (a role grant to everyone is refused `[GRANT_ALL_USERS]`). A user who holds any of these roles at use time gets nothing from any grant, whatever the grant says.

### 3.3 What each holder keeps independent of this matrix

Existing rules still apply on top and can only narrow: branch scoping (`branch.py`), the blind count and shift rules (`blind.py`), owner-only figures (D-036), cashier-is-never-an-accountant, the cashier allow-list, owner-only users / roles / User Permissions. A capability never adds a User Permission, a Custom DocPerm for anyone, or a role, except the carrier roles of section 2.4 under the owner's own save.

---

## 4. The scope model

### 4.1 A grant is one capability for one subject with one scope

One document = one capability for one subject. That keeps "each permission independent and switchable without affecting others" literal: switching a document does not touch the others.

| Field | Meaning and rule |
|---|---|
| `capability` | one id of the registry (section 2.1) |
| `effect` | `Allow` (default) or `Deny` (a Deny blocks, section 5.3) |
| `subject_type`, `subject_user` / `subject_role` | a named user, or a role from the owner's **approved role list** (OQ-13). Never `All`, `Desk User`, `Guest` or a never-list role. For a user: enabled, not Administrator, not holding a never-list role, not a cashier |
| `user_creation` | server-set `User.creation` of the subject user; the grant counts only for that record (R9-3 / R12-1 pattern: rename, delete and re-create never inherit) |
| `activities` | Company links, at least one. No wildcard; a new company never joins a grant |
| `branches` | Warehouse links (a branch = a warehouse, A2). Empty means "no branch-bound documents"; it never means "all". Optional `PARIS Branch Group` later, shared with the mobile design |
| `include_unbranched` | Check (B only): documents with no warehouse (a service Purchase Invoice) are visible if their company is in `activities`. Default off |
| `pos_profiles` | A only: explicit POS Profile links; each profile's `warehouse` must be in `branches` and its `company` in `activities`, re-checked at every use |
| `doctypes` | B only: exact doctypes from the family list of section 2.4 (more than one allowed) |
| `recipients` | `PUR-SHARE` / `STK-SHARE` only: the users or roles a share may go to (named; never-list excluded); `share_expiry_days` default 30, maximum 90 |
| `daily_limit` | A: uses per day (default 5). B-export: exports per day (default 20) and `max_rows_per_export` (default 5000); B-view: list volume cap (OQ-11) |
| `valid_from`, `valid_until` | dates. `valid_until` is mandatory for EXPORT (maximum 90 days from the grant) and recommended for everything else (OQ-14); `review_by` default +90 days and overdue grants are listed in the digest, not auto-removed (same as the mobile design) |
| `reason` | at least 10 characters, judged by `reason_rules` like any PARIS reason |
| `status` | `Active`, `Suspended`, `Revoked`, `Expired`. `Revoked` rows are kept (history); only the owner may delete, with a row |
| `granted_by`, `granted_on`, `revoked_by`, `revoked_on`, `revoke_reason`, `last_changed_by` | server-only |

### 4.2 Scope matrix by capability

| Dimension | CASH-* | PUR-VIEW / STK-VIEW | PUR-SHARE / STK-SHARE | PUR-EXPORT / STK-EXPORT |
|---|---|---|---|---|
| Activity (Company) | required | required | required, within the VIEW it needs | required, within VIEW |
| Branch set | required | required (or `include_unbranched`) | within VIEW | within VIEW |
| POS Profile set | required | n/a | n/a | n/a |
| Document types | n/a | required | required, within VIEW | required, within VIEW |
| Recipients / expiry | n/a | n/a | required | n/a |
| Caps | daily_limit | volume cap | per-day shares | per-day exports, rows |
| Validity | optional | optional | optional | mandatory (max 90 days) |

### 4.3 What a "scope match" means for a document (B)

A covered document D is inside a grant G when: `D.doctype` is in `G.doctypes`; `D.company` is in `G.activities`; and either all warehouses of D (parent set-warehouse plus item-row warehouses, for Stock Entry both `from_` and `to_`) are in `G.branches`, or D has no warehouse at all and `G.include_unbranched` is on. A document mixing a warehouse outside the set is outside the scope. This reuses and generalises `branch.warehouses_of_doc` and `q_by_warehouse`, and extends `WAREHOUSE_FIELDS` to Purchase Invoice, Purchase Order, Purchase Receipt, Material Request, Pick List (F8). `[ASSUMPTION]` ERPNext 16.60.0 field names: `set_warehouse` on Purchase Invoice, Purchase Order, Purchase Receipt, Material Request; `from_warehouse`, `to_warehouse` on Stock Entry; item rows `warehouse` (verified for PI, PO, PR, MR, SE in the JSON of the doctypes).

### 4.4 Questions this model asks the owner

Which Purchase / stock doctypes (OQ-3, OQ-4), whether purchasing is central or by branch (OQ-5), who may receive shares (OQ-7), role grants (OQ-13), validity rules (OQ-14).

---

## 5. Grant lifecycle

### 5.1 Who may do what

| Act | Who | Controls |
|---|---|---|
| Create, change, suspend, revoke, delete a grant | the designated owner only | owner signed in as himself through a cookie session (`access_control._owner_himself`), fresh step-up (`stepup.needed` / `fresh`), reason, never Administrator or a non-owner System Manager, never impersonated, never by token / bench-less job (RA-5 job proof) |
| Use a capability | the subject, each call | live read of the grant (section 6.1), scope, prerequisites, never-list |
| Raise `capability_mode` to enforce | owner, from the desk, with step-up | like `access_guard_mode`: raising needs nothing more, lowering is the bench's |
| Lower the mode / emergency suspend of a person | bench only (OS user logged) | `bench execute paris_erp.capability.suspend_user --kwargs "{'user': ..., 'reason': ...}"` writes `Suspended` and voids shares; the bench is exempt like the other rollback tools |

Registry integration: add rows to `access_registry._ACCESS`: `("PARIS Capability Grant", "AC-CAPABILITY-GRANT", "any", "capability_grant", ALL, ())`, same for the scope child tables' parent only (children are saved through the parent; `child_guard.refuse_alone` already refuses a child saved alone) and `("PARIS Capability Share", "AC-CAPABILITY-SHARE", "any", ...)` (the ledger is written only by PARIS code, never by a request: insert / change / delete by any request is refused, bench exempt). Add the ids to `access_control.ENFORCED`, the doctypes to `PROTECTED_DOCTYPES` (RA-1: Property Setter / Custom Field on them is owner + step-up) and to the Data Import refusal (`_import_is_security` already refuses registry doctypes). A grant therefore inherits the existing owner-only plus step-up behaviour on every route (REST v1 / v2, `frappe.client.*`, desk, bulk update, Data Import, jobs) instead of re-implementing it. The doctype controller also calls `_only_owner` like `PARIS Figures Grant` (second layer).

### 5.2 State machine

`Active` -> `Suspended` (owner, reversible, immediate) -> `Active`; `Active` / `Suspended` -> `Revoked` (owner, final: a new grant is a new document); `Active` -> `Expired` (the date passes: ineffective at once by the live check, the status written by the sweep); user disabled / renamed / deleted: the subject's grants become ineffective at once (checked live) and the sweep sets `Suspended` with a row (rename and delete follow `owner_guard.after_rename` for the Figures Grant: dropped and logged). A grant is never silently changed by another document's save.

### 5.3 Per-role versus per-user grants, precedence, conflicts

1. **Default deny.** No effective Allow means no capability.
2. **Deny beats Allow.** An effective `Deny` line (user or role) whose scope contains the context blocks it, whatever Allows exist. A Deny with an empty scope means "this capability, everywhere, for this subject". This is how the owner excludes one person from a role's capability without changing the role.
3. **Allows add up (union), they never combine into something wider than their parts.** A user's effective scope = union of the scopes of his user Allow grants and of the Allow grants of roles he holds at that moment. Prerequisites are evaluated per context (a VIEW from the role plus a SHARE from the user are consistent if the VIEW covers the context).
4. **User beats role only for Deny.** There is no "user Allow overrides role Deny": a role Deny is final; the owner removes the role Deny deliberately.
5. **Independence.** No capability implies another. The only link is the prerequisite (SHARE and EXPORT need VIEW in the same context). Revoking VIEW does not delete the SHARE grant; it becomes ineffective and the digest lists it as "ineffective: no view".
6. **Two grants on the same subject, capability, effect and overlapping scope** are refused at save (`[GRANT_OVERLAP]`): the owner edits the existing one. Different scopes are separate documents, which is the unit of audit.
7. **Role grants follow role membership live.** Removing the role from a user (owner act) ends the grant for him at the next call. The owner's approved role list (OQ-13) is a PARIS Settings table, owner-only.
8. **No self-grant, no widening, no delegation.** The grant doctype is owner-only (5.1). The owner needs no grant. A grant naming the actor himself is refused even for the owner `[BAD_PAYLOAD]` (same as `PARIS Figures Grant`: "the owner account needs no grant"). A holder cannot create, edit, copy, import or rename a grant, cannot add a role, cannot make a second holder. Share recipients get `read` only and no `share` right, so a share cannot be passed on.
9. **Fail closed** (P10): if a grant row is unreadable, a prerequisite lookup raises, or the scope resolver raises, the answer is Deny and a fault row is written (`access_control.fail_closed`, mode-dependent).

### 5.4 Audit rows and digest lines

All rows are PARIS Audit Log rows with the existing fields (actor, `acting_as`, `auth_method`, `route`, `target_doctype`, `target_name`, `target_user`, `sensitivity`, `outcome`, `rule`, before / after, hash chain). New events (added to `exceptions_report.LABELS` and, for the first group, to `audit_log.OWNER_EVENTS`):

| Event | When | Digest |
|---|---|---|
| `capability_grant` / `capability_change` / `capability_suspend` / `capability_revoke` | owner act; before / after of every field and each scope table as sorted lists; step-up proof recorded | every row, own heading "Capabilities", top of the day after recovery / chain events |
| `capability_denied` | a refused use (share outside scope, export without grant, cashier act outside profile set, self-grant, widening attempt) | grouped by actor with counts and first three routes; View denials are counted per user per doctype per day, not one row per request |
| `capability_share` / `capability_share_void` | each share created / each share voided and why (revoke, expiry, sweep, owner) | each row for PUR, count for STK |
| `capability_export` | each export, print / PDF family included: doctype, filters hash, rows, format, route | each row for PUR, per-user counts for STK |
| `cashier_add`, `cashier_link`, `cashier_move`, `cashier_toggle`, `cashier_edit` | each use of group A | each row |
| `capability_orphan_share` | a DocShare on a covered doctype with no active ledger row was found and removed (sweep) | top of the digest (it means something bypassed the guard: bench or direct SQL) |
| `capability_expiry_notice` | grants ending within 7 days; reviews overdue; ineffective grants | one list |
| `capability_fault` | a fail-closed fault | top |

The digest "Capabilities" section order: faults and orphan shares, grants and revocations, uses of CASH and EXPORT, shares, denied attempts, expiries and reviews.

---

## 6. Enforcement design (server side only)

### 6.1 One choke point: `paris_erp/capability.py` (new)

`capability.allowed(user, cap, ctx)` returns a decision (allowed, why, grant names) and `capability.require(cap, ctx)` raises `[CAPABILITY_REQUIRED]` (a `PermissionError` subclass like `AccessRefused`, HTTP 403) and writes the `capability_denied` row. Rules:
- Reads the grants with one constant SQL on `tabPARIS Capability Grant` and its scope tables (no meta, no Property Setter, no cast: the `settings_read.py` pattern of RA-1) for the user and for each role he holds, filtered on status, dates, `user_creation`, `enabled`, never-list.
- No cache across requests or users (D-039 (4)); a per-request dict inside `frappe.local` only, cleared whenever a grant or a user's roles change inside the same request.
- Fail closed through `access_control.fail_closed("capability", exc, ...)` (new component name; the CI fault injection `set_test_fault` gets the component `capability`).
- Mode: new `capability_mode` in PARIS Settings, read raw and strict (`settings_read`), values `audit` or `enforce`, missing / unknown = `enforce`, written `audit` explicitly by install. It applies only to the restrictive B gates on **existing** access (6.2-6.4): in `audit` they write `capability_would_deny` rows and refuse nothing. Group A and the DocShare creation guard are **new powers or already owner-only** and are enforced from the first day.

### 6.2 VIEW (PUR-VIEW, STK-VIEW)

| Layer | Mechanism | Notes |
|---|---|---|
| Data (documents) | `hooks.has_permission[<covered doctype>]` gains `paris_erp.capability.has_permission` (list form, appended to `branch.has_permission_by_warehouse` where it exists). For ptype `read`, `select`, `write`, `create`, `delete`, `submit`, `cancel`, `amend`, `print`, `email`, `export`, `share`, `report` it denies unless VIEW is effective for the document's scope. | Can only deny (Frappe contract) and cannot stop a DocShare (F1); the share part is 6.5. Child doctypes are reached through the parent (`has_child_permission`) |
| Data (lists) | `hooks.permission_query_conditions[<covered doctype>]` gains `capability.q_<doctype>` which returns `1=0` without VIEW and otherwise the OR of the per-grant scope conditions (doctype in the grant's list, company in activities, warehouse condition generalised from `branch.q_by_warehouse`, plus the unbranched clause). Covers `get_list`, `get_count`, REST lists, v2 lists, report-view, link search, `frappe.desk.search`. | Applies to Administrator as well (F6) |
| Request (Administrator, jobs) | `capability.request_rules(user, path, fd, cmd, http)` called from `blind.apply_rules` right after `owner_guard.route` (so for **every** user including Administrator) and from `blind.after_auth` (ARCH-1: token, Basic, OAuth). Refuses a route naming a covered doctype (resource / document / `getdoc` / `frappe.client.*` / `run_doc_method`, resolved with the existing `blind._doctype_of`, `_doctypes_named`, `method_of`, `canonical_method`) when the user has no VIEW at all. Administrator never has one. | Per-document scope is decided by the hooks; this layer is the coarse net for the users the hooks cannot veto (F6) and for method routes that build data without a document hook |
| Methods (aggregates) | The existing `overrides.GUARDED` wrappers and `blind.SERVER_AGGREGATE_METHODS` (`get_count`, number cards, dashboard charts, `get_stats`, `get_filter_dashboard_data`, `get_open_count`, `get_group_by_count`, `linked_with`) gain a call `capability.check_aggregate(doctype)`: an aggregate over a covered doctype is allowed only when the user's VIEW scope for it is complete for the context (the count is computed through the scoped query, so a partial scope returns the partial count, which is correct) | `get_open_count` over a covered doctype follows the same VIEW rule |
| Reports | A set `COVERED_REPORTS` (pure data, built by a CI scan like `alias_scan`: every standard Report of modules Accounts, Buying, Stock whose query or `ref_doctype` reads `tabPurchase Invoice`, `tabPurchase Order`, `tabPurchase Receipt`, `tabStock Entry`, ...): `query_report.run`, `background_enqueue_run`, `get_prepared_report_result`, `make_prepared_report` need the VIEW of the family; their export needs EXPORT. Examples (to be completed by the scan): Purchase Register, Item-wise Purchase Register, Purchase Analytics, Purchase Invoice Trends, Accounts Payable (+ Summary), Supplier Ledger Summary, Stock Ledger, Stock Balance, Stock Summary, Stock Analytics, Stock Ageing, Warehouse-wise Stock Balance | Query reports run SQL that ignores document hooks (this is why reports are listed, not hooked) |
| Side channels | `Version`, `Deleted Document`, `Communication`, `Comment`, `File` (via `branch.q_file` extension: `GUARDED_FILE_DOCTYPES` += the covered doctypes), `Prepared Report`, `Auto Email Report`: a row whose reference is a covered document is readable only with VIEW of that document. Supplier dashboard `__onload` totals and `Item.last_purchase_rate` / buying `Item Price`: named, decision OQ-19 (recommend: strip the Supplier dashboard money for non-owner, leave Item rate to the existing Item permission) | Add to the leakage tests of section 8 |
| Volume | A VIEW-only user cannot page through the whole table: list calls on covered doctypes are capped (`limit_page_length` at most 100, `fields=*` and unbounded `0` / `None` refused for non-EXPORT holders) and a per-user per-doctype daily row counter in the cache (soft cap, over it `[VIEW_VOLUME]` and a digest count). It makes a bulk dump visible and harder, it does not make it impossible (residual R3) | Values proposed, tuned in a spike (OQ-11) |

### 6.3 Branch scoping using the existing `branch.py` rules

- Branch of a document: `branch.warehouses_of_doc` generalised through `WAREHOUSE_FIELDS` (F8) and `branch.branch_of_profile` for profile-bearing documents. A document's branches must all be inside the grant's `branches`; mixed or foreign warehouses mean outside.
- `branch.is_restricted(user)` users keep every existing restriction in addition (AND). A capability never makes a restricted user see another branch's documents of the existing PARIS doctypes (Sales Invoice, POS documents, PARIS Cash Move ...): those are not covered by PERM-1.
- For group A: a profile is in the actor's scope when it is in `G.pos_profiles` and `branch_of_profile(profile)` is in `G.branches` and its `company` is in `G.activities`; a target cashier is in jurisdiction when **all** of `branch.profiles_of_user(target)` are in the scope (a cashier on a profile outside is not his). The check reads the live POS Profile rows each call.
- New branch or new POS Profile: never included automatically (explicit sets). A POS Profile whose `warehouse` is changed later (owner-only, AC-POS-PROFILE-ACCESS) leaves the grant's set unless the new warehouse is also in the branch set.

### 6.4 EXPORT / download: the route layer (primary control)

Because of F1 and F2 the hook cannot be the control. The gate is a method / request rule keyed on **function identity** (the existing router mirror: `blind.raw_method_of`, `canonical_method`, `by_cmd`, `doc_method_of`; `cmd=` on any path; v1 / v2 / `/api/method` spellings), placed in `blind.apply_rules` (cookie) and `after_auth` (token / Basic / OAuth), and, where an override wrapper exists, in `overrides._guarded_original` too (the same function runs on every route). Every route below needs `capability.require("<FAMILY>-EXPORT", doc / doctype / report)` and, for a doctype argument, uses `_doctypes_named` (string / JSON / `{doctype: [names]}`), canonical doctype spelling, and the reference of a named document.

| # | Route family | Methods / paths (to be completed by a CI "download scan" like `alias_scan`) |
|---|---|---|
| E1 | Print preview and PDF | `/printview`, `frappe.www.printview.get_html_and_style`, `get_rendered_raw_commands`, `frappe.utils.print_format.download_pdf` (guest-whitelisted: the guest path **with** `?key=` is refused for covered doctypes), `download_multi_pdf`, `download_multi_pdf_async`, `print_by_server`, `report_to_pdf` (all of `blind.PRINT_LAYER_METHODS` and `PRINT_PATHS`) |
| E2 | Report-builder and report export | `frappe.desk.reportview.export_query` (override exists), `frappe.desk.query_report.export_query` (override exists), `run_report_view_export_job` and any other enqueued export function (job layer below), `frappe.desk.form.grid_import.download_template`, `frappe.desk.reportview.get` with `as_list` / `with_comment_count` is VIEW, not export |
| E3 | Data Export / template with data | `frappe.core.doctype.data_export.exporter.export_data`, `frappe.core.doctype.data_import.data_import.download_template` with data, `download_errored_template` (`blind.DATA_EXPORT_METHODS`) |
| E4 | File content | `/files/...`, `/private/files/...` (File rows attached to a covered document; `branch.q_file` for the listing, request rule for the content), `frappe.core.api.file.zip_files`, `get_attached_images` |
| E5 | E-mail of a document | `frappe.core.doctype.communication.email.make` with a covered `reference_doctype` and any `print_format` / `attachments` / `attach_document_print`; internal recipients only (OQ-10); the view-link variant creates a Document Share Key (refused, 6.5) |
| E6 | Prepared Report and Auto Email Report of a covered report | `blind.REPORT_ATTACHMENT_METHODS` plus the download of the attachment file |
| E7 | Anything else that turns a covered document into a file | found by the scan; a method that is not on the scanned baseline fails the CI gate until reviewed (the `whitelist_baseline.json` idea of WP7) |

Job layer (RA-5, D-052 (2)): an export that runs in the background is refused for covered doctypes (`export_in_background` forced off: `[BACKGROUND_EXPORT]`). Any other job whose function is in the export set is bound at enqueue to the actor's capability decision (the `jobproof` idea: a `paris_capproof:<job_id>` key) and `hooks.before_job` re-checks at execution that the capability is still effective; a revoked or expired capability makes the job refuse and leave a row. A file already produced is served only through the file route (E4), which re-checks at download time.

The recipient of a share: his print / PDF / export is **his own** EXPORT or nothing. The share gives read of one document; the route gate does not accept "shared with me" as a reason to print (F1 / F2).

### 6.5 SHARE: the guard on DocShare (primary control) and the share ledger

1. **Creation.** The registry rule AC-DOCSHARE already hooks `before_insert`, `validate`, `on_trash` of DocShare for every route (F4). `access_control._share_is_sensitive` becomes module-based (RA-10) and gets one more branch: for a **covered doctype** `capability.decide_share(doc, op)` runs inside `decide()`:
   - owner (with step-up): allowed, no capability; the share is still recorded with `via=owner`.
   - actor holds an effective `<FAMILY>-SHARE` and `<FAMILY>-VIEW` for **this document's** scope (6.3), and: `read=1`, `write=submit=share=everyone=0` and every custom ptype 0; exactly one named recipient; recipient is an enabled, internal user, not the actor, not in the never-list, not a cashier, and inside `G.recipients`; the expiry is set within `share_expiry_days`; a reason is present (carried in `flags` by the PARIS share method or recorded as "no reason typed" and refused); within `daily_limit`.
   - anything else: refused `[CAPABILITY_REQUIRED]` / `[SHARE_NOT_READ_ONLY]`, row `capability_denied`, in enforce mode.
   - An update of an existing DocShare row that raises a right (`write`, `submit`, `share`, `everyone`) is refused the same way (this closes `set_permission`). Removal (`on_trash`): the owner, or the sharer of the row, or the voiding flow.
2. **The ledger** `PARIS Capability Share` (section 7): written by PARIS code only, in the same transaction as the DocShare insert (`after_insert` of the DocShare through the existing `"*"` doc_events entry): `docshare`, `grant`, `sharer`, `recipient`, `share_doctype`, `share_name`, `via`, `created_on`, `expires_on`, `status`. This is the source of truth for "which shares exist under which grant". A PARIS share method `paris_erp.api.share.share_document(doctype, name, recipient, reason)` is the intended UI; `frappe.share.add` and assignment still work because the guard sits on the DocShare document.
3. **Document Share Key** (F3): AC-SHARE-KEY becomes ENFORCED for covered doctypes: `before_insert` of a Document Share Key whose `reference_doctype` is covered is refused for everyone (the owner included, OQ-9), so no anonymous link can be made by the e-mail composer or any other route. A migration step lists and deletes existing keys of covered documents (owner reviews the list first). The guest print path with `?key=` for a covered doctype is also refused in the E1 rule (defence in depth if a key is ever restored from a backup).
4. **Sweep** `paris_erp.capability.sweep` (scheduler cron `*/5 * * * *`, next to `audit_chain.seal_pending`): (a) every DocShare on a covered doctype without an `Active` ledger row, or whose grant is not effective any more, or whose recipient is disabled or in the never-list, or past `expires_on`, is deleted and logged `capability_orphan_share` (this also catches shares made by the bench or SQL); (b) expired grants are set `Expired`; (c) pending void rows are retried; (d) the overdue-review list for the digest. Also run once at the end of every revocation (6.6).
5. **Optional layer S3 (OQ-20):** a runtime filter on `frappe.share.get_shared` installed at app load (as RA-5's `jobproof` wraps `enqueue`; no core file edited): for a covered doctype it drops any share whose ledger row is not `Active` with an effective grant. This makes "revoked" true even if the void transaction has not run yet, and is the only way to make a share obey a revocation inside a request already in flight. It is invasive (it wraps a core function used by the permission engine), so it needs the canary test of RA-5 (signature of `get_shared`) and the owner's decision; without it the layers 1, 2, 4 give "within the same request" voiding plus the 5-minute sweep as the failure backstop.

### 6.6 Revocation: immediate by construction

Revoke (or suspend, or expire, or a prerequisite lost, or the subject disabled) does, in this order, inside the owner's single request:
1. **Decision first.** Status is written `Revoked` / `Suspended` and the transaction is committed at a savepoint boundary the other steps cannot roll back (the same trick as `_refuse_direct`): every later call reads the live row, so every capability use is refused from the next statement (R1: no cross-request cache, `frappe.local` cache cleared).
2. **Void the shares** of the ledger under this grant (and, for a revoked VIEW or a lost prerequisite, the shares made by that sharer in that family): delete each DocShare in the flow `capability_revoke` (new entry in `DERIVED_FLOWS` for DocShare, with the revoke as the allowed cause), set the ledger row `Voided` with who / why, write `capability_share_void`; delete the Document Share Key rows of covered documents created under the user's name; clear the recipients' permission caches (`frappe.clear_cache(user=...)`).
3. **Delegations and jobs:** write a `paris_capvoid:<grant>` marker so that `before_job` refuses any pending export job of that grant; pending Prepared Reports / background exports of the user for covered doctypes are cancelled; a produced export file is refused by the file route (6.4). Group A has no delegation to void; the cashiers the manager created stay (they are real accounts; the owner decides) and optionally the owner ticks "also disable cashiers this person created" (default off).
4. **Sessions** (checkbox, default **on** for group B revocations, **off** for group A because a manager may be selling): `frappe.sessions.clear_sessions(user, force=True)`. Pushes `frappe.publish_realtime("paris_capability_revoked", user=...)` for open screens.
5. **Sweep once** (6.5 (4)) as the verifier and write the summary row with counts (grants changed, shares voided, keys deleted, jobs refused).
6. **Immediacy statement (honest):** the next server call after step 1 is refused. A recipient or manager whose screen already holds data keeps it on that screen; realtime document subscriptions already joined are not recalled by Python (`NOT TESTED` until a test with Socket.IO; mitigated by step 4's session end). A file already e-mailed out cannot be recalled, which is why e-mailed export is closed (F7).

### 6.7 Group A: the cashier methods and the guard rules they need

- `access_registry.DERIVED_FLOWS` gets `"cashier_admin": ("User", "Has Role", "POS Profile")` and `"capability_revoke": ("DocShare", "Document Share Key")`, `"capability_role_sync": ("Has Role",)`. `system_flow(name, cause)` (RA-11 (b)) refuses to start without a `cause` that is a real capability decision of this request (decision token set by `capability.require`), so no code path can open the flow without the check having passed.
- AC-POS-PROFILE-ACCESS and AC-USER are unchanged for every direct route: a non-owner saving a POS Profile's `applicable_for_users` or a User by REST / desk is still refused. The five methods are the only route a non-owner has.
- The writes inside the flow use `ignore_permissions=True` only on the named document and only the permitted fields; `doc.flags.paris_access_allowed = {"via": "capability", "grant": ...}` lets the guard record the cause; the validators of `roles.py`, `limits.py`, `child_guard` and `owner_guard` still run (the cashier-allow-list and cashier-is-never-an-accountant rules, the limit reason rules, the owner account protection).
- `branch.on_pos_profile_change` -> `sync_user_permissions` -> `system_flow("branch_sync", cause=...)` keeps working: its cause is the capability decision (RA-11 (b)); a profile save by a non-owner without a decision writes nothing and leaves a refusal row.
- Rate and replay: each method is POST, cookie session, CSRF-protected, `frappe.rate_limiter` 20 per minute per user `[ASSUMPTION A3 of the mobile design]`; an idempotency uuid argument makes a repeated call a no-op.

### 6.8 How it fits the method allow-list (D-042) and the mobile Follow-up Grant (UI-1)

**Allow-list (WP7, not built).** Subjects of the allow-list are the non-owner users that hold PARIS Cashier or PARIS Branch Manager or are `branch.is_restricted` (which includes partners and activity managers without an Accounts role). For them a method not on the list is refused whatever the capability says. So for each capability the allow-list gets entries with a new constraint kind `requires_capability`: (a) the five `cashier_admin.*` methods for the roles that may hold group A (branch manager, activity manager, partner); (b) the covered resource and read methods (`frappe.client.get`, `get_list`, `getdoc`, `/api/resource/<covered doctype>`), the print / export methods of 6.4 and the DocShare-creating methods for subjects, each allowed **only if** `capability.allowed(...)`. The two layers are independent and both must pass; the capability layer holds in `log` mode and before WP7 exists (it does not depend on it, section 6.9).

**Mobile Follow-up Grant.** Aligned, not duplicated:
| Aspect | Follow-up Grant (UI-1) | Capability Grant (PERM-1) | Alignment |
|---|---|---|---|
| Surface | `paris_erp.api.followup.*` only; adds no DocPerm / User Permission / query condition | desk and API document routes of covered doctypes; the five cashier methods | disjoint surfaces, so no conflicting second model |
| Shape | person + activity + branch / branch group + categories + operations, `user_creation`, `status`, `review_by`, `reason`, owner-only, no wildcard, `company_wide` ticked deliberately | the same fields; per role as well as per user; one capability per document | one registry style, one scope vocabulary, one binding rule; a later merge into one doctype family is possible (OQ-17) |
| Owner UI | "People and access" (`grants_list`, `grant_save`, `grant_revoke`) with 2FA | the same screen lists both kinds per person | one screen on the phone |
| Reuse | a follow-up method that one day shows a purchase or stock document calls `capability.require(...)` (no second implementation) | | single source of truth |
| Exclusions | a cashier holds neither; Administrator, System Manager, PARIS IT never | the same never-list | same code (`ADMIN_NOT_FOLLOWUP` / `GRANT_NEVER_ROLE`) |
| Digest | `followup_grant` rows | `capability_*` rows | one owner digest heading "People and access" with two sub-lists |
| Effect on each other | none: a Follow-up Grant (stock quantities, sales summary) gives no document access; a Capability Grant gives no follow-up category | | explicit in both tests |

### 6.9 Where PERM-1 sits in Repair Round A

D-054 amends D-052 (3) and (4): RA-10 and RA-11 are not owner-exclusive. Implementation order inside Round A stays as planned (`... RA-5 -> RA-10 -> RA-11`): RA-10 and RA-11 are first written as **owner-only** (the safe baseline), with exactly one extension point each: `capability.allows_share(...)` in `access_control._share_is_sensitive` / `decide` and `capability.allows_cashier(...)` in the POS Profile rule, both returning False until PERM-1 fills them. PERM-1 then adds the doctypes, the registry, the methods, the hooks and the sweep as its own commit series, each with tests, on the isolated branch; nothing is merged to main or production without Michael's approval. If PERM-1 is not approved, RA-10 / RA-11 stand as D-052 decided.

---

## 7. Data model sketch, migration and rollback (all inside `apps/paris_erp`, no core change)

### 7.1 New doctypes (module PARIS ERP)

| Doctype | Kind | Fields (sketch) | Permissions |
|---|---|---|---|
| `PARIS Capability Grant` | parent, `autoname format:CAP-{#####}`, track_changes | `capability` (Select = registry ids), `effect`, `subject_type`, `subject_user` (Link User), `subject_role` (Link Role), `user_creation` (Datetime, server), `activities` (Table: `PARIS Capability Activity`), `branches` (Table: `PARIS Capability Branch`), `pos_profiles` (Table: `PARIS Capability Profile`), `doctypes` (Table: `PARIS Capability Doctype`), `recipients` (Table: `PARIS Capability Recipient`), `include_unbranched`, `share_expiry_days`, `daily_limit`, `max_rows_per_export`, `valid_from`, `valid_until`, `review_by`, `reason`, `status`, `granted_by`, `granted_on`, `revoked_by`, `revoked_on`, `revoke_reason`, `last_changed_by` | read: System Manager (the guard refuses the rest; level-0 read for the owner); write / create / delete: System Manager row exists only because Frappe needs one, the real control is `AC-CAPABILITY-GRANT` + controller `_only_owner` (same pattern as the Figures Grant); PARIS IT: none |
| `PARIS Capability Activity`, `...Branch`, `...Profile`, `...Doctype`, `...Recipient` | child tables (one Link or Select each) | one field each | follow parent |
| `PARIS Capability Share` | ledger, `autoname format:CSH-{#####}` | `docshare`, `grant`, `sharer`, `recipient`, `share_doctype`, `share_name`, `via` (`capability` / `owner` / `legacy`), `created_on`, `expires_on`, `status` (`Active` / `Voided` / `Expired` / `Removed`), `voided_by`, `voided_on`, `void_reason`, `void_pending` | no write by any role: written only by PARIS code (controller refuses a request); read: owner |
| PARIS Settings (single) additions | fields | `capability_mode` (raw, strict, bench lowers), `capability_role_list` (Table of approved role grants, owner-only), `capability_view_cap` (rows / page / day) | level 2 / owner as the existing mode flags |

No change is made to DocShare or Document Share Key (no Custom Field on a core doctype); the ledger is the sidecar. Naming of ids is stable and the fixed doctype names go into `access_control.PROTECTED_DOCTYPES` (RA-1).

### 7.2 New roles, DocPerm and hooks

`PARIS Purchase Reader`, `PARIS Stock Reader` (and `PARIS Partner`, `PARIS Activity Manager` if the owner confirms them, A3) with Custom DocPerm as in 2.4, created by `install.ensure_roles` (like `APPROVER_ROLE`), removed by uninstall. Hooks: `has_permission` and `permission_query_conditions` entries (list form), `doc_events` for `DocShare` (ledger insert) and `Document Share Key`, `before_job`, scheduler cron `*/5`, whitelisted `paris_erp.api.cashier_admin.*` and `paris_erp.api.share.share_document`, `paris_erp.api.capability.*` (owner-only: `revoke`, `suspend`, `revoke_person`, `list_holders`).

### 7.3 Migration (test environment first; production only with separate approval)

1. Add doctypes, roles, settings fields (`bench migrate`; additive). `capability_mode = audit` written explicitly.
2. **Baseline report** (read-only bench function): per covered doctype, which users reach it today by role DocPerm, and every existing DocShare, Document Share Key, POS Profile user list, and which of them would lose access at enforce. The owner reads it on the phone as a short list (user, what, since when).
3. **Audit period** (recommend one to two weeks on `paris-test` with real use, 3 working days minimum like WP7 log mode): the B gates write `capability_would_deny` rows into the digest; the owner issues grants for the people who really use the documents.
4. **Legacy shares and keys:** each DocShare on a covered doctype is imported as a ledger row `via=legacy` only on the owner's per-row decision; the rest and every Document Share Key of a covered document are removed at enforce (list shown first). A legacy share has no grant, so the sweep would remove it; it is kept only with an owner-created grant.
5. **Enforce** (owner, desk, step-up): raising `capability_mode`. The first day after, the digest top lists denied uses (people who needed a grant).
6. Group A and the DocShare creation guard are enforced from step 1 (they add no pre-existing access).

### 7.4 Rollback

- **Mode** (fast, no data loss): the bench sets `capability_mode = audit` (lowering is the bench's, logged with the OS user, like `set_mode`): the B gates log and refuse nothing, i.e. pre-PERM-1 behaviour for view / export. The DocShare creation guard and group A stay enforced (they never had a pre-PERM-1 open state; RA-10 / RA-11 baseline is owner-only).
- **Emergency person suspend:** `paris_erp.capability.suspend_user` (bench).
- **Code rollback:** revert the PERM-1 commits on the isolated branch; the rollback point is created and verified before implementation (like `paris-rollback-repairA` = `02df311`); the new doctypes remain unused; `before_uninstall` removes carrier roles, Custom DocPerm, settings rows; ledger and grant data are kept unless the owner drops them.
- **Lock-out:** the owner is never subject to a capability (bench stays open); a wrong grant can only deny a non-owner. The worst case is a missing grant: fix by issuing it (step-up) or by lowering to audit.
- **Data safety:** no migration rewrites a financial document; the only deletes are DocShare rows and Document Share Key rows of covered documents, listed before they are removed.

---

## 8. Test plan (written before code; local tests prove logic only, not real Supabase / production behaviour)

Environment (all): isolated test site per D-043 / D-051, `access_guard_mode = enforce`, `capability_mode` as stated, step-up enabled for the owner fixture. Users (TEST only, extending the access-plan fixtures): `own` owner (TOTP), `mgrA`, `mgrB` branch managers of branch A / B, `actm` activity manager (activity X), `par` partner, `cacc` chief accountant, `acc` accountant, `nacc` accountant without designation, `it1` PARIS IT, `c1` cashier of A, `c2` cashier of B, `c3` unlinked cashier, `sm2` non-owner System Manager, Administrator (web, from the CI gateway address), `rcpt` an ordinary internal user (share recipient). Data: two companies X (retail) and Y (factory), warehouses WA, WB (X) and WF (Y), POS Profiles PA (WA), PB (WB), documents of each covered doctype per warehouse, one unbranched Purchase Invoice per company, one Purchase Invoice spanning WA and WB. Every test is reported as name, PASS / FAIL / NOT TESTED, environment, evidence, untested limits (the Quality Gate format).

### 8.1 Generated positive / negative matrix (PM-M)

For each of the 11 capabilities x each of the 8 holder types x each state {no grant, Allow in scope, Allow for another branch, Allow for another activity, Allow for another doctype, expired, suspended, revoked, Deny override, role-grant, role removed}: expected result is derived mechanically from the matrix (sections 3.2, 5.3). The NEVER cells must be refused **even when a grant row is forced in by the bench**. Output is a table of 11 x 8 x 11 = 968 cases with the expected result and the observed one; any difference is a FAIL.

### 8.2 Named tests by theme

**Group A (CASH)**
| Id | Test | Expected |
|---|---|---|
| PM-A01 | `mgrA` with CASH-ADD adds cashier `n1` unlinked | allowed; User created with only PARIS Cashier; no password known to `mgrA`; row `cashier_add`; `n1` reads nothing |
| PM-A02 | same call by `mgrA` without a grant; by `acc`, `cacc`, `it1`, `c1`, `sm2`, Administrator | refused `[CAPABILITY_REQUIRED]` / `[ACCESS_OWNER_ONLY]`, no user created, row `capability_denied` |
| PM-A03 | `mgrA` adds a user with roles `["PARIS Cashier","Accounts User"]`, `["PARIS Branch Manager"]`, a role profile, `user_type` other, an API key, a typed password | refused; nothing written (roles allow-list, N1) |
| PM-A04 | `mgrA` links `n1` to PA with CASH-LINK; to PB; to a disabled profile | PA allowed (User Permissions rows for PA only, flow row names the capability cause); PB refused; disabled refused |
| PM-A05 | link `mgrB` (a manager) or an accountant as a cashier | refused `[CASHIER_TARGET]` |
| PM-A06 | CASH-MOVE `n1` PA -> PB when the grant has PA only; PA -> PA2 in scope; with an open shift | PB refused; PA2 allowed atomic (never half-moved); open shift refused |
| PM-A07 | CASH-TOGGLE disable a cashier with an open shift; without; enable one whose roles changed | open shift refused; otherwise allowed, sessions ended; role-changed refused |
| PM-A08 | CASH-EDIT every field outside the whitelist: roles, `enabled`, email, password, API key, 2FA, User Permission, figures grant, limits | each refused, nothing changed |
| PM-A09 | self-targeting (`mgrA` acts on himself), owner as target, Administrator as target | refused |
| PM-A10 | direct routes by `mgrA`: REST PUT POS Profile `applicable_for_users`, desk save, `frappe.client.set_value`, User insert, Has Role insert, User Permission insert, Data Import of POS Profile | all refused (owner-only rules intact) |
| PM-A11 | `daily_limit` exceeded | the sixth use refused, row |
| PM-A12 | the flow `cashier_admin` / `branch_sync` called from the bench-less code without a decision | writes nothing, refusal row |
| PM-A13 | profile `warehouse` changed by the owner after the grant | the manager's scope on that profile is gone unless the new warehouse is in the branch set |

**Group B view / scope leakage**
| Id | Test | Expected |
|---|---|---|
| PM-V01 | `cacc` with PUR-VIEW for X lists / opens Purchase Invoice of X | allowed; company Y documents absent from lists, counts, link search, global search, `linked_with`, reports; direct open of a Y document refused |
| PM-V02 | grant limited to branch WA: document with WA only; with WB only; spanning WA and WB; unbranched with and without `include_unbranched` | WA yes; WB no; mixed no; unbranched per flag |
| PM-V03 | grant for Purchase Invoice only; open a Purchase Order, Supplier Quotation | refused |
| PM-V04 | PUR-VIEW does not give STK documents and the reverse; neither gives Sales Invoice / Payment Entry | refused |
| PM-V05 | `acc` (Accounts User) with **no** grant (the DocPerm default today) | audit mode: allowed + `capability_would_deny` row; enforce mode: refused (the "default none" proof) |
| PM-V06 | Administrator and `sm2` open / list covered documents by REST, v2, `getdoc`, `frappe.client.get`, `get_list` | refused (request layer F6; hooks for `sm2`) |
| PM-V07 | `it1` and `c1` with a forced grant row | refused (never-list) |
| PM-V08 | side channels: `Version`, `Deleted Document`, `Communication`, `Comment`, `File` list and content, `Prepared Report`, Supplier dashboard totals, `linked_with`, `get_open_count`, `get_group_by_count`, number card / dashboard chart over a covered doctype | none leaks a document, a name or an out-of-scope total to a non-holder or out of scope |
| PM-V09 | covered reports (Purchase Register, Stock Ledger, ...) run by a non-holder and by an in-scope holder | non-holder refused; holder sees only scope rows |
| PM-V10 | volume: `limit_page_length=0`, `fields=*`, 10,000-row paging by a VIEW-only user | capped / refused `[VIEW_VOLUME]`, digest count |
| PM-V11 | cashier allow-list: a cashier session calls any covered route | refused by the existing rules too |

**Share (SHARE)**
| Id | Test | Expected |
|---|---|---|
| PM-S01 | `par` with PUR-VIEW + PUR-SHARE shares an in-scope Purchase Invoice read-only with `rcpt` | allowed; DocShare `read=1`, rest 0; ledger row Active; expiry set; `capability_share` row; `rcpt` reads it |
| PM-S02 | same without PUR-SHARE; with SHARE but no VIEW; out of scope document; recipient outside `recipients`; recipient is `it1` / a cashier / Administrator / the sharer himself | refused each |
| PM-S03 | share with `write=1`, `submit=1`, `share=1`, `everyone=1`, a custom ptype; `set_permission` raising a right on an existing row; REST insert of a DocShare row; `frappe.client.insert` | refused; the row stays read-only |
| PM-S04 | `rcpt` tries to edit, delete, submit, cancel, amend, re-share the shared document; print / PDF / export / e-mail it | all refused (read only; print needs his own EXPORT) |
| PM-S05 | assignment route: `par` assigns a covered document to `rcpt` (ToDo) | the implied DocShare passes the same guard: allowed only under SHARE and read-only, otherwise the assignment fails and no ToDo remains |
| PM-S06 | Document Share Key: `get_document_share_key` on a covered document (e-mail composer with view link) by every actor incl. owner; guest `printview?key=` and `download_pdf` with a pre-existing key | refused / refused; existing keys purged by the migration step |
| PM-S07 | `ToDo`, `Note`, `Event` read-only share (ordinary collaboration) | unaffected, no row (RA-10 test kept) |
| PM-S08 | share expiry: at `expires_on`, and the sweep | access gone at the live check (S3 on) or by the sweep (S3 off); row `Expired` |
| PM-S09 | direct DB / bench created DocShare on a covered document (an orphan) | sweep removes it, `capability_orphan_share` at the digest top |
| PM-S10 | `daily_limit` of shares | refused above it |

**Export (EXPORT) and bypass routes**
| Id | Test | Expected |
|---|---|---|
| PM-E01 | VIEW holder without EXPORT: print preview, `download_pdf`, `download_multi_pdf(_async)`, `print_by_server`, `/printview`, `get_html_and_style` for a covered document | each refused (F2 proof), by every spelling: `/api/method`, `/api/v1/method`, `/api/v2/method`, `cmd=` on another path, trailing segment, trailing slash |
| PM-E02 | `reportview.export_query` CSV and XLSX, `query_report.export_query`, Data Export, `download_template` with data, grid `download_template`, for covered doctypes and covered reports | refused without EXPORT; allowed in scope with EXPORT (row count and filters hash logged) |
| PM-E03 | `sm2` (`can_export` True, F5) and Administrator export a covered doctype | refused |
| PM-E04 | `export_in_background=1`; e-mail of a document with print / attachment; `Communication.make` with a covered `reference_doctype` | refused `[BACKGROUND_EXPORT]` / internal-only rule |
| PM-E05 | attachment content: `/private/files/...` and `/files/...` of a file attached to a covered document; `zip_files`; `get_attached_images` | refused without EXPORT; metadata listing follows VIEW |
| PM-E06 | export scope leakage: in-scope holder exports with filters naming out-of-scope company / warehouse; `fields` naming other doctypes' columns; `visible_names` of foreign documents | out-of-scope rows absent or request refused |
| PM-E07 | a request naming the doctype in every parameter variant (`doctype`, `doc`, `ref_doctype`, `dt`, `parent_doctype`, string / JSON / `{doctype:[names]}`, accented / full-width spelling, R10-7, R12-1) | the gate still sees it |
| PM-E08 | dispatchers: `make_mapped_doc`, `search_widget`, `validate_link_and_fetch` named method pointing at an export | the inner method is checked |
| PM-E09 | token / Basic / OAuth (`after_auth`) and Flow / MCP routes | same refusals |
| PM-E10 | the CI download scan: the set of whitelisted functions that return a file or print is equal to the reviewed baseline | any new function fails the gate until reviewed |

**Self-grant, widening, delegation**
| Id | Test | Expected |
|---|---|---|
| PM-G01 | every non-owner (`mgrA`, `par`, `cacc`, `acc`, `it1`, `c1`, `sm2`, Administrator, a holder of every capability) creates, edits, copies, deletes a grant: REST v1 / v2, `frappe.client.*`, `set_value`, bulk update, desk, Data Import, rename | refused on each route; row `capability_denied` |
| PM-G02 | a holder edits **his own** grant's scope or `valid_until`; adds a branch; adds a role to himself; `Has Role` / carrier role insert | refused |
| PM-G03 | the owner without a fresh code creates / changes / revokes a grant; with an old code; replayed code; from an impersonation session; with a token | `[STEP_UP_REQUIRED]` / refused; with a fresh code allowed |
| PM-G04 | the owner grants himself; grants a never-list user or role; `All`; overlapping grant; a SHARE with no VIEW | refused with the specific message |
| PM-G05 | a holder creates a role grant by adding a user to a role holding a grant | refused (AC-USER-ROLES) |
| PM-G06 | grant bound to `user_creation`: rename the user; delete and re-create the id | the new record inherits nothing |
| PM-G07 | Property Setter / Custom Field on a grant doctype, Client / Server Script touching grants | owner + step-up only (RA-1, RA-6) |
| PM-G08 | precedence: role Allow + user Deny; user Allow + role Deny; two Allows with different scopes; Deny with empty scope | per section 5.3 |

**Revocation immediacy**
| Id | Test | Expected |
|---|---|---|
| PM-R01 | owner revokes `par`'s PUR-SHARE after he made 3 shares; read at once by `rcpt` | the next call of `rcpt` is refused; 3 DocShare rows gone, 3 ledger rows Voided, 3 `capability_share_void` rows |
| PM-R02 | revoke PUR-VIEW: shares made under SHARE and EXPORT lose effect; open session of the holder (second request) | refused on the next request; shares voided |
| PM-R03 | revoke while an export request is in flight (parallel) and a queued export job | the job refuses at execution; a produced file is refused at download |
| PM-R04 | revoke during a manager's selling shift (group A) | his next cashier-management call is refused; his selling is unaffected |
| PM-R05 | the void step fails midway (fault injection) | the status is already Revoked (decision first), the pending rows are retried by the sweep, and with S3 the shares are already ineffective; digest shows the fault |
| PM-R06 | suspend then reactivate | shares voided during suspension are not resurrected; a new share is needed |
| PM-R07 | subject disabled / role removed / grant expired / user renamed | all capabilities stop at the next call |
| PM-R08 | Document Share Keys of the revoked user's documents | deleted |
| PM-R09 | `kill_sessions` on / off | on ends the sessions; off leaves them but every call is refused |
| PM-R10 | realtime: a client joined to a covered document room before revocation | NOT TESTED in the first batch; documented limit; needs a Socket.IO test |
| PM-R11 | bench `suspend_user` | works with no owner code, logged with the OS user |

**Audit and digest**
| Id | Test | Expected |
|---|---|---|
| PM-U01 | every owner act (grant, change, suspend, revoke, delete) | exactly one row each with before / after (scope tables as sorted lists), reason, step-up flag, hash chain verifies (`audit_chain.verify_day`) |
| PM-U02 | every use (share, export, each A method) and every refusal | one row each, real actor, grant id, route; a refusal row survives the 403 (deferred write, RA-9: long names 140 / 191 / 1000 characters) |
| PM-U03 | the digest of the day lists grants, revocations, shares, exports, denials, expiries, orphan shares in the order of 5.4; a manager and an accountant cannot read it | PASS / FAIL |
| PM-U04 | `fail_closed`: fault injection in `capability` (component) in enforce and audit modes | enforce: refuse + row; audit: row only; bench exempt |
| PM-U05 | the audit rows never contain document contents, passwords or reset links | masked |

**Regression (must stay green):** review2..review12 suites, `audit_pos`, `paris_cash_diff`, pos-api, pos-ui, `d041_access`, RA-1..RA-9 tests, the K03 / S02 expectations, B08 (extended to the module rule and the capability path), B10 (direct route refused, derived flow needs a cause). No attack test is removed or weakened.

**Independent review:** after the developer's tests; the reviewer re-runs every bypass attempt of 8.2 against the final diff and checks the share-bypass fact F1, the download scan, and the "default none" proof PM-V05. Developer tests are not sufficient evidence.

---

## 9. Open questions for the owner (numbered, each with a recommendation)

Priority A = decide before any implementation. Priority B = default recommendation applies if no answer, flagged in the review.

**OQ-1 (A). What exactly is "edit cashier permissions"?** Nothing per-cashier exists today: a cashier's rights come from the PARIS Cashier role, the POS Profile caps (discount, cash-out, write-off, owner-only with a reason, D-025 #5, D-026 #1) and the branch User Permissions that the system derives.
Recommendation: v1 = a narrow whitelist: name, mobile, language, send reset link, sign out everywhere (section 2.3). Anything that widens what a cashier may do stays owner-only.
Pros: safe, testable, matches today's design, cannot create a privilege path. Cons: if you meant "change a cashier's discount limit or his return rights", this does not give it; that needs a new per-cashier limit concept and a separate design.

**OQ-2 (A). Who may hold the cashier-management capabilities?** Options: manager, activity manager, partner, any named employee, accountants.
Recommendation: branch manager, activity manager, partner (named, scoped); never accountants or the chief accountant (separation of duties N1); never PARIS IT or a cashier. Sub-question: is "unlink without a new profile" part of CASH-MOVE (recommended) or its own capability?
Pros: closes the "create cashier then approve his money" pattern; fits "manager or any named employee". Cons: if the chief accountant should add cashiers, you must change the matrix by a reviewed code change, not by a grant.

**OQ-3 (A). Which purchase documents does "purchase invoices" cover?** Recommend: core = Purchase Invoice; selectable per grant = Purchase Order, Supplier Quotation, Request for Quotation; Payment Entry / Journal Entry stay outside (money documents, owner and accounting roles).
Pros: matches your wording, small, easy to audit. Cons: a Purchase Order carries supplier prices too; if left out of a grant it stays hidden even from the person who works with it; a wider default means more exposure.

**OQ-4 (A). Which documents are "stock documents"?** Recommend core = Stock Entry, Stock Reconciliation, Material Request, Delivery Note; selectable = Purchase Receipt, Pick List, Landed Cost Voucher; Sales Order stays under the selling rules; stock quantities (Bin, Stock Ledger Entry, Stock Balance report) belong to the mobile `stock_levels` category.
Pros: separates documents from quantities, avoids two models for the same data. Cons: Purchase Receipt is both a stock document and a purchase price carrier; where it sits changes who sees supplier prices; a user who needs quantities only must be given the mobile category or a report decision.

**OQ-5 (A). Are purchases central per activity or per branch?** The matrix scopes by warehouse; a service Purchase Invoice has no warehouse.
Recommendation: treat purchasing as central per activity (grants by activity and document type, `include_unbranched` off by default) and give branch scope only to stock documents; a branch manager gets no PUR capability by default.
Pros: simple and matches how a factory / head-office buys. Cons: if branches buy locally, the unbranched purchase documents need a cost-center or warehouse rule that does not exist today (assumption A2).

**OQ-6 (A). Carrier roles or manual roles?** Recommend the app-created roles `PARIS Purchase Reader` / `PARIS Stock Reader` assigned automatically while the person holds a grant (section 2.4).
Pros: a grant is self-sufficient, revocation also removes the role (defence in depth), no hand-assigned roles. Cons: two moving parts to keep in step; a role is assigned by the system on the owner's save (a registered derived flow to review); alternative (hand-assigned standard roles) is simpler but leaves orphans.

**OQ-7 (B). Who may receive a read-only share?** Recommend: a named, enabled internal user inside the grant's recipient list, never a cashier, PARIS IT, Administrator or the sharer; default expiry 30 days, maximum 90; a reason on each share.
Pros: audited, bounded, cannot leak to an external or a technician. Cons: sharing with a new colleague needs the owner to add him to the list first.

**OQ-8 (B). Does a read-only share let the recipient print or download?** Recommend no: the recipient needs his own EXPORT.
Pros: keeps "view separate from download" true for shares. Cons: a colleague who only needed a PDF must get a grant, or the sharer must send it by an approved route.

**OQ-9 (B). Public share links (Document Share Key).** Recommend: refuse for covered documents for everybody (owner included) and purge the existing ones.
Pros: they are anonymous, never expire as the owner expects, and bypass every capability. Cons: you lose "send a link to a supplier"; use an owner-approved e-mail of the PDF under EXPORT instead.

**OQ-10 (B). E-mailing a covered document or report.** Recommend: allowed only with EXPORT, internal recipients only, no background "e-mail me the file".
Pros: a mailed file cannot be recalled, so it must be rare and logged. Cons: external e-mails to suppliers go through you or the chief accountant's grant.

**OQ-11 (B). How strict is "view only" against bulk copying?** A viewer can page a list through the API and obtain a dump. Recommend list caps and a daily row counter (section 6.2) and an honest note that screenshots and copying by hand cannot be prevented.
Pros: makes bulk dumping visible and slower. Cons: it is a deterrent, not a wall; the caps can annoy a heavy legitimate reader, tuned in a spike.

**OQ-12 (B). Step-up level.** Recommend: the 10-minute window for every grant act, plus a single-use code (like `lower_mode`) for granting any EXPORT and any company-wide scope; and, after WP3b is generalised to non-owners, an optional fresh 2FA for each EXPORT use.
Pros: the most sensitive grants cost one extra code; export use stays frictionless until you ask for more. Cons: more codes to enter on the phone; the per-use 2FA needs about 1.5 developer-days (mobile design 6.3) and each user must have his own OTP secret.

**OQ-13 (B). Role grants or per-person only?** D-049 asked for per-person flexibility, D-054 says per user or per role. Recommend: per person by default, role grants only for roles on your approved list in settings, plus a per-user Deny.
Pros: a role grant covers all accountants in one act; a Deny excludes one. Cons: a new member of the role inherits at once (only you can add him, with step-up); more to review.

**OQ-14 (B). Validity.** Recommend: EXPORT must expire within 90 days; others have a review date (90 days) shown in the digest, no automatic removal, except CASH which may be open-ended.
Pros: export power never lingers; people are not cut off silently. Cons: you must renew EXPORT grants every quarter.

**OQ-15 (B). What a VIEW revocation also does.** Recommend: it also voids the shares and exports made under it and ends sessions (option on for B, off for A).
Pros: immediate and complete. Cons: ending sessions interrupts the person's other work; the checkbox lets you choose.

**OQ-16 (A). Rollout order and the effect on today's accountants.** With "default none", accountants lose Purchase Invoice and stock access until granted. Recommend: audit mode first (1 to 2 weeks on `paris-test`), then grants, then enforce; baseline report before.
Pros: nobody is locked out blind. Cons: for that period the documents are as open as today.

**OQ-17 (B). One doctype family with the Follow-up Grant?** Recommend: two doctypes now, same fields, same registry style, same owner screen; revisit a merge when the mobile design is approved.
Pros: no change to the reviewed Figures Grant and no wait for UI-1. Cons: two lists in the owner's screen until merged.

**OQ-18 (B). PARIS Branch Authority (finding F9).** A non-owner System Manager can create one today. Recommend a separate ledger item: owner-only with step-up, in the registry, audited like a capability.
Pros: closes the same "widen a manager's scope" gap. Cons: touches existing, reviewed behaviour (D-025 #3) and its tests.

**OQ-19 (B). Side channels of purchase prices** (Item last purchase rate, buying Item Price, Supplier dashboard totals, Bin valuation). Recommend: strip Supplier dashboard money for anyone without PUR-VIEW; treat Item rates as the Item permission's business for now and list them as accepted residuals.
Pros: closes the cheapest leak at low cost. Cons: Item rates are used by daily work; hiding them needs a wider design.

**OQ-20 (B). Runtime filter of `frappe.share.get_shared` (layer S3).** Recommend: accept it, with the canary test.
Pros: revocation holds even for requests already in flight and if the void step faults; no 5-minute window. Cons: it wraps a core permission function (same style as RA-5's `enqueue` wrapper, but more central); an upgrade could change it; it needs the Upgrade Gate canary. Without it the backstop is the in-request void plus the 5-minute sweep.

**OQ-21 (B). Cashier credentials at creation.** Recommend a reset link to the cashier's own e-mail or mobile channel; the manager never sees a password.
Pros: no shared secret, no manager can later act as the cashier. Cons: a cashier without e-mail needs a channel; the fallback is the owner setting the first password.

**OQ-22 (B). Disabling a cashier who has an open shift.** Recommend: refused until the shift is genuinely closed.
Pros: protects the cash count and the closing rules (D-030, D-035). Cons: a cashier who walks off mid-shift needs a manager close first.

---

## 10. Assumptions, limits and residual risks

**Assumptions:** A1..A4 (section 1.2); `[ASSUMPTION]` Frappe 16.60.2 behaviours F1-F7 hold at the pinned version (read from the source; every one has a test in 8.2 that would fail on an upgrade); `[ASSUMPTION]` the `frappe.rate_limiter` and `before_job` hook points behave as the access plan assumes (WP7 spike); `[ASSUMPTION]` the list of covered reports and download routes is completed by the CI scans named in 6.2 and 6.4 (the lists here are from reading the code, not exhaustive); `[ASSUMPTION]` all names of ERPNext doctype fields are as in the JSON of 16.60.0 (checked for the five main doctypes).

**Residual risks (stated, not hidden):**
- R1 Screenshots, phone photos, hand copying of what a VIEW holder sees. No server control exists. Only the audit trail and the volume caps.
- R2 Data already displayed or already e-mailed before a revocation stays with the person (next request is refused).
- R3 A VIEW holder can dump a list page by page through the API; caps make it visible and slow, not impossible.
- R4 Direct SQL, `bench`, database access and restored backups bypass the application: detection only (sweep, orphan-share row, hash chain, off-box head), as in the access plan's limit.
- R5 A System Manager who is not the owner and is not blocked by a route rule found later: the CI download scan and the allow-list gate are the mitigation; the independent review must try.
- R6 Realtime document subscriptions joined before a revocation (untested, section 6.6).
- R7 The branch of a purchase document is an inference from warehouses (A2); a purchase without a warehouse is activity-level.

**Files PERM-1 would touch (for the later implementation; nothing changed now):** new `capability.py`, `capability_registry.py`, `api/cashier_admin.py`, `api/share.py`, `api/capability.py`, five doctype folders and the ledger; changed `access_registry.py` (rows, `DERIVED_FLOWS`), `access_control.py` (`ENFORCED`, `PROTECTED_DOCTYPES`, `_share_is_sensitive`, `decide`, `system_flow`), `branch.py` (`WAREHOUSE_FIELDS`, `q_file`, `GUARDED_FILE_DOCTYPES`), `blind.py` (`apply_rules`, `after_auth`), `overrides.py` (export wrappers), `hooks.py` (permission hooks, `before_job`, scheduler, doc_events), `exceptions_report.py` (labels, section), `audit_log.py` (`OWNER_EVENTS`), `install.py` (roles, DocPerm), `settings_read.py` (`capability_mode`), `roles.py` (read only), tests under `tests/paris/`. No file of Frappe or ERPNext.

**Work packages (rough, for planning, not an approval request):** PERM-1a doctypes, registry, `capability.py`, grant lifecycle and audit (M); PERM-1b group A methods and flows (M); PERM-1c VIEW hooks, report / side-channel set and branch resolver (L); PERM-1d SHARE guard, ledger, sweep, key purge, revocation (M); PERM-1e EXPORT route layer and job proofs, download scan (L); PERM-1f digest, mode rollout, baseline report, docs (S); then independent review. Sizing is indicative only and needs the Quality Gate's own plan before any approval.
