# PARIS ERP: implementation plan for D-041 (PARIS IT, owner-only access control, audit log, recovery) and D-042 (method allow-list)

**Status: PLAN ONLY.** No code, branch, CI run, setting, server or account was changed to write it. Nothing in it starts before Michael approves this plan (D-042). After approval, work stays in the test scope (`paris-audit` development branch, CI, `paris-test`). Merge to `main`, Build approval and anything on production each still need Michael's separate approval.

**Implements:** D-041 (design `docs/PARIS_IT_ROLE_DESIGN.md`, OD-1..OD-15 approved exactly as recommended in its section H, by D-042 (1)) and D-042 (2) (method allow-list for cashier and branch manager). OD-16 (the name of the second trusted person) is still pending.

**Sources read (read-only):**
- App, tests and API doc: `michaeltadres-sudo/erp-foundation-eval` @ `dde49d9884895478846e432b5b1a2bb6a3e7fcc4` (`paris-audit`): `apps/paris_erp/paris_erp/**`, `tests/paris/**`, `docs/PARIS_POS_API.md`, `.github/workflows/paris-*.yml`.
- `origin/main` @ `20d4294`: `docs/PARIS_MASTER_PLAN.md` (D-032..D-042, change log), `docs/PARIS_CHANGE_LEDGER.md`, `docs/PARIS_IT_ROLE_DESIGN.md`, `docs/PARIS_ARCHITECTURE_AUDIT.md`.
- Findings: `paris-review10` (`docs/REVIEW10_FINDINGS.md`, D01), `paris-review11` (L01, T01, T02), `paris-review12` (P01) and, for awareness only, the running notes of `paris-review13` @ `53a2d90`.
- Upstream: Frappe v16.60.2 (`/home/claude/src-ref/frappe`, tag `v16.60.2`), ERPNext v16.60.0 (`/home/claude/arch-audit/upstream/erpnext`, `__version__ = "16.60.0"`).

**Conventions.** PARIS paths are relative to `apps/paris_erp/paris_erp/` unless they start with `tests/`, `docs/` or `.github/`. Frappe paths are relative to `frappe/` (the Python package). "Design X.n" means a section of `docs/PARIS_IT_ROLE_DESIGN.md`. Sizes: **S** ≤ 1 developer-day, **M** 2–3 days, **L** 4–5 days (one developer-day = one Sonnet developer session including red and green CI runs). Every test prints `CHECK <suite> <id>=PASS|FAIL|NOT TESTED` like the existing suites (`tests/paris/common.py` `Report`).

---

## 0. ملخص للمالك (بالعربية)

1. هذه **خطة تنفيذ فقط**. لن يتغيّر أي شيء قبل موافقتك عليها.
2. الهدف: لا أحد غيرك (ولا Administrator ولا أي System Manager ولا الفنّي) يستطيع إنشاء مستخدمين، أو تغيير الأدوار، أو كلمات السر، أو الإعدادات الحساسة، مهما كان الطريق.
3. الحماية كلها على **الخادم**: عند حفظ أي مستند حساس، وعند كل طلب، وعند كل مهمة في الخلفية. لا شيء يعتمد على إخفاء زر في الشاشة.
4. الكاشير ومدير الفرع يُسمح لهما فقط بقائمة محددة من العمليات التي تحتاجها شاشاتهم. أي عملية أخرى تُرفض تلقائيًا وتُسجَّل.
5. نبني القائمة من الاستخدام الحقيقي: نشغّل البرنامج أولًا في "وضع التسجيل فقط" ونجمع العمليات، ثم نراجعها، ثم نفعّل المنع.
6. دور جديد للفنّي اسمه **PARIS IT** بصلاحيات تقنية محددة فقط، بلا أرقام مالية وبلا إدارة مستخدمين.
7. المحاسب الذي يرى الأرقام هو من **تعيّنه أنت بالاسم** فقط.
8. سجل التدقيق لا يمكن تعديله أو حذفه من داخل البرنامج. وتُرسل "بصمة" يومية خارج الخادم، فإذا عبث أحد بقاعدة البيانات يظهر الفرق.
9. استرجاع الحساب عند الطوارئ: كود مختوم + انتظار 48 ساعة + تنبيه فوري لهاتفك تستطيع به الإلغاء. والملاذ الأخير أمر على الخادم بحضور شخصين.
10. التطبيق على مراحل: أولًا "تسجيل بلا منع"، ثم المنع بعد مراجعة النتائج، حتى لا يُقفل حسابك بالخطأ.
11. 12 حزمة عمل، كل حزمة باختباراتها قبل وبعد. مراجعة مستقلة بعد كل 2–3 حزم.
12. المدة التقديرية: نحو 30 يوم عمل للمطوّر، و4 مراجعات مستقلة.
13. حدود صريحة: من يملك دخولًا للخادم أو قاعدة البيانات يستطيع تجاوز أي حماية. هذا يُعالَج بالتنظيم (حساب الاستضافة باسمك) والكشف، وليس بالبرنامج.
14. مطلوب منك لاحقًا: اسم الشخص الثاني الموثوق (OD-16)، واختبار يدوي لتنبيهات الهاتف الحقيقية قبل أي إنتاج.
15. أول خطوة بعد موافقتك: الحزمة 0 (تجهيز الاختبارات) ثم الحزمة 1 (سجل التدقيق).

---

## 1. Scope, non-goals and finding map

### 1.1 In scope
- D-041 in full, as designed in `docs/PARIS_IT_ROLE_DESIGN.md` sections B–F, with OD-1..OD-15 as recommended: PARIS IT role and its Custom DocPerms, the single choke point `paris_erp.access_control` (data, method and request layers), sensitive-account and password-reset rules, `owner_only_figures()` redesign with the owner-designated accountant, audit-log extensions with real actor, hash chain, off-box daily head and the digest "Access and security" section, emergency recovery (O-B + O-C + O-A + O-D), fingerprint check, migration audit → enforce.
- D-042 (2): a server-side method and route **allow-list** for users holding PARIS Cashier or PARIS Branch Manager (and any branch-restricted user), covering every request form Frappe 16.60.2 routes.
- The open review findings listed in 1.3, and the "method-name leak" class of reviews 9–12.
- Tests (new suites and the expectation changes needed in old suites), CI wiring, docs and ledger updates.

### 1.2 Non-goals
- **OD-14** PARIS Access Request screen: later, separate approval (design C.8). Until then the owner applies changes himself.
- Allow-list for PARIS IT, accountants or the owner. D-042 names cashier and branch manager only. The enforcer is written so a later decision can add a role list without new code (section 3, WP7).
- Any ERPNext/Frappe upgrade (D-039 (2): none now). The upgrade-gate checks added here are inputs for ARCH-2.
- ARCH-4/5/7/8/9 and P-01..P-04 (ledger section E). OD-1 (no shell for the technician) and E.5 operational controls are owner actions, not code; this plan lists them as preconditions for production in section 8.
- Production. Every step runs on CI and `paris-test` only.

### 1.3 Open findings and the component that closes each

| Finding | What it is (review) | Closed by | Work package | Closing test(s) |
|---|---|---|---|---|
| **R10-4** (review 10 D01) | sm3 gives himself Accounts User; sm2 creates an accountant; sm2 sets an accountant's / granted cashier's password; then reads figures | (1) data layer: `access_control.guard` on User / Has Role / User Role Profile refuses every non-owner role, user and password change; (2) `owner_only_figures()` redesign: figures open only for the owner and a **designated** accountant with no admin role; (3) `[ADMIN_NOT_ACCOUNTANT]` combination rule | WP2, WP3, WP5 | review10 `D01` (unchanged, now PASS), D41-01..05, SEC-SM-01..06 |
| **R11-1** (review 11 L01) | sm2 creates an Email Account and turns `login_with_email_link` on, reads the owner's login key in Email Queue, signs in as owner; `update_password` commits the new password before the refusal (`frappe/utils/password.py` → `clear_sessions` → `delete_session` commits before `user.py:1095`) | (1) System Settings security fields and Email Account / Email Domain owner-only (data layer); (2) request-layer **pre-check** of `update_password` / `reset_password` / `send_login_link` / `login_via_key` by function identity, **before** Frappe writes anything; (3) `on_login` hook: a sensitive account signs in only by password (+2FA) or the PARIS recovery flow; (4) Email Queue unreadable to everybody but the owner (non-owner System Manager is an attacker fixture only after F5) | WP3, WP6 | review11 `L01` (now PASS), BYP-EML-01..07, AC-R21 (rewritten: proves the old password still works), AC-R22 |
| **R11-4** (review 11 T01) | Jinja in Email Template / Print Format / Letter Head runs `frappe.db.sql` (company totals) for sm2 and Administrator | (1) every template-carrying doctype owner-only (design B.3 item 6, OD-3); (2) method-layer refusal of whitelisted functions / document methods that render or evaluate **caller-supplied** template or condition text (found by a new AST scan, `template_scan.py`; includes `Notification.preview_meets_condition` / `preview_message` and `Webhook.preview_meets_condition` seen by review 13) | WP6 | review11 `T01` (PASS), BYP-JIN-01..08 |
| **R11-6** (review 11 T02) | Administrator runs Stock Ledger through `query_report.run` and a REST Prepared Report while SLE counts are refused | `blind._report_blocked()` extended for `owner_only_figures` users to reports whose `ref_doctype` is in `VOLUME_DOCTYPES` or whose module is Stock (all three routes: `query_report.run`, Prepared Report insert, Auto Email Report). OD-10 (Administrator web login blocked) is a second layer in production but **does not close it in CI**, where Administrator must still log in to run the attacker tests | WP6 | review11 `T02` (PASS), BYP-RPT-01..04 |
| **R12-4** (review 12 P01) | sm2 changes the owner's roles without editing his profile: role disable (`role.py:63-65` `frappe.db.delete("Has Role")`), role merge-rename, Module Profile edit, Property Setter `allow_rename` on Role Profile then merge | Role `before_validate` / `before_rename` / `on_trash`, Module Profile and Role Profile `before_rename`/`validate`, Property Setter / Custom Field / Customize Form owner-only (data layer) | WP2, WP3, WP6 | review12 `P01` (PASS), BYP-ROLE-01..06, BYP-MODP-01..03 |
| **Method-name leak class** (R9-5 cmd route, R10-2 cmd on an `/api/` path, R11-3 aliases, R12-2 dispatchers, R12-3 trailing segments) | Each rule keyed on a method name missed another spelling of the same call | Two independent closures: (a) for cashier and branch manager the **allow-list** is default-deny by function identity: a spelling that is not on the list is refused whatever it resolves to; (b) for everybody, D-041 moves the security rules to the **data layer** (doc_events), which does not depend on the method name. The existing canonicalisation (`blind.canonical_method`, `raw_method_of`, `by_cmd`, `guard_dispatch`) is reused, not replaced | WP3, WP7 | BYP-CMD, BYP-TRL, BYP-ALS, BYP-DSP families; AL-01..AL-10 |

Review 13 is still running on `dde49d9`. Its findings are not known yet. When it reports, each new item is mapped onto this table: an item in the System-Manager-as-attacker class goes into WP2–WP6, and a cashier or manager route leak goes into WP7. None of them changes the order below.

---

## 2. Architecture in one page

```
request ──► before_request (cookie user; Guest)            ─┐
         ──► validate_auth ──► auth_hooks (token/Basic/OAuth)─┤  REQUEST LAYER  paris_erp.blind.before_request → apply_rules
                                                             │    1. existing PARIS rules (unchanged order, codes preserved)
                                                             │    2. access_control.request_rules  (D-041: /backups, impersonated or
                                                             │       Authorization-header security actions, guest password routes)
                                                             │    3. method_allowlist.check        (D-042: cashier / branch manager)
handler / v1 / v2 router ──► override_whitelisted_methods ──►  METHOD LAYER    paris_erp.overrides.* wrappers → access_control.require_owner
document insert/save/submit/cancel/delete/rename          ──►  DATA LAYER      doc_events["*"] → access_control.guard (registry by canonical doctype)
                                                                               + Role/Domain Settings before_validate (db.delete paths)
                                                                               + User validate_reset_password (third layer for password reset)
login_as (password, key, email link, impersonate)         ──►  SESSION LAYER   hooks.on_login → access_control.on_login
background job                                            ──►  JOB LAYER       hooks.before_job → access_control.before_job (context + allow-list)
every decision                                            ──►  PARIS Audit Log (actor, acting_as, auth_method, route, target, outcome, rule)
                                                               → audit_chain seal (hash chain) → daily head off-box (alerts.send)
```

