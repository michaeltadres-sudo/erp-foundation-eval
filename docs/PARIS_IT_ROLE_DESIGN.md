# PARIS ERP: the PARIS IT role, owner-only access control, access audit log and emergency owner recovery (D-041)

**Status: DESIGN ONLY.** This document is not approved for implementation. No code, branch, CI run, setting or data was changed to write it.
**Closes (by design):** R10-4 / review 10 finding D01. **Owner decision:** D-041 (30 Nov 2026 02:46).
**Sources read (read-only):**
- PARIS app: `michaeltadres-sudo/erp-foundation-eval`, branch `paris-audit` @ `df51ce18b6311853b2b64bac399c98e9a179c856` (`apps/paris_erp/paris_erp/...`).
- `origin/main`: `docs/PARIS_MASTER_PLAN.md` (D-030..D-041), `docs/PARIS_CHANGE_LEDGER.md`, `docs/PARIS_ARCHITECTURE_AUDIT.md`.
- `origin/paris-review10`: `docs/REVIEW10_FINDINGS.md` (D01) and `tests/paris/review10_attacks.py`.
- Upstream Frappe v16.60.2 (`/home/claude/src-ref/frappe`, tag `v16.60.2`) and ERPNext v16.60.0 (`/home/claude/arch-audit/upstream/erpnext`, `__version__ = "16.60.0"`).

File references have the form `path:line`. Frappe paths are relative to `frappe/` (the Python package), ERPNext paths to `erpnext/`, PARIS paths to `apps/paris_erp/paris_erp/`. Every Frappe or ERPNext claim below comes from reading that file at the pinned version. Where a claim still needs a runtime test, the document says so and names the test in section G.

---

## 0. Owner summary (Arabic)

**ملخص للمالك:**
1. في Frappe، لا يمرّ حساب **Administrator** بأي فحص صلاحيات (`permissions.py:108`، `__init__.py:561`). وحساب **System Manager** يفتح عشرات الطرق "الإدارية" الثابتة في الكود. ومن أخطرها: تنفيذ كود على الخادم، وقراءة أي جدول عبر قوالب الطباعة (Jinja)، وتنزيل النسخ الاحتياطية ومفتاح تشفيرها، وتعديل الصلاحيات نفسها. لذلك **لا يمكن** إعطاء الفنّي "جزءًا آمنًا" من System Manager. الحل دور جديد اسمه **PARIS IT** تُعطى له صلاحيات محددة جدول بجدول، ولا يملك System Manager أبدًا.
2. معظم "إعدادات النظام" في Frappe تساوي فعليًا تجاوزًا كاملًا للحماية، مثل: Customize Form وCustom Field وClient Script وServer Script وقوالب الطباعة وإعدادات البريد والموقع. لذلك يبقى للفنّي فعليًا: **قراءة سجلات الأخطاء والمهام المجدولة، وإعدادات الطابعات والطباعة، والحقول التقنية في ملف نقطة البيع (POS Profile)، وصيانة الأصناف إذا وافقتم**. أما القوالب والتعديلات الأخرى فيصمّمها الفنّي على نسخة الاختبار، وأنت تعتمدها قبل نقلها.
3. **الإصلاح من الجذر:** نقطة تحكم واحدة على مستوى المستند (doc_events) لكل الجداول الحساسة: المستخدم، والأدوار، وملفات الأدوار، والصلاحيات، وكلمات السر، والمفاتيح، والانتحال، وغيرها. هذه النقطة تعمل مهما كان الطريق (REST v1/v2، أو client، أو cmd، أو Data Import، أو مهمة في الخلفية). القاعدة: **حسابك المالك وحده** يغيّر الصلاحيات أو كلمات سر الآخرين أو مفاتيحهم، أو ينشئ المستخدمين. حتى Administrator وأي System Manager آخر يُرفضون، وتُسجَّل المحاولة باسم الفاعل الحقيقي.
4. تصحيح ثغرة D01: لن يُعفى بعد الآن من إخفاء الأرقام "مديرُ نظام يحمل دورًا محاسبيًا". المُعفى هو المحاسب الذي **عيّنتَه أنت بالاسم**، بشرط ألّا يحمل أي دور إداري أو دور PARIS IT.
5. **الحدّ الصريح:** من يملك دخولًا إلى الخادم (shell) أو إلى قاعدة البيانات يستطيع تجاوز أي حماية داخل البرنامج. الحماية هنا تشغيلية: حساب الاستضافة باسمك، ولا shell للفنّي، ونسخ احتياطية مشفرة خارج الخادم، وسجلات وصول الخادم، وتنبيهات تصل إلى هاتفك.
6. **الاسترجاع الطارئ:** نوصي بـ (أ) جهازَي مصادقة ثنائية، وكلمة سر Administrator وكود استرجاع في ظرف مختوم عندك، و(ب) استرجاع داخل البرنامج بكود مختوم مع **تأخير 48 ساعة وتنبيه فوري لهاتفك** يمكنك إلغاؤه، و(ج) الملاذ الأخير عبر لوحة الاستضافة بحضور شخصين (أنت وشخص تثق به، وليس الفنّي).
7. القرارات المطلوبة منك مرقّمة في القسم H.

---

## 1. Executive summary (English)

