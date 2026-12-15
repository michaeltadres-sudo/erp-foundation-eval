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

## Owner decisions, 28 Nov 2026 06:20 (Michael approved the lead's proposed defaults)
1. **A new customer's credit limit is 0.** A customer the cashier creates gets no credit until a manager sets a limit
   (`PARIS Settings.default_credit_limit` is removed). Offline credit for such a customer is still accepted at sync (05:08
   decision) and logged as a `credit_limit_exceeded` Sync Issue (reason "no credit limit"). Tests P10, P36.
2. **Discount cap by role.** `POS Profile.paris_max_discount_percent` (cashier) and `paris_max_discount_percent_manager`
   (users with the **PARIS Branch Manager** role). `Sales Manager` is deliberately NOT treated as a manager: ERPNext 16
   lets only Sales Manager open and close a POS shift, so every cashier holds it (see question Q4b). Test P48.
3. **Cash-move reasons are a fixed list** (`PARIS Cash Move Reason`, each mapped to an account). Tests P19, P20.
4. **Loyalty is earned only when the customer has a name and a valid mobile;** a walk-in earns nothing
   (`dont_create_loyalty_points=1` otherwise). Test P49.
5. **Gift cards:** no expiry for now (P24b); a return refunds each payment to where it came from (P38). Provisional
   until the accountant reviews the gift-card accounting.

## Owner rule: never drop an offline sale (lead, 28 Nov, review finding 4)
An offline sale that cannot be posted as it is (synced on another day, before or outside the open shift, by a cashier
who does not own the open shift, at an implausible time, over stock, over the discount cap, with a price that does not
balance, with a redemption, or failing any other check) is **never refused or lost**: it is saved as a **Draft** Sales
Invoice with its original date and data, outside any shift (`is_created_using_pos=0`, so nothing reaches today's
ledger or closing), and a **PARIS Sync Issue** keeps the full payload for the manager/accountant. Only an entry that
is not marked offline (`NOT_OFFLINE`), has no uuid, or comes from a user who is not a cashier of the profile is refused.

## Owner decision D-034 — who sees sales figures is set by the owner, per person