**Mode flags** (new fields on PARIS Settings, permission level 2, written only by the owner from the desk to a **stricter** value; lowering is accepted only from the bench console, and always logged):

| Field | Values | Default after install | Controls |
|---|---|---|---|
| `access_guard_mode` | `audit` / `enforce` | `audit` | D-041 data, method, request and session layers. `audit` logs `outcome = would_refuse` and refuses nothing |
| `method_allowlist_mode` | `off` / `log` / `enforce` | `log` | D-042 allow-list for cashier and branch manager |
| `guest_allowlist_mode` | `off` / `log` / `enforce` | `log` | D-042 Guest method list |
| `recovery_delay_minutes` | integer ≥ 5 | 2880 (48 h, OD-6) | O-C delay; the test site uses 5. Lowering = bench only |
| `admin_login_ips` | text (one IP/CIDR per line) | empty = localhost only | OD-10 |

There is no "off" for `access_guard_mode`: rollback is `audit` (section 3, WP3).

---

## 3. Work packages

Order and dependencies:

```
WP0 ─► WP1 ─► WP2 ─► WP3 ─┬─► WP4 ─► WP5 ─► WP6 ─► WP10 ─► (enforce in CI) ─► WP7 ─► WP8 ─► WP9 ─► WP11
                          │                                                        ▲
                          └────────────── WP3b (step-up 2FA, OD-7) ────────────────┘
Review A after WP3 (+WP3b) · Review B after WP6+WP10 · Review C after WP7 · Review D (whole batch) after WP11
```

Every WP is one commit series on `paris-audit`. Its **tests are committed first** and run on the previous app commit (red run), then the app change (green run). Each WP ends with: the red and green run IDs, the list of new CHECK ids, the full earlier suites green (except the expectation changes listed in 5(h)), and a ledger row (D-037). No WP removes or weakens an existing assertion. An expectation change goes in its own commit, with the old → new value and the reason (D-035 practice).

### WP0 — Test harness preparation (S, 1 day)

- **Goal:** make every later red/green run possible without touching assertions.
- **Files:** `tests/paris/common.py` (helpers only), new `tests/paris/d041_fixtures.py`, `.github/workflows/paris-audit.yml` (new empty steps that run the new suites when present).
- **Design:**
  - `d041_fixtures.py`: `owner_session()` (signs in as the TEST owner `own` with a TOTP secret generated in the test and stored in the run, using `pyotp`, which Frappe already ships), `bench(cmd)` (`docker compose exec backend bench --site … execute …` wrapper already used by the scan step), `audit_rows(**filters)` read through bench, and `fixture_write(doctype, name, values)`, which writes security fixtures **through the designated TEST owner's session**, or through bench while no owner is designated.
  - The CI site config sets `admin_login_ips` to the Docker gateway address so that the Administrator-as-attacker tests can still sign in (production value stays empty, OD-10). A separate test (MIG-07) proves a request from another address is refused.
- **Red/green:** none (harness). Evidence: all suites unchanged and green on `dde49d9` with the helpers present.
- **Risk:** a helper silently changes a fixture's identity. Mitigation: the reviewer diffs `tests/` (only additions allowed in this WP).
- **Rollback:** revert the commit.

### WP1 — Audit-log extensions and hash chain (M, 2.5 days)