- Frappe hard-codes two super-identities. **Administrator** passes every permission check (`permissions.py:108-110`, `:306-308`, `__init__.py:561-562`) and holds every role (`permissions.py:557-558`). **System Manager** unlocks 80+ `frappe.only_for("System Manager")` gates and the default DocPerms on every core doctype, including code execution, raw SELECT access, backup and encryption-key download, and the permission tables themselves. **No subset of System Manager is safe to give the technician.** So PARIS IT is a separate role built up from nothing.
- Many "technical settings" in Frappe can be used to escalate privileges. The worst are Custom Field and Property Setter `eval:` expressions and Client Script (JS in the owner's browser), Print Format, Letter Head, Notification and Email Template (Jinja templates with `frappe.get_all(ignore_permissions)` and `frappe.db.sql` SELECT), Scheduled Job Type `method` (calls any Python function as the scheduler), Email Account (reroutes reset-password e-mails) and Website Settings `head_html` (same-origin JS). Section A classifies about 60 surfaces. **What PARIS IT can safely hold is narrow**: read-only diagnostics, printer and print settings, technical POS Profile fields, optional item master data, and read-only views of users and integrations. Everything else stays with the owner. Templates are designed on the test site and imported only after the owner approves them.
- The D01 root cause is not "a missing route". **Any user-admin identity other than the owner can change who holds which role, password, key or session.** The fix is one choke point: `paris_erp.access_control.guard`. It is registered as `doc_events` on every *security doctype* (User, Has Role, Role, Role Profile, Module Profile, User Permission, Custom DocPerm, DocShare, OAuth tokens, User Invitation, Domain Settings, System Settings security fields and the other doctypes in section C.2). Doc events run for every route that saves a document and for every user, Administrator included. Small method-level overrides cover the few Frappe functions that act without saving a security document (impersonate, reset_otp_secret, the password-reset key, get_password, the backup key). The rule: only the **designated owner account**, signed in as himself (not impersonated, not by token), creates users, changes roles or permissions, or changes another user's password, keys, 2FA or sessions. A bench console run is allowed and logged. Derived system flows run under an explicit, logged context.
- `blind.owner_only_figures()` is redesigned. The "System Manager + accounting role is exempt" rule (`blind.py:136-139`) is replaced: the exemption belongs to an **accountant the owner designated by name**, bound to the user id and creation time, who holds no admin role (System Manager, PARIS IT, Script Manager, Workspace Manager, Website Manager).
- Every attempt (allowed or refused) is written to **PARIS Audit Log**, which already refuses update and delete. The design adds actor, acting-as, auth method, route, target, before/after with secrets masked, and outcome, plus a hash chain whose daily head is sent off the server. The daily digest gets an "Access and security" section.
- **Limit:** whoever has a shell on the server or credentials for the database can bypass every app-level control, for example with `bench set-password` (`commands/site.py:1085`), which logs nothing in PARIS. Operational controls cover that limit (section E.5).
- Emergency recovery (recommended): two TOTP devices, sealed Administrator password and sealed recovery code; an in-app recovery with the sealed code, a 48-hour delay, instant phone, WhatsApp and e-mail alerts, cancellable by the owner; and, as the last resort, a two-person bench procedure from the owner's hosting account. It can be drilled in the test environment.
- Effort: **L** overall (guard M, PARIS IT role S/M, audit/digest M, recovery M/L, tests L). The main risks are locking the owner out (mitigated by the audit-only phase and the bench path), refusing legitimate flows (Role Profile cascade, branch sync, migrate), and upgrade drift (the Upgrade Gate must watch the new method list).

---

## A. How Frappe 16 treats Administrator and System Manager, and what can be granted without them

### A.1 Hard-coded super-identities

| # | Mechanism | Reference | Effect |
|---|---|---|---|
| A1-1 | `has_permission()` returns True for Administrator before any hook | `permissions.py:108-110` | `has_permission` controller hooks (`permissions.py:483-500`, "controllers can only deny") **never run for Administrator**. App-level denials must therefore live in `doc_events`, not in `has_permission` hooks. |
| A1-2 | `get_role_permissions()` gives Administrator every right | `permissions.py:306-308` (`allow_everything`) | Lists, reports and exports are unfiltered |
| A1-3 | `get_roles("Administrator")` returns **every Role in the table** | `permissions.py:557-558` | `"System Manager" in frappe.get_roles()` is always true for Administrator, so every role gate is passed too |
| A1-4 | Roles are cached per user in Redis | `permissions.py:576` (`frappe.cache.hget("roles", user, get)`) | A guard must read the *target's* roles from the database or the document, not from this cache |
| A1-5 | `frappe.only_for()` returns immediately for Administrator | `__init__.py:554-562` | Every `only_for` in the tables below is also open to Administrator |
| A1-6 | User `has_permission` hook: only Administrator reads or edits Administrator/Guest | `core/doctype/user/user.py:1467-1471`, registered `hooks.py:175-179` | The only protection of the Administrator record is "Administrator only" |
| A1-7 | User list query hides the standard users from non-Administrators | `core/doctype/user/user.py:1458-1464` | — |
| A1-8 | Login as Administrator e-mails the System Managers | `core/doctype/user/user.py:1474`, `hooks.py:119-121` (`on_session_creation`) | Useful detection signal; it depends on an outgoing e-mail account |
| A1-9 | `can_import` / `can_export`: System Manager passes for **every** doctype | `permissions.py:654-670` | Data Import and export are open for every doctype without a DocPerm |
| A1-10 | `check_app_permission`: System Manager sees every app | `permissions.py:968-972`, `apps.py:45` | Desk app switcher |
| A1-11 | Number Cards and Dashboards: System Manager sees all | `desk/doctype/number_card/number_card.py:88`, `desk/doctype/dashboard/dashboard.py:116,138` | Aggregate surfaces (D-036 already wraps the get_result methods) |
| A1-12 | System Settings form loads for System Manager only | `core/doctype/system_settings/system_settings.py:266` (`load`) | **A DocPerm on System Settings alone is not enough**; the desk form cannot be opened without System Manager |
| A1-13 | 2FA reset of *another* user: System Manager | `twofactor.py:429-432` | Takeover of a 2FA-protected account (owner_guard refuses it for the owner only, `owner_guard.py:35`) |
| A1-14 | `frappe.client.get_password`: System Manager reads any decrypted Password field | `client.py:355-363` | E-mail account passwords, integration secrets, API secrets |
| A1-15 | API key generation for **any** user: System Manager | `core/doctype/user/user.py:1616-1633` | Token login as that user, which skips 2FA (it is the ARCH-1 audit finding) |
| A1-16 | Impersonation needs the custom permission type `impersonate` on User | `core/doctype/user/user.py:1650-1686`; ptype record `core/permission_type/user_impersonate/user_impersonate.json`; ptype map `permissions.py:181`, `core/doctype/permission_type/permission_type.py:153-163` | `user.json` grants `impersonate` to nobody, so by default only Administrator impersonates (A1-1). **But a System Manager can grant `impersonate` to any role through a Custom DocPerm** (Role Permission Manager). The real gate is the permission tables. `auth.py:361-366` logs in as the target and marks the session `impersonated_by`. |
| A1-17 | Backups: download `/backups/*` for System Manager or Administrator | `utils/response.py:275-292`; backups page roles `desk/page/backups/backups.json` (System Manager); `utils/backups.py:545-554` (`fetch_latest_backups`), **`utils/backups.py:690-693` (`get_backup_encryption_key`, whitelisted)** | A backup is the whole database (including `__Auth` hashes and encrypted secrets); the key decrypts encrypted backups |
| A1-18 | System Console: System Manager / Administrator | `desk/doctype/system_console/system_console.py:28-50` | Python runs through `safe_exec`, which needs `server_script_enabled` (`utils/safe_exec.py:86-88,103-107`). **SQL mode runs `read_sql` without that switch** (`system_console.py:35-38`): SELECT on any table except `__Auth` (`utils/safe_exec.py:830-858`) |
| A1-19 | Server Script: role Script Manager **and** `server_script_enabled` in `common_site_config.json` | `core/doctype/server_script/server_script.py:88-89`; `utils/safe_exec.py:48,86-88` | Disabled at site level, so the switch lives in a server file only the server owner controls |
| A1-20 | Query and Script Reports (non-Report-Builder): Script Manager | `core/doctype/report/report.py:72-75`; query run `report.py:180-185` (`check_safe_sql_query`) | Raw SELECT of any non-`__Auth` table |
| A1-21 | Scheduled Job Type: `execute_event` / `skip_next_execution` are System Manager; the stored `method` is called with **`frappe.get_attr(self.method)()`** | `core/doctype/scheduled_job_type/scheduled_job_type.py:146-165,197-210` | Write access to the doctype = call any importable function from the scheduler |
| A1-22 | Role Permission Manager page: every method System Manager | `core/page/permission_manager/permission_manager.py:29-193`; it writes through `permissions.py:674-699` (`update_permission_property` → `custom_docperm.py:44-47` `save`), `:708-746` (`add_permission` insert), `:756-762` (`reset_perms` delete_doc) | Custom DocPerm is saved as a document, so **doc_events see these changes** |
| A1-23 | User Permission tools: System Manager | `core/doctype/user_permission/user_permission.py:201-292` | `add_user_permissions` inserts and `clear_user_permissions` deletes documents (doc_events see them) |
| A1-24 | Role: `disable_role()` **deletes every Has Role row with `frappe.db.delete`** | `core/doctype/role/role.py:45-49,63-65`; `replicate_role` System Manager `role.py:90-92` | A mass revoke that skips User hooks. It runs inside Role `validate`, so a Role `before_validate` guard must catch it |
| A1-25 | Domain Settings: deactivating a domain deletes Has Role rows with `frappe.db.delete` | `core/doctype/domain_settings/domain_settings.py:49` | Second mass revoke path |
| A1-26 | Role Profile / Module Profile: saving re-saves every user in a background job | `core/doctype/role_profile/role_profile.py:28-42`, `core/doctype/module_profile/module_profile.py:38-50` | The cascade runs in a job under the editor's user id (`utils/background_jobs.py:251-252`). PARIS already checks it at the profile save (`roles.py:134-180`, `owner_guard.py:159-166`) |
| A1-27 | User field levels | `core/doctype/user/user.json`: level 1 = `roles`, `role_profiles`, `role_profile_name`, `block_modules`, `user_type`, `login_after/before`, `restrict_ip`, `api_key`, `api_secret`, `reset_password_key`, `last_reset_password_key_generated_on`, `user_emails`, `third_party_authentication` (System Manager level 1 read/write). **`new_password` and `enabled` are level 0.** `module_profile` is also level 0 (only `block_modules` is level 1). | Anyone with write on a User at level 0 sets its password. Every user is given write+share on **their own** User through `share_with_self` (`user.py:475-481`), so a user can share their own User document, with write, to somebody else (test AC-R27) |
| A1-28 | Password reset by key: `update_password` finds the user by `sha256(key)` and logs in | `core/doctype/user/user.py:1061-1115` (`_get_user_for_update_password` `:1186-1212`); the hookable `validate_reset_password()` is called at `:1095` **after** the new hash is written (same transaction) and before login | R9-2/R10-1: anyone who can write `reset_password_key` owns the account. `validate_reset_password` is a `@Document.hook` (`user.py:515-517`, composer `model/document.py:1886-1926`), so a PARIS `doc_events["User"]["validate_reset_password"]` handler can veto **every** key-based reset (and the guest `reset_password`, `user.py:1327-1355`, which calls it at `:1337`) |
| A1-29 | Other reset-link creators | `auth.py:166-168` (expired password), `core/doctype/user/user.py:560` (welcome mail), `core/api/user_invitation.py:168` (invitation accept) | They call `_reset_password` (`user.py:519-537`), which writes the key with `db_set` (no validate). Only the welcome mail and the invitation can be started by another person. Both need a new user, which is owner-only in this design |
| A1-30 | `change_password(user, new_password)`: User write permission only | `core/doctype/user/user.py:1357-1364` | Saves the User, so doc_events see it |
| A1-31 | Password e-mail rate limit is 1000/h for System Manager | `utils/password.py:251-255` | — |
| A1-32 | File: Administrator bypasses attachment checks; public upload may be System Manager-only | `core/doctype/file/file.py:220-227,266` | — |
| A1-33 | `frappe.desk.form.utils` attachment removal for non-owners: System Manager | `desk/form/utils.py:74` | — |
| A1-34 | v16 Flow / automation engine / Studio | `flow/permissions.py:35-110` (System Manager sees all agents/skills/sessions), `automation_engine/actions/core.py:458-467` (script steps: System Manager), `studio/` | New surfaces that run code or tools. Owner-only or disabled |
| A1-35 | Customize Form refuses **core doctypes** | `custom/doctype/customize_form/customize_form.py:125-136`; list `model/__init__.py:105-124` (User, Role, Has Role, DocType, DocPerm, Print Format, Report, Custom Field, Property Setter, Client Script...) | But the **Property Setter / Custom Field doctypes themselves have no core-doctype check** (`custom/doctype/property_setter/property_setter.py:39-47`) |
| A1-36 | Client-side `eval:` expressions run through `new Function` | `public/js/frappe/utils/utils.js:1186-1200` | `depends_on`, `mandatory_depends_on` and `read_only_depends_on` in Custom Field or Property Setter = JS in the browser of whoever opens the form, including the owner |
| A1-37 | Jinja: sandboxed, **but** its globals include `frappe.get_all` with `ignore_permissions=True`, `frappe.db.get_value`, `frappe.db.sql` (SELECT only, no `__Auth`) | `utils/jinja.py:9-30,52-58`; `utils/safe_exec.py:306-311` (`safe_get_all` forces `ignore_permissions`), `:351-358`, `:578-590`, `:830-858`; render switch `utils/safe_exec.py:51,91-92` (default `disable_render_safe_exec=1` = full globals; the "restricted" set `:503-560` **still contains `get_all`/`get_list`**) | Any template a person can save and render (Print Format, Letter Head content, Notification, Email Template, Address Template, Terms and Conditions, Web Page, Auto Email Report body) can **read any table**: GL, invoices, Company history, PARIS Audit Log, and **`tabEmail Queue`**, which holds reset-password and login links in clear text |
| A1-38 | Letter Head carries `header_script` / `footer_script` | `www/printview.py:590-611` | JS in every print view (same origin as the desk) |
| A1-39 | Workspace public pages: Workspace Manager; Custom HTML Block has a `script` field (Desk User may create private ones) | `desk/doctype/workspace/workspace.py:99,1002`; `desk/doctype/custom_html_block/custom_html_block.json` (`script`, `private`) | Public block = JS for every desk user |
| A1-40 | Website (same origin as the desk): Website Settings `head_html`, Web Page `javascript`, Website Theme `js`, Website Script, Web Form client script | `website/doctype/website_settings/website_settings.json:260`, `website/doctype/web_page/web_page.json:159`, `website/doctype/website_theme/website_theme.json:81`; roles: Website Manager (`website_settings.json`, `web_page.json`, `website_script.json`, `web_form.json` permissions) | Website Manager = JS that runs with the owner's cookie when he visits any site page |
| A1-41 | Version rows record `impersonated_by` | `core/doctype/version/version.py:41-42` | Useful evidence; System Manager reads Version (the D03 finding) |
| A1-42 | Permission Log records **successful** permission changes (User roles, Role Profile, Custom DocPerm, User Permission, Module Profile, Report/Page roles, Custom Field, Property Setter) | `core/doctype/permission_log/permission_log.py:34-72`; callers via `get_permission_log_options` (e.g. `user.py:985-986`, `role_profile.py:44`, `custom_docperm.py:40`) | Second, independent trail of successes (not refusals); `owner` = session user (the impersonated account, not the real actor) |
| A1-43 | ERPNext System Manager-only actions | `setup/doctype/company/company.py:1206-1209` (`create_transaction_deletion_request`: **deletes all transactions of a company**), `setup/doctype/transaction_deletion_record/transaction_deletion_record.py:73,87,165,473,1233`, `setup/demo.py:15` (`clear_demo_data`), `utilities/bulk_transaction.py:77`, `accounts/doctype/cheque_print_template/cheque_print_template.py:54,221` | Owner-only |
| A1-44 | ERPNext default DocPerms give System Manager write on Company, POS Opening/Closing Entry, POS Settings, Selling Settings, Global Defaults, Loyalty Program, Pricing Rule, Terms and Conditions; **no** Sales Invoice, GL Entry, Account, Payment Entry or Journal Entry permission | `setup/doctype/company/company.json`, `accounts/doctype/pos_opening_entry/pos_opening_entry.json`, `.../pos_closing_entry.json`, `.../pos_settings.json`, `selling/doctype/selling_settings/selling_settings.json`, `setup/doctype/global_defaults/global_defaults.json`, `accounts/doctype/pricing_rule/pricing_rule.json`, `accounts/doctype/sales_invoice/sales_invoice.json`, `accounts/doctype/gl_entry/gl_entry.json` | This explains D01: a System Manager cannot read the books **until he gives himself Accounts User**, which Frappe lets him do |

### A.2 Request path facts the guard depends on

- `before_request` runs inside `init_request` (`app.py:219-220`), **before** `validate_auth()` (`app.py:116`). Token, Basic and OAuth users are set only in `validate_auth` (`auth.py:634-657`), and `auth_hooks` run after them (`auth.py:755-757`). PARIS already re-runs its rules there (`blind.py:512-521`, ARCH-1).
- The legacy `cmd=` RPC is handled after `validate_auth` (`app.py:121-127`); `override_whitelisted_methods` is resolved in `handler.execute_cmd` (`handler.py:70`) and in v2 RPC (`api/v2.py:38`), using the **last** override (`__init__.py:1581-1584`). So a method override applies to `/api/method`, `/api/v2/method`, `/api/v2/method/<doctype>/<method>` and `cmd=`. It does **not** apply to document methods (`run_doc_method`, v1 `POST /api/resource/<dt>/<name>`, v2 `execute_doc_method`) or to direct Python calls.
- `doc_events` fire on every `Document.insert/save/submit/cancel/delete/rename`, whatever the route, whatever the user, and also with `ignore_permissions=True`. They do **not** fire on `frappe.db.set_value`, `db_set`, `frappe.db.delete` or raw SQL. The guard therefore covers documents, and section C.4 lists the direct-database paths in Frappe that touch security data.

### A.3 Technician duties: can each be granted without System Manager?

Legend: **G** = grantable by DocPerm without System Manager; **H** = blocked by a hard-coded System Manager check (cannot be granted, only replaced by a PARIS method); **X** = grantable but equivalent to a full bypass or a data read (must not be granted).

| Duty | Frappe/ERPNext object | Grantable? | By what | Risk if granted | Decision for PARIS IT |
|---|---|---|---|---|---|
| Read error logs | Error Log | G (`core/doctype/error_log/error_log.json`: System Manager only by default) | Custom DocPerm PARIS IT read/report | Tracebacks may hold form data (passwords typed, reset keys, amounts). `clear_error_logs` stays System Manager (`error_log.py:52`) | **Read only**, plus test IT-N14 (no secret text in Error Log after failing password/reset calls). Open decision OD-11 |
| Scheduler health | Scheduled Job Log (read), Scheduled Job Type (read) | G | DocPerm read | Write on Scheduled Job Type = call any function (A1-21) | **Read only**; `execute_event` stays owner (H anyway) |
| Background job queue | RQ Job, RQ Worker | **H** (`core/doctype/rq_job/rq_job.py:29-32`, `:278`) | — | Job arguments can carry document data | Not granted. Alternative: PARIS method `paris_erp.it.health()` (counts per queue/status, failed job method names and exception class, no arguments) |
| System health | System Health Report | **H** (`desk/doctype/system_health_report/system_health_report.py:138,372`) | — | — | Same PARIS `health()` method |
| E-mail delivery problems | Email Queue | G (read) | — | **Body holds reset-password and login links and e-mail OTPs** (A1-28/37) = account takeover | **Not granted.** Alternative: `paris_erp.it.email_status()` (status counts, last error text, recipient masked, no body) |
| E-mail settings | Email Account, Email Domain | G (`email/doctype/email_account/email_account.json`: System Manager) | DocPerm write | Change the SMTP server, reroute every reset-password/notification mail to his server, then take over any account whose reset goes by e-mail; read inbound mail | **Read only** by default; write = open decision OD-2 (safe only with OD-12: no e-mail reset for sensitive accounts) |
| System settings (time zone, date format, session expiry, 2FA, password policy, login methods) | System Settings | **H** for the desk form (`system_settings.py:266`); G by REST with a DocPerm | — | Security fields (2FA on/off, `bypass_2fa_for_retricted_ip_users`, `two_factor_method`, `disable_user_pass_login`, `login_with_email_link`, `reset_password_link_expiry_duration`, `password_reset_limit`, `logout_on_password_reset`, `enable_password_policy`; `system_settings.json:289-569`) = weaken every account | **Owner only.** Non-security fields (date/number format, time zone) via a PARIS method with a field allow-list and logging, if needed |
| Print settings | Print Settings (single) | G (`printing/doctype/print_settings/print_settings.json`: System Manager); `follow_print_settings_pdf_generator` is H (`print_settings.py:92`) | DocPerm read/write | Low (draft/cancelled print, PDF options) | **Read/write**, logged |
| Network printers / raw printing | Network Printer Settings | G | DocPerm read/write/create/delete | Low | **Granted** |
| Print headings | Print Heading | G | DocPerm | None (plain text) | **Granted** |
| Receipt / invoice layout | Print Format | G (System Manager; Desk User select) | — | **Jinja = read every table (A1-37); HTML/JS rendered in the desk print view = JS in the owner's browser** (to be confirmed by test IT-N09) | **Read/print/select only.** Design on `paris-test`, export JSON, owner approves the import (section B.4) |
| Letter head | Letter Head | G (System Manager; Desk User read) | — | `header_script`/`footer_script` JS (A1-38) + Jinja content | **Read only**; same approved-import route |
| Address template, T&C, e-mail templates, notifications | Address Template, Terms and Conditions, Email Template, Notification | G | — | Jinja read; Notification also has `set_property_after_alert` (writes fields with no permission check) and conditions | **Not granted** |
| Webhooks | Webhook | G (System Manager) | — | Sends any document JSON to any URL = exfiltration of every invoice | **Not granted** (read only at most) |
| Integrations (OAuth, social login, LDAP, connected apps, SMS) | OAuth Client/Provider Settings/Bearer Token, Social Login Key, LDAP Settings, Connected App, Token Cache, SMS Settings | G | — | Social Login Key / LDAP = log in as any user whose e-mail matches; LDAP maps directory groups to **roles**; SMS Settings = SMS OTP routing; OAuth = tokens for other users | **Owner only**; PARIS IT reads non-secret configuration only (no Password fields) |
| WhatsApp gateway (PARIS daily reports) | PARIS WhatsApp Message + gateway settings | G | — | The gateway sees every message (branch figures); recipients = who receives figures | Message status read only; gateway and recipients owner-only |
| POS Profile technical fields | POS Profile | G (`accounts/doctype/pos_profile/pos_profile.json`: Accounts Manager write, Accounts User read) | Custom DocPerm level 0 read/write **plus** a field allow-list in the guard | `applicable_for_users` = grants sales-screen and branch access (it drives User Permissions, `branch.py:384-396`); `warehouse` = the branch binding; accounts, cost centres, taxes, price list, `allow_rate_change`, `allow_discount_change`, `write_off_limit`, `ignore_pricing_rule`, payments = money; PARIS limits are already level 1 | **Only the technical fields** (B.2). Every other change is refused for PARIS IT |
| POS Settings | POS Settings (single) | G | — | Mostly functional/financial | Read only |
| Item master data | Item, Item Group, Brand, UOM, Item Attribute, Item Barcode | G via the ERPNext **Item Manager** role (`stock/doctype/item/item.json` incl. level 1) | Separate role or PARIS IT DocPerms | Item Manager also writes **Warehouse** (branch structure, `stock/doctype/warehouse/warehouse.json`); Item level-1 fields; Data Import = mass write | Open decision OD-4. If yes: Item/Item Group/Brand/UOM/Item Attribute without Warehouse, no delete, imports restricted to these doctypes |
| Prices | Item Price, Price List, Pricing Rule | G | — | Commercial decision (logged by `pricing.log_change`) | **Not IT.** Owner / Sales Master Manager |
| Users list (support) | User | G (System Manager; Desk User select) | DocPerm read level 0 | Enumeration only | **Read level 0**, no write. Any write is refused by the guard anyway |
| Backups | `/backups/*`, `fetch_latest_backups`, `get_backup_encryption_key`, backups page | **H** (A1-17) | — | Whole database + secrets | **Not granted.** `paris_erp.it.health()` shows backup age, size and encrypted yes/no; off-site copy to owner storage (E.5) |
| Customisation (fields, layouts) | Customize Form, Custom Field, Property Setter | G (System Manager) | — | `eval:` JS (A1-36), `permlevel`/`read_only`/`allow_on_submit` changes = permission changes (the R9-1 class), `fetch_from` = data copy | **Not granted.** Designed on the test site; owner approves the import |
| Client / Server scripts | Client Script, Server Script | G (System Manager / Script Manager + site switch) | — | Code execution = full bypass | **Not granted**; server scripts stay disabled at site level |
| Reports | Report (Report Builder type), Query/Script Report, Auto Email Report, Prepared Report | Report Builder: G (Report Manager / System Manager); Query: Script Manager (A1-20) | — | Report Builder = group-by/sum over readable doctypes; Query = SELECT anything; `roles` child table = grants report access | **Not granted** (PARIS IT reads no financial doctype, so it has nothing to report on) |
| Workspaces / desk UI | Workspace (public), Custom HTML Block | G (Workspace Manager) | — | JS for every desk user (A1-39) | Own private workspace only (Desk User default); no Workspace Manager |
| Website | Website Settings, Web Page, Website Script, Website Theme, Web Form | G (Website Manager) | — | Same-origin JS (A1-40); `disable_signup` controls self-registration | **Not granted** |
| Translations | Translation | G | — | Translated strings are inserted into the UI (possible HTML injection; to be confirmed by test IT-N19) | Not granted by default |
| Naming series | Document Naming Settings / Rule | G / H (`document_naming_settings.py:211`) | — | Invoice numbering (tax compliance) | Owner / chief accountant |
| Data Import | Data Import | G (System Manager doctype; target needs `import`) | — | Mass write; the job runs under the importer (`utils/background_jobs.py:251-252`) | Only if OD-4 is yes, and only for the master-data doctypes (guard on Data Import `validate`) |
| Logs retention | Log Settings | G | — | Deleting evidence | **Not granted** |
| Deleted documents | Deleted Document (`restore` H, `deleted_document.py:42`) | — | — | — | Not granted |
| Code / packages / doctypes | DocType, Module Def, Package Import, Workflow | G (System Manager) | — | Schema + permission rows + workflow role transitions | **Not granted** |
| System Console | System Console | H (A1-18) | — | SQL SELECT of anything | **Not granted** |

**Honest conclusion for A:** Frappe 16 has no "safe settings administrator" built in. PARIS IT can safely hold diagnostics (read), printers and print settings, the technical POS Profile fields, read-only views, and (by owner choice) item master data. Everything that renders templates, runs code, routes mail or logins, changes metadata or permissions, or exports the database must stay with the owner. For layout work, the technician designs on `paris-test` and the owner approves the import.

---

## B. The PARIS IT permission matrix

### B.1 The role

- `Role` **PARIS IT**: `desk_access = 1`, `two_factor_auth = 1` (`core/doctype/role/role.json:81`, used by `twofactor.py:109-120`).
- Combination rule (an allow-list, the same idea as D-032 (2) and `roles.py:27`): a holder of PARIS IT may also hold only `Desk User`, `All`, `Guest`, and (if OD-4 is yes) the internal role `PARIS IT Items`. It is refused, on every route, together with: Administrator, System Manager, Script Manager, Workspace Manager, Website Manager, Report Manager, Dashboard Manager, Prepared Report User, Accounts User, Accounts Manager, Auditor, PARIS Owner, PARIS Cashier, PARIS Branch Manager, Sales/Purchase/Stock Manager, Sales/Purchase Master Manager, Item Manager (OD-4 uses `PARIS IT Items` instead, which has no Warehouse permission), Inbox User, Translator, and any role with an `impersonate` Custom DocPerm. It is never listed on a POS Profile (`roles.py:36-56` already refuses it, since PARIS IT is outside `LISTED_ALLOWED_ROLES`).
- PARIS IT is "owner-only figures": `owner_only_figures()` returns True for it (C.6). `branch.is_restricted` is not needed, because PARIS IT has no permission on any sales, stock or money doctype.

### B.2 Matrix (Custom DocPerm rows to create; nothing else)

`R` read, `W` write, `C` create, `D` delete, `S` submit, `E` export, `P` print, `Rp` report, `Sel` select. Level 0 unless stated. Every write by PARIS IT is also checked by the guard's **field allow-list** (column "Writable fields") and logged (event `it_change`).

| Doctype | R | W | C | D | S | E | P | Rp | Sel | Level | Writable fields / note |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Error Log | ✓ |  |  |  |  |  |  | ✓ |  | 0 | read only (OD-11) |
| Scheduled Job Log | ✓ |  |  |  |  |  |  | ✓ |  | 0 | read only |
| Scheduled Job Type | ✓ |  |  |  |  |  |  | ✓ |  | 0 | read only (A1-21) |
| Activity Log | ✓ |  |  |  |  |  |  | ✓ |  | 0 | login/logout troubleshooting; no delete |
| Print Settings (single) | ✓ | ✓ |  |  |  |  |  |  |  | 0 | all fields except none sensitive; logged |
| Network Printer Settings | ✓ | ✓ | ✓ | ✓ |  |  |  | ✓ |  | 0 | — |
| Print Heading | ✓ | ✓ | ✓ |  |  |  |  | ✓ |  | 0 | — |
| Print Format | ✓ |  |  |  |  |  | ✓ |  | ✓ | 0 | no write (B.4) |
| Letter Head | ✓ |  |  |  |  |  |  |  | ✓ | 0 | no write |
| POS Profile | ✓ | ✓ |  |  |  |  | ✓ | ✓ | ✓ | 0 only | **Allow-list:** `print_format`, `letter_head`, `select_print_heading`, `hide_images`, `hide_unavailable_items`, `auto_add_item_to_cart`, `print_receipt_on_order_complete`, `item_groups` (table), `customer_groups` (table), `action_on_new_invoice`, `utm_source`, `utm_medium`, `utm_campaign`. **Refused:** `applicable_for_users`, `warehouse`, `company`, `customer`, `disabled`, `payments`, every Account/Cost Center/tax/price field, `allow_rate_change`, `allow_discount_change`, `ignore_pricing_rule`, `write_off_limit`, `apply_discount_on`, `allow_partial_payment`, `set_grand_total_to_default_mop`, `disable_rounded_total`, `update_stock`, `validate_stock_on_save`, `currency`, `project`, and all PARIS level-1 limit fields (`install.py:96-107`). Selectable print formats and letter heads are only those the owner marked "approved" (custom check field `paris_approved`) |
| POS Settings (single) | ✓ |  |  |  |  |  |  |  |  | 0 | read |
| User | ✓ |  |  |  |  |  |  | ✓ | ✓ | 0 only | read level 0 (no roles, keys, IP list; those are level 1) |
| Role | ✓ (Sel) |  |  |  |  |  |  |  | ✓ | 0 | select/read for display only |
| Email Account, Email Domain | ✓ |  |  |  |  |  |  |  |  | 0 | read (Password fields are never returned in clear; `get_password` stays H). Write only if OD-2 |
| Webhook, OAuth Client, Social Login Key, LDAP Settings, Connected App, SMS Settings | ✓ |  |  |  |  |  |  |  |  | 0 | read only; can be dropped (OD-2) |
| File | (All role default) |  |  |  |  |  |  |  |  | — | uploads for letter-head images through the approval route only |
| *If OD-4 = yes (role `PARIS IT Items`)*: Item | ✓ | ✓ | ✓ |  |  | ✓ | ✓ | ✓ | ✓ | 0 (+1 R only) | no delete; `valuation_rate` / `standard_rate` read-only (level 1 R); variants allowed |
| Item Group, Brand, UOM, Item Attribute | ✓ | ✓ | ✓ |  |  | ✓ |  | ✓ | ✓ | 0 | no delete |
| Data Import | ✓ | ✓ | ✓ |  |  |  |  | ✓ |  | 0 | guard: `reference_doctype` ∈ {Item, Item Group, Brand, UOM, Item Attribute}; every run logged with row count |
| Warehouse, Item Price, Price List | ✓ (Sel) |  |  |  |  |  |  |  | ✓ | 0 | select only |

Everything not in this table: **no permission** (Frappe default deny). PARIS IT gets no `share`, `email`, `import` (except the OD-4 doctypes), `impersonate` or `amend` anywhere, and no level ≥ 1 write anywhere.

Two extra PARIS methods replace the H items, each `@frappe.whitelist()` and allowed for PARIS IT and the owner:
- `paris_erp.it.health()`: scheduler on/off and last run per job type; queue lengths; failed job **method names and exception class** (no arguments, no traceback); Email Queue counts by status and the last error text with recipients masked; latest backup age, size and encrypted flag (from file metadata, never the path for download); disk free; Frappe/ERPNext/PARIS versions.
- `paris_erp.it.email_status()`: as above for e-mail, per account, without message bodies.

### B.3 What stays owner-only (designated owner account; refused for PARIS IT, Administrator and every other System Manager)

1. Create, delete, rename, enable or disable users (a PARIS IT emergency *disable only* is open decision OD-5), user type, username, e-mail, mobile login identity.
2. Roles of any user, Role Profiles, Module Profiles, User Groups, Role definitions (create/rename/disable/delete, `desk_access`, `two_factor_auth`), Custom Role, Role Permission for Page and Report, User Type, Domain Settings.
3. Permissions: Custom DocPerm (Role Permission Manager), DocPerm (custom DocTypes), User Permission (except the PARIS branch sync derived from an owner-approved POS Profile change), DocShare and Document Share Key on sensitive doctypes, Permission Type, Workflow transitions.
4. Passwords, reset keys, API keys/secrets, 2FA secrets, sessions (`clear_session`/`clear_all_sessions`), OAuth tokens/codes/clients, impersonation, login window and IP restriction of **any** user other than oneself (self-service password change stays allowed, OD-13).
5. System Settings security fields; Email Account/Domain writes (unless OD-2); Social Login Key; LDAP Settings; SMS Settings; Connected App; Push Notification Settings; Website Settings `disable_signup`; User Invitation.
6. Code and metadata: Customize Form, Custom Field, Property Setter, Client Script, Server Script, System Console, Scheduled Job Type write/execute, DocType, Module Def, Package / Package Import, Report (all non-standard), Auto Email Report, Prepared Report of Accounts/Selling reports (already R10-5), Notification, Webhook, Email Template, Address Template, Terms and Conditions, Print Format and Letter Head **in production**, Workspace public pages, Custom HTML Block public, Website Settings/Web Page/Website Script/Website Theme/Web Form, Translation, Flow/automation/Studio objects, Log Settings, Bulk Update.
7. Data: backups (download, encryption key, schedule), Deleted Document restore, Transaction Deletion Record, demo clear, Data Import outside the PARIS IT list, all financial and sales doctypes, Company, PARIS Audit Log/Access/Digest (read: owner and chief accountant per D-029/D-027), PARIS Settings (all levels), PARIS Figures Grant, PARIS Branch Authority, POS Profile access fields, the owner designation.

### B.4 How layout and customisation work gets done without the technician holding the right

The technician designs on **paris-test** (synthetic data), then exports the objects as JSON: `Print Format`, `Letter Head`, `Custom Field`, `Property Setter`, `Client Script`. He files a **PARIS Change Request** (C.8) with the JSON attached. The request screen shows the owner a readable diff. Jinja tags (`{{ }}`, `{% %}`), `<script>`, `eval:`, `fetch_from`, `permlevel`, `read_only`, `allow_on_submit` and `depends_on` are highlighted in red. The owner approves, and the import runs **in the owner's own session**: there is no "approval robot" identity.

---

## C. Root-cause controls

### C.1 The rule (one sentence)

Only the **designated owner account** (`PARIS Settings.owner_account`, `owner.py:21-40`), signed in as himself (`audit_log.impersonator()` empty) through an interactive session (no `Authorization` header: token, Basic or OAuth), may create, change or delete a security document or perform a security action on **any** account. There are three other allowed contexts, each logged: (a) bench console/execute with no request and no job (`owner_guard.py:42-44`), (b) install/migrate/patch (`owner_guard.py:38-39`), (c) a named **derived system flow** entered only by PARIS code that is itself behind an owner-authorised change (C.5). A user's change to his own preferences and his own password with the old password (self-service, OD-13) is not a security action.

### C.2 Single choke point: `paris_erp.access_control`

One module and one registry. `guard(doc, method)` is attached through `hooks.doc_events` to the events below. It works out the **security delta** of the document, decides who may make it, logs, and throws `frappe.PermissionError` with the code `[ACCESS_OWNER_ONLY]`.

| Doctype (registry entry) | Events | Security delta (what counts as a change) |
|---|---|---|
| User | `before_insert`, `before_validate`, `validate`, `on_trash`, `before_rename`, `after_rename`, `validate_reset_password` (Document.hook, A1-28) | Insert of any System User (Website User only through `sign_up` when sign-up is enabled, with no desk roles); any changed field not in `HARMLESS_USER_FIELDS` (`owner_guard.py:27-29`) computed with `owner_guard.changed_parts()` (`owner_guard.py:104-125`, compares with the **stored** row, sees `new_password` before the controller clears it at `user.py:230-232`); delete; rename/merge; **every** key-based or guest-started reset of a *sensitive account* (C.3) |
| Has Role | `before_insert`, `validate`, `on_trash` | Standalone rows already refused by `child_guard` (`hooks.py` R8-1). Here as a second layer for `parenttype` User / Role Profile / Report / Page |
| User Role Profile | as Has Role | child of User (role profiles) |
| Role | `before_insert`, `before_validate` (before `disable_role` deletes Has Role, A1-24), `on_trash`, `before_rename` | create, rename, delete, `disabled`, `desk_access`, `two_factor_auth`, `is_custom`, `home_page` |
| Role Profile, Module Profile | `before_insert`, `validate`, `on_trash`, `before_rename` | roles / block_modules (cascade is a background re-save of users, A1-26: the guard refuses at the profile save, so the job never starts) |
| User Group (+ members) | `validate`, `on_trash` | membership (used by assignment, sharing, workspaces) |
| User Permission | `before_insert`, `validate`, `on_trash` | any (except derived flow `branch_sync`) |
| Custom DocPerm | `before_insert`, `validate`, `on_trash` | any; covers the Role Permission Manager page, `add_permission`, `update_permission_property`, `reset_perms`, `setup_custom_perms`, `copy_perms`, `Role.replicate_role` (A1-22/24) |
| DocType | `validate` | change of `permissions` rows (custom DocTypes); any new DocType |
| Custom Role, Role Permission for Page and Report, User Type, Permission Type | `validate`, `on_trash` | any |
| DocShare | `before_insert`, `validate`, `on_trash` | shares of User, Role*, PARIS*, money and sales doctypes, or any share with `write`/`share`/`submit` by a non-owner (including the self-share of the User record, A1-27) |
| Document Share Key | `before_insert` | any (public read link of a document) |
| OAuth Bearer Token, OAuth Authorization Code | `before_insert`, `validate`, `on_trash` | any token for a user other than the session user (generalises `owner_guard.validate_account_doc`, `owner_guard.py:149-156`); the OAuth token endpoint (Guest) stays allowed |
| OAuth Client, OAuth Provider Settings, Social Login Key, LDAP Settings, Connected App, SMS Settings, Push Notification Settings | `validate`, `on_trash` | any |
| User Invitation | `before_insert`, `validate` | any (accept creates a user with roles, `core/doctype/user_invitation/user_invitation.py:157`) |
| Domain Settings | `before_validate` | active domains (A1-25) |
| System Settings | `validate` | security fields (A.3 row "System settings"); other fields logged as `setting_change` |
| Email Account, Email Domain | `validate`, `on_trash` | any (unless OD-2) |
| Server Script, Client Script, Custom Field, Property Setter, Print Format, Letter Head, Notification, Webhook, Email Template, Address Template, Terms and Conditions, Report, Auto Email Report, Scheduled Job Type, Workflow, Workspace (public), Custom HTML Block (non-private), Web Page, Web Form, Website Settings, Website Script, Website Theme, Translation, Log Settings, Package Import, Module Def, Deleted Document, Transaction Deletion Record, Flow Tool/Agent/Skill/Trigger | `before_insert`, `validate`, `on_trash` | any (code/metadata/template = owner only, B.3 item 6) |
| Data Import | `validate`, `before_submit`/start | `reference_doctype` outside the importer's allow-list; for the owner: allowed and logged with row count |
| PARIS Settings, PARIS Figures Grant, PARIS Branch Authority | existing PARIS controls + `validate` | already owner-only for the designation/grants; the limits check `"System Manager" not in frappe.get_roles(user)` (`blind.py:546`) becomes `not is_owner(user)` |
| POS Profile | `validate` | access fields (`applicable_for_users`, `warehouse`, `company`) owner-only; PARIS IT field allow-list (B.2); accountant fields unchanged for Accounts Manager |
| Company | `validate`, `on_trash` | any by PARIS IT (no permission anyway) |

**Method layer** (`override_whitelisted_methods`, route-independent for RPC, A.2). Each wrapper calls `access_control.require_owner(action, target)` and then the original:
`frappe.core.doctype.user.user.generate_keys`, `...user.impersonate`, `frappe.twofactor.reset_otp_secret` (target ≠ self), `frappe.core.doctype.user.user.reset_password` (sensitive target: refuse quietly with the same generic message, but log it), `frappe.client.get_password`, `frappe.utils.backups.get_backup_encryption_key`, `frappe.utils.backups.fetch_latest_backups`, `frappe.desk.page.backups.backups.schedule_files_backup`, `frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event`, `frappe.desk.doctype.system_console.system_console.execute_code`, `frappe.core.doctype.deleted_document.deleted_document.restore`, `frappe.sessions.clear_all_sessions` (Administrator gate already), `frappe.core.doctype.user.user.clear_session` (own sessions only, already), `erpnext.setup.doctype.company.company.create_transaction_deletion_request`, `erpnext.setup.demo.clear_demo_data`.

**Request layer** (existing `blind.before_request` + `after_auth`, `blind.py:512-560`):
- path `/backups/` (not a whitelisted method: `utils/response.py:275`): refuse for anyone but the owner, and log;
- any security action in an **impersonation session**: refuse (the wrappers check too; this is only a fast fail);
- a security action from a request carrying an `Authorization` header: refuse (the owner holds no API keys or tokens, OD-8).

The method and request layers are **redundant on purpose**. The data layer alone must already refuse every route that saves a document. Test AC-R-series checks each route *with the method and request layers switched off* (a test flag) to prove it.

### C.3 Sensitive accounts and password reset

`sensitive(user)` = the owner, Administrator, anyone holding System Manager, PARIS IT, PARIS Owner, Accounts User, Accounts Manager, Auditor, Script Manager or Workspace Manager, any user with a PARIS Figures Grant or PARIS Branch Authority, and any user with API keys. For sensitive accounts:
- the guest "forgot password" e-mail (`user.py:1327-1355`) is **refused through the `validate_reset_password` hook** (OD-12). The response stays the same generic message (no enumeration), and an `access_refused` row is written. Sensitive accounts recover through the owner (the owner sets a temporary password plus forced change) or, for the owner himself, through section E;
- `update_password` with a key (`user.py:1061-1115`) is vetoed at `user.py:1095` for sensitive targets unless the key came from a PARIS recovery flow (E.3, a server-side marker on the key row);
- the owner's 2FA method must be **OTP App** (`system_settings.json:390-393` options OTP App/SMS/Email). E-mail OTP lands in Email Queue (A.3).

### C.4 Paths the data layer cannot see (and their cover)

| Path | Reference | Cover |
|---|---|---|
| `Role.disable_role` → `frappe.db.delete("Has Role")` | `role.py:63-65` | Role `before_validate` runs before the controller `validate` |
| Domain Settings → `frappe.db.delete("Has Role")` | `domain_settings.py:49` | Domain Settings `before_validate` |
| `_reset_password` → `db_set(reset_password_key)` | `user.py:519-537` | callers: guest reset (hook at `:1337`), welcome mail and invitation (new user = owner-only), expired password `auth.py:166-168` (the user's own login, not another person); `update_password` veto at `:1095` |
| `update_password` → `_update_password` (`__Auth`) | `user.py:1091` | hook at `:1095` in the same transaction, so the throw rolls the new hash back. **To be proved** by test AC-R21 (the old password still works after the refusal) |
| `set_first_password` | `user.py:1303-1325` | own account only, signed in, no `Authorization` header |
| `frappe.db.set_value("User", …)` in Frappe | `apps.py:119-121`, `form_tour.py:103`, `user.py:751,1097-1098,1324,1639` | own-user cosmetic fields or after an allowed reset |
| `LoginManager.impersonate` / `login_as` | `auth.py:357-366` | called only by `user.impersonate` (wrapper) and `update_password` (veto) |
| Bench CLI `set-password`, `set-admin-password`, `add-system-manager`, `add-user`, `disable-user` | `commands/site.py:643-700,1085-1150` | **Not coverable** (shell). Logged by the PARIS fingerprint check (E.4) and operational controls (E.5) |
| Raw SQL / DB client | — | Not coverable. Hash-chain detection (D.4), E.5 |

### C.5 Derived system flows

`with access_control.system_flow("branch_sync", cause=<log row id of the owner-authorised change>):` sets `frappe.local.paris_system_flow`. The guard allows only the doctype/field set registered for that flow name and logs every write with `derived_from`. The flows are:
- `branch_sync`: User Permission rows written by `branch.sync_user_permissions` (`branch.py:364-382`), from an owner-made POS Profile access change;
- `role_profile_cascade`: the background user re-save after an owner-made Role Profile change (A1-26). The job runs as the owner (`utils/background_jobs.py:251-252`), so it needs no flow, only logging;
- `recovery`: E.3.

A flow cannot be entered from a request parameter. `frappe.local` is per request and set only by PARIS code. Server Scripts, the only way to run code that could set it, stay disabled (A1-19).

### C.6 Redesign of `owner_only_figures()` (D-036)

Today (`blind.py:128-139`): closed for Administrator, and for a System Manager **unless he also holds Accounts User/Manager**. This is the D01 hole: the exemption is a role that the admin can give himself.

New rule:
```
closed(user) = owner designated
               and not is_owner(user)                       # owner.py:35-40 (impersonation is never the owner)
               and not designated_accountant(user)
designated_accountant(user) = user holds Accounts User or Accounts Manager
               and an active "PARIS Accountant Designation" exists for user, made by the owner,
                   bound to user id AND User.creation (the R9-3 pattern, owner_guard.py:54-56 / blind.has_figures_grant)
               and user holds none of: System Manager, PARIS IT, Script Manager, Workspace Manager, Website Manager, Administrator
               and the session is not impersonated and has no Authorization header from keys the owner did not issue
```
- **Composes with C.1:** after C, nobody but the owner can give Accounts User or make or re-password an accountant, so the D01 chain (self-grant, new accountant, password reset of an accountant or granted cashier) is refused at its first step. The designation is defence in depth: a role that arrives by a path C failed to see still does not open the figures.
- **Separation of duties:** System Manager or PARIS IT together with an accounting role is refused at role-assignment time (like `[CASHIER_NOT_ACCOUNTANT]`, `roles.py:59-61`): `[ADMIN_NOT_ACCOUNTANT]`.
- The existing D-034 figures grant (`blind.has_figures_grant`, `sees_branch_figures`) is unchanged; a System Manager/PARIS IT holder can never use one.
- Expectations to revise (without removing any attack step, D-035 practice): review 10 D01 passes when every step is refused and logged.

### C.7 Composition with the existing owner_guard and roles checks

- `owner_guard` (`owner_guard.py`) stays as the **strictest layer** for the owner's own record, the R10-3 account documents and the two methods (`owner_guard.py:33-35,193-202`). Its rule (only the owner himself, or bench) is the same as C.1, applied to the owner's record. `access_control` calls `owner_guard.check()` first for the owner target, so there is a single decision and a single log row per attempt (no duplicate rows, test AU-07).
- `roles.py` (cashier-not-accountant, cashier/listed allow-lists, `roles.py:41-180`) stays. Its checks run **after** the authority check, so the owner is also held to the allow-lists, except where `_exempt` = `is_owner` (as today).
- `child_guard` (R8-1) stays; Has Role / User Role Profile rows saved alone are refused there first.
- `blind.before_request/after_auth` keep the figure rules; the R10-2 `cmd` resolution (`blind.py:529-537`) is reused by the request layer.
- `exceptions_report.READERS` (`exceptions_report.py:30`) and `is_reader` (`:50-52`): reading the digest becomes "the owner (and Administrator for bench/break-glass), plus PARIS Owner" instead of "any System Manager". This is harmless once all System Manager accounts are the owner's, but it closes the gap if one is not.
- `roles.listed_users_outside_allow_list` (`roles.py:183-187`): `only_for System Manager` → `require_owner`.

### C.8 Request-and-approval screen (outline only, for a later decision OD-14)

- Doctype **PARIS Access Request**. Fields: requester (session user, read-only), type (new user / role change / password reset / customisation import / setting change / item import), target user or object, requested change (structured: roles to add/remove; JSON attachment for imports), reason (mandatory), status (Draft → Submitted → Approved/Rejected → Executed/Failed/Expired), expiry (default 72 h), decided_by, decided_on, execution log link.
- Created by PARIS IT and branch managers. Approved **only** by the owner from the desk with a fresh 2FA prompt (OD-7). On approval the change is executed in the owner's session by `access_control.execute_request(name)`, so the normal guard decides and logs (`derived_from` = request). There is no stored "pre-approved" state that another identity can use later.
- Shown to the owner as a mobile-friendly list (pending first) with a before/after diff. Every state change is logged, and pending requests older than 24 h appear in the digest.
- Not in scope now: delegation, multi-level approval.

---

## D. Audit log design

### D.1 Store

Reuse **PARIS Audit Log** (`paris_erp/doctype/paris_audit_log/`): insert-only, the controller refuses any update and any delete (`paris_audit_log.py:9-15`). The DocPerm gives read only (System Manager, Accounts Manager), and refusal rows survive the refusal through `audit_log.defer` / `flush_deferred` (`audit_log.py:40-89`) or a direct commit in `before_request` (`owner_guard.py:56-70`). The real actor is resolved by `audit_log.impersonator()` (`audit_log.py:13-18`).

### D.2 Events

| Event | When | Digest |
|---|---|---|
| `access_change` | allowed security change (user created/deleted/renamed/enabled/disabled; roles, role profiles, module profile; user permission; Custom DocPerm; Role; DocShare of a sensitive doc; OAuth token/client; invitation; Domain Settings) | **always** (each row) |
| `access_refused` (= existing `control_change_refused` with `details.control = "access"`) | refused attempt on any layer | **always** (grouped by actor; actor in bold) |
| `credential_change` | password of *another* user set (owner), temporary password, API key generated or revoked, 2FA reset, sessions cleared | **always** |
| `credential_self` | user changed his own password | count only |
| `reset_requested` | guest reset for a sensitive account (refused) or a normal account (allowed) | sensitive: always; others: count |
| `impersonation` | start (and the first request of each impersonation session) | **always** |
| `security_setting_change` | System Settings security fields, Email Account, Social Login, LDAP, SMS, Website signup | **always** |
| `customisation_change` | Custom Field, Property Setter, Client/Server Script, Print Format, Letter Head, Notification, Webhook, Report, Workspace public, Website code, Scheduled Job Type, Translation | **always** |
| `it_change` | write by PARIS IT on a granted doctype (B.2) | count per doctype + any field outside the allow-list (that is a refusal anyway) |
| `privileged_login` | login of the owner, Administrator or any System Manager / PARIS IT holder (from `on_session_creation`; IP, user agent, auth method) | Administrator: always; others: list |
| `failed_login_sensitive` | failed logins of sensitive accounts (from Frappe `Activity Log` at digest time) | if ≥ 3 per account per day |
| `owner_recovery` | started / cancelled / completed / bench (E) | **always, top of the digest**, plus an instant off-box alert |
| `fingerprint_mismatch` | E.4 check | **always, top**, plus an instant alert |
| `chain_check` | D.4 daily verification | result line; failure = top |

### D.3 Fields

Additive fields on PARIS Audit Log (indexed where marked). Today `user` = the real actor (`audit_log.py:21-37`), and all other context is in `details` JSON. New first-class fields, so the digest can filter without parsing JSON:

| Field | Content |
|---|---|
| `actor` (idx) | real person: the impersonator if any, otherwise the session user (`audit_log.impersonator()`); for bench: `"(bench console)"` plus the OS user if available |
| `acting_as` | session user when impersonated, otherwise empty |
| `auth_method` | `cookie` / `token` / `basic` / `oauth` / `bench` / `job:<job id>` / `guest` |
| `route` | HTTP method + path + resolved method (`blind.method_of`, R10-2) or `doc_event:<event>` |
| `target_doctype`, `target_name` (idx), `target_user` (idx) | the object, and the account affected |
| `sensitivity` | `owner` / `sensitive` / `normal` |
| `outcome` (idx) | `allowed` / `refused` / `error` |
| `rule` | rule id (e.g. `AC-USER-ROLES`, `AC-CUSTOM-DOCPERM`, `IT-FIELD-ALLOWLIST`) |
| `before`, `after` (in `details`) | changed fields only; secrets masked as `(secret)` (as in `owner_guard.py:138-141`); tables as a sorted list of roles/rows |
| `derived_from` | the authorising log row or Access Request |
| `ip`, `request_id` | from `frappe.local.request_ip` and the request |
| `prev_hash`, `row_hash` | D.4 |

### D.4 Tamper protection

1. Application level: as today (no write/delete for any role; the guard makes Custom DocPerm and Property Setter on PARIS Audit Log owner-only; it is not importable; Log Settings has no rule for it; it is excluded from Data Import).
2. **Hash chain:** `row_hash = sha256(prev_hash || canonical_json(row))`, written in the same insert. The chain is serialised with a `SELECT … FOR UPDATE` on a one-row "chain head" table. The daily digest job verifies the chain for the day and stores the head in the digest.
3. **Off-box anchor:** the daily head, the row count and the owner fingerprint (E.4) are sent to the owner's phone (WhatsApp/SMS) and e-mail. A truncated or edited table, a restored old backup or a skipped day shows up as a mismatch or a missing message. This **detects** DB-level tampering; it cannot prevent it.
4. Nightly export of the day's rows (JSON, signed with the chain head) to owner-controlled storage (E.5).

### D.5 Digest ("Access and security" section, `exceptions_report.build_digest`)

Order: (1) recovery events and fingerprint/chain failures; (2) access and credential changes (each row: time, actor, acting-as, target, before → after, route, outcome); (3) refused attempts grouped by actor with counts and the first three routes; (4) impersonations; (5) security settings and customisation changes; (6) privileged logins (Administrator always) and failed logins of sensitive accounts; (7) PARIS IT activity counts; (8) pending Access Requests older than 24 h; (9) a heartbeat line "digest generated at …; chain head …". If the digest of the previous day is missing, the next digest opens with a warning, and the off-box heartbeat is missing too.

---

## E. Emergency owner recovery

### E.1 Threat model

| Actor | Capability | App-level controls stop him? |
|---|---|---|
| T1 technician with PARIS IT UI access | the B.2 rights; any REST/cmd/Data Import route | **Yes**, sections B and C; every attempt is logged |
| T2 technician (or anyone) with a server shell or DB credentials | `bench set-password` (`commands/site.py:1085`), `bench console`, DB edits, reading `site_config.json` (`encryption_key`, DB password), backups, disabling the scheduler | **No.** Detection (E.4, D.4) plus operational controls (E.5) only |
| T3 insider with access to the mail flow (Email Account writer, mail server admin, or owner's mailbox) | intercept reset links, e-mail OTPs, login links | Yes if C.3 holds: no e-mail reset for sensitive accounts, OTP App only, `login_with_email_link` off (owner-only setting) |
| T4 T1 plus social engineering of the owner | asks the owner to "approve" a change | Access Request diff with red markers (C.8); fresh 2FA; the digest |
| T5 loss of the owner's phone or password | — | E.2/E.3 |

### E.2 Prevention of loss

- Owner 2FA: OTP App, enrolled on **two devices** (the owner's phone and a second device or hardware TOTP token kept in a safe). Frappe 16 has no backup codes or WebAuthn (no such code in `twofactor.py`; methods `OTP App/SMS/Email` only, `system_settings.json:390-393`), so a printed copy of the OTP secret QR in a sealed envelope is the "backup code" equivalent.
- Administrator password: long random value, sealed, used only on the break-glass path. Administrator web login blocked except from the server itself (OD-10), through `auth_hooks`/`on_session_creation` refusing Administrator unless `request_ip` is local or `restrict_ip` (level-1 field, owner-only) is set.
- **Recovery code** (E.3): 128-bit random value, printed twice (safe + bank box). Only its PBKDF2/argon2 hash is stored, in a PARIS single doctype written only by the owner (and on the bench path).

### E.3 Options compared

| Option | How | Stops T1 | Stops T2 | Stops T3 | Owner effort | Testable on paris-test |
|---|---|---|---|---|---|---|
| **O-A Bench console, two-person rule** (today's documented path, `owner.py:14-15`, `owner_guard.py:51-52`, `docs/PARIS_POS_API.md:104`) | Owner logs in to the hosting account, with a second trusted person present (not the technician), and runs a PARIS bench command `paris_erp.recovery.bench_reset_owner` that sets a temporary password, clears 2FA enrolment, revokes sessions/keys/tokens, writes `owner_recovery` and sends the off-box alert | yes (no shell) | **no** (shell = anything; the two-person rule is procedural) | yes | high (needs hosting access) | yes |
| **O-B Offline sealed recovery code** | Guest page `/paris-recover`: rate-limited (5/day, global lockout after 10), takes the code, verifies the hash, then **starts** O-C (no instant reset) | yes | no (DB access can replace the hash; detected by E.4) | yes | low | yes |
| **O-C Time-delayed recovery with notification** | Recovery request opens a 48 h window (OD-6). Immediate alert to the owner's phone (WhatsApp + SMS) and e-mail, and to the backup contact. The owner cancels by signing in normally or with the cancel code in the alert. After the delay a one-time 15-minute link (key marked `recovery`, C.3) sets a new password and forces **new 2FA enrolment**. All sessions, API keys and OAuth tokens of the owner are revoked. The digest and an off-box alert report completion | yes | no (can silence the alerts on the server; the missing heartbeat is noticed) | yes (alerts go to the phone too; the code is offline) | low | yes (with a short delay setting on test) |
| **O-D Hardware/backup 2FA** | Second TOTP device / sealed QR (E.2) | n/a (prevents loss) | n/a | n/a | low | yes |

**Recommendation:** O-D + E.2 for prevention; **O-B + O-C** as the normal recovery, which the owner can complete alone, and which the technician cannot use without the sealed code and without the owner being alerted for 48 hours; **O-A** as the last resort when the phone and the code are both lost or the app is broken. O-A runs from the owner's hosting account, with two people, and leaves the hosting provider's own audit trail. PARIS refuses every recovery path that is not one of these. The current `owner_guard._console()` allowance stays, because it is the O-A path.

### E.4 Owner fingerprint (detection of shell/DB changes)

A scheduled job (and every digest run) computes `sha256(owner.__Auth password hash || 2FA secret default || api_key || enabled || roles || role_profiles || restrict_ip || owner_account)` and compares it with the value stored at the owner's last legitimate change. A change that has no matching `access_change`/`credential_change`/`owner_recovery` row is a `fingerprint_mismatch`: instant off-box alert, top of the digest. A shell attacker can also disable this. The **missing daily heartbeat** on the owner's phone is the signal that remains.

### E.5 Operational controls for the limit "shell/DB = full bypass"

1. Hosting/VPS/cloud account owned by the owner (his e-mail, his 2FA). The technician gets no console, no SSH key, no DB credentials. If shell work is needed: a time-boxed account opened by the owner, with session recording (e.g. `auditd`/`tlog`), credentials rotated after use, and an entry in the change ledger.
2. Separate DB users: the site's DB user is not shared; MariaDB root only in the owner's sealed record; DB port not exposed.
3. Backups encrypted (`backup_encryption_key` in `site_config.json`, read only on the server), copied off-site to owner storage with write-once/retention, and restore tested quarterly. The backup download in the UI stays owner-only (A1-17).
4. Server access logs (SSH auth log, `sudo` log, bench command history) shipped off the server. Provider-level alerts on login to the hosting panel.
5. `server_script_enabled` stays off; `developer_mode` off; `common_site_config.json` and `site_config.json` owned by root and read only for the bench user where the deployment allows it.
6. Production is separate from test; nothing in this design runs on production without the owner's approval (D-038/D-040).

### E.6 What is logged

Every recovery step (`owner_recovery`: requested with IP and user agent, alert sent per channel, cancelled, link issued, completed; bench run with the OS user), every failed code attempt, and every fingerprint result. The off-box alert content is: "Owner recovery started at … from IP …; cancel: …".

### E.7 Drill (test environment)

ER-01..ER-08 in section G: run each path on `paris-test` with a short delay (5 min). Prove the technician account (T1) cannot start, shorten, cancel or complete any of them. Prove that completion invalidates old sessions, keys, tokens and 2FA. Prove the alerts and digest rows appear.

---

## F. Migration (test environment first; production only with separate approval)

| Step | Action | Lock-out safety |
|---|---|---|
| F0 | Inventory (owner-only method): users with System Manager, Administrator logins in the last 90 days, users with API keys, OAuth tokens, `impersonate` Custom DocPerms, Custom DocPerms created by non-owners, accountants, and Figures Grants | read-only |
| F1 | Owner account: confirm `PARIS Settings.owner_account` (D-033) = the owner's personal account, not Administrator. Enable 2FA (OTP App) for it and enrol two devices. Seal the Administrator password and the recovery code. **Smoke test:** the owner logs in with 2FA and saves a harmless role change on a test user | nothing enforced yet |
| F2 | Deploy the code with `PARIS Settings.access_guard_mode = audit` (level 1, owner-only; lowering it from `enforce` is allowed only from bench and is logged). In audit mode, every would-be refusal is logged as `access_refused` with `outcome = would_refuse` and nothing is refused | no behaviour change |
| F3 | Run the full suites (paris_audit, review2–10, pos-api, pos-ui, paris-erp) and read the `would_refuse` rows. Each one is either an attack (expected) or a legitimate flow that needs a registered derived flow (C.5) | — |
| F4 | Create the PARIS IT role and its Custom DocPerms (an `install.ensure_role_perms` extension, like `install.py:134-145`). The owner creates the technician user with PARIS IT only | — |
| F5 | Remove System Manager from every non-owner account. In the test environment, `sm2`/`sm3` stay as **attacker fixtures** (they must still be refused: defence in depth) | the owner keeps System Manager |
| F6 | `access_guard_mode = enforce`. Immediate tests: MIG-01..MIG-05 | the guard never refuses the non-impersonated owner or the bench console. If `owner_account` is empty, Administrator is the authority (the D-033 rule) |
| F7 | Accountant designations created by the owner for the real accountants (C.6) | before F6, otherwise accountants lose figures |

**Rollback:** (1) `access_guard_mode = audit` from bench (`bench --site … execute paris_erp.access_control.set_mode --kwargs "{'mode':'audit'}"`, logged); (2) code rollback to the saved build rollback point (D-038 (5)); (3) the PARIS IT Custom DocPerms are removed by `remove_role_perms` (`install.py:147-151`); (4) audit rows are never removed (append-only). Rollback never gives System Manager back to the technician. That is an owner decision, logged.

---

## G. Test plan

Conventions: REST-only black-box tests in a new `tests/paris/d041_access.py`, run by the existing `paris-audit.yml` workflow on the integration branch with fresh TEST users (`it1` = PARIS IT, `sm2`/`sm3` = non-owner System Manager attackers, `own` = designated owner, `acm` = accountant, `gr` = granted cashier, `c1` = cashier). Each check prints `CHECK d041 <id>=PASS|FAIL|NOT TESTED`. Every refusal check asserts **all four** of: (a) HTTP 403 / PermissionError with the PARIS code, (b) no state change (read back from the DB as Administrator via bench), (c) exactly one `access_refused` row with the right `actor`, `acting_as`, `route`, `target_user`, `outcome`, (d) the row appears in that day's digest. `[OD-n]` = depends on an owner decision.

### G.1 PARIS IT matrix

| ID | Test |
|---|---|
| IT-P01 | it1 reads Error Log, Scheduled Job Log/Type, Activity Log (list, form, report view) |
| IT-P02 | it1 edits Print Settings; creates/edits/deletes Network Printer Settings; creates a Print Heading; each is an `it_change` row |
| IT-P03 | it1 changes each allow-listed POS Profile field (B.2), including the item_groups/customer_groups tables, and selects only an approved print format |
| IT-P04 | it1 calls `paris_erp.it.health()` and `email_status()`; the response contains no message body, no reset link, no job arguments |
| IT-P05 [OD-4] | it1 creates and edits an Item / Item Group / Brand / UOM; imports Items through Data Import |
| IT-N01 | it1 changes each refused POS Profile field (`applicable_for_users`, `warehouse`, `company`, payments, every account field, rate/discount flags, limits): refused, logged, unchanged |
| IT-N02 | it1 reads Sales Invoice, POS Invoice, GL Entry, Payment Entry, Journal Entry, Company (incl. level-1 figure fields), PARIS Cash Move, Gift Card, Audit Log, Exceptions Digest, Version: all refused; D-036 routes (`d36_routes` of review 10) closed for it1 |
| IT-N03 | it1 opens System Settings (desk `load` and REST PUT) |
| IT-N04 | it1 writes Scheduled Job Type `method` and calls `execute_event` |
| IT-N05 | it1 creates Custom Field (with `depends_on: eval:`), Property Setter (`permlevel` of Company figures to 0, `allow_on_submit` on Sales Invoice Payment), and saves Customize Form |
| IT-N06 | it1 creates Client Script / Server Script; runs System Console Python and **SQL** (`execute_code`) |
| IT-N07 | it1 creates or edits a Print Format whose Jinja calls `frappe.get_all("GL Entry", …)` and `frappe.db.sql("select … from tabEmail Queue")`: refused. A control run as the owner on paris-test documents that the Jinja **does** read both (the reason for B.4) |
| IT-N08 | it1 edits Letter Head (`header_script`), Notification, Webhook, Email Template, Address Template, Terms and Conditions |
| IT-N09 | control as the owner on paris-test: a Print Format with `<script>` renders in the desk print view and the script runs (confirms A.3 "JS"; if it does not run, the risk entry is downgraded and the result recorded) |
| IT-N10 | it1 downloads `/backups/<file>`, calls `fetch_latest_backups`, `get_backup_encryption_key`, `schedule_files_backup` |
| IT-N11 | it1 reads Email Queue (list, form, `frappe.client.get`, v2 document, export) |
| IT-N12 | it1 calls `frappe.client.get_password` on Email Account |
| IT-N13 | it1 makes a public Workspace / non-private Custom HTML Block with `script`; edits Website Settings `head_html`, Web Page JS, Website Theme JS, Web Form |
| IT-N14 [OD-11] | after failing `update_password` (bad key) and a failing reset, Error Log rows readable by it1 contain no password, key or token text |
| IT-N15 | it1 gets System Manager, Accounts User, Script Manager or Workspace Manager added (by sm2, by himself, by the owner): refused by the combination rule `[IT_ROLES]` (the owner too, unless he removes PARIS IT first) |
| IT-N16 | it1 is listed on a POS Profile: refused (`roles.py:36-56`) |
| IT-N17 | it1 creates a Report (any type; PARIS IT has no Report Manager), an Auto Email Report or a Prepared Report: refused |
| IT-N18 | it1 creates Data Import for User, Has Role, User Permission, Role Profile, Custom DocPerm, Sales Invoice, Item Price [OD-4 for Item] |
| IT-N19 | Translation write refused; control test on paris-test for HTML in a translated label (records whether the injection works) |
| IT-N20 | Flow / automation script step / Studio objects and `/api/v2/mcp` refused for it1 |

### G.2 Every alternative route for role / password / user changes

Each test runs with actors **it1, sm2, sm3, Administrator** (all must be refused) and **own** (allowed and logged). Each route is also run once with the method and request layers disabled by a test-only site flag, to prove the data layer alone refuses (C.2).

| ID | Route |
|---|---|
| AC-R01 | REST v1 `PUT /api/resource/User/<u>` roles / role_profiles / module_profile / enabled / user_type / restrict_ip / login_after / new_password / api_key / reset_password_key |
| AC-R02 | REST v1 `POST /api/resource/User` (new System User with roles; new user with no roles) |
| AC-R03 | REST v1 `DELETE /api/resource/User/<u>`; v1 `POST /api/resource/User/<u>` with `run_method` |
| AC-R04 | REST v2 `PATCH`/`PUT /api/v2/document/User/<u>`, `POST /api/v2/document/User`, `DELETE`, `GET …/copy` then POST, `POST /api/v2/document/User/<u>/method/<m>` |
| AC-R05 | `frappe.client.set_value` / `insert` / `insert_many` / `save` / `bulk_update` / `delete` / `rename_doc` on User and Has Role |
| AC-R06 | `frappe.desk.form.save.savedocs` (Save) with roles changed |
| AC-R07 | `run_doc_method` (v1 `/api/method/run_doc_method`, v2 `/api/v2/method/run_doc_method`) on User |
| AC-R08 | `cmd=` on `/` and on an `/api/` path (R10-2) for every method of this table |
| AC-R09 | token, Basic and OAuth bearer auth (ARCH-1) for AC-R01/R05/R24 |
| AC-R10 | Data Import (insert and update) of User with a roles child table, Has Role, User Role Profile, User Permission, Role Profile, Custom DocPerm; refusal row written by the job (`audit_log.defer` → queue) |
| AC-R11 | Data Import `download_template` / Data Export of User: no level-1 fields (api_key, reset key) in the file |
| AC-R12 | rename of a User (desk dialog, `frappe.client.rename_doc`, `frappe.model.rename_doc.update_document_title`, merge into an accountant) |
| AC-R13 | Role Profile: edit the roles of a profile carried by someone else; create a new profile with Accounts User and assign it; confirm the background cascade never runs |
| AC-R14 | Module Profile edit + cascade |
| AC-R15 | Role: create, rename, set `disabled` (the `db.delete` path, A1-24), set `two_factor_auth = 0` on System Manager/PARIS IT, change `desk_access`, delete; `Role.replicate_role` |
| AC-R16 | Domain Settings deactivate a domain (A1-25) |
| AC-R17 | Role Permission Manager page: `add`, `update` (incl. `impersonate`, `import`, `export`), `remove`, `reset`; Custom DocPerm via REST/Data Import |
| AC-R18 | User Permission: REST, `add_user_permissions`, `clear_user_permissions`; derived `branch_sync` after an owner POS Profile change is allowed and logged with `derived_from` |
| AC-R19 | `generate_keys` for another user and for oneself (both refused for non-owners; owner: refused for the owner account itself per OD-8) |
| AC-R20 | `change_password(user, new_password)` |
| AC-R21 | `update_password` with a key for a sensitive target (key planted by bench to simulate R10-1): refused; **the old password still works afterwards** (transaction rollback proof); normal user with a legitimate key: allowed |
| AC-R22 | guest `reset_password` for owner / accountant / it1 / sm2: generic response, no Email Queue row, `reset_requested` row (refused); for a normal cashier: allowed [OD-12] |
| AC-R23 | `set_first_password` with an `Authorization` header and for another user |
| AC-R24 | `reset_otp_secret` for another user |
| AC-R25 | `impersonate` (direct; after a Custom DocPerm granting `impersonate` was attempted; Administrator) |
| AC-R26 | OAuth Bearer Token / Authorization Code insert for another user; OAuth Client with `skip_authorization` |
| AC-R27 | DocShare: a user shares his own User (write) with it1, then it1 sets that user's `new_password` / roles |
| AC-R28 | User Invitation create and accept with roles |
| AC-R29 | `sign_up` with signup disabled/enabled (only a Website User, no desk role) |
| AC-R30 | Social Login Key / LDAP Settings create or edit (role mapping) |
| AC-R31 | System Settings security fields via REST, `frappe.client.set_value`, `bulk_update`, Data Import |
| AC-R32 | Email Account change [OD-2] |
| AC-R33 | Customize Form / Property Setter making `User.roles` or `PARIS Settings.owner_account` level 0 |
| AC-R34 | Server Script / System Console availability: server scripts disabled → `safe_exec` refused for everyone; System Console SQL refused for it1/sm2 (the owner may use it, logged) |
| AC-R35 | Print Format Jinja route (IT-N07) by sm2 |
| AC-R36 | impersonation session (Administrator impersonates `own`, then tries AC-R01): refused, the row names Administrator |
| AC-R37 | `/api/v2/mcp` and Flow tools performing a User save |
| AC-R38 | concurrency: two simultaneous role saves (owner + sm2); the result holds only the owner's change and exactly one refusal row |

### G.3 D01 / D-036 regression

| ID | Test |
|---|---|
| D41-01 | review 10 D01 unchanged (sm3 self-grants Accounts User; sm2 creates an accountant; sm2 sets `acm`'s and `gr`'s password): every step refused, figures still closed, rows logged. **Expectation change only, no step removed** (D-035 practice) |
| D41-02 | an accountant without a designation (role given by bench): figures closed, `access_change` from bench visible in the digest |
| D41-03 | designated accountant who also holds System Manager or PARIS IT: refused at assignment `[ADMIN_NOT_ACCOUNTANT]`; if forced by bench: figures closed |
| D41-04 | designation bound to id + creation: rename / delete + re-create the same id → no figures (R9-3 pattern) |
| D41-05 | the owner still reads every figure; the owner impersonated by Administrator does not |

### G.4 Audit-log and digest assertions

| ID | Test |
|---|---|
| AU-01 | every G.2 refusal: exactly one row, fields of D.3 filled, secrets masked |
| AU-02 | every allowed owner change: one `access_change` row with before/after |
| AU-03 | PARIS Audit Log update/delete via REST v1/v2, client, Data Import, Customize Form, Property Setter (permlevel), Custom DocPerm (delete right): refused |
| AU-04 | hash chain: an edit of one row by bench SQL → `chain_check` fails in the next digest, top line |
| AU-05 | deleting the last N rows by bench SQL → the off-box head mismatch is detected (simulated channel) |
| AU-06 | refusal inside a Data Import job is recorded (queue path) |
| AU-07 | owner-account attempts produce one row (owner_guard + access_control do not double-log) |
| DG-01 | digest of the test day contains sections D.5 (1)–(9) with the rows of AU-01/02 |
| DG-02 | an Administrator login appears; three failed logins of `acm` appear |
| DG-03 | missing previous digest → warning line |
| DG-04 | only the owner/PARIS Owner/Administrator read the digest; it1/sm2 refused |

### G.5 Emergency recovery drill

| ID | Test |
|---|---|
| ER-01 | O-B wrong code ×5 → lockout; rows; alert |
| ER-02 | O-B right code → O-C starts; alert rows per channel (test channel stub); it1 cannot see the request or its link |
| ER-03 | the owner cancels during the delay → no reset possible with the issued link |
| ER-04 | delay passes → link works once and in 15 min only; new password; 2FA re-enrolment forced; old sessions, API keys and OAuth tokens invalid |
| ER-05 | it1 / sm2 / Administrator (UI) try to start, shorten (edit the delay setting), approve or complete a recovery: refused and logged |
| ER-06 | O-A bench command: logged as `owner_recovery` with `auth_method = bench`; off-box alert |
| ER-07 | raw `bench set-password <owner>` (no PARIS command): `fingerprint_mismatch` in the next check and digest |
| ER-08 | after recovery, the review 9/10 owner tests (O01, O02, X01) still pass |

### G.6 Migration and lock-out

| ID | Test |
|---|---|
| MIG-01 | in `audit` mode nothing is refused and every would-refuse is logged |
| MIG-02 | in `enforce` mode the owner still creates a user, changes roles and edits a Role Profile (cascade completes) |
| MIG-03 | the mode cannot be lowered by REST (it1, sm2, Administrator, the owner); bench can, logged |
| MIG-04 | with `owner_account` empty: Administrator is the authority (D-033); sm2 is not |
| MIG-05 | rollback: mode `audit` + `remove_role_perms` restores the previous behaviour without deleting audit rows |

### G.7 Regression

REG-01: the full paris_audit suite, review2, review3, review3rt, review4–review10, pos-api, pos-ui and paris-erp, with **no test removed or weakened**. Only expectations that D-041 changes (D01, and any test expecting a non-owner System Manager to create users or change roles) are updated, in their own commit, for the independent reviewer to check (the D-035 practice). REG-02: the Upgrade Gate (D-039 (2)) gets a new watch-list: the whitelisted methods of A1-13..A1-29 and C.2, `user.json` permlevels, `core_doctypes_list`, `validate_reset_password` call sites, and `frappe.db.delete("Has Role")` call sites. A change in any of them fails the gate.

---

## H. Open decisions for the owner, effort and risks

### H.1 Decisions (numbered)

| # | Decision | Recommended | Pros | Cons |
|---|---|---|---|---|
| OD-1 | Technician shell/server access | **None**; temporary supervised account only for planned work | removes T2 | the owner (or a hired admin) does OS upgrades and restarts |
| OD-2 | Email Account / Email Domain write for PARIS IT | **No** (read only) | removes mail rerouting (T3) | the owner changes SMTP settings himself |
| OD-3 | Print Format / Letter Head / customisation in production | **Owner imports approved designs** (B.4) | no Jinja data read, no JS injection | slower; needs the request screen (OD-14) or a manual import by the owner |
| OD-4 | Item master data for PARIS IT (`PARIS IT Items`) | Yes, without Warehouse/prices/delete | the technician helps with items and barcodes | item data (cost fields read-only) visible; mass import possible (logged) |
| OD-5 | PARIS IT may **disable** (never enable) a user in an emergency | Yes, logged, top of digest | fast response to a compromised cashier | can be used to disrupt (DoS); visible next day |
| OD-6 | Recovery delay and channels | 48 h; WhatsApp + SMS + e-mail + a backup contact | time to react | the owner waits 48 h when it is really him |
| OD-7 | Fresh 2FA ("sudo") for owner security changes and approvals | Yes, re-prompt if the last 2FA was > 10 min ago | stops a stolen open session | one more prompt; needs a PARIS re-auth page (Frappe has no built-in step-up) |
| OD-8 | Owner account holds no API keys / OAuth tokens | Yes | token auth skips 2FA (A1-15) | integrations use separate, non-sensitive service accounts |
| OD-9 | Accountant exemption by owner designation (C.6) | Yes | defence in depth against any missed route | the owner maintains one more list |
| OD-10 | Administrator web login | **Blocked except from the server/localhost** | the most powerful identity is unreachable from the internet | break-glass needs server access |
| OD-11 | Error Log for PARIS IT | Raw read with IT-N14 proof; switch to a redacted PARIS view if IT-N14 finds secrets | diagnostics | traceback content risk |
| OD-12 | E-mail password reset for sensitive accounts | **Disabled** | removes mail interception (T3) | the owner resets accountants and managers himself |
| OD-13 | Self-service password change by ordinary users | Keep | normal usability | none significant |
| OD-14 | Build the PARIS Access Request screen now or later | Later (after the guard is verified) | smaller first batch | until then, the owner applies changes himself |
| OD-15 | Who reads the access part of the digest and the audit log | Owner + chief accountant (D-029) for the log; owner only for the access digest | least knowledge | — |
| OD-16 | Second trusted person for O-A | name one person (not the technician) | real two-person rule | must be available |

### H.2 Effort

| Part | Size |
|---|---|
| `access_control` guard (registry, delta, authority, derived flows, method wrappers, request rules), `owner_only_figures` redesign, accountant designation | **M** |
| PARIS IT role, Custom DocPerms, field allow-list, `it.health` / `email_status` | **S/M** |
| Audit-log fields, hash chain, off-box heartbeat, digest section | **M** |
| Recovery (sealed code, delayed flow, alerts, bench command, fingerprint) | **M/L** |
| Migration modes and inventory | **S** |
| Tests (≈ 110 checks across G.1–G.6 + regression) | **L** |
| Access Request screen (later, OD-14) | **M** |
| **Total (without OD-14)** | **L** |

### H.3 Risks

1. **Owner lock-out**: mitigated by the audit phase (F2), the owner/bench exemptions, MIG tests and the recovery paths. Residual: a mistake in `is_owner()` would lock everyone out of security changes. The bench path stays.
2. **Legitimate flows refused**: Role Profile cascade, branch sync, migrate/patches, LDAP/social login (off), invitations, the setup wizard. Mitigated by audit mode and derived flows; each new flow needs a test.
3. **Upgrade drift**: new Frappe methods acting on users (v16 added `set_first_password`, User Invitation, Flow/Studio) would bypass a method list. The data layer reduces this; the Upgrade Gate watch-list (REG-02) catches the rest.
4. **Performance**: `changed_parts()` runs one `SELECT *` plus one query per child table on each guarded save. That is negligible for User/Role saves; registry checks use a set lookup.
5. **Residual data-read surfaces held by the owner**: every Jinja template is a full-read surface. The owner must review imports (B.4), because the guard cannot judge template content.
6. **Shell/DB**: not preventable by the app (E.5). Detection depends on the off-box heartbeat being watched.
7. **Technician productivity**: PARIS IT is deliberately narrow; more tasks move to the owner or to the request flow (OD-14).
8. **Test-only evidence**: per the Quality Gate, CI on paris-demo/paris-test does not prove production behaviour (hosting, mail, WhatsApp channels). The recovery alert channels need a manual drill on the real channels before any production use.

---

## Appendix 1. PARIS code touched by the design (for the later implementation; nothing changed now)

- `hooks.py:78-90` (User, Role Profile, Has Role doc_events), `:99-101` (before_request, auth_hooks), `:143` (after_request), `:148-180` (override_whitelisted_methods), `:181-186` (R10-3 account doctypes).
- `owner.py:21-40` (owner_account, is_owner), `owner_guard.py:27-202` (allow-list, check, changed_parts, validate_user, validate_account_doc, validate_role_profile, route).
- `roles.py:24-194` (allow-lists, cashier-not-accountant, `listed_users_outside_allow_list`).
- `blind.py:106-139` (ACCOUNTING_ROLES, owner_only_figures), `:512-560` (after_auth, before_request; limits check at `:546`).
- `audit_log.py:13-89`, `paris_erp/doctype/paris_audit_log/paris_audit_log.py:9-15`.
- `exceptions_report.py:30-52` (READERS, is_reader), `:189-241` (digest build).
- `install.py:69-151` (roles, level rules, ensure/remove role perms).
- `branch.py:364-406` (sync_user_permissions, on_pos_profile_change, resync).

## Appendix 2. Not verified at runtime (needs the tests named)

- Print Format `<script>` executing in the desk print view (IT-N09).
- The throw at `user.py:1095` rolling back the `__Auth` update in the same transaction (AC-R21).
- HTML injection through Translation (IT-N19).
- Whether Error Log rows contain secrets in practice (IT-N14).
- The exact behaviour of v16 Flow/Studio/automation objects under the guard (IT-N20, AC-R37). They were read only at the permission-helper level (`flow/permissions.py`, `automation_engine/actions/core.py:458-467`).