- **Default:** every cashier and every branch manager is blind (D-025 #6, D-032 (3)), exactly as before.
- **The grant:** the doctype **PARIS Figures Grant** (Arabic: "صلاحية رؤية أرقام المبيعات"; fields: المستخدم / User, السبب / Reason,
  منحها / Granted by, تاريخ المنح / Granted on). To grant: the owner opens the list (search "PARIS Figures Grant"), presses
  "New" (جديد), picks the person, writes the reason (at least 10 characters) and saves; to remove: opens the row and presses
  Delete (حذف). One row = one person.
- **Who may:** only the designated owner account (`owner_account`, D-033). Administrator, any other System Manager, the chief
  accountant, a branch manager and a cashier are refused (`[OWNER_ONLY]` or no permission) on every route, because the check is on
  the document (insert, save, delete, rename): /api/resource, /api/v1/resource, /api/v2/document, frappe.client.*, set_value,
  bulk update / delete, Data Import. A refused attempt is logged.
- **What a granted user sees:** the sales and totals of his OWN branch (SUM / COUNT over Sales Invoice and the shift documents,
  group-by counts, list-view counts), limited by the branch permission conditions. Other branches stay closed, and so does every
  company-wide figure (account balances, reports, number cards and charts, GL / Payment / Journal reads, the Customer overview,
  the Company counts: D-033).
- **His own drawer stays blind:** the grant applies only while he has NO open shift of his own. While his shift is open, every figure
  route is blind again, `shift_summary` is refused and the closing preview shows no expected amount; after the shift is closed the
  figures return. (This is how "expected cash of the shift he is closing is revealed by no route" is enforced: a branch total includes
  that drawer's sales, so it cannot be allowed while the drawer is open.)
- **Log and effect:** every grant and removal is a PARIS Audit Log row (`figures_grant`: who, for whom, when, before / after, reason)
  and appears in the daily exceptions digest. The table is read on every request, so a removal applies at once.


### D-035 - shift boundaries for a granted user

The "may see figures" grant applies only while the user has no open shift. From the instant his POS Opening Entry is
submitted he is blind on every route the blind count covers (the same list as an ungranted cashier). A draft POS
Closing Entry, a refused or failed close, or a closing the owner cancelled afterwards (the shift is Open again) do not
restore figures; only a submitted, valid closing does, and then only his own branch (not another branch, not
company-wide, not balances or reports). If the owner removes the grant during the shift, he stays blind after closing.
Data Import cannot create, change or remove a grant: the doctype is not importable as shipped, and even if a System
Manager makes it importable the controller refuses and logs everyone but the designated owner account.


## Review 9 fixes (R9-1 .. R9-6)

**R9-1 shift state is derived, never typed.** `POS Opening Entry.status` / `pos_closing_entry` are allow-on-submit in ERPNext. A save
of a submitted opening entry (any route: resource, v1, v2 PUT / PATCH, `frappe.client.set_value` / `save` / `bulk_update`, `savedocs`, the
`cmd` route, Data Import update) is accepted only if it writes the state derived from the closings (a submitted, not failed POS Closing Entry
of that shift gives `Closed` + that closing, none gives `Open`), which is what ERPNext's own closing and cancel path writes. Anything else is
refused (`[SHIFT_STATE]`, Administrator included) and logged (`control_change_refused`, real actor). A shift is also *open* for the PARIS rules
(blind count, `close_shift`, one open shift) while it has no submitted closing, whatever its status field says (`shift_guard.open_shifts`).

Allow-on-submit fields of the money / shift documents (ERPNext v16.60.0), and what is done with each:

| Document | Guarded after submit (refused on every route) | Allow-on-submit but not money, branch or shift state (not guarded) |
| --- | --- | --- |
| POS Opening Entry | `status`, `pos_closing_entry` (only the derived state is accepted) | - |
| POS Closing Entry | `status` | `paris_exception_reason` (the owner's logged reason for a cancel) |
| Sales Invoice / POS Invoice | `cost_center`, `project`, `loyalty_redemption_account`, `cash_bank_account`, `account_for_change_amount`, `write_off_account`, `unrealized_profit_loss_account`, `additional_discount_account` | `po_no`, `po_date`, `letter_head`, `group_same_items`, `select_print_heading`, `sales_team` (table), `from_date`, `to_date`, `auto_repeat`, `update_auto_repeat_reference`, `consolidated_invoice`, `dispatch_address_name`, `dispatch_address`, `title` |
| Sales Invoice Item / POS Invoice Item | `income_account`, `expense_account`, `cost_center`, `project`, `discount_account` | `service_stop_date`, `actual_batch_qty`, `actual_qty`, `page_break`, `company_total_stock` |
| Sales Taxes and Charges (rows) | `account_head`, `cost_center`, `project`; rows added or removed | - |
| Sales Team (rows) | `sales_person`, `allocated_percentage`, `allocated_amount`, `commission_rate`, `incentives`; rows added or removed | `contact_no` |
| Packed Item, Sales Invoice Timesheet | - | `actual_qty`, `projected_qty`, `ordered_qty`, `page_break`, `timesheet_detail` |

`shift_guard.unaccounted()` lists any allow-on-submit field of these documents that is in neither column; a test (D36_02) requires it to be empty,
so a field added by an ERPNext update shows up there.

**R9-2 the owner account is protected.** While `owner_account` is designated, only that account (signed in as himself, not through an
impersonation session) changes its password, email, username, enabled flag, user type, roles / role profile, API key / secret, login window and IP
restriction, deletes or renames it, resets its 2FA secret, or is impersonated. Administrator and every other System Manager are refused on every
route (`[OWNER_ACCOUNT]`, logged with the real actor). An audit row written during an impersonation session names the impersonator as the user
and carries `impersonated_by` / `acting_as` in its details. A person acting as the owner through impersonation is not the owner (`owner.is_owner`).
**Lost owner account (recovery):** server access only. On the bench console (`bench --site <site> console` or `bench execute`: no web request and
no background job) the change is allowed and every change to the owner account is written as a PARIS Audit Log row `owner_account_change`.
Then designate the new account as described under D-033.

**R9-3 a grant follows the person.** When a user ID that holds a figures grant is renamed, the grant is dropped with the rename and logged (`figures_grant`, action removed,
via user rename); the owner grants again to the new id. `has_figures_grant` also requires the grant's `user` field to equal the id, so a stale row is never a grant for whoever carries the id.

**R9-4** `frappe.desk.notifications.get_open_count` is re-counted with the user's own permissions (his branch's documents) for every branch
user, for every doctype, and its per-day timeline is removed. A count of a linked table that cannot be tied to one link field is shown as 0.
**R9-5** the rules of `before_request` apply on the legacy `cmd=` route for any path. **R9-6** `download_template` with `export_records` other
than `blank_template` is refused to branch staff on every route (reportview and report exports were already refused).

**R9-3 (stable identifier).** The grant also records `user_creation`, the creation time of the User record it was made for (set by the server at
grant time, never typed; only the owner changes a grant). `has_figures_grant` requires the grant's `user` field to equal the id AND the recorded
creation time to equal the creation time of the record that now carries the id, so a deleted and re-created id, a stale row or a renamed-into id
never inherits a grant. A grant made before this rule (no creation time) is not a grant until the owner grants again.

## Owner decision D-036 - the company's volume of activity is for the owner account only

While an owner account is designated (D-033), the company-wide indicators are closed to the designated owner's peers: Administrator and a System
Manager who is not the owner and holds no accountant role (an Accounts Manager / Accounts User keeps his accounting reports). They keep every
technical duty (users, roles, settings, doctypes, backups, plain document lists and single documents). Closed on every route (/api/resource, v1,
v2, `frappe.client.*`, reportview, the `cmd` route, desk getdoc): Company open counts; the Company's figure fields (`transactions_annual_history`,
`total_monthly_sales`, `sales_monthly_history`: removed from the Company document, refused in a list / value / filter naming them or `*`); the goal
graph; Number Card and Dashboard Chart results; stock / balance chart sources and balance methods; group-by, sidebar, stats, filter-dashboard and
counts over the money doctypes; SUM / COUNT in any syntax over the money doctypes; Accounts / Selling reports. Refusal: `[COMPANY_FIGURES]`, logged
(`control_change_refused`, details.control "company-wide figures") under the actor. Before an owner is designated Administrator is the owner (nothing
is closed). Not covered: a plain list of rows (one row each) is a technical read and stays open.

## Independent review 13 fixes (R13-1, R13-2, R13-3)
**R13-1 MCP and Flow are open to the designated owner only (D-041 direction).** `/api/v2/mcp` (tools/call `call_method`) and `frappe.flow.*` run any whitelisted
method the caller names inside a request whose path is not that method, so owner_guard.route and the other per-method rules never saw it (a System Manager who also
holds an accounting role cleared the owner's OTP secret). `blind.caller_named_rule`: anyone but the owner (Administrator while none is designated) is refused
(`[OWNER_ACCOUNT]`) and the attempt is a PARIS Audit Log row (`control_change_refused`, `(MCP / Flow)`); for the owner the named method is run through
`blind.apply_rules` as a second layer. Restricted users and owner-only-figures users keep their earlier refusals.
**R13-2** the static check `no_exact_comparison_with_the_owner_account` follows the owner account by data flow (assignment, unpacking, walrus, `in` over a tuple / list /
set, dict keys, `__eq__` / `__contains__`) to any exact comparison; CI step U05 (the reviewer's) plants eight such shapes. **R13-3** the router-parsing test asserts the
concrete empty method for a non-method path.

## Independent review 12 fixes (R12-1, R12-2, R12-3) - implementation on `paris-audit`
(R12-4 the owner's roles changed through a role disable / merge, a Module Profile or a Property Setter, and R10-4, R11-1, R11-4, R11-6 wait for the owner's
decision D-041 and are not changed.)

**R12-1 one account, however its id is typed.** MariaDB matches a user id case-insensitively and ignores trailing spaces, and Frappe's rename / merge / link
code finds the record that way, so a comparison of ids by `==` is not the comparison the database makes (a rename of the owner typed in UPPER CASE passed
`owner_guard.protected`). `owner.same_user(a, b)` resolves each id to the stored name (`owner.stored_name`) and compares strip + casefold; it is used by
`owner_guard.protected`, `owner.is_owner`, the owner-only checks of `limits`, the figures grant (`blind.has_figures_grant`, `PARIS Figures Grant.validate`).
Session users are already stored names; only ids typed in a request (rename_doc old / new name, impersonate, reset_otp_secret, grants) needed it.

**R12-2 a method named in an argument runs under the rules of that method.** `frappe.model.mapper.make_mapped_doc` / `map_docs` (`method`),
`frappe.desk.treeview.get_all_nodes` (`tree_method`), `frappe.desk.search.search_widget` / `search_link` / `frappe.client.validate_link_and_fetch` (`query`) and
`frappe.handler.upload_file` (`method`) call another whitelisted method with arguments taken from other parameters, so the rules keyed on the request (doctype,
field specs in `fields` / `fieldname`, the method) saw a harmless dispatcher (`map_docs(method="frappe.client.get_value", target_doc='[{"SUM": ...}]')` gave a
blind cashier his shift total and Administrator the company total). `blind.guard_dispatch` computes the arguments the inner method really gets
(`blind.DISPATCH_ARGUMENTS`, bound to its signature) and runs the whole rule set on them (`blind.apply_rules`, the same function `before_request` uses): a
test-module method is refused, a guarded method keeps its rules, an aggregate over a money doctype is refused for the blind cashier and for every non-owner.
It runs in `before_request` (every route, `cmd=` on `/` included) and in `override_whitelisted_methods` wrappers (`guarded_methods.DISPATCHER_METHODS`), so it
also holds where a dispatcher is reached without a request. `upload_file` is a guest route and is guarded in `before_request` only. **Flow** (the agent's
`call_api` / `run_action` tools, `frappe.flow.*`) and **MCP** (`/api/v2/mcp`, `tools/call`) run any whitelisted method the caller names with the caller's
arguments: closed to every user the blind count or the company-figure rule applies to (cashier, branch manager, Administrator and System Manager who are not the
owner). CI step "Alias scan" now also runs `paris_erp.dispatch_scan` (AST: every whitelisted function that hands a parameter-derived value to
`get_attr` / `frappe.call` / `override_whitelisted_method` / `run_method` or to another dispatcher) over every installed app and fails when a dispatcher is
neither routed through `guard_dispatch` nor in `alias_scan.NOT_DISPATCHERS` (reviewed, with the reason).

**R12-3 the method is resolved as the router resolves it.** `blind.raw_method_of` copies Frappe's parsing: v1 (`/api/method/<path:method>`, `/api/v1/method/...`)
runs `method.split("/")[0]` (so `/api/method/<m>/x` is `<m>`); v2 has `/method/<method>` and `/method/<doctype>/<method>` (the doctype's controller module) and
nothing longer; `cmd=` wins over any path. A name without a dot is Frappe's deprecated shorthand (looked up in `frappe.handler`): `canonical_method` resolves it
(`upload_file`, `run_doc_method`, ...), then by function identity as before (R11-3).

## Independent review 11 fixes (R11-2, R11-3, R11-5, TI-1, CC6a) - implementation on `paris-audit`
(R11-1 email-link login / Email Account / System Settings / reset-password commit, R11-4 Jinja templates with SQL, R11-6 Administrator Stock Ledger report and
R10-4 wait for the owner's decision D-041 and are not changed.)

**R11-2 merge into the owner.** `owner_guard.before_rename` checks the old AND the new name: a rename or merge whose old or new name is the owner account is
refused on every route (a merge rewrites every link to the old user onto the new name by SQL, so it moved OAuth tokens and User Permissions).

**R11-3 rules follow the function.** `blind.method_of` resolves the requested method to the guarded method that is the same function object
(`blind.canonical_method`; `frappe.get_attr` returns one object for every module that imports a whitelisted function, e.g. `data_import.get_count` is
`reportview.get_count`, `print_format.run` is `query_report.run`). A method of a test module (`frappe.tests.*`, `erpnext.tests.*`, any `*.test_*`
module) is refused for everybody (`[TEST_MODULE]`). CI step "Alias scan" (`paris_erp.alias_scan.report`): finds every alias of a whitelisted function by
AST (module-level `from X import name`, chains followed) and fails when an alias of a guarded function does not resolve to the guarded method.

**R11-5 every Role Profile.** Editing the roles of any Role Profile the owner carries (`role_profile_name` and every `User Role Profile` row) is owner only.

**TI-1.** `tests/paris/audit_static.py` exits 1 on a failed check and the static step keeps that exit code; a CI self-test plants a failing static check and
asserts the step would fail. No line of the four workflow files contains the literal text of a failed check (the word comes from `$FW`), and the
feature-off negative control of paris-erp is printed as `NEGCTL-CHECK` / `NEGCTL-RESULT`, so a log grep of `CHECK ...=FAIL` / `RESULT` finds only executed checks.

**CC6a.** `paris_concurrency.has_deadlock` matches the deadlock error type / text (`QueryDeadlockError`, "Deadlock found") in the error of a request that failed only.

## Independent review 10 fixes (R10-1 .. R10-3, R10-5 .. R10-8) - implementation on `paris-audit`
(R10-4, a System Manager giving himself accounting roles / creating accountants / setting passwords, waits for an owner decision and is not changed.)

**R10-1 / R10-3 the owner's User record is an allow-list.** While an owner is designated, any field or child row of that User record (and of
the documents below) that differs from the stored record is refused when the actor is anybody but the owner himself (not through an impersonation),
unless the field is on the harmless list in `owner_guard.HARMLESS_USER_FIELDS` (modified, modified_by, last_login, last_active, last_ip,
last_known_versions, language, time_zone, desk_theme, mute_sounds, thread_notify, send_me_a_copy, allowed_in_mentions, banner_image, user_image,
bio, location, interest, gender, birth_date, the name fields). Everything else is refused, `reset_password_key` and
`last_reset_password_key_generated_on` included, and every child table (roles, social logins, user emails, defaults, blocked modules). The same
rule applies to an OAuth Bearer Token, an OAuth Authorization Code, a User Permission and a Contact that names the owner account (a Guest session, the
OAuth token endpoint, is not a person and is not refused), and to editing the roles of the Role Profile the owner carries. Each refusal is a
`control_change_refused` row under the real actor. Lost-owner recovery is unchanged (bench console only, logged). Not covered here: an external
login provider (LDAP, social login key) that signs in as the owner by itself; that is a deployment decision.

**R10-2 `cmd` wins.** Frappe runs `form_dict.cmd` before it routes an `/api/` path. `blind.method_of` returns `cmd` first, on every path and verb, and
the doctype / count / document-method rules ignore the path when `cmd` is set.

**R10-5 print, export, attachment.** D-036 for a non-owner: a print of the Company (any print method or `/printview`, whichever parameter names the
doctype), a Data Import template or Data Export with data over a money doctype or the Company, `download_attachment` / `download` / `send_now` of a
Prepared Report / Auto Email Report of an Accounts or Selling report, the attachment file of such a Prepared Report, and inserting such a Prepared
Report or Auto Email Report, are refused (`[COMPANY_FIGURES]`).

**R10-6 linked documents.** `frappe.desk.form.linked_with.get` and `get_submitted_linked_docs` are wrapped (`overrides.py`): branch staff get only the
documents they may read, no hidden count, no names of other branches.

**R10-7 exports and prints.** `download_template` is an export unless `export_records` is exactly `blank_template` (omitted, empty, other case are
exports). The shift-document print rule reads `doctype` and `doc` (string, JSON, or `{doctype: [names]}`) and covers `download_multi_pdf_async`.

**R10-8 other volume.** D-036 totals / counts / groupings also cover `PARIS Gift Card`, `Version`, `Stock Ledger Entry`, `Loyalty Point Entry` and
`Sales Taxes and Charges` (`blind.VOLUME_DOCTYPES`).

## Independent review 8 and owner decisions D-033 (R8-1 to R8-9) — implementation on `paris-audit`

- **R8-1 child rows.** A child doctype (Sales Invoice Payment, Sales Invoice Item, POS Opening / Closing Entry Detail, POS Invoice
  Reference, Payment Entry Reference, Journal Entry Account, POS Profile User ...) is never written on its own: `child_guard.route`
  refuses POST / PUT / PATCH / DELETE on `/api/resource/`, `/api/v1/resource/` and `/api/v2/document/` for any child doctype, and a `"*"`
  hook (`child_guard.refuse_alone`, before_insert / validate / before_update_after_submit / on_trash) refuses a child row saved
  without its parent's save (`frappe.client.insert`, `set_value`, `delete`, bulk routes); error `[CHILD_ROW_ALONE]`. The one
  allow-listed child is `DefaultValue`. A row saved with its parent has the parent's `creation`; a row inserted on its own does not, so
  the server's expected cash (`drawer.trusted_payments`, `trusted_opening`, used by `shift_summary`, `close_shift` and the cash
  difference) counts only rows of a submitted parent that were saved with it: a row already in the database that was written some
  other way moves no figure.
- **R8-2.** `POS Profile User` rows are validated on their own (`roles.validate_pos_profile_user`): the allow-list (D-032 (2)) and the
  cashier-is-never-an-accountant rule.
- **R8-3.** `customer_overview.get_customer_overview` / `get_customer_receivables` are balance methods (refused to a blind cashier);
  document methods reachable through `run_doc_method` and `/api/v2/document/<dt>/<name>/method/<m>` are scanned (`docmethods` in
  `tests/paris/scan_aggregates.py`) and `set_advances` / `add_timesheet_data` are refused to a blind user. The scan follows helper calls
  one level. Every baseline hit has a reason (category + one line), checked by `aggregate_scan_check.py`.
- **R8-4 setup load mode.** The mode is stored in the daily digest with a warning while it is on; the install-time switch-on is a log
  row; it ends by itself after `setup_load_mode_days` (default 14) days: past its end date it counts as off at once and the daily job
  switches it off with a log row. Only the designated owner switches it on again or extends it.
- **R8-5.** A PARIS Exceptions Digest is never deleted, by anyone (Administrator included).
- **R8-6.** Mutual approvals count `approved` decisions only (a rejection is never half of a pair) inside a rolling window
  (`mutual_approval_window_days`, default 7).
- **R8-7.** A Role Profile edit that would give a listed user a role outside the allow-list fails in the editor's request and
  leaves a `control_change_refused` row in the log (written after the request, since the failed request rolls back).
- **R8-8 (D-033).** The company-wide figures of the Company (`transactions_annual_history`, `total_monthly_sales`,
  `sales_monthly_history`) are permission level 1, readable by System Manager / PARIS Owner only; `get_open_count` for Company and
  `frappe.utils.goal.get_monthly_goal_graph_data` are refused to branch users. Counts inside a branch / shift scope stay.
- **R8-9 (D-033) owner account.** PARIS Settings `owner_account` (Link to User, permission level 1). The exemption from the POS
  Profile allow-list, from the cashier-role rules and from the setup-mode restrictions belongs to this account only
  (`paris_erp.owner.is_owner`); System Manager or Administrator alone grants nothing. Setting or changing it needs a reason and is
  logged. **Safe default on a fresh install** (no owner set): only `Administrator` is the owner, it alone may set `owner_account`,
  once; afterwards only the designated owner changes it (`[OWNER_ONLY]` for everyone else). **Lost account:** a System Manager cannot
  recover it through the desk; on the server, `bench --site <site> execute frappe.db.set_single_value --args "['PARIS Settings','owner_account','']"`
  (a bench operator, logged in the server's own history) resets it so that Administrator is the owner again, then designate again.
  Review 8's K03 / S02 expectation that a second System Manager is exempt is superseded by D-033 and fails by design.

## Owner decision D-032, 29 Nov 2026 00:14 — implementation on `paris-audit`
1. **Blind count: strong, not absolute; scan after every update.** `tests/paris/scan_aggregates.py` scans the
   installed frappe / erpnext (whitelisted methods building aggregates from a doctype / chart / card, balance /
   outstanding / value methods, every `set_onload` key); `tests/paris/aggregate_scan_check.py` compares it with the
   reviewed baseline `tests/paris/aggregate_scan_baseline.json` (frappe 16.60.2, erpnext 16.60.0) and with paris_erp's
   guard lists. paris-audit.yml runs it on every build (`CHECK paris_scan ...`): a new or renamed hit fails until it is
   reviewed and either guarded or classified (`--baseline` rewrites the baseline after review). Daily monitoring of
   drawer differences continues (cash difference posting, exceptions report).
2. **Allow-list for everyone on a sales screen.** A user listed on a POS Profile holds only `roles.LISTED_ALLOWED_ROLES`
   (PARIS Cashier, PARIS Branch Manager, All / Guest / Desk User; System Manager, the owner, may be listed; Administrator)
   — checked when listing, and when the user's roles change (User, Has Role, Role Profile). Migration: an older-style
   cashier (Sales User / Stock User ...) must be given the PARIS Cashier role instead before being listed again;
   `paris_erp.roles.listed_users_outside_allow_list` (System Manager) lists who still needs it. **Test fixtures:** our
   suites already use PARIS Cashier; the reviewer's `review3_attacks.py` lists a legacy-role user (`lc`) and needs the
   same migration on its side.
3. **A manager who sells is blind-counted.** `blind.is_blind`: a branch manager with his own open shift is blind like a
   cashier on every route (reports, aggregates, server aggregates, form totals); `_sees_expected`: no expected amount
   for a profile he is selling on (preview, shift summary). A manager who is not selling still supervises his branch's
   other drawers.
4. **Mutual approvals.** `exceptions_report.mutual_approvals`: pairs of people who approved each other's requests that
   day (cash moves above the limits, cross-branch actions, return approvals): both parties, each operation with amount
   and reason; rows flagged `mutual_approval`; `daily_exceptions` returns `mutual_approvals`; the digest keeps them
   (`mutual_approvals`, `mutual_count`). Monitoring only, no block.
5. **Initial setup load.** PARIS Settings `setup_load_mode` (permission level 1, owner only, a reason for each switch,
   logged as limit_change; on after a fresh install, never switched on by a migrate). While on, and only then:
   Administrator may create customers with credit limits, and the owner may configure a new POS Profile's first limits,
   without a typed reason; each row is logged with who / when and the reason `[SETUP_LOAD] ...`. It never covers a
   change of an existing limit, cancels, approvals or any other financial operation. The daily report shows the mode.

## Independent review 7 fixes (R7-1, R7-2, chart creators) — implementation on `paris-audit`
Scans re-run on the exact versions CI runs: frappe **v16.60.2**, erpnext **v16.60.0** (`paris_erp/guarded_methods.py`).
- **R7-1 form onload.** `doc_events["*"]["onload"] = blind.strip_onload` removes money aggregates from a form's
  `__onload` for a blind cashier, after the controller's onload, on every route (desk getdoc v1 / v2). `set_onload`
  scan (76 calls) classified: **money aggregates, removed** — `dashboard_info` (Customer, Supplier, Sales Person, from
  `erpnext.accounts.party.get_dashboard_info`: billing this year, total unpaid; a `get_all` SUM outside permissions),
  `opening_invoices_summary` (Opening Invoice Creation Tool), `activity_summary` (Project hours / costing);
  **no money total** — settings flags and booleans (`make_payment_via_journal_entry`, `allow_to_make_qc_after_submission`,
  `backflush_*`, `can_update_items`, `has_reserved_stock`, `apply_tds`, `can_freeze_account`, `stock_exists`,
  work order / job card / BOM / production plan / subcontracting quantities and flags, item valuation method),
  address / contact lists, print / email / user / version / dashboard / module helpers. A blind cashier opens a
  Customer form only (his permissions); the rule is generic for every doctype.
- **R7-2 balances.** Refused to a blind cashier (any route; `blind.SERVER_AGGREGATE_METHODS`, wrappers generated in
  `overrides.py`): `erpnext.accounts.utils.get_account_balances`, `get_account_balances_coa`,
  `bank_reconciliation_tool.get_account_balance`, `bank_account.get_closing_balance_as_per_statement`,
  `account_balance_timeline.get` (chart source), `journal_entry.get_default_bank_cash_account` (returns the balance),
  `journal_entry.get_average_exchange_rate`, `journal_entry.get_outstanding`,
  `payment_entry.get_outstanding_reference_documents`, `payment_entry.get_reference_details`,
  `invoice_discounting.get_invoices`, `stock_value_by_item_group.get` (chart source),
  `quick_stock_balance.get_stock_item_details`, `sales_funnel.get_funnel_data`. Found by a second scan: whitelisted
  methods whose name or body is about balance / total / outstanding / value / chart / stats / count, or that call
  `get_balance_on`, `get_account_balance(s)`, `get_outstanding*`, `get_stock_value`, `get_stock_balance`. Not guarded:
  `get_balance_on` and `get_dashboard_info` (not whitelisted in these versions), stock **quantity** helpers
  (`get_stock_balance`, `stock_reconciliation.get_items` / `get_stock_balance_for`, `pick_list.get_item_details`,
  `get_latest_stock_qty`: quantities a cashier already sees for his branch), methods on a document (`self`), account
  / party / company lookups without amounts, counts (`get_count`, `get_reconciled_count` ...).
- **Chart / card creators** (`create_dashboard_chart`, `create_report_chart`, `add_chart_to_dashboard`,
  `create_number_card`, `create_report_number_card`, `add_card_to_dashboard`) insert with ignore_permissions: refused
  to every branch user (`[PERMISSION]`).
- Residual: a future version may add other server-side totals; re-run the two scans on each upgrade.

## Independent review 6 fixes (R6-1, R6-3) — implementation on `paris-audit`
- **R6-1 aggregates built on the server.** Frappe 16 offers no supported hook at query execution that sees the
  executed fields: `permission_query_conditions` (the only per-query hook, in both `frappe.model.db_query` and
  `frappe.database.query.Engine`) receives the user and doctype only. Without editing core (or monkey-patching it, which
  we do not do), the request-side check (fields / fieldname / pluck / group_by / distinct, every route) and the
  money-doctype query hook stay, and the whitelisted methods that build an aggregate **on the server** are guarded at
  the method (`blind.SERVER_AGGREGATE_METHODS`, refused to a blind cashier; `override_whitelisted_methods` →
  `paris_erp/overrides.py`, every route). They were found by an AST scan of the frappe v16.60.2 and erpnext v16.60.0
  sources (the exact versions CI runs; re-run in review 7) for `@frappe.whitelist` methods taking a doctype / chart /
  card and an aggregate, field or group-by input (43 hits). Guarded now:
  `frappe.desk.doctype.number_card.number_card.get_result`, `...number_card.get_percentage_difference`,
  `frappe.desk.doctype.dashboard_chart.dashboard_chart.get`, `frappe.desk.reportview.get_stats`,
  `frappe.desk.reportview.get_filter_dashboard_data`, `frappe.workflow.doctype.workflow.workflow.get_workflow_state_count`,
  `frappe.desk.notifications.get_open_count`, `frappe.core.doctype.data_import.data_import.get_export_count`,
  `erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get` (in addition to
  review 3: closing helpers, query_report run / export, prepared reports, reportview export / sidebar stats, listview
  group-by count). Other scan hits are already covered or carry no money aggregate: `frappe.client.get_list` /
  `get_value` / `frappe.desk.calendar.get_events` / `frappe.www.list.get_list_data` (field specs in the request: request
  check and query hook), `frappe.client.get_count` (a count, open by design), link-search queries of
  `erpnext.controllers.queries` and of account / journal entry / RFQ / material request (search results, no totals),
  `payment_entry.get_payment_entry` / `get_reference_details`, `journal_entry.get_payment_entry_against_order`,
  `unreconcile_payment.*`, `production_plan.get_items_for_material_requests` (need accounting / manufacturing rights a
  cashier lacks), form / print / customize helpers (`save_report`, `download_multi_pdf`, `create_custom_format`,
  `grid_import.*`, `get_data_for_custom_field`, `customize_form.*`, `global_search_settings.*`,
  `automation_engine.get_param_options`, `client.get_password` / `get_single_value` / `set_value`). **Residual:** a new
  Frappe / ERPNext whitelisted method that builds an aggregate on the server would need adding to the list; the scan
  script is the check to repeat on each upgrade.
- **R6-3** tatweel (U+0640) and Arabic diacritics (U+064B-U+065F, U+0670) are removed before the reason rules.
- **R6-2 recorded only (owner decision pending):** allow-list versus deny-list for users listed on a POS Profile
  without the PARIS Cashier role (review 6 F2c: HR Manager, Purchase User, Website Manager are not on the deny-list).

## Independent review 5 fixes (F1b, F2, F4) — implementation on `paris-audit`
- **F1b aggregates in any syntax.** `blind._spec_aggregate` treats as an aggregate any field spec with a function in text
  (`sum(x)`, `SUM(x) as t`, `distinct x`), any Frappe 16 dict spec (`{"SUM": "x"}`, `{"COUNT": "*"}`, alias dicts),
  nested or JSON-encoded, in `fields`, `fieldname` or `pluck`, and any `group_by` / `distinct`. Enforced twice: in
  before_request for every route, and **at the query**: the permission query hook of the money doctypes
  (`branch._query` → `blind.guard_aggregate_query`) refuses a blind cashier's permission-checked list / value / count
  query whose request asks for an aggregate, whatever route or syntax reached it.
- **F2 everyone listed on a POS Profile.** A PARIS Cashier holder: the strict allow-list (PARIS Branch Manager is an
  allowed combination). A user listed **without** PARIS Cashier (an older-style cashier): none of
  `roles.LISTED_DENIED_ROLES` (Auditor, PARIS Owner, Accounts User / Manager, Stock / Item / Purchase / Sales Master /
  Report / Dashboard / Workspace managers, Analytics), at listing time or later. System Manager (the owner opening a
  shift) may be listed. **Not a full allow-list for older-style cashiers**: the reviewer's own review 3 setup lists a
  legacy Sales User / Sales Manager / Stock User cashier and the owner; moving every cashier to PARIS Cashier would let
  the strict allow-list cover everyone (lead to decide).
- **F4 reasons.** Reasons made only of 1-2 letter pieces are refused; the Arabic keyboard rows count as keyboard runs;
  Arabic / English "I don't know" and no-reason phrases (مش عارف، معرفش، بدون سبب، لا يوجد، اي حاجة، ولا حاجة ...)
  and fillers (ليه، بقى، كده، عادي ...) do not count as words. Remaining risk: three real but empty words still pass
  (e.g. a plausible but false sentence); the owner's daily review of the report remains the control.
- **Recorded only (owner decision needed):** a branch manager who also sells is not blind-counted; two managers can
  approve each other's cash-outs; the Administrator data load (first credit limits, first profile limits) is logged
  without a reason.

## Independent review 3 / 4 fixes (F1-F6) — implementation on `paris-audit`
- **F1 every API route.** `blind.method_of` reads the method of `/api/method`, `/api/v1/method`, `/api/v2/method` and
  `/api/v2/method/<doctype>/<method>`; resources of `/api/resource`, `/api/v1/resource`, `/api/v2/document` and
  `/api/v2/doctype/<dt>/count`. Enforced **at the method** too: `hooks.override_whitelisted_methods` points the ERPNext
  closing helpers (get_invoices, make_closing_entry_from_opening, get_cashiers, merge-log get_pos_invoices), the report
  methods (query_report.run / export_query, prepared_report make / queued) and the export / group-by / sidebar methods
  to `paris_erp/overrides.py`, which applies `blind.check_method` and then runs the original (still whitelisted for the
  same HTTP methods). Frappe resolves overrides in v1 and v2 alike. A branch user is also refused `/api/v2/mcp` (off by
  default in Frappe).
- **F2 cashier roles.** PARIS Cashier combines only with `roles.CASHIER_ALLOWED_ROLES` (PARIS Branch Manager, plus All /
  Guest / Desk User): User (any route), a Has Role row saved on its own, Role Profile, POS Profile listing →
  `[CASHIER_ROLES]`. No System Manager exemption for a PARIS Cashier holder. **PARIS Branch Manager is on the list on
  purpose** (managers sell and approve through the cashier screen; the role is branch-restricted): **allowed combination, confirmed by the lead**.
- **F3 controls in the report.** `enable_cash_difference_posting` is permission level 1 (System Manager), changed only
  with a new reason and logged as `limit_change` (before / after). A refused attempt by anyone else to change a POS
  Profile limit or a PARIS Settings control is refused explicitly and logged (`control_change_refused`, committed on its
  own). New report events: `gift_card_cancel`, `cash_move_cancel`, `credit_limit_change`, each with before / after and
  **a required specific reason** (lead decision on D-027 B, same reason rules: `[REASON_REQUIRED]` / `[REASON_QUALITY]` /
  `[REASON_REPEATED]`):
  - gift card cancel: `gift_card_cancel_entry(entry, reason)` (branch manager);
  - cash move cancel: `cancel_cash_move(cash_move, reason)` (Accounts Manager / System Manager), or in the desk: write
    `PARIS cancel reason` on the posted move (allow on submit), then Cancel; a cancel without it is refused;
  - credit limit change: Customer field `PARIS reason for the credit limit change`, a new one for each change; only
    Administrator creating a customer (data load) needs none (still logged).
  The cashier screen has none of these three actions (they are manager / accountant / desk flows).
- **F4 reasons.** NFKC, invisible characters removed, Cyrillic / Greek look-alikes mapped to Latin; filler words and
  phrases (English / Arabic: lorem ipsum, no clear reason, بدون سبب ...), keyboard runs (asdf, qwer, hjkl, sdfg ...), a
  word of one repeated letter; **at least three real words**. Residual risk: three real but meaningless words still
  pass; the owner's daily review of the report remains the real control.
- **F5** Pricing Rule and Pick List are refused to branch staff (`[BRANCH_STOCK_GUARD]`).
- **F6** digest builds of one day are serialised by a named DB lock held until commit, with a rollback-and-retry on a
  deadlock / duplicate: concurrent builds give one digest and no error.
- **Recorded only:** F7 customer bulk list (D-029 #2, offline design); F9 a manager's exceptional discount is
  self-approved (owner decision needed).

## Owner decisions D-029, 28 Nov 2026 17:37 — implementation on `paris-audit`
1. **A discount above the cashier cap needs a clear reason**, a manager's included. `submit_invoice` /
   `sync_offline` take `discount_reason`; above the cashier cap (any line, the invoice discount or the effective
   total) it is required (`[DISCOUNT_REASON_REQUIRED]`) and judged like every exception reason (`[REASON_QUALITY]`,
   `[REASON_REPEATED]`). Offline, a refused sale becomes a review draft (Sync Issue, never lost). The cashier's own
   cap stays absolute: no reason lifts it (`[DISCOUNT_OVER_LIMIT]`). The `exceptional_discount` log row records the
   employee, the discount (per line, invoice, amount, effective %), the cashier and manager caps at that time, the
   approving user and role (the manager who made the sale) and the reason. The payment dialog shows a reason box
   when the discount is above the cashier cap and refuses to send without one.
2. **Offline customer list: unchanged**, deferred to the independent offline design (recorded only).
3. **The chief accountant reads the detailed PARIS Audit Log read-only, and every read is recorded**: each list /
   count / report / get_value (permission query hook) and each row opened (has_permission hook) by any user but
   Administrator leaves a **PARIS Audit Log Access** row (user, roles, time, list or row, request path and filters),
   written and committed at the end of the request (`after_request`). Nobody creates, changes or deletes a log row
   or an access row (read-only permissions and the controllers). Access rows are read by the owner (System Manager)
   only. Not recorded: reads by Administrator, and server code reading with `ignore_permissions` (the exceptions
   report, reason checks).

## Owner decisions D-027 and independent review 2 — implementation on `paris-audit`
Test environment only; nothing merged, deployed or run on real data.

**Review 2 fixes**
- **#1 (priority) stock gap**: dedicated least-privilege role **PARIS Cashier** (no Sales User, Sales Manager or Stock
  User); a branch user creates / changes / submits / cancels / deletes no Stock Entry, Delivery Note, Sales Order,
  Stock Reconciliation, Purchase Receipt or Material Request (`[BRANCH_STOCK_GUARD]`); stock documents and ledgers
  are read only for the user's own branches.
- **#3 deny by default** (`branch.is_restricted`): every signed-in user except System Manager, Accounts Manager,
  Accounts User and Administrator is branch-restricted; a user on no POS Profile reads no branch document.
  **Rule for the future**: any new stock / warehouse role that must work across branches has to be added to
  `branch.CHAIN_WIDE_ROLES` explicitly (an owner decision); otherwise it is restricted.
- **#4** POS Profile and ERPNext's closing helpers are branch-scoped. **#9** File lists hide other branches'
  attachments. **#11** branch users run no report unless allow-listed (`blind.REPORT_ALLOW`, empty).
- **#7** POS Profile limits (shift cap, move cap, cashier and manager discount caps) are permission level 1,
  System Manager only (System Manager also gets POS Profile read/write at level 0, which ERPNext does not give it).
- **#8 + D-027 A two-person rule**: a return approval binds the approved lines, quantities and amount
  (`APPROVAL_LINES` / `APPROVAL_AMOUNT`); the person who approved can never execute it (`PERMISSION`, the owner
  included); the approval records items, quantities, amount, original and receiving branch, executor, approver,
  reason and times; single use under a locking read.
- **#13** recorded only (not implemented, as instructed).

**D-027 B: the owner's daily exceptions report** (in the app only; no WhatsApp, no e-mail)
- Source: PARIS Audit Log. Events: `pos_exception` (incl. closing cancels), `limit_change`, `exceptional_discount`
  (a discount above the cashier cap, allowed by the manager cap), `refund_mode_override`, `return_approval`,
  `return_approval_used`, `cross_branch_approval`, `authority_change` (Branch Authority granted / changed /
  enabled / disabled), `cash_limit_approval` (a cash move above the limits approved or rejected). Each row: employee,
  branch, transaction, action, value **before** and **after**, reason, timestamp.
- `paris_erp.exceptions_report.daily_exceptions(day)` — one day (default today). `run_daily_digest(day)` and the
  scheduler (`cron 15 0 * * *`, `scheduled_digest`, for the day that ended) write one **PARIS Exceptions Digest** per
  day (`EXC-YYYY-MM-DD`): exactly that day's rows (`[00:00, next 00:00)`), each once; a second run rewrites the same
  digest. Read by **System Manager and PARIS Owner only**; written by the server only.
- **Limit changes need a reason**: POS Profile `paris_limit_change_reason`, PARIS Settings `limit_change_reason`
  (level 1), a new one for each change (`[LIMIT_REASON_REQUIRED]`). The first configuration of a new profile needs
  none and is logged with `initial = 1`.
- **Reason quality** (server side, `paris_erp/reason.py`, pure rules in `reason_rules.py`), for exceptions, return
  approval requests, limit changes and branch authorities: minimum length (10; 5 for a cashier's return request, as
  before), at least two real words, no repeated character or short pattern (`aaaaaaaaaa`, `..........`,
  `abcabc...`), no placeholder (`test`, `n/a`, `no reason`, `تجربة` ...) → `[REASON_QUALITY]`; the same reason by the
  same person on the same day for another document → `[REASON_REPEATED]`.
- The raw PARIS Audit Log stays readable by Accounts Manager (D-025); the report and digests are owner-only.

**Open questions for the owner**
1. The offline bootstrap still sends the whole customer list to every cashier screen (kept as is, D-026 #4).
2. (Closed by D-029 #1: a reason is now required for a discount above the cashier cap.)

## Owner decisions D-026, 28 Nov 2026 15:45 (Michael) — implementation on `paris-audit`
1. **Per-shift cash-out limit 1,500 EGP** (PARIS Settings, System Manager only), as D-025 #5.
2. **Closing only through the cashier screen.** pos_guard also guards POS Closing Entry: created / submitted only
   by `close_shift` (or a logged exception with a reason); cancelled only by Accounts Manager / System Manager after
   writing the reason on the closing. `paris_erp/blind.py` (before_request) closes every other route to the
   expected cash for a cashier (`[BLIND_COUNT]`): ERPNext `pos_closing_entry.get_invoices` and similar, Accounts /
   Selling / money reports (run, export, prepared), group_by or function fields on money doctypes (frappe.client,
   /api/resource, reportview, group-by counts, sidebar stats), exports, Mode of Payment / GL / Payment Ledger /
   Payment Entry / Journal Entry, prints of POS Opening / Closing Entry. **Open**: his own invoices, lines and
   receipts. **Accepted limit**: he can add up his own receipts by hand (or list them one row each).
3. **Cross-branch return**: approved by a manager of the receiving branch **or the owner** (System Manager or
   PARIS Owner); `approver_role` (Branch Manager / Owner) is recorded and logged; single use and all controls stay.
4. **Gift cards and customers are chain-wide.** Gift card ledger (PARIS Gift Card / Entry) readable by branch
   managers (their branches) and accountants only. The customer bulk-list limit was not implemented: the offline
   bootstrap gives the whole customer list to every cashier screen (open question for the owner).
5. **A cashier is never an accountant** (`paris_erp/roles.py`): User, POS Profile and Role Profile validate hooks
   refuse `[CASHIER_NOT_ACCOUNTANT]` (cashier = listed on a POS Profile or role PARIS Cashier; accountant = Accounts
   User / Manager; System Manager and Administrator excluded).

## Owner decisions D-025, 28 Nov 2026 14:30 (Michael, after the independent cashier audit) — implementation on `paris-audit`
1. **No POS sale outside the cashier flow** (`paris_erp/pos_guard.py`). Sales Invoice / POS Invoice hooks (validate,
   before_submit, before_cancel, before_update_after_submit, on_trash) refuse any POS document (is_pos,
   is_created_using_pos or a POS Profile, now or before this save) with `[POS_API_ONLY]` (HTTP 403) unless the request
   is inside the cashier API (`cashier_api()` sets `frappe.flags.paris_pos_api`, request-local, not settable by a client)
   or it is a logged exception: an **Accounts Manager or System Manager** with a written reason — the document field
   `paris_exception_reason` (≥ 10 characters) for a REST create / draft edit / submit / draft delete, or
   `paris_erp.pos_guard.exception_action(invoice, action=submit|cancel, reason)` for posting a review draft or cancelling
   a sale (a plain `frappe.client.cancel` is refused even for them). Each exception writes a **PARIS Audit Log** row
   (event `pos_exception`: user, roles, action, document, branch, reason). A PARIS Branch Manager is not an exception role.
   A branch-restricted user (below) also cannot create a Sales Invoice without a POS Profile outside the API.
2. **Branch separation** (`paris_erp/branch.py`). Branch = the POS Profile's warehouse; a user's branches = the
   warehouses of the POS Profiles that list him. Branch-restricted users (listed on a profile or PARIS Branch Manager,
   and none of System Manager / Accounts Manager / Accounts User) read only their branches' Sales Invoice, POS Invoice,
   POS Opening/Closing Entry, PARIS Cash Move, PARIS Sync Issue, PARIS Gift Card, PARIS WhatsApp Message and PARIS
   Return Approval: Frappe `permission_query_conditions` (every list, get_value, get_count) and `has_permission` (every
   single document) hooks. ERPNext User Permission rows (allow POS Profile, applicable for POS Opening Entry, POS
   Closing Entry, PARIS Cash Move, PARIS Sync Issue) are kept equal to the user's branch profiles on every POS Profile
   save (defence in depth; removed on uninstall). They are not used for Sales Invoice: ERPNext's `make_sales_return`
   checks read access on the original invoice, which would make the approved cross-branch return impossible.
   **Cross-branch return**: `request_return_approval` (cashier, receiving branch) → `decide_return_approval` (a PARIS
   Branch Manager of the RECEIVING branch, not the requester) → `find_invoice_for_return(approval=…)` shows that one
   sale's lines only (no customer data) → `submit_return(payload with "approval")` (single use; stock into the receiving
   warehouse, refund in the receiving shift). The **PARIS Return Approval** records the original and receiving branch
   and profile, the requester, the approving manager, the reason, the return invoice; changes are tracked and logged.
3. **Branch-scoped approvals**: `approve_cash_move` and `gift_card_cancel_entry` need a PARIS Branch Manager of the
   document's branch; another branch only with an enabled **PARIS Branch Authority** (System Manager creates it, off by
   default, tracked); each use is logged (`cross_branch_approval`). The owner (System Manager) stays chain-wide.
   `gift_card_reconcile` shows a branch manager the cards sold in his branches only.
4. **Refunds to the original payment method**: the money part of a return is shared over the sale's own modes (cash
   net of change) in proportion to what each can still give back (`pos_logic.refund_by_mode`). A `refund_mode` that
   differs needs an approved PARIS Return Approval with that `refund_mode` (same-branch manager) → `[APPROVAL_REQUIRED]`
   otherwise; the use is logged (`refund_mode_override`).
5. **Cash-out limit per shift**: besides the per-move cap (POS Profile `paris_cash_move_cap`, default 500), the posted
   cash outs of one shift may total at most POS Profile `paris_cash_out_shift_cap`, else PARIS Settings
   `cash_out_shift_limit` (**default 1,500 EGP — proposed, to be confirmed by the owner**). A move above it waits for the
   branch manager (`why: "shift_limit"`). Locking read under the shift lock: concurrent moves cannot both pass.
6. **Blind count**: `close_shift(preview=1)` gives a cashier only the modes and opening amounts (`blind: 1`); a branch
   manager of that branch and the accountants (Accounts User / Manager, System Manager) see the expected amounts, also
   through `shift_summary(pos_profile)`. The closing answer has `expected`, `counted` and `differences`.
7. **Gift card maximum**: PARIS Settings `gift_card_max_balance` (default 5,000): an issue above it or a top-up that would
   take the balance above it is refused `[GIFT_CARD_LIMIT]` (card row locked). The two limits are PARIS Settings fields at
   permission level 1: only System Manager writes them.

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
| `NO_PRICE` / `PRICE_UNKNOWN` | item has no price in the profile's price list / no known price at the offline time |
| `DISCOUNT_OVER_LIMIT` | a line, invoice or total discount above the caller's cap (cashier or PARIS Branch Manager) |
| `CREDIT_NOT_ALLOWED` | unpaid amount > 0 but the profile does not allow partial payment |
| `CREDIT_PHONE_REQUIRED` | credit sale without customer name or mobile |
| `BAD_PHONE` | mobile does not match `^01[0125][0-9]{8}$` (any sale where a phone is given) |
| `CREDIT_LIMIT` | online: outstanding + unpaid > the customer's credit limit, or the customer has no limit (new customers) |
| `PAYMENT_TOO_LOW` / `PAYMENT_TOO_HIGH` | cash-sale payments below the total; non-cash payments above the total (change is cash only) |
| `INSUFFICIENT_STOCK` | qty > on-hand in the profile warehouse |
| `LOYALTY_OFFLINE` / `GIFT_CARD_OFFLINE` | redemption sent with `offline: 1` or inside `sync_offline` |
| `LOYALTY_BALANCE` | not enough live points, or no loyalty program |
| `GIFT_CARD_UNKNOWN` / `GIFT_CARD_BALANCE` / `GIFT_CARD_LEDGER_MISMATCH` | card not found or disabled / overspend / cached balance differs from the ledger |
| `GIFT_CARD_API_ONLY` / `GIFT_CARD_JE` | Gift Card payment or balance change outside the API / direct cancel of an issue or top-up Journal Entry |
| `RETURN_QTY` | returning more than sold minus already returned |
| `REASON_REQUIRED` / `REASON_UNKNOWN` | cash move without a reason / reason not in the fixed list for that direction |
| `APPROVAL_REQUIRED` / `APPROVAL_PENDING` | cash move above the cap submitted without approval / closing while a move waits |
| `DUPLICATE_IN_PROGRESS` | another request is saving the same `client_uuid` right now: send it again (sync answers `retry`) |
| `NOT_OFFLINE` / `OFFLINE_TIME` / `OTHER_DAY` / `OTHER_USER` / `BEFORE_SHIFT` / `PRICE_MISMATCH` | sync only: see `sync_offline` |
| `DEVICE_CLOCK_MISSING` / `DEVICE_CLOCK_SKEW` / `DEVICE_CLOCK_BACKWARDS` | a sale marked offline whose `device_now` is missing or too far from the server's clock (D-115): see `sync_offline` |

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
`since` (datetime) limits `items`/`customers` to rows modified after it (delta refresh), and also returns every item
whose Item Price in the profile's list changed after it (a price change does not touch the Item); stock and price are
always current values. `profile` also carries `max_discount_percent_for_me`, `cash_move_cap` and `is_manager`.
The cache holds every customer's name, phone and balance (open question Q8). Gift-card balances are **not** cached (online only).

### `customer_balance(customer, pos_profile)` → live balance (online)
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
Rules, in the order the server checks them (all before anything is committed):
1. **Caller.** The caller must be a cashier of `pos_profile` (`PERMISSION`), checked before anything is read.
2. **Idempotency.** A `client_uuid` already stored on a Sales Invoice of this profile → that invoice with
   `"status": "duplicate"`. Two requests with the same uuid at the same moment: one creates, the other gets
   `DUPLICATE_IN_PROGRESS` and gets `duplicate` when it sends again.
3. Shift: exactly one Open shift of the profile, opened today by the caller (V2); its row is locked for the rest of the
   request, so a sale, cash move or gift-card sale and the closing of the same shift are serialised.
4. **Customer.** `customer_phone`, when given, must match `^01[0125][0-9]{8}$` (`BAD_PHONE`). If `customer` is given it
   is used; else a phone finds the Customer whose `paris_mobile` equals it, or (with `customer_name`) creates one with the
   cashier's own Customer permission and **no credit limit** (owner decision 1); else the walk-in customer.
5. **Prices** from the profile's price list on the server (`NO_PRICE`); a client `price` is ignored.
6. **Discounts.** Each line, the invoice discount and the effective total discount must each be ≤ the caller's cap:
   `paris_max_discount_percent` for a cashier, `paris_max_discount_percent_manager` for a PARIS Branch Manager.
7. **Stock** (`INSUFFICIENT_STOCK`); ERPNext's negative-stock check stays as the final guard.
8. **Redemptions** (online only). Loyalty: the Customer row is locked and the live points are read with a locking read
   (`LOYALTY_BALANCE`), then ERPNext validates again. Gift card: the card row is locked, `amount ≤ balance`
   (`GIFT_CARD_BALANCE`), a `Gift Card` payment row, and a ledger entry −amount in the same transaction.
9. **Payments / change / credit.** Change only from Cash (`PAYMENT_TOO_HIGH`). Paid < total is a **credit sale**: the
   profile allows it, name + valid mobile required, never the walk-in, outstanding + unpaid ≤ a limit above 0.
10. Insert + submit. Points are earned only with a name and a valid mobile (owner decision 4).

Response: `{"status": "created"|"duplicate"|"review", "invoice", "docstatus", "customer", "customer_name", "customer_phone",
"grand_total", "paid_amount", "change_amount", "outstanding_amount", "loyalty_points_redeemed", "gift_card_balance", "whatsapp_message"}`.

### `find_invoice_for_return(pos_profile, invoice=None, date=None, phone=None)`
By number (exact) or by posting date (and optional phone). Up to 50 submitted non-return POS invoices:
`{"invoices": [{"invoice", "posting_date", "customer_name", "customer_phone", "grand_total", "lines": [{"row", "item_code", "qty", "returned_qty", "returnable_qty", "rate", "image"}]}]}`

### `submit_return(payload)` (review finding 1, owner decision 5)
```json
{"client_uuid": "...", "pos_profile": "...", "original_invoice": "ACC-SINV-...",
 "lines": [{"row": "<Sales Invoice Item name>", "qty": 1}], "refund_mode": "optional: Cash or TEST Card", "note": "optional"}
```
- The original invoice row is locked and the returned quantities are read with a locking read, so two returns of the
  same line are serialised (`RETURN_QTY` for the second).
- **Each payment share goes back to where it came from**, pro rata on the cumulative amount returned
  (`pos_logic.refund_split`, so several partial returns add up exactly to a full one):
  - the **gift card** share: a negative `Gift Card` payment row on the return (Dr receivable, Cr the gift card
    liability) and a `Return` ledger entry +amount on the card;
  - the **loyalty** share: the points go back, and the money side is a Journal Entry Dr receivable (against the
    return, which keeps its own outstanding) / Cr the redemption (expense) account. A write-off line was tried first
    and rejected: ERPNext books it against the ORIGINAL invoice, which then shows a false outstanding;
  - the **rest** in cash or card: `refund_mode`, by default the original's main non-gift mode. For a credit sale the
    open debt is reduced first, and only the part above it is paid out.
- Points: ERPNext's own return path deletes ALL of the original's point entries and re-creates only the earned ones
  (giving back every redeemed point, writing a negative earned entry on a full return) and REFUSES the return when the
  earned points were already spent ("Loyalty Points earned has been redeemed", UI e2e U15b). `loyalty_program` is
  fetched from the customer on every save, so PARIS clears it on its own returns in `before_submit` (after validation)
  and writes one correcting entry per return ("PARIS return: points adjusted"), so the sale and its returns together
  hold exactly the earned points of the kept part (0 without name + phone) minus the redeemed points not yet given
  back. Earned points that were already spent are still taken back, so a balance can go below zero (question Q9).
  Cancelling the return cancels its loyalty Journal Entry and deletes the correcting entry (not tested).
- Response: `{"status", "return_invoice", "return_against", "grand_total" (negative), "refunds": [{"mode", "amount"}], "refund", "loyalty_points_back"}`.

### `cash_move(pos_profile, direction, amount, reason, note=None, client_uuid=None)` (review finding 6)
- `reason` is a **PARIS Cash Move Reason** (fixed list, each mapped to an account and allowed for In, Out or Both):
  missing → `REASON_REQUIRED`, not in the list for that direction → `REASON_UNKNOWN`. `note` is free text.
- Up to `POS Profile.paris_cash_move_cap` (default **500 EGP**): submitted at once, Journal Entry cash ↔ the reason's
  account. Response `{"status": "created", "cash_move", "journal_entry", "drawer_effect": ±amount}`.
- Above the cap: saved with `approval_status = Pending`, no Journal Entry, no drawer effect
  (`{"status": "pending_approval", ...}`). It blocks the closing until a manager decides.
- `approve_cash_move(cash_move, approve=1|0)`: a **PARIS Branch Manager** (not the cashier who asked) approves (posts)
  or rejects it. Others → `PERMISSION`.
- Every move of the shift (and every gift-card sale) is written onto the closing (`POS Closing Entry.paris_cash_moves`).

### `close_shift(pos_profile, counted=None, preview=0)` (review finding 3)
- `preview=1` → `{"shift", "modes": [{"mode_of_payment", "opening_amount", "invoice_payments", "drawer_moves", "expected_amount"}], "moves": [...], "pending_approval": [...]}`.
- Otherwise `counted = {"Cash": 1234.5, ...}` (a mode left out counts as expected) makes and submits the POS Closing
  Entry with the server's expected amounts; the PARIS cash difference feature posts any real difference. Response
  `{"status": "closed", "closing", "journal_entry", "differences"}`.
- **The native desk closing still works after cash moves:** the desk sends expected = opening + invoice payments. When a
  mode's sent figure equals that desk figure, the server overwrites it with its own (adding the cash moves and
  gift-card cash) instead of refusing. Any other gap is left as sent and the PARIS check still refuses it as tampered
  (CD6, P34). With the cash difference feature off, the expected amount is also corrected, so cash moves never show as
  a false shortage.

### Loyalty
- Earning: ERPNext's own, on submit, only for a customer with a name and a valid mobile (owner decision 4).
- `loyalty_balance(customer)` → `{"customer", "loyalty_program", "points", "conversion_factor", "value"}` (live).
- Redeeming: `submit_invoice` with `redeem_loyalty_points: N` (online only, locked live check).

### Gift card (review findings 5 and 11)
- `gift_card_issue(pos_profile, amount, mode_of_payment="Cash", customer=None, client_uuid=None)`: the **server makes a
  random code** `GC-` + 12 characters (60 bits); a code sent by the client is ignored. No expiry (owner decision 5).
- `gift_card_topup(pos_profile, card_code, amount, mode_of_payment="Cash", client_uuid=None)`.
- Both post a Journal Entry Dr payment account / Cr gift card liability, linked to its ledger entry
  (`Journal Entry.paris_gift_card_entry`). **A direct cancel of that Journal Entry is refused** (`GIFT_CARD_JE`).
- `gift_card_cancel_entry(entry)` (PARIS Branch Manager): cancels an issue or top-up whose money is still on the card:
  an `Issue Cancelled` ledger entry −amount (cash out of the open shift's drawer) and the Journal Entry cancelled.
- `gift_card_balance(pos_profile, card_code)`: the caller must be a cashier of a profile of the card's company.
- `gift_card_reconcile()` (PARIS Branch Manager): every card's cached balance against the sum of its ledger.
  Every balance change also checks this first (`GIFT_CARD_LEDGER_MISMATCH`).
- The balance cannot be edited in the form (controller check), and a card with ledger entries cannot be deleted.
- Redeem: `submit_invoice` with `gift_card: {card_code, amount}` (online only). Cancelling the invoice gives the amount
  back to the card (`Reversal` entry). A Sales Invoice with a `Gift Card` payment that did not come through this API is
  refused on submit (`GIFT_CARD_API_ONLY`).

### `sync_offline(batch)` (review findings 2, 4 and 12)
`batch` = JSON list of `submit_invoice` payloads made offline. Each must carry `"offline": 1`, its `client_uuid` and
`offline_created_at` (site time, `YYYY-MM-DD HH:MM:SS`) and, since D-115, `device_now`: the device's own clock at the moment it
sends the batch (same format; the screen stamps it on every send, `paris_pos.js syncNow`, without changing the stored payload).
Each entry is processed independently in its own savepoint.
- **Prices**: a client `price` is ignored. The server uses the price that was valid at `offline_created_at`: the current
  Item Price if it has not changed since, else the old rate from the first **PARIS Price Change** logged after that
time (every Item Price rate change is logged by paris_erp, Item Price on_update). When no
  price can be determined (`PRICE_UNKNOWN`) the sale is kept as a Draft for review. The discount cap is checked against
  that server price.
- **Plausible time**: `offline_created_at` missing or more than 5 minutes in the future → `OFFLINE_TIME`; on another day
  → `OTHER_DAY`; before the open shift started → `BEFORE_SHIFT`; the open shift belongs to another cashier →
  `OTHER_USER`; no open shift → `NO_OPEN_SHIFT`. All of these are kept for review (owner rule), never posted into
  today's shift.
- **Device clock (D-115, owner decision 15 Dec 2026)**: checked right after the two `OFFLINE_TIME` cases and before the day and
  shift checks. The server compares `device_now` with **its own clock when the request arrived** (taken once per request, so
  waiting for locks inside a long batch is not counted as clock error):
  - `device_now` missing, `null`, not a string, or not exactly `YYYY-MM-DD HH:MM:SS` (a `T` and fractional seconds accepted)
    → `DEVICE_CLOCK_MISSING`;
  - |device_now − server clock| above the tolerance → `DEVICE_CLOCK_SKEW` (the device's clock is wrong now, so the times it gave
    its sales cannot be trusted; the message gives the gap in seconds, ahead or behind);
  - `offline_created_at` later than `device_now` by more than the tolerance → `DEVICE_CLOCK_BACKWARDS` (the clock was changed
    between the sale and the sync).
  All three are kept for review as Sync Issue `Timestamp` (Draft with the time the device gave, outside any shift; the issue's
  details hold `device_now` and `server_received_at`), with the one owner alert every sync issue gets (D-116: one alert per
  problem during the pilot). **The rule measures the device's clock, not the sale's age**: a sale made at 10:00 on a device with
  a right clock and synced at 15:00 sends `device_now` 15:00, gap 0, and is posted (if its shift is still open and it is the same
  day). Tolerance: PARIS Settings `offline_clock_tolerance_minutes`, **default 5 minutes** (0 or empty = default), permission
  level 1, a logged limit (owner only, fresh reason, PARIS Audit Log `limit_change`). The same rule applies to an online
  `submit_invoice` that says `"offline": 1` (refused there, so the online route cannot skip it).
  Limit: a device whose clock is set wrong for a sale and set right again before it syncs is not detected by this rule
  (`device_now` is right at sync); the day and shift checks still bound the sale's time, and a request crafted by hand can
  send any `device_now` (this rule guards against wrong device clocks, not against a forged payload).

| Case | Result | Stored |
|---|---|---|
| Not marked offline / no uuid / caller not a cashier of the profile | `refused` (`NOT_OFFLINE` / `BAD_PAYLOAD` / `PERMISSION`) | nothing |
| UUID already synced and submitted | `duplicate` + invoice | nothing new |
| UUID already kept as a Draft under review | `review` + the same draft + the code of its issue | nothing new |
| Same uuid being saved by another request right now, or posted by it while this one waited (H3) | `retry` (send it again; then `duplicate`) | nothing |
| UUID already kept for review with no draft (H3) | `review` + its issue, not judged again | nothing new |
| Database deadlock (H3) | the whole request fails (the database rolled the batch back): send the batch again | nothing |
| Lock wait timeout on a stock row (H3) | `retry`, code `BUSY` | nothing |
| Plausible, in the caller's open shift, all checks pass | `created` | invoice |
| Credit sale above the limit, or customer without a limit (owner decisions) | `created`, code `CREDIT_LIMIT_EXCEEDED` | Sync Issue `credit_limit_exceeded` |
| Redemption (`LOYALTY_OFFLINE` / `GIFT_CARD_OFFLINE`) | `review`, Draft without the redemption | Sync Issue `Offline Redemption` |
| Stock short | `review`, Draft | Sync Issue `Stock` |
| Client price differs and the payments do not balance at the server price (`PRICE_MISMATCH`), discount over the cap, price unknown | `review`, Draft at the server price | Sync Issue `Price` |
| Time or shift problem (see above) | `review`, Draft with the original date, outside any shift | Sync Issue `Timestamp` / `Session` |
| Device clock missing / too far from the server's / ran backwards (D-115) | `review`, code `DEVICE_CLOCK_MISSING` / `DEVICE_CLOCK_SKEW` / `DEVICE_CLOCK_BACKWARDS`, Draft | Sync Issue `Timestamp` |
| Credit without name / valid mobile, any other check | `review`, Draft | Sync Issue `Credit` / `Item` / `Payment` / `Error` |
| Even a Draft cannot be made (e.g. no known item) | `review`, no invoice | Sync Issue with the full payload |

Response: `{"results": [{"client_uuid", "status", "invoice", "code", "issue"}]}`. A retried batch returns the same
invoices and never adds a second Sync Issue for the same uuid and type.

**Owner alert (H3 R7).** Every new Sync Issue (each review above and each `credit_limit_exceeded`) writes a PARIS Audit Log row,
event `sync_issue` ("Offline sale flagged at sync (to review)" in the owner's daily exceptions report and digest), and a desk
notification (Notification Log) to the designated owner, in the same transaction as the issue. **Stock (H3 R4):** the stock check
reads the Bin rows with a locking read, so two tills selling the last pieces at the same moment give one sale and one `Stock`
review (never an `Error`). Evidence: `docs/reviews/H3.md`.

### `queue_whatsapp_invoice(invoice)` (stub)
Creates (once per invoice) a **PARIS WhatsApp Message** with `status = Pending`. **No message is sent**: no external
service is connected; choosing and paying for one needs the owner's approval. `BAD_PAYLOAD` when the invoice has no phone.

### New data (all module "PARIS ERP")
- Custom fields:
  - `Sales Invoice`: `paris_client_uuid` (unique, no_copy), `paris_customer_name`, `paris_customer_phone`,
    `paris_invoice_note`, `paris_offline_created_at`, `paris_loyalty_refund_points`;
  - `Sales Invoice Item.paris_line_note`; `Customer.paris_mobile` (unique);
  - `POS Profile`: `paris_max_discount_percent` (cashier), `paris_max_discount_percent_manager`, `paris_cash_move_cap` (default 500);
  - `POS Closing Entry.paris_cash_moves`; `Journal Entry.paris_gift_card_entry`.
- Doctypes: `PARIS Sync Issue`, `PARIS Cash Move` (submittable, approval), `PARIS Cash Move Reason`, `PARIS Gift Card`,
  `PARIS Gift Card Entry`, `PARIS WhatsApp Message`, `PARIS Price Change`.
- Role: `PARIS Branch Manager` (created on install and migrate).

### Where `ignore_permissions` is used (review finding 8)
Only for documents the cashier role must not write itself (P42 proves the cashier gets 403 on each):
generated Journal Entries (cash moves, gift cards), `PARIS Gift Card` / `PARIS Gift Card Entry`, `PARIS Cash Move`,
`PARIS Sync Issue`, `PARIS WhatsApp Message`, `PARIS Price Change`, and the Loyalty Point Entries and loyalty Journal Entry of a return (ERPNext writes its own the
same way). Sales Invoices, returns, Customers and POS Closing Entries are written with the cashier's own permissions.

## Part 3. Tests and open questions
Tests: `tests/paris/pos_api_test.py` (REST, TEST data, branches `TEST-WH-BR4` / `TEST-WH-BR5`, profiles `TEST POS API` /
`TEST POS API B`), run by `.github/workflows/paris-pos-api.yml` (input `app_commit` re-runs the tests against older app
code for red evidence). Sales, returns, cash moves, gift cards and sync run as the least-privilege TEST cashier of PR #1.
Each prints `CHECK paris_pos <name>=PASS|FAIL|NOT TESTED expected=… actual=…`. Pure rules are unit-tested in
`tests/paris/test_pos_logic.py`.

Open questions for the owner:
- Q1 (answered 28 Nov 06:20: new customers start with credit limit 0.)
- Q2 (answered 28 Nov 05:08: offline credit allowed, posted at sync, over-limit logged.)
- Q3 Offline sales kept as Drafts for review: who reviews them, and how fast? A reviewed draft is posted outside any shift.
- Q4 (answered 28 Nov 06:20: discount cap by role.) Q4b: the manager role is PARIS Branch Manager, not Sales Manager,
  because every cashier must hold Sales Manager to open/close a shift in ERPNext 16. Confirm.
- Q5 Gift card accounting (Bank-type liability clearing account, V5): accountant to confirm. No expiry for now.
- Q6 (answered 28 Nov 06:20: fixed reason list.) Which reasons and accounts? The cap per move is 500 EGP by default.
- Q7 WhatsApp provider (Green-API or other): cost and approval before anything is connected.
- Q9 A return of a sale whose earned points were already spent takes those points back, so the customer's balance can
  go below zero (blocks redeeming until it is positive again). Keep that, or take the value off the cash refund instead?
- Q8 (review 14b) The offline cache holds every customer's name, phone and balance in the browser. Keep it, limit it
  (e.g. only customers with credit), or look phones up online only? Not changed until the owner decides.

## D-041 WP1: audit-log fields, row hash, seals (hash chain), published heads

- PARIS Audit Log (and PARIS Audit Log Access) rows carry new fields: `actor` (the real person), `acting_as`, `auth_method` (cookie / token / basic / oauth / bench / job / guest), `route`, `target_doctype`, `target_name`, `target_user`, `sensitivity`, `outcome`, `ip`, `request_id`, `row_hash` (log only: `rule`, `derived_from`). Secrets never reach `details` (`audit_log.mask`). The doctypes are not importable, renamable or change-tracked; the controller also refuses a row whose hash is not the hash of its own content. Old rows keep empty new fields.
- `audit_chain.seal_pending` appends PARIS Audit Seal rows (`seal_hash = sha256(prev_hash | seq | rows)`) outside any sale transaction: after a request that wrote audit rows (it never waits for its lock, a busy sealer is skipped), every five minutes, and in a nightly full sweep. `audit_chain.verify_day(day)` recomputes row hashes and seal links (edited row, missing row, row in no seal or two seals, broken seal). `audit_chain.publish_head(day)` appends the day's row count and last seal hash to the site's `private/paris-audit-heads.jsonl` (the stub off-box channel; the CI workflow uploads it as artifact `paris-audit-heads`).
- Limits: a row inserted by raw SQL before the next seal is sealed like any other (the hash is not keyed); detection covers edits, deletions and chain tampering. The digest section and the off-box comparison are WP9.