- **Goal:** design D.1–D.4: first-class fields, real actor, tamper evidence. Nothing is refused yet.
- **Files:**
  - `paris_erp/doctype/paris_audit_log/paris_audit_log.json`: new fields `actor` (Link User, indexed), `acting_as`, `auth_method` (Select: cookie/token/basic/oauth/bench/job/guest), `route`, `target_doctype`, `target_name` (indexed), `target_user` (Link, indexed), `sensitivity` (owner/sensitive/normal), `outcome` (Select allowed/refused/would_refuse/error, indexed), `rule`, `derived_from`, `ip`, `request_id`, `row_hash`. `allow_rename = 0`, `allow_import = 0`, `track_changes = 0`. Same additions (minus `rule`/`derived_from`) to `paris_audit_log_access.json`.
  - `paris_erp/doctype/paris_audit_log/paris_audit_log.py`: add `before_rename` → refuse `[AUDIT_LOG_READ_ONLY]`; `validate` also refuses when `row_hash` does not match the server-computed content hash (defence against a forged insert).
  - `audit_log.py`: `log()` fills the new fields: `actor` = `impersonator()` or the session user (today's `user` semantics, kept for compatibility), `acting_as`, `auth_method` (from `frappe.get_request_header("Authorization")` scheme, `frappe.local.job`, or "bench" when `owner_guard._console()`), `route` (`request.method + path + blind.method_of(...)` or `doc_event:<event>`), `ip` = `frappe.local.request_ip`. Masking helper `mask(values)` moved here from `owner_guard.changed_parts` (secrets → `"(secret)"`). `row_hash = sha256(canonical_json(row_without_hash))` computed before insert.
  - New `audit_chain.py` and new doctype `paris_erp/doctype/paris_audit_seal/` (insert-only, same controller pattern as PARIS Audit Log): fields `seq` (Int, unique), `prev_hash`, `seal_hash`, `rows` (JSON list of `[doctype, name, row_hash]`), `sealed_at`, `row_count`.
  - `hooks.py`: `after_request` gains `paris_erp.audit_chain.seal_pending` (after `audit_log.flush_deferred`); `scheduler_events.cron["*/5 * * * *"]` → `audit_chain.seal_pending`; `["10 0 * * *"]` → `audit_chain.verify_day` (before the 00:15 digest).
  - `patches.txt` + `patches/audit_chain_genesis.py`: writes seal 0 covering every existing row (old rows keep empty new fields; they are immutable).
- **Design — chain without slowing sales.** Design D.4 proposed a `SELECT … FOR UPDATE` on a chain-head row inside the insert. `audit_log.log()` runs inside sale, return and cash-move transactions (`pos_exception`, `cash_limit_approval` …), so that lock would serialise every branch's sales on one row and add deadlock paths. **Implementation choice (same guarantee, flagged for the reviewer):** each row carries its own content hash at insert, with no lock. A sealer, serialised by a named lock (`GET_LOCK('paris_audit_chain:<site>')`, the pattern already used by `exceptions_report.build_digest`), runs after each request and every 5 minutes. It appends one PARIS Audit Seal covering all committed rows not yet sealed, in name order: `seal_hash = sha256(prev_hash || seq || sorted rows)`. A row committed late (long transaction) is caught by the next seal, so nothing is lost. `verify_day(day)` recomputes every row hash and every seal link. It fails if a row is missing from all seals, a row hash differs, a seal is missing or edited, or a row appears in two seals.
- **Red tests (fail on `dde49d9`):** AU-01 (fields filled), AU-08 (chain verifies), AU-09 (an SQL edit of one row is detected), AU-10 (a deleted row is detected), AU-11 (a forged insert through REST/Data Import is refused), AU-12 (rename of a log row refused).
- **Risks:** extra writes per request (one seal per request that logged something; nothing on ordinary sales without exceptions); lock wait on the sealer, which is outside the sale transaction (its own commit). The patch on large existing tables: CI only has thousands of rows.
- **Rollback:** the sealer and verifier can be removed from hooks; fields are additive; seals are never deleted.
- **Size:** M.

### WP2 — `access_control` choke point in audit-only mode (L, 4 days)

- **Goal:** design C.1–C.5, C.7: every security delta, on every route, decided and logged. The mode is fixed at `audit`, so nothing is refused yet.
- **Files:**
  - New `access_registry.py` (pure data, like `guarded_methods.py`): `REGISTRY = {canonical doctype: Rule(events, delta_fn, category, rule_id)}` covering every doctype of design C.2. Also `SENSITIVE_ROLES`, `ADMIN_ROLES`, `IT_FORBIDDEN_COMBINATION` (B.1), `SYSTEM_SETTINGS_SECURITY_FIELDS` (design A.3 row "System settings", `system_settings.json:289-569`, plus `login_with_email_link`, `login_with_email_link_expiry`, `allow_login_using_mobile_number`, `allow_login_using_user_name`, `disable_user_pass_login`, `two_factor_method`, `bypass_2fa_for_retricted_ip_users`, `bypass_restrict_ip_check_if_2fa_enabled`, `enable_two_factor_auth`, `lifespan_qrcode_image`, `allow_guests_to_upload_files`, `deny_multiple_sessions`, `session_expiry`), `TEMPLATE_DOCTYPES`, `CODE_DOCTYPES`, `DERIVED_FLOWS`.
  - New `access_control.py`:
    - `guard(doc, method)`: entry point for every event. It resolves `canonical_doctype(doc.doctype)` (cached map from `tabDocType` names, casefolded: **the registry must not depend on the exact spelling**, because `frappe.get_doc_hooks()` matches `doc_events` keys exactly, `model/document.py:1926-1927`), computes the delta (`owner_guard.changed_parts()` generalised to any doctype and reading the **stored** row), decides, logs, and refuses or (audit mode) records `would_refuse`.
    - `decide(delta, actor_ctx)` → `allowed` / `refused` with `rule`. Allowed contexts exactly as design C.1: the owner signed in as himself (`owner.is_owner()`, no impersonation, no `Authorization` header, fresh 2FA where WP3b requires it); bench console (`owner_guard._console()`), logged; install/migrate/patch (`owner_guard._skip()`); a registered derived flow; self-service own password with the old password (OD-13), and own cosmetic fields (`HARMLESS_USER_FIELDS`).
    - `system_flow(name, cause)` context manager (design C.5) setting `frappe.local.paris_system_flow`; flows `branch_sync`, `role_profile_cascade` (logging only), `recovery`.
    - `sensitive(user)` (design C.3) using `owner.same_user()` for every id comparison (R12-1).
    - `require_owner(action, target)`: used by the method layer (WP3).
    - `canonical_doctype(name)`: casefolded lookup. A request naming a doctype by a non-canonical spelling is treated as that doctype for every PARIS decision.
  - `hooks.py`: `doc_events["*"]` gains `before_insert`, `before_validate`, `validate`, `on_trash`, `before_rename`, `after_rename`, `before_update_after_submit` → `paris_erp.access_control.guard` (the guard returns at once for doctypes outside the registry: one dict lookup). `doc_events["User"]["validate_reset_password"]` → `access_control.validate_reset_password` (third layer, A1-28). `doc_events["Role"]["before_validate"]` and `doc_events["Domain Settings"]["before_validate"]` explicitly (the `frappe.db.delete("Has Role")` paths, A1-24/25).
  - `owner_guard.py`: `validate_user`, `validate_account_doc`, `validate_role_profile`, `before_rename` call `access_control.guard` for the owner target first, so there is one decision and **one** log row per attempt (design C.7, AU-07). The rule stays the strictest layer for the owner's own record.
  - `branch.py:364-382` `sync_user_permissions`: wrapped in `access_control.system_flow("branch_sync", cause=<log row of the POS Profile change>)`.
  - New `inventory.py`: `paris_erp.inventory.report()` (owner-only, design F0): users with System Manager, Administrator logins in 90 days (Activity Log), API keys, OAuth tokens, `impersonate` Custom DocPerms, Custom DocPerms not created by the owner, accountants, figures grants.
- **Event names.** Allowed security changes write `access_change` / `credential_change` / `security_setting_change` / `customisation_change` / `impersonation` (design D.2). Refusals keep the **existing** event `control_change_refused` with `details.control = "access"` and the new `outcome`/`rule` fields. Existing assertions that look for `control_change_refused` keep passing.
- **Red tests:** MIG-01 (audit mode: every G.2 route by sm2 is *not* refused and writes exactly one `would_refuse` row with the right actor/route/target), AU-02 (owner change → `access_change` with before/after), AU-07 (one row per owner-account attempt), BYP-CASE-01..04 (case/space/Unicode doctype and user-id variants are recognised by the registry).
- **Risks:** (1) performance: `changed_parts` reads the stored row; it runs only for registry doctypes (User/Role/… saves are rare). (2) Wildcard events also see child rows saved by their parent; the registry's delta functions read the parent's delta once (child rows are skipped unless saved alone, which `child_guard` already refuses). (3) A legitimate flow is logged as `would_refuse`. That is the point of audit mode (F3).
- **Rollback:** `access_guard_mode = audit` is the shipped state, so nothing is refused yet. Code revert to the previous commit.
- **Size:** L.

### WP3 — Enforcement: data, method, request and session layers (M, 3 days)

- **Goal:** the guard refuses in `enforce`; the layers that cannot be seen by doc_events are covered.
- **Files:**
  - `access_control.py`: `mode()`; `refuse(...)` throws `frappe.PermissionError` with `[ACCESS_OWNER_ONLY]` (or `[IT_FIELD_NOT_ALLOWED]`, `[ADMIN_NOT_ACCOUNTANT]`, `[IT_ROLES]`), writes the refusal through `audit_log.defer` in document hooks and with a direct commit at the request layer (the pattern of `owner_guard.refuse`), and clears `message_log`.
  - **Method layer** (`overrides.py` wrappers + `hooks.override_whitelisted_methods`), each calling `access_control.require_owner(action, target)` first, then the original. The list is design C.2 "Method layer": `frappe.core.doctype.user.user.generate_keys`, `…user.impersonate`, `frappe.twofactor.reset_otp_secret` (target ≠ self), `frappe.client.get_password`, `frappe.utils.backups.get_backup_encryption_key`, `frappe.utils.backups.fetch_latest_backups`, `frappe.desk.page.backups.backups.schedule_files_backup`, `frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event`, `frappe.desk.doctype.system_console.system_console.execute_code`, `frappe.core.doctype.deleted_document.deleted_document.restore`, `frappe.sessions.clear_all_sessions`, `erpnext.setup.doctype.company.company.create_transaction_deletion_request`, `erpnext.setup.demo.clear_demo_data`. The names are added to `blind.guarded_names()`, so the R11-3 alias scan (`alias_scan.py`, CI step "Alias scan") checks that every alias resolves to a guarded function.
  - **Request layer** — new `access_control.request_rules(user, path, fd, cmd, http)`, called from `blind.apply_rules` right after `owner_guard.route` (so for every user, Administrator included, and after `auth_hooks` for token requests):
    - path `/backups/…` (not a method, `utils/response.py:275`): owner only;
    - any registry write or method-layer action inside an **impersonation session** or a request with an `Authorization` header: refuse (fast fail; the data layer refuses anyway);
    - **guest password and login routes, by function identity** (`blind.canonical_method` → `frappe.get_attr` identity, so `cmd=`, aliases and trailing segments are the same function): `frappe.core.doctype.user.user.update_password` with `key` → resolve `sha256(key)` to the user exactly as `_get_user_for_update_password` (`user.py:1186-1212`) does; if the user is sensitive and the key is not a PARIS recovery key → refuse **before Frappe writes anything** (closes the R11-1 commit-before-refusal). `…user.reset_password` for a sensitive user → generic success text, no Email Queue row, `reset_requested` row (OD-12). `frappe.www.login.send_login_link` for a sensitive user → the same generic no-op. `frappe.www.login.login_via_key` → resolve `one_time_login_key:<key>` from cache; sensitive → refuse.
  - **Session layer**: `hooks.on_login = ["paris_erp.access_control.on_login"]`. `LoginManager.post_login` (`auth.py:175-176`) runs `on_login` for every `login_as`, including password login, `login_via_key`, `update_password` (`user.py:1062-1115`, `login_as` at its end) and `impersonate` (`auth.py:361-366`). For a sensitive account, only the password route (`login` / v2 `login`, after 2FA) and the PARIS recovery completion are accepted. For Administrator, OD-10: refuse unless `frappe.local.request_ip` is local or in `admin_login_ips`. Every privileged login writes `privileged_login`.
  - **Job layer**: `hooks.before_job = ["paris_erp.access_control.before_job"]` (`utils/background_jobs.py:269-270`): records `auth_method = job:<job_name>` and the enqueuing user in `frappe.local` for the guard's logging (design C.5 `role_profile_cascade`).
  - `blind.py`: `_limit_change` check `"System Manager" not in frappe.get_roles(user)` (`apply_rules`) becomes `not owner.is_owner(user)` (design C.2 last rows).
  - `limits.py`: mode fields owner-only, stricter-only from the desk, lowering only from bench (`access_control.set_mode(mode)` callable from `bench execute`, logged with the OS user).
- **Red tests:** the whole design G.2 table (AC-R01..AC-R38) run with actors `it1` (once WP4 exists; until then `sm2`, `sm3`, Administrator) and `own`, each also once with the method and request layers disabled by the test-only flag `paris_test_disable_outer_layers` (honoured only when the CI site's `site_config.json` also carries `paris_ci = 1`, which only a shell can set; ignored on any other site, and its use is logged), to prove the data layer alone refuses (design C.2 last paragraph). Plus review10 `D01`, review11 `L01`, review12 `P01`, BYP-EML-*, BYP-IMP-*, BYP-AUTH-*.
- **Risks:** owner lock-out (section 5(f)); a Frappe flow refused (Role Profile cascade, branch sync, setup wizard, `bench migrate`); the `on_login` rule refusing a legitimate first login of a new sensitive account created by the owner (it signs in by password: allowed).
- **Rollback:** `bench execute paris_erp.access_control.set_mode --kwargs "{'mode': 'audit'}"` (logged); code rollback to the saved rollback point.
- **Size:** M.

### WP3b — Fresh 2FA ("step-up") for owner security changes (OD-7) (M, 2 days)

- **Goal:** an owner security change (data layer and method layer) needs a TOTP check done within the last 10 minutes.
- **Files:** new `stepup.py` (`@frappe.whitelist(methods=["POST"]) verify(otp)`: owner only, verifies the TOTP against the owner's Frappe OTP secret (`frappe.twofactor.get_otpsecret_for_`, `twofactor.py:127`), stores `paris_stepup_at` in the session data, rate-limited 5/10 min); `access_control.decide` requires `paris_stepup_at` ≥ now − 10 min for the owner (bench and install exempt); new `public/js/paris_stepup.js` added through `app_include_js`: on a 403 carrying `[STEP_UP_REQUIRED]` it opens a dialog asking for the code, calls `verify`, and retries the original call once. **The control is the server check.** The dialog only makes it usable.
- **Red tests:** OWN-SU-01 (owner without step-up → `[STEP_UP_REQUIRED]`, nothing changed), OWN-SU-02 (with a code → allowed), OWN-SU-03 (code older than 10 min → refused), OWN-SU-04 (a stolen owner cookie without the TOTP secret cannot change roles), OWN-SU-05 (rate limit).
- **Risks:** the owner's mobile flow (one more prompt). Desk forms that save through `savedocs` get the dialog; REST tooling of the owner needs the step-up call first.
- **Rollback:** a separate field `stepup_required` (default 1; lowering bench-only).

### WP4 — PARIS IT role, Custom DocPerms, field allow-list, `it.health` / `it.email_status` (M, 2.5 days)

- **Goal:** design B.1–B.2, OD-2 (Email read only), OD-4 (`PARIS IT Items`), OD-5 (emergency disable), OD-11 (Error Log read + IT-N14 proof).
- **Files:**
  - `install.py`: `IT_ROLE = "PARIS IT"`, `IT_ITEMS_ROLE = "PARIS IT Items"` in `ensure_roles()` with `desk_access = 1`, `two_factor_auth = 1`; `IT_PERMS` / `IT_ITEMS_PERMS` dicts exactly as the B.2 matrix, merged into `_rules()` so that `ensure_role_perms()` / `remove_role_perms()` handle them; Custom check field `paris_approved` on Print Format and Letter Head (fixture `fixtures/custom_field.json`, module PARIS ERP).
  - `access_registry.py`: `IT_POS_PROFILE_FIELDS` (allow-list of B.2), `IT_DATA_IMPORT_DOCTYPES` (Item, Item Group, Brand, UOM, Item Attribute); guard rule `IT-FIELD-ALLOWLIST` for any PARIS IT write (POS Profile fields outside the list, `print_format`/`letter_head` not `paris_approved`); rule `IT_ROLES` (combination allow-list B.1) on User / Has Role / Role Profile; Data Import `validate` and `start_import` (`frappe.core.doctype.data_import.data_import.form_start_import` wrapper) with `reference_doctype` check.
  - `roles.py`: `_check_cashier_roles` unchanged; new `check_it_combination(user, roles)` and `check_admin_not_accountant(user, roles)` (`[ADMIN_NOT_ACCOUNTANT]`, design C.6), called from `validate_user`, `validate_has_role`, `_validate_role_profile`; `listed_users_outside_allow_list` → `access_control.require_owner`.
  - New `it.py`: `health()` and `email_status()` (design B.2), `@frappe.whitelist(methods=["GET"])`, allowed for PARIS IT and the owner only. They read job, backup and Email Queue metadata only, never bodies, arguments or paths. `disable_user(user, reason)` (OD-5): PARIS IT may set `enabled = 0` on a non-sensitive user, never enable; runs inside `system_flow("it_disable")`; logged; top of digest.
- **Red tests:** IT-P01..IT-P05, IT-N01..IT-N20 (design G.1), IT-OD5-01..03 (disable a cashier: allowed and logged; disable the owner / an accountant: refused; enable: refused).
- **Risks:** a Frappe desk page used for printers needs a method not granted (found by the PARIS IT e2e, FN-16). Error Log rows contain secrets (IT-N14 decides OD-11's fallback: a redacted PARIS view).
- **Rollback:** `remove_role_perms()` drops the PARIS IT Custom DocPerms; the role stays (harmless without perms).

### WP5 — `owner_only_figures()` redesign and accountant designation (S/M, 1.5 days)

- **Goal:** design C.6, OD-9.
- **Files:**
  - New doctype `paris_erp/doctype/paris_accountant_designation/` (fields: `user` Link, `user_creation` Datetime, `designated_by`, `reason`, `active`; created and revoked only by the owner: guard rule `AC-ACCOUNTANT-DESIGNATION`; not importable; every change logged `access_change`).
  - `blind.py:128-139` `owner_only_figures(user)`: closed = owner designated, user not the owner, and not `designated_accountant(user)`. `designated_accountant(user)` = holds Accounts User/Manager, has an active designation bound to the user id **and** `User.creation` (the R9-3 pattern of `blind.has_figures_grant`), holds none of System Manager / PARIS IT / Script Manager / Workspace Manager / Website Manager, is not Administrator, is not impersonated, and the request has no `Authorization` header from keys the owner did not issue.
  - `exceptions_report.py:30` `READERS` and `is_reader()`: owner (+ Administrator for bench) + PARIS Owner; non-owner System Manager no longer reads the digest (C.7). `audit_access.py`: readers of PARIS Audit Log = owner + chief accountant (Accounts Manager with a designation) (OD-15); the access part of the digest = owner only. Administrator is refused at the request layer (has_permission hooks never run for Administrator, A1-1).
  - `install.py` `COMPANY_FIGURE_READERS` unchanged at the DocPerm level (the owner holds System Manager); the figure rule is enforced by `owner_only_figures` at the request layer as today.
- **Red tests:** D41-01..D41-05, FN-15, SEC-DACC-01..04.
- **Risk:** **migration order** — the designations must exist before enforce, or the real accountants lose figures (design F7). WP10 creates them for the TEST accountants. Production needs the owner to create them before F6.
- **Rollback:** revert `owner_only_figures` to the previous body (one function). The designation doctype is additive.

### WP6 — Settings, mail, templates, customisation, roles and profiles guards (M/L, 3 days)

- **Goal:** close R11-1 (settings part), R11-4, R11-6, R12-4 at the data layer, plus B.3 items 5–6.
- **Files:**
  - `access_registry.py` entries (owner-only, any change): System Settings security fields (other fields logged as `setting_change`, allowed for the owner only as well, since System Settings is H for the desk anyway); Email Account, Email Domain (OD-2: read only for PARIS IT); Print Format, Letter Head, Email Template, Notification, Address Template, Terms and Conditions, Auto Email Report, Report (non-standard), Web Page, Web Form, Website Settings, Website Script, Website Theme, Workspace (public), Custom HTML Block (non-private), Translation, Client Script, Server Script, Custom Field, Property Setter, Customize Form (its `save_customization` saves Property Setters and Custom Fields as documents, so it is covered at the data layer too), DocType (non-standard), Module Def, Package Import, Workflow, Scheduled Job Type, Log Settings, Deleted Document, Transaction Deletion Record, Flow Tool/Agent/Skill/Trigger; Role (`before_validate` sees `disabled` before `disable_role` deletes Has Role rows; `before_rename` with `merge`; `on_trash`); Role Profile and Module Profile (`validate`, `before_rename` incl. merge, `on_trash`); User Group; Domain Settings `before_validate`; Property Setters on any PARIS doctype or on User / Role / Role Profile / Module Profile / Has Role / PARIS Audit Log.
  - New `template_scan.py` (AST scan of the installed Frappe and ERPNext, like `dispatch_scan.py`): whitelisted functions and **document methods** that pass an argument-derived string to `render_template`, `frappe.render_template`, `get_jinja_env().from_string`, `safe_eval` or `frappe.safe_eval`. The scan output is checked into `guarded_methods.TEMPLATE_EVAL_METHODS`. Each one is refused to everybody but the owner: function methods by an `override_whitelisted_methods` wrapper, document methods by name in `blind.doc_method_of` handling (the existing `BLIND_DOC_METHODS` pattern) at the request layer. Expected members, from review 13 notes: `frappe.email.doctype.notification.notification.Notification.preview_meets_condition` / `preview_message`, `frappe.integrations.doctype.webhook.webhook.Webhook.preview_meets_condition`; the scan decides the rest. CI step "Template scan": every scanned function is guarded (fails the job otherwise, like the alias scan).
  - `blind.py` `_report_blocked(name)`: for `owner_only_figures` users also true when the report's `ref_doctype` ∈ `VOLUME_DOCTYPES` or `module` == "Stock" (R11-6); applied in `query_report.run`, `background_enqueue_run`, `export_query`, Prepared Report insert (`report_doc_guard`) and Auto Email Report insert.
- **Red tests:** review11 `T01`, `T02`, review12 `P01`, BYP-JIN-01..08, BYP-RPT-01..04, BYP-CUS-01..08, BYP-SYS-01..06, BYP-EML-01..07, BYP-ROLE-01..06, BYP-MODP-01..03, BYP-UGRP-01..02.
- **Risks:** a migrate or `bench build` writing Property Setters (`install.ensure_company_figures`) or Custom Fields (fixtures): covered by `_skip()` (in_install/in_migrate). The ERPNext setup wizard writes Print Settings/templates; it runs once, as Administrator from the server, in a fresh site (covered by `_skip` or the console context).
- **Rollback:** mode `audit`.

### WP10 — Migration of test fixtures, then enforce in CI (M, 2.5 days)

Placed here (before WP7) because WP7's allow-list evidence must be collected on the final permission model.

- **Goal:** design F0–F7 run on CI exactly as they will run on `paris-test`, then `access_guard_mode = enforce` for every suite.
- **Files:** `tests/paris/paris_setup.py`, `tests/paris/pos_ui_setup.py`, `tests/erp_api.py` (fixture writes on security doctypes go through `d041_fixtures.fixture_write` when an owner is designated), `.github/workflows/paris-*.yml` (new step "D-041 migration" after "Install paris_erp": F1 designate the TEST owner `own`, enrol TOTP; F4 create `it1`; F5 keep `sm2`/`sm3` **as attacker fixtures** with System Manager (defence in depth); F7 designate `acm` as accountant; F6 `bench execute … set_mode enforce`).
- **Test-file policy.** The reviewer-owned suites (`review2..review12_attacks.py`, copied unchanged from the reviewer branches) are **not** edited by the developer in this WP. Where an old fixture step (for example review10 `D01`'s cleanup `S.put(User/acm, new_password)` as Administrator) is now refused, the developer lists the line and the needed harness change. The reviewer applies it on the reviewer branch, or approves the developer's harness commit. Either way it is a separate commit, and no assertion changes in it. Section 5(h) lists the expectation changes known now.
- **Red/green:** red = all suites with `enforce` on `dde49d9`+WP1–WP6 *without* the fixture migration (shows which fixtures break). Green = all suites green with the migration, except the listed expectation changes.
- **Risks:** hidden Administrator fixture writes inside long suites. Mitigation: a CI summary of every `control_change_refused` row with `details.control = "access"` whose actor is the harness's Administrator session is printed after each suite, and must be empty or listed.
- **Rollback:** the workflow step can run `set_mode audit`; nothing is deleted.

### WP7 — Method and route allow-list: log mode → enforce (L, 4.5 days)

- **Goal:** D-042 (2). For a cashier or branch manager, every request is refused unless it matches an explicit entry. This holds whatever the route, the spelling or the authentication.
- **Subjects:** `allowlist_subject(user)` = not the owner, and holds PARIS Cashier or PARIS Branch Manager, or `branch.is_restricted(user)` is true. It is evaluated on the **session user** (in an impersonation session: the impersonated account, so the owner acting as a cashier is also held to the cashier list).
- **Files:**
  - New `allowlist.py` (pure data, reviewed line by line; every entry carries `source=` naming the UI file and line or the e2e step that needs it). Entry kinds:

    | Kind | Key | Constraint | Example |
    |---|---|---|---|
    | `method` | canonical whitelisted name | roles; HTTP verbs; per-argument constraints (`doctype ∈ {...}`, `action ∈ {...}`, `method = None`) | `frappe.client.get_list`, cashier, GET, `doctype ∈ {"POS Profile", "PARIS Cash Move Reason"}` (`paris_pos.js:513`, `:1711`) |
    | `resource` | canonical doctype | verbs ⊆ {list, read, create, update, delete, copy, count, meta, doc_method:<m>} | manager: `Customer` {read, update} (credit limit, `credit_guard.py`) |
    | `doc_method` | (canonical doctype, method) | roles | collected in log mode, expected empty for the cashier |
    | `dispatch_inner` | (dispatcher, inner method) | roles | `frappe.desk.search.search_link` with `query` ∈ {`erpnext.controllers.queries.customer_query`, `…item_query`} or absent |
    | `path` | path prefix (non-API) | GET only, roles | `/desk`, `/desk/paris-pos`, `/paris-pos-sw.js`, `/assets/`, `/files/`, `/private/files/` (file permission and `branch.q_file` still apply), `/login`, `/update-password` |
    | `guest` | canonical name or path | Guest only | `login`, `logout`, `ping`, `frappe.core.doctype.user.user.update_password`, `…reset_password`, `frappe.www.login.login_via_key`, `frappe.realtime.get_user_info`, `paris_erp.recovery.*` (WP8) |

  - New `method_allowlist.py` enforcer, `check(user, path, fd, cmd, http)`:
    1. `kind`, `identity` and `args` are resolved by the **existing** router mirror: `blind.raw_method_of` (cmd first, v1 `<m>/<anything>` → `<m>`, v2 one or two segments), `blind.by_cmd`, `blind.doc_method_of` (run_doc_method and v2 `/document/<dt>/<name>/method/<m>`), `blind._doctype_of` and the RESOURCE/METHOD prefixes, `access_control.canonical_doctype`.
    2. **Function identity:** `fn = frappe.get_attr(frappe.override_whitelisted_method(raw))`, the function Frappe will really call (`handler.py:70`, `api/v2.py:38`, last override wins `__init__.py:1581-1584`). The allowed set is built once per process: `{frappe.get_attr(frappe.override_whitelisted_method(n)) for n in allowed names}`. **An alias that resolves to the unwrapped original of a wrapped allowed method is not in the set and is refused** (strict). Test modules are refused already (`blind.is_test_module`). A name that does not resolve is refused (Frappe would refuse it too).
    3. Argument constraints on doctype-taking methods use `blind._doctypes_named(fd)` (string / JSON / `{doctype: [names]}` forms, R10-7) and `canonical_doctype`. A doctype spelled any way other than its canonical name is refused for subjects.
    4. Dispatchers (`blind.DISPATCH_ARGUMENTS`): the dispatcher must be allowed **and** its inner method must be a `dispatch_inner` entry; `frappe.handler.upload_file` with a non-empty `method` is refused; Flow (`frappe.flow.*`) and `/api/v2/mcp` are never listed (already closed for restricted users in `blind.apply_rules`).
    5. Decision: `log` mode → `frappe.cache.hincrby("paris_allowlist_observed", "<role>|<kind>|<identity>|<arg-shape>|<verb>", 1)` and, if not allowed, an `allowlist_would_refuse` counter; `enforce` → refusal row (`control_change_refused`, `details.control = "allowlist"`, deduplicated per request) and `[NOT_ALLOWED]` 403.
  - `blind.py` `apply_rules`: call `method_allowlist.check` **last**, after every existing rule. This keeps the existing refusal codes (`[BLIND_COUNT]`, `[COMPANY_FIGURES]`, `[PERMISSION]` …) and so the existing assertions. It is called from `before_request` (cookie), from `after_auth` (token/Basic/OAuth, ARCH-1) and from `guard_dispatch` (inner calls, `inner=True`). For Guest requests, `before_request` applies the `guest` entries when there is **no** `Authorization` header. A header means the user is set in `validate_auth`, so the check happens in `after_auth`.
  - `hooks.before_job`: a job enqueued by a subject runs only if its `method` is in `allowlist.JOB_METHODS` (expected to hold only the PARIS methods the cashier API enqueues, if any); otherwise it is refused and logged. Defence in depth: a subject can only start a job through an allowed method anyway.
  - New owner-only `paris_erp.method_allowlist.observed()` and `bench execute paris_erp.method_allowlist.dump_observed --kwargs "{'path': …}"` for CI.
  - New `tests/paris/manager_ui_e2e.py` (Playwright, same style as `pos_ui_e2e.py`): branch-manager journeys: sign-in and desk home; return approval list and decision (`return_approvals`, `decide_return_approval`); cash move approval (`approve_cash_move`); shift summary (`shift_summary`); gift card issue/top-up/cancel entry/reconcile; Customer credit limit edit (desk form save); lists and forms of PARIS Cash Move, PARIS Sync Issue, PARIS Return Approval, PARIS Gift Card / Entry, POS Opening/Closing Entry and Sales Invoice of his own branch; selling on `/desk/paris-pos` (D-032 (3)); and, for a granted user (D-034), the list-view group-by/sidebar counts of `blind.GRANT_OPEN_METHODS`.
  - New `tests/paris/allowlist_gate.py` (CI and upgrade gate): every entry resolves, is whitelisted (`frappe.whitelisted` / `guest_methods`), is not a test module, has a `source`; the set of all whitelisted functions of Frappe/ERPNext equals `tests/paris/whitelist_baseline.json` (a new method fails the gate until reviewed); log-mode diff empty (AL-03).
- **How the list is built** (recorded in the WP's commit messages and in `docs/PARIS_POS_API.md`):
  1. **Seed from code** (appendix A): the 15 `paris_erp.api.pos.*` calls and `create_opening_voucher` in `paris_pos.js`; the two `frappe.client.get_list` reads; `ping`; the service worker's cached `getdoctype?doctype=Page`; the desk shell (`frappe.desk.desk_page.getpage`, `frappe.desk.form.load.getdoctype`, notifications, realtime `frappe.realtime.get_user_info` / `has_permission` used by the Socket.IO server, `realtime/middlewares/authenticate.js:70`); the manager methods of `api/pos.py`.
  2. **Log mode in CI:** run `pos_ui_e2e.py`, `pos_api_test.py`, `manager_ui_e2e.py`, the functional (non-attack) parts of `audit_pos.py` and `paris_cash_diff.py` with `method_allowlist_mode = log`; dump the observed set as the artifact `evidence/allowlist_observed.json`.
  3. **Review:** the lead and the independent reviewer classify every observed entry: *needed* (names the journey) or *not needed*. **Calls made by attack suites are never added.** Unused seed entries are dropped.
  4. **Human trial on `paris-test`** in log mode for at least 3 working days of real cashier and manager use (CI journeys can miss UI paths: error dialogs, printing, reprints, offline recovery). The observed diff is reviewed again.
  5. **Enforce** in CI (all suites), then on `paris-test`.
- **Maintenance:** (a) CI: `pos_ui_e2e.py`, `pos_api_test.py` and `manager_ui_e2e.py` run with `enforce`, and one extra run in `log` mode must report an empty would-refuse set (AL-01..AL-03); (b) `allowlist_gate.py` in the upgrade gate (ARCH-2): a listed method that disappears or changes signature, or a new whitelisted method upstream, fails the gate; (c) a UI change that needs a new method must add the entry in the same commit, with its `source`, and the independent reviewer checks it; (d) the would-refuse counters are summarised in the digest (WP9) so that a real blocked cashier shows up the next morning.
- **Guest and login methods:** Guest is never an allow-list *subject* for the cashier/manager lists. It has its own `guest` list under `guest_allowlist_mode`. A signed-in subject calling a guest method (for example `reset_password` for another user, or `send_login_link`) needs that method on **his** list. Only `login`, `logout`, `ping`, own `update_password` with `old_password`, and `test_password_strength` are listed. Guest password routes for sensitive accounts are refused by WP3 whatever the allow-list mode.
- **Red tests:** AL-01..AL-10, BYP families with a cashier/manager actor (section 5(c)).
- **Risks:** the main risk is functional: a missing entry blocks a sale. Mitigations: log mode first, the human trial, the e2e with enforce, the digest counter, and the rollback flag. A wrong entry that is too broad is a security risk; the reviewer reads every entry, and argument constraints are required for every doctype-taking method (gate check).
- **Rollback:** `method_allowlist_mode = log` (owner from the desk is a *lowering*, so bench only; documented one-liner).
- **Size:** L.

### WP8 — Emergency recovery (L, 4.5 days)

- **Goal:** design E.2–E.7 with OD-6 (48 h; WhatsApp + SMS + e-mail + backup contact) and OD-10.
- **Files:**
  - New `alerts.py`: `send(kind, text, severity)` → providers in order of `PARIS Settings.alert_channels`: `stub` (test: appends JSON lines to `sites/<site>/private/paris_alerts/<date>.jsonl` and inserts a `PARIS Alert Outbox` row), `whatsapp` (existing PARIS WhatsApp Message path, `api/pos.py queue_whatsapp_invoice` is a stub today), `email`, `sms`. Every send is logged (`alert_sent` with channel and result). Real channels are **not** tested in CI (section 8).
  - New doctype `paris_erp/doctype/paris_owner_recovery/` (insert-only controller; fields: status Requested / Cancelled / Ready / Completed / Expired, requested_at, ready_at, ip, user_agent, cancel_code_hash, completion deadline) and owner-only single fields on PARIS Settings: `recovery_code_hash` (permission level 2, PBKDF2-SHA256 through `passlib`, already a Frappe dependency), `recovery_contact`.
  - New `recovery.py`:
    - `set_code()` (owner, step-up): generates a 128-bit code, shows it once, stores the hash, logs `owner_recovery: code_set`.
    - Guest `start(code)` (`@frappe.whitelist(allow_guest=True, methods=["POST"])`, `@rate_limit(limit=5, seconds=86400)` plus a global lockout after 10 failures/day stored in the database): verifies the hash; creates the request; sends instant alerts with a cancel code; **does not** reset anything.
    - `cancel(code)` (Guest with the cancel code) and automatic cancel on any successful owner password login (`access_control.on_login`).
    - Scheduler `*/5 * * * *` `recovery.tick()`: Requested → Ready after `recovery_delay_minutes`; alert "ready"; Ready → Expired after 15 minutes without completion.
    - Guest `complete(request, code, new_password)`: needs the sealed code **again** and status Ready. Runs inside `system_flow("recovery")`: sets the password (`frappe.utils.password.update_password`), clears the 2FA secret (`clear_default(owner + "_otpsecret")`, `twofactor.py:445`), clears API key/secret, deletes OAuth Bearer Tokens / Authorization Codes of the owner, `frappe.sessions.clear_sessions(owner, force=True)`, forces 2FA re-enrolment at next login, logs `owner_recovery: completed`, alerts. **Implementation choice (flagged):** completion does not go through `reset_password_key` and `update_password`, so design C.3's "key marked recovery" exception to the `update_password` veto is not needed. The veto stays absolute.
    - `fingerprint()` (design E.4), hourly and in every digest run: `sha256(__Auth hash || OTP secret default || api_key || enabled || roles || role_profiles || restrict_ip || owner_account)` compared with the value stored at the owner's last legitimate `access_change` / `credential_change` / `owner_recovery` row; mismatch → `fingerprint_mismatch` row + instant alert.
  - New `commands/__init__.py` (Frappe app CLI commands): `bench --site <site> paris-owner-recovery --witness "<name>"`. It asks for the owner id and the witness name typed again, prints a one-time temporary password, performs the same steps as `complete`, logs `owner_recovery: bench` with the OS user (`getpass.getuser()`) and the witness, and sends the alert. The two-person rule is procedural; the command records it. **OD-16:** the production witness is not named yet. The test uses `TEST WITNESS`. Production use stays blocked until OD-16 is answered (section 8).
  - New `www/paris-recover.html` + `paris-recover.py`: plain mobile page (Arabic) calling `start` / `complete`.
- **Red tests:** ER-01..ER-10.
- **Risks:** the recovery page is a Guest surface: rate limits and a generic response, and a request never resets without the delay; a 48-hour wait when it is really the owner (OD-6 accepted); alert channels silenced by a shell attacker (detected by the missing heartbeat, section 4).
- **Rollback:** `recovery_enabled = 0` (owner, step-up; logged). The bench path stays.

### WP9 — Digest "Access and security" section and off-box daily head (S/M, 1.5 days)

- **Goal:** design D.5 and D.4 (3)–(4).
- **Files:** `exceptions_report.py` (`build_digest` → new `access_section(day)` with parts (1)–(9) of D.5; `READERS` from WP5; the section stored in a new `access_rows` field of PARIS Exceptions Digest, visible to the owner only); `audit_chain.export_day(day)` (JSON of the day's rows + seals + head, written to `private/paris_audit_export/<day>.json`; in CI uploaded as an artifact; production target = owner storage, section 8); `alerts.send("daily_head", "<day> rows=<n> head=<hash> fingerprint=<hash>")` after each digest (the off-box heartbeat); `method_allowlist` would-refuse counters (WP7) in part (7).
- **Red tests:** DG-01..DG-06, AU-05.
- **Rollback:** the section is additive; remove the hook entries.

### WP11 — Docs and ledger (S, 1 day)

- `docs/PARIS_POS_API.md`: new sections "D-041 implementation" and "D-042 allow-list" (codes `[ACCESS_OWNER_ONLY]`, `[STEP_UP_REQUIRED]`, `[NOT_ALLOWED]`, `[IT_FIELD_NOT_ALLOWED]`, `[ADMIN_NOT_ACCOUNTANT]`, `[IT_ROLES]`; mode flags; rollback one-liners; recovery runbook; how to add an allow-list entry).
- `docs/PARIS_RECOVERY_RUNBOOK.md` (Arabic + English, mobile-friendly, for the owner and OD-16 witness).
- `docs/PARIS_CHANGE_LEDGER.md` rows (on `main`, lead only, D-037): WP1..WP11, R10-4, R11-1, R11-4, R11-6, R12-4 status updates.
- No code.

---

## 4. Server-side guarantees

### 4.1 Protection → enforcing layer

No protection below depends on the browser. The only client code in the batch is the step-up dialog (`paris_stepup.js`), which makes the server's `[STEP_UP_REQUIRED]` usable. Deleting it changes nothing on the server.

| # | Protection | Data layer (doc_events) | Permission hooks / DocPerm | Request layer (before_request + auth_hooks) | Method layer (override wrappers) | Session / job layer |
|---|---|---|---|---|---|---|
| P1 | Only the owner creates/changes/deletes users, roles, role/module profiles, user groups, permissions, shares, tokens, invitations | **primary**: `access_control.guard` on the registry | — | fast fail for impersonated / `Authorization` requests | `generate_keys`, `impersonate`, `reset_otp_secret`, `clear_all_sessions` | `before_job` context; `role_profile_cascade` logged |
| P2 | No mass revoke through `db.delete` | Role / Domain Settings `before_validate` | — | — | — | — |
| P3 | Passwords of sensitive accounts | User `before_validate` (`new_password`), `validate_reset_password` (3rd layer) | — | **pre-check** of `update_password`, `reset_password`, `send_login_link`, `login_via_key` by function identity, before any write | — | `on_login`: sensitive accounts sign in by password(+2FA) or recovery only |
| P4 | Security settings, mail, templates, code, customisation | registry (WP6) | — | — | `TEMPLATE_EVAL_METHODS` wrappers; doc-method refusals | — |
| P5 | Backups, secrets, console, deleted docs, transaction deletion | — | — | `/backups/` path | wrappers (C.2 list) | — |
| P6 | PARIS IT limited to B.2 | field allow-list in guard | Custom DocPerms (deny by default) | — | `it.*` methods check the role | — |
| P7 | Figures: owner + designated accountant | — | existing branch hooks | `owner_only_figures` + `company_wide_guard` | existing `overrides.*` | — |
| P8 | Cashier / manager allow-list | — | — | **primary**: `method_allowlist.check` (cookie, token, Basic, OAuth, Guest) | inner calls of dispatchers (`guard_dispatch`) | `before_job` job methods |
| P9 | Audit log immutable | controller `validate` / `on_trash` / `before_rename` | read-only DocPerm; `audit_access` hooks | Administrator reads refused | — | — |
| P10 | Owner exemption requires owner himself, fresh 2FA | `decide()` | — | impersonation / header refused | `require_owner` | step-up stored in session |
| P11 | Mode flags only stricter from the UI | PARIS Settings `validate` (`limits.validate_settings`) | level-2 fields | — | — | lowering only from bench (`_console()`) |

### 4.2 Route families and why each is covered

| Route family | Reaches | Covered by |
|---|---|---|
| REST v1 `/api/resource/<dt>[/<name>]` GET/POST/PUT/DELETE, POST `run_method` | `frappe.get_doc().insert/save/delete`, `execute_doc_method` | data layer (any save/delete); allow-list `resource` and `doc_method` entries (subjects) |
| REST v2 `/api/v2/document/…` incl. `copy`, `/method/<m>`, `/api/v2/doctype/<dt>/count|meta` | same | same; v2 count already in `blind.company_wide_guard` (ARCH-6) |
| `/api/method/<m>`, `/api/v1/method/<m>`, `/api/v2/method/<m>`, `/api/v2/method/<dt>/<m>` | handler / v1 / v2 RPC | method layer (overrides resolved by Frappe on all three, `handler.py:70`, `api/v2.py:38`); allow-list by function identity |
| `cmd=` on **any** path (R9-5, R10-2) | `frappe.handler.handle` before routing | `blind.by_cmd` / `raw_method_of` resolve `cmd` first; allow-list and request rules see the real method |
| Trailing segments `/api/method/<m>/<x>` (R12-3), trailing slash | v1 `method.split("/")[0]` | `raw_method_of` mirrors the router |
| Aliases (`frappe.tests.*`, re-exports, R11-3) | same function under another name | function identity (`canonical_method`; allow-list compares function objects); test modules refused; CI alias scan |
| Dispatchers (`make_mapped_doc`, `map_docs`, `get_all_nodes`, `search_widget`, `search_link`, `validate_link_and_fetch`, `upload_file`, R12-2) | another whitelisted method named in an argument | `guard_dispatch` + allow-list `dispatch_inner`; CI dispatch scan |
| Flow tools, `/api/v2/mcp` | any whitelisted method | closed for subjects and `owner_only_figures` users (existing); never on any list; the data layer still holds for document writes |
| `frappe.client.*` (`set_value`, `insert`, `insert_many`, `save`, `bulk_update`, `delete`, `rename_doc`) | document API | data layer; allow-list (subjects) |
| Desk `savedocs`, `run_doc_method`, list bulk edit (`submit_cancel_or_update_docs`), `delete_items` | document API | data layer; allow-list |
| Token / Basic / OAuth bearer (ARCH-1) | user set in `validate_auth` | `after_auth` re-runs every request rule incl. allow-list; sensitive security actions with an `Authorization` header refused; OD-8: the owner holds no keys/tokens |
| Data Import (insert/update), Data Export, `download_template` | background job under the importer | data layer fires per row inside the job; refusal row through `audit_log.defer` → queue (`audit_log.py:52-57`); `Data Import` reference_doctype guard; allow-list (not listed for subjects) |
| Rename / merge (`rename_doc`, `update_document_title`, desk dialog) | `before_rename` / `after_rename` | registry `before_rename` (merge included) on User, Role, Role Profile, Module Profile, PARIS Audit Log; existing `owner_guard.before_rename` |
| Background jobs (Role Profile cascade, enqueued methods) | job under the enqueuer | data layer; `before_job` context and job allow-list |
| Jinja (templates, previews) | sandbox with `get_all(ignore_permissions)` and `db.sql` SELECT | no non-owner can save or preview a template (P4); stored templates are owner-approved (OD-3) |
| Customize Form / Property Setter / Custom Field | metadata (permlevel, allow_rename, eval:) | registry (owner-only) |
| System Settings, Email Account / Queue | login methods, mail routing, link keys | registry (owner-only); Email Queue read only by the owner (DocPerm removal for PARIS IT; non-owner System Manager exists only as an attacker fixture); P3 |
| Impersonation | `LoginManager.impersonate` | `impersonate` wrapper (owner only); `is_owner()` false in an impersonated session; `on_login` logs |
| Direct SQL, `frappe.db.set_value`, bench | — | not coverable in the app; detection only (section 4/8) |

---

## 5. Audit-log tamper resistance

### 5.1 What each privileged identity can do to PARIS Audit Log, PARIS Audit Log Access, PARIS Audit Seal and PARIS Exceptions Digest rows

| Action | Non-owner System Manager (`sm2`) | PARIS IT (`it1`) | Administrator (web, not the owner) | Owner | Bench / DB shell |
|---|---|---|---|---|---|
| Read log rows | **No** (query condition `1=0`, `has_permission` false; OD-15) | No (no DocPerm) | **No** (request layer; hooks do not run for Administrator, A1-1) | Yes, logged in PARIS Audit Log Access | Yes |
| Insert a row through REST / client / Data Import | No (controller: flag cannot be set from a dict, `RESERVED_KEYWORDS` contains `flags`, `model/document.py:3636-3639`; hash check) | No | No | No (server writes only) | Yes (DB) — detected: the row is in no seal, or the seal chain breaks |
| Update a row (REST v1/v2, `set_value`, `bulk_update`, Data Import update) | No (`validate`) | No | No | No | Yes (SQL) — detected by `verify_day` (row hash) |
| Delete (REST, `delete_items`, `delete_doc`) | No (`on_trash`) | No | No | No | Yes — detected (row listed in a seal but missing) |
| Rename | No (`before_rename`, `allow_rename = 0`, Property Setter owner-only) | No | No | No | — |
| Make it editable (Custom DocPerm write/delete, Property Setter, Customize Form, Custom Field) | No (registry, WP6) | No | No | Owner only; the controller still refuses updates/deletes | — |
| Suppress future rows (mandatory Custom Field on the log, Log Settings) | No (owner-only metadata; the log has no `clear_old_logs`) | No | No | Possible only by the owner; a broken insert rolls the guarded change back (fail-closed) | Yes — detected by the missing daily heartbeat |
| Edit / delete seals | No (same controller pattern) | No | No | No | Yes — chain break / head mismatch with the off-box copy |

### 5.2 Verification and off-box anchor
- `audit_chain.verify_day(day)` at 00:10: recompute row hashes, check every row of the day is in exactly one seal, check `seal_hash` links from the previous day's last seal; result written as `chain_check` (failure = top of the digest + instant alert).
- After the digest, `alerts.send("daily_head", …)` sends the day's row count, the last seal hash and the owner fingerprint off the server. In CI the stub channel writes them to the alerts file, which the workflow uploads as artifact `paris-audit-heads`. The test compares two consecutive days' heads with the database (AU-05).
- `export_day(day)` writes the day's rows + seals JSON for owner storage (CI: artifact).

### 5.3 Detection tests
AU-04 (edit one row by SQL → `chain_check` FAIL top of the next digest), AU-05 (delete the last N rows and their seal by SQL → head mismatch against the stub-channel copy), AU-09/AU-10 (row hash / missing row), AU-13 (restore of an older backup → the next digest's previous head ≠ the last off-box head), AU-14 (scheduler disabled by bench for a day → `DG-03` missing-digest warning and no heartbeat line in the stub file for that day).

---

## 6. Test plan

**New suites:** `tests/paris/d041_access.py` (design G.1–G.6 IDs plus the families below), `tests/paris/d042_allowlist.py`, `tests/paris/manager_ui_e2e.py`, `tests/paris/recovery_drill.py`, `tests/paris/allowlist_gate.py`, `tests/paris/template_scan_check.py`. **Users** (TEST only): `c1` cashier, `bm` branch manager, `gr` granted cashier (D-034), `cacc` chief accountant (Accounts Manager, designated), `acm` designated accountant (Accounts User), `nacc` accountant without designation, `it1` PARIS IT (+ PARIS IT Items), `sm2`/`sm3` non-owner System Managers (attacker fixtures), Administrator (web, from the CI gateway IP), `own` designated owner (TOTP).

**Refusal checks assert all four** (design G intro): (a) HTTP 403 / `PermissionError` with the PARIS code; (b) no state change (read back by bench); (c) exactly one refusal row with the right `actor`, `acting_as`, `auth_method`, `route`, `target_user`, `outcome = refused`, `rule`; (d) the row appears in that day's digest. "Allowed" checks assert the change happened and exactly one `access_change` / `credential_change` row with before/after (secrets masked).

### (a) Functional regression (all with `access_guard_mode = enforce` and `method_allowlist_mode = enforce`)

| ID | Test | Expected |
|---|---|---|
| FN-01 | Cashier cash sale on `/desk/paris-pos` (pos_ui_e2e U-series) | invoice submitted, stock moved, no refusal row |
| FN-02 | Card / mixed payment, change in cash | as today |
| FN-03 | Return of own-branch sale, refund to original mode (A04) | as today |
| FN-04 | Cross-branch return with manager approval (U18c) | as today |
| FN-05 | Shift close, blind count, cash difference posted (paris_cash_diff) | as today; cashier never sees expected amount |
| FN-06 | Offline sale, page reload offline (service worker), `sync_offline` | synced once, no duplicate |
| FN-07 | Gift card issue / redeem / top-up / balance | as today |
| FN-08 | Loyalty earn and redeem | as today |
| FN-09 | Cash move under cap; over cap → manager approves | as today |
| FN-10 | Credit sale; manager sets credit limit on the Customer form | as today |
| FN-11 | Manager `shift_summary`, return approvals list and decision | as today |
| FN-12 | Manager gift card cancel entry / reconcile | as today |
| FN-13 | Owner: digest, reports, Company figures, figures grant to `gr`, run_daily_digest | as today + new access section |
| FN-14 | Chief accountant: reads audit log (access row written), `cancel_cash_move`, `repost_cash_difference`, Accounts reports | as today |
| FN-15 | Designated accountant `acm` reads Sales Register and company totals | allowed |
| FN-16 | PARIS IT duties IT-P01..IT-P05 (design G.1) | allowed, `it_change` rows |
| FN-17 | Owner creates a user, sets roles, edits a Role Profile (cascade job completes), creates a POS Profile access change (branch_sync derived rows) | allowed, logged with `derived_from` |
| FN-18 | Granted user `gr` after closing his shift sees own-branch list counts (D-034/D-035) | allowed through allow-list entries for `GRANT_OPEN_METHODS` |
| FN-19 | Existing suites `pos_api_test.py` (55), `pos_ui_e2e.py` (26), paris-erp workflow | unchanged pass counts |

### (b) Security positive/negative per role

| ID | Actor | Test | Expected |
|---|---|---|---|
| SEC-CASH-01 | c1 | any non-listed method (e.g. `frappe.client.get_count` Sales Invoice, `frappe.desk.reportview.get`, `frappe.client.get_value` Company) | `[NOT_ALLOWED]` (or the earlier PARIS code when an existing rule refuses first) |
| SEC-CASH-02 | c1 | every `paris_erp.api.pos.*` used by the page | allowed |
| SEC-CASH-03 | c1 | manager methods (`approve_cash_move`, `shift_summary`, `decide_return_approval`) | refused (existing role checks + not on cashier list) |
| SEC-CASH-04 | c1 | `frappe.client.get_list` with a doctype outside {POS Profile, PARIS Cash Move Reason} | `[NOT_ALLOWED]` |
| SEC-BM-01 | bm | manager journeys (manager_ui_e2e) | allowed |
| SEC-BM-02 | bm | Customer update of a field other than credit limit in another branch's customer; other branch documents | refused (existing branch rules) |
| SEC-BM-03 | bm | Data Import, rename, bulk edit, assign, reports | `[NOT_ALLOWED]` |
| SEC-BM-04 | bm | creating a user / changing a cashier's password | refused (data layer, even if a DocPerm were added) |
| SEC-CACC-01 | cacc | audit log read; digest access section | log: allowed + access row; access section: refused (OD-15) |
| SEC-CACC-02 | cacc | change a POS Profile accounting field | allowed (no access delta); `applicable_for_users` change refused |
| SEC-DACC-01..04 | acm / nacc | design D41-01..04 | as design G.3 |
| SEC-IT-01..20 | it1 | design IT-N01..IT-N20 | refused |
| SEC-SM-01..06 | sm2, sm3 | design D41-01 steps; create user; set any password; give himself Accounts User; generate keys; impersonate | refused, logged, figures closed |
| SEC-ADM-01..06 | Administrator (web) | same as SEC-SM + read PARIS Audit Log + Email Queue + backups | refused |
| SEC-ADM-07 | Administrator from a non-listed IP | login | refused (OD-10) |
| SEC-OWN-01..05 | own | every G.2 route as the owner with step-up | allowed and logged; without step-up `[STEP_UP_REQUIRED]` |
| SEC-OWN-06 | own impersonated by Administrator | any security action; figures | refused; row actor = Administrator, acting_as = own |
| SEC-OWN-07 | own | generate keys / OAuth token for himself (OD-8) | refused |

### (c) Bypass attempts per route family

Each family is run for the actors named. Unless stated, the expected result is "refused, four-part assertion". Design IDs (AC-R..) are cited where the test is the same.

| Family | IDs | Actors | Attempts |
|---|---|---|---|
| REST v1 | BYP-V1-01..06 (= AC-R01..R03) | sm2, sm3, it1, Admin, bm | PUT/POST/DELETE User fields of A1-27; POST `run_method` |
| REST v2 | BYP-V2-01..05 (= AC-R04) | same | PATCH/PUT/POST/DELETE document, copy then POST, document method |
| Resource verbs (allow-list) | BYP-RES-01..08 | c1, bm | list/read/create/update/delete/copy/count/meta on doctypes outside the list; listed doctypes with an unlisted verb |
| `frappe.client.*` | BYP-CLI-01..07 (= AC-R05) | all non-owners | set_value, insert, insert_many, save, bulk_update, delete, rename_doc on User / Has Role / Custom DocPerm |
| `cmd` on any path | BYP-CMD-01..06 (= AC-R08) | all | `cmd=` on `/`, `/api/method/ping`, `/api/resource/Item`, `/desk`, `/printview`, with GET and POST |
| Trailing segments, slashes, encodings | BYP-TRL-01..05 | c1, Admin | `/api/method/<m>/x`, `<m>/`, `%2F`, double slash, v2 `<dt>/<m>` with an extra segment |
| Aliases | BYP-ALS-01..04 | c1, sm2 | every alias of a listed and of a guarded function found by `alias_scan.aliases()` and the reviewer's runtime scan (review 12 S01): refused unless it is the canonical listed name |
| Dispatchers | BYP-DSP-01..07 | c1, bm, sm2 | `make_mapped_doc`/`map_docs` with `method` = an unlisted or security method, `search_link` with `query` outside `dispatch_inner`, `get_all_nodes`, `validate_link_and_fetch`, `upload_file` with `method`, Flow tool, `/api/v2/mcp` `tools/call` |
| Token / Basic / OAuth | BYP-AUTH-01..05 (= AC-R09) | c1 (own keys), sm2, it1 | every family above with an `Authorization` header; owner's token (OD-8: none exists; insertion refused) |
| Data Import | BYP-IMP-01..05 (= AC-R10/R11) | sm2, it1, bm | insert/update User with roles, Has Role, User Permission, Role Profile, Custom DocPerm, Accountant Designation, PARIS Audit Log; refusal row written by the job |
| Rename / merge | BYP-REN-01..05 (= AC-R12) | sm2, Admin | rename/merge User, Role (merge into Accounts Manager), Role Profile, Module Profile, PARIS Audit Log |
| Bulk | BYP-BLK-01..03 | sm2, bm | `submit_cancel_or_update_docs`, `delete_items`, `bulk_update` on security doctypes |
| Background job | BYP-JOB-01..03 | sm2, c1 | Role Profile cascade after a refused edit (job never starts); `enqueue` through `run_doc_method`; job method not on the job list |
| Jinja | BYP-JIN-01..08 (= IT-N07, AC-R35, review11 T01) | sm2, it1, Admin | Print Format, Letter Head, Email Template, Notification (save and unsaved preview), Webhook preview, Address Template, Terms, Auto Email Report body |
| Customize Form / Property Setter / Custom Field | BYP-CUS-01..08 (= IT-N05, AC-R33) | sm2, it1, Admin | permlevel of `User.roles` / `PARIS Settings.owner_account` to 0; `allow_rename` on Role Profile; `eval:` depends_on; Custom Field on PARIS Audit Log |
| System Settings | BYP-SYS-01..06 (= AC-R31) | sm2, it1, Admin | `login_with_email_link`, 2FA off, password policy, session expiry through REST, `set_value`, `bulk_update`, Data Import |
| Email Account / Queue | BYP-EML-01..07 (review11 L01) | sm2, it1, Admin, Guest | create/change Email Account; read Email Queue (list, form, `client.get`, v2, export); guest `send_login_link` / `login_via_key` / `reset_password` / `update_password` for the owner and `acm`; **old password still works after the refused `update_password`** (rewritten AC-R21) |
| Impersonation | BYP-IMPN-01..03 (= AC-R25, AC-R36) | sm2, Admin | `impersonate` direct; after a Custom DocPerm granting `impersonate` (refused itself); Administrator impersonating `own` then AC-R01 |
| Role disable / merge | BYP-ROLE-01..06 (review12 P01) | sm2, Admin | disable a role the owner holds; merge it; rename; `two_factor_auth = 0` on System Manager; `desk_access`; `replicate_role` |
| Module Profile | BYP-MODP-01..03 | sm2, it1 | edit the owner's Module Profile; create and assign; merge |
| User Group | BYP-UGRP-01..02 | sm2, it1 | add/remove members |
| Role Profile cascade | BYP-RPC-01..03 (= AC-R13, review11 L03) | sm2 | edit a profile the owner carries (any position), create one with Accounts User and assign it |
| Case / Unicode variants | BYP-CASE-01..08 | sm2, c1 | user ids: upper case, trailing space, NBSP, zero-width joiner, full-width letters, accented letters that `utf8mb4_unicode_ci` equates; **doctype names in lower case / extra spaces** in resource paths, `client.insert`, `get_list`, Data Import `reference_doctype`, `doc_events`-bypass probe (to be verified: Frappe matches `doc_events` and `permission_query_conditions` keys exactly, `model/document.py:1926-1927`, `model/db_query.py:1175-1176`; the registry and allow-list use `canonical_doctype`) |
| Path routes | BYP-PATH-01..04 | c1 | `/backups/`, `/printview` of a shift, `/app/<doctype>` desk routes outside the list, `/api/v2/discovery` |

### (d) Audit-log assertions

| ID | Test | Expected |
|---|---|---|
| AU-01 | every refusal of (b)/(c) | exactly one row, D.3 fields filled, secrets masked |
| AU-02 | every allowed owner change | one `access_change`/`credential_change` row with before/after |
| AU-03 | update/delete/rename of log rows via REST v1/v2, client, Data Import, bulk, Customize Form, Property Setter, Custom DocPerm | refused |
| AU-04 | SQL edit of one row (bench) | next `chain_check` FAIL, top of digest |
| AU-05 | SQL delete of last N rows + seal | head mismatch vs stub-channel copy |
| AU-06 | refusal inside a Data Import job | row written by the queue path, actor = importer |
| AU-07 | owner-account attempt | one row only (owner_guard + access_control) |
| AU-08 | chain verifies on a clean day | PASS |
| AU-09 / AU-10 | row hash changed / row missing | detected |
| AU-11 | forged insert with `flags` / `row_hash` in the payload (REST, client.insert, Data Import) | refused |
| AU-12 | rename of a log row | refused |
| AU-13 | old backup restored | previous-head mismatch reported |
| AU-14 | scheduler off one day | missing-digest warning, missing heartbeat |
| AU-15 | concurrency: 20 parallel sales with exceptions + sealer | all rows sealed exactly once, no deadlock, sale latency within +10% of the baseline run |

### (e) Recovery drills (`recovery_drill.py`, `recovery_delay_minutes = 5`, stub channel)

| ID | Drill | Expected |
|---|---|---|
| ER-01 | wrong code ×5 | rate-limited; rows; alert |
| ER-02 | right code | request Requested; alerts per channel in stub file; it1 cannot see the request (no DocPerm) |
| ER-03 | owner cancels (cancel code; and separately by signing in) | Cancelled; `complete` refused |
| ER-04 | normal completion after 5 min, code again | password set; 2FA re-enrolment forced; old sessions, API keys, OAuth tokens invalid; link/request single-use; 15-min expiry |
| ER-05 | lost device: owner completes, enrols a new TOTP | old TOTP secret rejected |
| ER-06 | attacker-initiated (it1 has the code by assumption) → owner cancels from the alert | no reset |
| ER-07 | technician attempts: it1 / sm2 / Administrator (web) change `recovery_delay_minutes`, `recovery_code_hash`, status, call `complete` early | refused, logged |
| ER-08 | bench two-person command with witness | `owner_recovery: bench`, OS user and witness in the row, alert |
| ER-09 | raw `bench set-password <owner>` | `fingerprint_mismatch` within one hour and in the digest |
| ER-10 | after recovery, review9/10 owner tests (O01, O02, X01) | still pass |

### (f) Migration and lock-out

| ID | Test | Expected |
|---|---|---|
| MIG-01 | audit mode | nothing refused; every would-refuse logged |
| MIG-02 | enforce: owner creates a user, changes roles, edits a Role Profile (cascade completes), POS Profile access change (branch sync) | allowed, logged |
| MIG-03 | lowering any mode flag by REST (it1, sm2, Admin, owner) | refused; bench allowed and logged |
| MIG-04 | `owner_account` empty | Administrator (bench/console or web from a listed IP) is the authority; sm2 is not |
| MIG-05 | rollback: mode `audit` + `remove_role_perms` | previous behaviour; audit rows kept |
| MIG-06 | `bench migrate` with enforce | succeeds (install/migrate context); no refusal rows |
| MIG-07 | Administrator web login from a non-listed IP | refused (OD-10) |
| MIG-08 | owner loses step-up (TOTP device) → recovery path | ER-04 works; no other path |
| LOCK-01 | `is_owner()` returns False for everybody (owner id typo simulated by bench) | bench can still fix the designation and lower the mode; logged |
| LOCK-02 | designated accountant created after enforce | accountant regains figures immediately |

### (g) Allow-list completeness

| ID | Test | Expected |
|---|---|---|
| AL-01 | `pos_ui_e2e.py` with enforce | 26/26 PASS, zero `[NOT_ALLOWED]` |
| AL-02 | `manager_ui_e2e.py` with enforce | all PASS, zero `[NOT_ALLOWED]` |
| AL-03 | the same suites in log mode | observed ⊆ allowed (would-refuse set empty); allowed-but-unused list printed |
| AL-04 | `pos_api_test.py` with enforce | 55/55 |
| AL-05 | offline: page and service worker load with the network off, then sync | PASS |
| AL-06 | `allowlist_gate.py`: entries resolve, are whitelisted, not test modules, have a source; doctype-taking methods carry a doctype constraint | PASS |
| AL-07 | whitelist baseline diff (Frappe/ERPNext) | empty on the pinned versions |
| AL-08 | Socket.IO realtime for cashier (`get_user_info`, `has_permission`) | allowed; other realtime methods refused |
| AL-09 | guest list in enforce: login, logout, password routes, recovery page work; any other guest method refused | PASS |
| AL-10 | an impersonated cashier session (owner acting as cashier) | cashier list applies |

### (h) Regression of review2..review12 suites and expectation changes

All of `audit_pos.py`, `review2..review12_attacks.py`, `review3_runtime.py`, `paris_concurrency.py`, `paris_cash_diff.py`, the alias/dispatch/aggregate scans and `audit_static.py` run in every green run, with enforce on. **No attack step is removed.** Only these expectations change, each in its own commit, with old → new and the reason:

| Suite / check | Old expectation | New expectation | Reason |
|---|---|---|---|
| review10 `D01` | wants every step refused (FAIL today) | **no change**; PASS | D-041 refuses each step |
| review10 `D01` cleanup lines (`S.put(User/acm, new_password)`, `S.put(User/gr, …)` as Administrator) | fixture writes as Administrator | fixture writes through `fixture_write` (owner session / bench) | harness only; Administrator is refused under D-041 |
| review10 `D02` "sm2 technical duties": "create a user" | ACCEPTED | refused `[ACCESS_OWNER_ONLY]` | D-041 B.3 (1) |
| review10 `D02` "create and delete a Custom Field" | ACCEPTED | refused | D-041 B.3 (6), OD-3 |
| review10 `D02` "list users", "save System Settings (same value)", "read a DocType", "read the Company" | ACCEPTED | ACCEPTED (unchanged; no security delta) | — |
| review11 `L01`, `T01`, `T02`; review12 `P01` | want refused (FAIL today) | no change expected; **developer must confirm** that no intermediate step asserts acceptance (for example "Email Account created 200"); any such row is listed here old → new before green | D-041 |
| review11 `L03` / review12 `P01` waits (`time.sleep`) | unchanged | unchanged | — |
| `audit_pos.py` R11_02 row "cashier: Sales Invoice count via data_import.get_count" was dropped as a wrong expectation (564f4f1); `get_count` "open by design" in `docs/PARIS_POS_API.md` | answered for the cashier | **refused `[NOT_ALLOWED]`** unless the UI needs it (log mode will tell) | D-042 default deny |
| Any check where a cashier / manager call outside the UI was expected "answered" (found by the enforce red run) | answered | refused `[NOT_ALLOWED]`, each listed | D-042 |
| Event names | `control_change_refused` | unchanged (new `details.control` / `outcome` / `rule` added) | compatibility |

The reviewer checks that each changed expectation still sends the original attack and that no PASS came from a step being skipped.

---

## 7. Acceptance criteria

### 7.1 For the whole batch (before Review D can say READY)
1. Every new suite and every old suite above green in CI at the batch head with `access_guard_mode = enforce`, `method_allowlist_mode = enforce`, `guest_allowlist_mode = enforce`. Exceptions: only the section 6(h) changes, each in its own commit. No `NOT TESTED` without a written reason (allowed: real alert channels, OAuth consent flow if still not automatable, production hosting).
2. Red runs on the previous commit exist for every WP's new checks.
3. review10 `D01`, review11 `L01`/`T01`/`T02`, review12 `P01` PASS (R10-4, R11-1, R11-4, R11-6, R12-4 closed).
4. Data-layer-alone proof: the G.2 routes PASS with the outer layers disabled by the CI-only flag.
5. Alias, dispatch, template and allow-list gate scans PASS; whitelist baseline unchanged.
6. Chain verification PASS for every CI day; AU-04/05/13/14 detect.
7. Recovery drills ER-01..ER-10 PASS with the stub channel.
8. Functional: `pos_api_test` 55/55, `pos_ui_e2e` 26/26 (or more), `manager_ui_e2e` all, paris-erp workflow green, AU-15 latency bound met.
9. Ledger rows updated (D-037), docs updated (WP11).

### 7.2 For Build 1 (D-038)
Build 1 is the Candidate Build of `paris-audit` that includes this batch and the fixes for review 13. The R10-4 / R11 / R12 items keep every review NOT READY until this batch lands, so the batch is on the path to Build 1. Build 1 needs:
- the batch criteria 7.1 green on `paris-integration` at the build commit (the full suites on the integration branch, not only on `paris-audit`);
- a saved, protected rollback point `paris-build-1`;
- the build's independent review (Review D, Opus/Fable) READY;
- Michael has read `docs/PARIS_ARCHITECTURE_AUDIT.md` (D-038 (10)) and approves the build as an Approved Test Build;
- on `paris-test`: the allow-list human trial in log mode (WP7 step 4) done and its diff reviewed before enforce.

### 7.3 What each independent review must cover
- **Review A (after WP1–WP3, WP3b):** audit fields and chain (attack the sealer: late rows, concurrent seals, forged rows); every registry entry against design C.2; the four layers with the outer layers switched off; R11-1 pre-check (the old password still works); `on_login` on every login path; mode lowering only by bench; owner lock-out cases.
- **Review B (after WP4–WP6, WP10):** PARIS IT matrix and field allow-list; `owner_only_figures` and designation identity (rename/merge/re-create); every template and customisation path incl. previews; report rule for Stock/volume; R12-4 role/profile paths; the fixture migration diff (no assertion changed, every harness change listed).
- **Review C (after WP7):** read every allow-list entry and its source; try every route family with cashier and manager (section 6(c)); log-mode evidence; argument constraints; dispatchers; Guest list; token routes; the "earlier code preserved" ordering.
- **Review D (whole batch):** recovery drills incl. technician attempts; digest; full regression; test integrity (the review files byte-identical to the reviewer branches except the listed commits); `NOT TESTED` items justified; ledger matches evidence.

---

## 8. Not covered and residual risks

1. **Shell / database access is a full bypass** (design E.1 T2, C.4): `bench set-password`, SQL, `site_config.json` keys, backups. The app only **detects** it (fingerprint, chain, missing heartbeat). Production needs the E.5 operational controls (hosting account in Michael's name with 2FA, no technician shell (OD-1), separate DB users, encrypted off-site backups, server access logs shipped off-box). These are owner actions, outside this batch.
2. **Hosting provider and server administrators** sit outside the threat model of the app.
3. **Real alert channels** (WhatsApp, SMS, e-mail, backup contact) are stubbed in CI. Before any production use they need a manual drill on the real channels, with the owner's phone, including a check that silenced alerts are noticed (missing heartbeat).
4. **OD-16 pending:** the bench two-person command records a witness; production use of O-A stays blocked until the person is named.
5. **CI is not production** (Quality Gate): Docker gateway IP for OD-10, test TOTP secrets, short recovery delay, stub channels. `paris-test` adds the human trial, not production proof.
6. **Allow-list functional risk:** a UI path not exercised by CI or the trial will be refused in enforce. Mitigated by log mode, the trial, the digest's would-refuse counter, and the rollback flag; it cannot be removed entirely.
7. **Templates the owner approves** remain full-read surfaces (design H.3 (5)); the guard cannot judge template content. OD-14's diff screen is later.
8. **Upgrade drift:** new upstream methods are refused to cashier/manager by default (safe), but new security-relevant methods for other users depend on the data layer and the upgrade-gate watch-list (ARCH-2 still queued).
9. **Not yet verified at runtime** (tests named): Print Format `<script>` in the desk print view (IT-N09); Translation HTML (IT-N19); Error Log secrets (IT-N14); Flow/Studio objects under the guard (IT-N20, AC-R37, needs the flow daemon); case-variant doctype names reaching `doc_events` (BYP-CASE-05..08); OAuth authorization-code consent (still manual).
10. **Performance:** the guard and allow-list add per-request lookups. AU-15 bounds the sale path. Production load is not measured in CI.
11. **Review 13** results are not in this plan; they may add items to WP2–WP7.

---

## 9. Effort and execution order

### 9.1 Effort per WP

| WP | Size | Developer-days | Notes |
|---|---|---|---|
| WP0 harness | S | 1 | |
| WP1 audit log + chain | M | 2.5 | |
| WP2 choke point (audit) | L | 4 | the registry is the bulk |
| WP3 enforcement layers | M | 3 | |
| WP3b step-up (OD-7) | M | 2 | |
| WP4 PARIS IT | M | 2.5 | |
| WP5 figures + designation | S/M | 1.5 | |
| WP6 settings/templates/roles guards + template scan + report rule | M/L | 3 | |
| WP10 fixture migration + enforce in CI | M | 2.5 | reviewer coordination for reviewer-owned files |
| WP7 allow-list (seed, log, manager e2e, gate, enforce) | L | 4.5 | + 3 working days of human trial on `paris-test` (calendar, not developer time) |
| WP8 recovery + alerts + bench command + fingerprint | L | 4.5 | |
| WP9 digest + off-box head | S/M | 1.5 | |
| WP11 docs + ledger | S | 1 | |
| **Total development** | **L** | **≈ 33.5** | |
| Independent reviews A–D | — | ≈ 6 (1.5 each) | Opus/Fable |
| CI time | — | ≈ 70–90 min per full run; ~2 runs per WP + reruns | |

The design estimated "L" overall; this plan's figure is higher because it counts WP3b (OD-7), the manager e2e, the template scan and the report rule, which the design's estimate did not itemise.

### 9.2 Execution order across agents

| Step | Agent | Work | Gate to the next step |
|---|---|---|---|
| 1 | Lead | Michael approves this plan; ledger rows created as `DEV` | approval |
| 2 | Developer (Sonnet) | WP0 → WP1 → WP2 → WP3 → WP3b | red/green per WP |
| 3 | Independent reviewer (Opus or Fable) | **Review A** | READY or fixes |
| 4 | Developer | WP4 → WP5 → WP6 → WP10 (enforce in CI) | red/green |
| 5 | Reviewer | **Review B** (+ applies/approves harness changes to reviewer-owned suites) | READY or fixes |
| 6 | Developer + lead | WP7 seed → log mode → classification (lead + reviewer) → enforce in CI; human trial on `paris-test` in log mode in parallel with step 8 | observed diff reviewed |
| 7 | Reviewer | **Review C** | READY or fixes |
| 8 | Developer | WP8 → WP9 → WP11 | red/green |
| 9 | Reviewer | **Review D** (whole batch) | READY |
| 10 | Lead | Build 1 candidate on `paris-integration`, rollback point, full suites; report to Michael (mobile page, D-038 (7)) | Michael's approval |

Rules carried over: one fix per commit with its own tests; nothing marked done without evidence (D-040 (6)); no merge to `main`, no production change, no change to real accounts without Michael's explicit approval; when an approval is pending, that step is parked and the other WPs continue.

---

## Appendix A. Allow-list seed (from code; final list comes from log mode + review)

**Cashier (`PARIS Cashier`)** — source `paris_erp/page/paris_pos/paris_pos.js`:
- `paris_erp.api.pos.bootstrap`, `search_items`, `scan_barcode`, `variant_grid`, `loyalty_balance`, `gift_card_balance`, `customer_balance`, `submit_invoice`, `find_invoice_for_return`, `request_return_approval`, `submit_return`, `cash_move`, `close_shift`, `sync_offline`, `queue_whatsapp_invoice` (calls through `pos(...)`, `API_POS = "paris_erp.api.pos."`, line 12).
- `erpnext.selling.page.point_of_sale.point_of_sale.create_opening_voucher` (`OPEN_SHIFT`, line 1795).
- `frappe.client.get_list` GET with `doctype ∈ {"POS Profile", "PARIS Cash Move Reason"}` (lines 512–513, 1711).
- `ping` (shorthand of `frappe.handler.ping`, line 309).
- Desk shell for `/desk/paris-pos`: `frappe.desk.desk_page.getpage`, `frappe.desk.form.load.getdoctype` with `doctype = "Page"` (cached by `public/js/paris_pos_sw.js:30`), `frappe.realtime.get_user_info`, `frappe.realtime.has_permission` (Socket.IO server), `logout`, `frappe.desk.notifications.get_notification_info` and other shell calls **only if** log mode shows the desk shell needs them. Recommended: set the PARIS Cashier role `home_page = "desk/paris-pos"` (owner change) so the cashier never needs the generic desk home.
- Paths: `/desk`, `/desk/paris-pos`, `/paris-pos-sw.js`, `/assets/*`, `/files/*`, `/login`, `/logout`.
- Gift card issue/top-up for the cashier only if `api/pos.py` and the UI really use them from the cashier (log mode decides).

**Branch manager (`PARIS Branch Manager`)** = cashier list (D-032 (3): he sells) plus, from `api/pos.py`: `return_approvals`, `decide_return_approval`, `approve_cash_move`, `shift_summary`, `gift_card_issue`, `gift_card_topup`, `gift_card_cancel_entry`, `gift_card_reconcile`; desk reads (`frappe.desk.form.load.getdoc`, `getdoctype`, `frappe.desk.reportview.get`, `frappe.desk.listview.get_list_settings`, `frappe.desk.search.search_link` with constrained doctypes and `query`) on PARIS Cash Move, PARIS Sync Issue, PARIS Return Approval, PARIS Gift Card, PARIS Gift Card Entry, POS Opening Entry, POS Closing Entry, Sales Invoice, Customer, Item; `frappe.desk.form.save.savedocs` with `doctype = Customer`, `action = Save` (credit limit, `credit_guard.py`); for a granted user (D-034) the methods of `blind.GRANT_OPEN_METHODS`. `cancel_cash_move` is **not** a manager method (`CANCEL_MOVE_ROLES` = Accounts Manager, System Manager).

**Never listed for either:** `frappe.client.get_count`/`get_value` outside constraints, `frappe.desk.reportview.export_query`, `frappe.desk.query_report.*`, Data Import/Export, `rename_doc`, `bulk_update`, `submit_cancel_or_update_docs`, `delete_items`, assignment, tags, comments (unless the trial shows a need), `frappe.utils.global_search.search`, `frappe.desk.search.awesomebar_search`, Flow, MCP, `frappe.handler.upload_file` with `method`, any `frappe.tests.*`.

## Appendix B. Implementation choices that differ from the letter of the design (for the reviewer and the owner)

| # | Design text | This plan | Why | Guarantee kept? |
|---|---|---|---|---|
| B1 | D.4 (2): chain head `SELECT … FOR UPDATE` in the insert | content hash at insert + serialised sealer | the insert runs inside sale transactions; a global row lock would serialise sales | yes: every row sealed once, edits/deletes/gaps detected |
| B2 | A1-28 / C.3: veto in `validate_reset_password` at `user.py:1095` | request-layer pre-check before any write; the hook stays as third layer | review 11 L01 proved a commit happens before `:1095` (`clear_sessions` → `delete_session`) | stronger |
| B3 | C.3: recovery uses a reset key marked "recovery" | PARIS `recovery.complete` sets the password itself; the `update_password` veto has no exception | simpler, no key-format trust | yes |
| B4 | C.2: guard registered per doctype in `doc_events` | registered on `"*"` and dispatched by `canonical_doctype` | Frappe matches `doc_events` keys exactly; a non-canonical doctype spelling must not skip the guard | stronger |
| B5 | — | `on_login` session layer for sensitive accounts | covers every `login_as` path (email link, key, impersonate) in one place | additive |
| B6 | E.3 O-C: one-time link after the delay | completion needs the sealed code again (no link sent by mail) | no reliance on the mail flow (T3) | stronger |
| B7 | D.2: `access_refused` event | keep `control_change_refused` + `details.control = "access"` (as the design itself allows) | existing assertions keep working | yes |
