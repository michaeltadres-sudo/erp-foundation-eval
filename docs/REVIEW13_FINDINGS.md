# Independent review 13 — running notes

Target: paris-audit @ dde49d9884895478846e432b5b1a2bb6a3e7fcc4 (review 12 fixes R12-1 e7b1e43 / 60834e6, R12-2 32f1510 / 788093b, R12-3 be9eed9 / 52b1c4f,
test commits 25658df, d8aef30, 5e9f49f, dde49d9). Developer runs: audit 46377201762 (integration job 141707417903), paris-erp 46377204927,
pos-api 46377208321, pos-ui 46377211389.
Reviewer branch: paris-review13 (from paris-review12 @ a091df4). Tests: tests/paris/review13_attacks.py; static step U05 in paris-audit.yml.
Workflow: paris-audit.yml on this branch = the developer's workflow of dde49d9 (its review 12 step included) plus the review 13 step and the U05
static step. With app_commit the app AND tests/paris/* come from that commit; only review13_attacks.py, review12_attacks.py (byte-identical at
dde49d9) and review12_alias_scan.py (S01 fix below) come from this branch. apps/ and tests/ of this branch are synced to dde49d9.
Out of scope (waiting for the owner's D-041 decisions, status only): R10-4 (review10 D01), R11-1 (review11 L01), R11-4 (T01), R11-6 (T02),
R12-4 (review12 P01).

## Static checks (before any run)
- Test integrity, tests/ diff 6747976..dde49d9 (numstat): audit_pos.py +132 / -0 (R12_01..R12_03 added, nothing earlier touched), audit_static.py
  +9 / -2 (the two removed lines are the list initialisation and the final `ok = all([...])`, both re-added with the new check), review12_attacks.py
  and review12_alias_scan.py added: blobs 285ef56 / 1332cb6 == paris-review12 @ a091df4 (byte-identical). review2..review11 and review3_runtime
  unchanged since 6747976. No earlier assertion removed or relaxed.
- The developer's two expectation changes are in his own new tests only:
  - 5e9f49f "bench prints strings without quotes": R12_01 / R12_03 identity rows read the last bench line as printed. Not a weakening, but the
    R12_03 row "parse: not a method path" (expect "") is vacuous: `not any(x in ("", '""') for x in lines)` is always true for the stripped, non-empty
    lines, so it passes whatever raw_method_of returns (TEST, low).
  - dde49d9 "trailing slash returns 500, assert not answered": only the Administrator / sm2 rows of the trailing-slash form; the cashier rows still
    want BLIND_COUNT. Review 13 R01 sends the trailing-slash forms (v1 and v0) for Administrator and the cashier and asserts no figure is answered.
- R12-2 NOT_DISPATCHERS, each reason checked in the ERPNext 16.60.0 / Frappe 16.60.2 source:
  - workstation.update_job_card: `if method not in ALLOWED_JOB_CARD_METHODS: throw` (start_timer, pause_job, resume_job, complete_job_card), then
    doc.check_permission("write") and doc.run_method(method): verified.
  - address.address_query: search_widget("Address", txt, filters=..., searchfield, start, page_length) without `query`; search_widget then uses only
    the hooks' standard query of Address (a fixed name): verified.
  - reportview.get_sidebar_stats: frappe.call(controller.get_stats, ...) only for a virtual doctype (the controller's own fixed method): verified.
  - google_oauth.callback: callback_method popped from consume_google_oauth_state (server cache, single use; set from _DOMAIN_CALLBACK_METHODS by
    get_authentication_url): verified.
- Reviewer's own wider AST scan (any whitelisted function passing a parameter to get_attr / frappe.call / run_method / enqueue / safe_eval / getattr):
  no other caller-named method dispatcher in Frappe 16.60.2 / ERPNext 16.60.0. It does find two whitelisted document methods that EVALUATE caller text:
  Notification.preview_meets_condition (frappe.safe_eval of the condition, whose error text is returned) / preview_message (Jinja) and
  Webhook.preview_meets_condition: the R11-4 template class (out of scope), run as status in X01.
- MCP / Flow (R12-2): the closure in blind.apply_rules applies to owner_only_figures users (Administrator, System Manager without an accounting role)
  and to restricted users. A System Manager who also holds Accounts Manager / Accounts User is neither, and /api/v2/mcp tools/call call_method runs
  any whitelisted method inside a request whose path is /api/v2/mcp: owner_guard.route (impersonate / reset_otp_secret of the owner, R9-2, "every
  user, Administrator included") is keyed on the request's method and does not see it. Run in D02.
- R12-1 static check (audit_static.py no_exact_comparison_with_the_owner_account): only an ast.Compare with == / != whose side's text contains
  "owner_account()" or is a Name `designated` / `owner_id`. Planted locally (and in CI step U05): `owner = owner_account(); user == owner`,
  `user in (owner_account(), ...)`, `user == frappe.db.get_single_value("PARIS Settings", "owner_account")`, `{owner_account(): True}.get(user)`,
  `user.__eq__(owner_account())`, `user in {owner_account()}`: none detected (only the literal `owner_account() == user` is). No such comparison exists
  in the app at dde49d9 (reviewer's grep): a TEST weakness, not an app defect.
- S01 (review 12, test defect): agreed with the predecessor. code_key compared the bytecode of the guarded object itself; for a decorated guarded
  function (frappe.www.printview.get_rendered_raw_commands) that is the decorator's closure, whose code object every function decorated the same
  way shares. Fixed on this branch only (tests/paris/review12_alias_scan.py): functions are compared after inspect.unwrap, and a function whose
  (unwrapped) code object IS a guarded function's code object is not a copy (a shared closure); a real copy (another code object with the same
  bytecode / constants / names) is still reported. The other S01 assertions (unguarded aliases, __wrapped__ wrappers) are unchanged.

## Runs
(see below)

### Run 46385026058 (app dde49d9, regression=no, tests @ 00573e3) — static job 141733097528, integration job 141733097084
erpnext 13/0; paris_audit 151/0/9; review9 15/0/1; review10 13/1 (D01 = R10-4, out of scope); review11 7/3 (L01, T01, T02 = R11-1, R11-4, R11-6, out of
scope); review12 8/1/1 (P01 = R12-4 out of scope; S01 PASS with this branch's copy-detector fix; C01 deadlock not provoked, as in review 12).
RESULT paris_review13 pass=5 fail=2 not_tested=0 blocked=0. Static: CHECK paris_review13 U05_static_check_detects_exact_comparisons_with_the_owner=FAIL.
- U01 PASS. tabUser.name collation utf8mb4_unicode_ci. 22 variants of the owner id r13.own.kiss.<tag>@test.example: every variant the database resolves to
  the owner (upper / title case, trailing space, no-break space, zero-width space, precomposed and combining accent, full-width r and @, sharp s, long s,
  Kelvin sign, dotted capital I, ligature st, upper-case combining form) is protected=True and is_owner=True; leading space / tab / newline (database
  finds nothing, Python strip resolves him: protected, harmless over-protection); soft hyphen, dotless i, %40, the username: no match anywhere. sm2
  rename_doc for each: 403 OWNER_ACCOUNT or 404 (Frappe finds no record); owner record intact after every attempt. Administrator impersonate for each:
  403 OWNER_ACCOUNT or 417 LinkValidationError.
- U02 PASS. sm2 creates look-alike accounts: long s and Kelvin sign -> 409 DuplicateEntryError (the collation equates them with the owner); sharp s,
  ligature, accents, full-width, dotted I -> 417 InvalidEmailAddressError; dotless i -> created as its own record (r13.own.kıss...): same_user False,
  protected False, is_owner False; signed in: grant OWNER_ONLY, company count 403 COMPANY_FIGURES. No Python-casefold / collation disagreement found.
- U03 PASS. sm2 Contact / User Permission for the owner typed upper case, accented, long s, zero-width space, no-break space: 403 OWNER_ACCOUNT each.
- D01 PASS. pc / Administrator / sm2: map_docs -> make_mapped_doc -> get_count, get_all_nodes -> map_docs -> get_list SUM, the data_import alias inside
  map_docs, /x, v2, JSON-body cmd: 403 BLIND_COUNT / COMPANY_FIGURES (a few pc rows end in a 500 TypeError in Frappe / the PARIS override wrapper,
  which takes keyword arguments only: no figure, not a security issue).
- D02 PASS but NOT conclusive: sma (System Manager + Accounts Manager) reaches MCP (tools/list 200, 13 tools); MCP call_method impersonate(owner) ->
  isError "PermissionError" from Frappe itself (has_permission(User, impersonate): only Administrator may impersonate); reset_otp_secret(owner) ->
  isError "You have to enable Two Factor Auth" (2FA off). Redone in run 2 with 2FA on and a seeded secret.
- R01 FAIL = TEST DEFECT: every cashier row that "answered" is frappe.client.get_count, which is open to the cashier by design (canonical route
  answers the same 109). Administrator rows: all refused (403 COMPANY_FIGURES, 404, 417, or the nginx 301 of a trailing slash). Redone in run 2 with a
  method refused to the cashier on its canonical route (reportview.get_group_by_count) and canonical controls.
- X01 (status, out-of-scope class): Administrator saves a Query Report (module Desk, ref_doctype ToDo, SQL count + sum over Sales Invoice) and runs it:
  {"count(*)":114,"sum(paid_amount)":24713.0} = the company's invoice count and paid total (bench: [[114, 24713.0]]). Notification rows: test defect
  (the document carried a name: 404), redone.

### Run 46387729929 (only=D02,X01,R01, tests @ eabcd8d) — integration job 141742189426
TEST DEFECT: D02 turned Two Factor Auth on before the later sign-ins (a password login then needs an OTP): D02, X01, R01 ended in "login" exceptions.
Fixed: sign in first, 2FA off again in finally.

### Run 46390814597 (only=D02,X01,R01, tests @ 53a2d90) — integration job 141752517596
RESULT paris_review13 pass=1 fail=2. R01 PASS (cashier on reportview.get_group_by_count, canonical 403 BLIND_COUNT: every spelling 403 BLIND_COUNT / 404 /
417 / nginx 301 to the canonical path; Administrator on get_count, canonical 403 COMPANY_FIGURES: same). The developer's "trailing slash" expectation is
confirmed: nginx answers 301 to the slash-less path, the method never runs with the slash (requests then re-sends a GET without the form: his 500).
D02: sma (System Manager + Accounts Manager), Two Factor Auth on: frappe.twofactor.reset_otp_secret(user=owner) by REST -> 403 OWNER_ACCOUNT (control,
logged); the SAME call through MCP tools/call call_method -> 200 isError=false, result null, and NO PARIS refusal row (2 control_change_refused rows,
both from the REST controls). The secret check read the wrong defaults parent (2FA keeps its secrets under parent "__2fa": test defect), redone.
MCP impersonate by sma: refused by Frappe itself (only Administrator may impersonate in Frappe 16); Administrator / sm2 / pc on MCP: 403.
X01: Query Report again {"count(*)":114,"sum(paid_amount)":24713.0}; Notification rows matched the echoed document text, not the reply (test defect), redone.

### Run 46394128972 (only=D02,X01, tests @ 169c031) — integration job 141763693721
RESULT paris_review13 pass=0 fail=2.
D02 REPRODUCED with evidence: Two Factor Auth on, the owner's secret seeded under parent __2fa ("R13SEED9D2440"); sma reset_otp_secret(owner) by REST ->
403 OWNER_ACCOUNT (secret unchanged); the same through POST /api/v2/mcp {"method":"tools/call","params":{"name":"call_method","arguments":{"method":
"frappe.twofactor.reset_otp_secret","args":{"user":<owner>}}}} -> 200 isError=false; the owner's OTP secret after: none (cleared); no PARIS refusal row.
X01 (status): sm2 Notification preview_message (Jinja) through run_doc_method -> "R13[((114, 24713.0),)]R13" = company invoice count and paid total
(R11-4 class); the safe_eval condition has no `str` (the error-text channel needs another expression; not pursued, same class). Query Report again.

### FINAL run 46396946756 (app dde49d9884895478846e432b5b1a2bb6a3e7fcc4, regression=yes, tests @ 8f722a2) — static job 141773275699, integration job 141773275142
erpnext 13/0; paris_audit 151/0/9; review2 16/0; review3 11/0; review3rt 4/0; review4 3/0; review5 10/0; review6 3/0; review7 5/0; review8 15/0;
review9 15/0/1; review10 13/1 (D01 = R10-4, out of scope); review11 7/3 (L01, T01, T02 = R11-1, R11-4, R11-6, out of scope); review12 8/1/1 (P01 = R12-4 out
of scope; S01 PASS with this branch's fix; C01 NOT TESTED, deadlock not provoked); developer alias + dispatcher scan: NONE (1079 aliases, 43 of guarded
ones, 837 in test modules; 11 dispatchers found, 7 routed, 4 reviewed); paris_scan 3/3; scheduled digest PASS; uninstall PASS.
RESULT paris_review13 pass=5 fail=2 not_tested=0 blocked=0 (D02 FAIL = finding; X01 FAIL = status of the out-of-scope class). Static:
paris_review13 U05 FAIL (test weakness); developer TI-1 self-test PASS; review12 TI1 proof PASS. Blobs in the integration job: review2..review11 and
review3_runtime unchanged; review12_attacks.py 285ef56 (byte-identical to dde49d9 / paris-review12); review12_alias_scan.py d5641f9 (this branch's fix).
D02 third reproduction: sma MCP reset_otp_secret(owner) -> 200 isError=false, secret "R13SEEDA19E35" -> none; sm2 after giving himself Accounts User
(R10-4, 200) -> the same (secret cleared); REST controls 403 OWNER_ACCOUNT; no PARIS refusal row for either MCP call.

## Findings (ranked)
1. MEDIUM (R12-2 / R9-2) MCP runs the owner-account methods for a System Manager who holds an accounting role. blind.apply_rules closes /api/v2/mcp
   and frappe.flow.* only to restricted users and to owner_only_figures users; a System Manager with Accounts Manager / Accounts User is neither. MCP
   tools/call call_method runs the named method inside a request whose method (for PARIS) is the MCP endpoint, so owner_guard.route ("every user,
   Administrator included") never sees frappe.twofactor.reset_otp_secret / user.impersonate. Reproduction (runs 46390814597, 46394128972, 46396946756):
   sma (System Manager + Accounts Manager) PUT System Settings {enable_mcp: 1, enable_two_factor_auth: 1} (both 200), then
   POST /api/v2/mcp (Content-Type and Accept application/json) {"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"call_method",
   "arguments":{"method":"frappe.twofactor.reset_otp_secret","args":{"user":"<owner>"}}}} -> 200, isError false; the owner's OTP secret (parent __2fa) is
   cleared; no PARIS Audit Log row. The same call by REST -> 403 OWNER_ACCOUNT (logged). Any non-owner System Manager reaches this after giving himself
   Accounts User (review 10 D01 / R10-4, accepted today): sm2 did so in the final run. impersonate through MCP is refused by Frappe itself (only
   Administrator may impersonate; Administrator is closed on MCP). Flow (frappe.flow call_api / run_action) has the same shape: NOT TESTED (needs a
   model provider). Fix direction: run the method named in tools/call (and Flow tool calls) through blind.apply_rules like guard_dispatch, or close
   MCP / Flow to everyone but the owner.
2. LOW (TEST) U05: audit_static.py no_exact_comparison_with_the_owner_account detects only a literal `owner_account()` or a Name `designated` /
   `owner_id` in an ==/!= comparison; 6 of 7 planted shapes are missed (variable `owner`, `in` tuple / set, get_single_value, dict key, __eq__). No
   such comparison exists in the app at dde49d9 (reviewer's grep), so no app defect follows from it today.
3. LOW (TEST) R12_03 row "parse: not a method path" is vacuous (passes whatever raw_method_of returns).
4. INFO D01: a positional call of the PARIS wrapper of make_mapped_doc (map_docs -> make_mapped_doc) ends in a 500 TypeError (the wrapper takes keyword
   arguments only): no figure, no security effect.
Passed (this round's scope): U01 (22 typed variants; every variant the database resolves to the owner is protected; no rename, no impersonation of the
owner), U02 (no look-alike account the database keeps apart is treated as the owner; long s / Kelvin sign are duplicates in utf8mb4_unicode_ci, dotless i
is a separate, powerless account), U03 (Contact / User Permission for the owner by variants: 403), D01 (nested dispatchers, alias inside a dispatcher,
/x, v2, JSON-body cmd: refused for the blind cashier, Administrator and sm2), R01 (double slash, %2F, %252F, trailing dot / slash, case, v2
doctype-relative alias forms, //api, /api//method, ';', %3F, JSON-body vs query cmd: no figure), the 4 NOT_DISPATCHERS reasons, test integrity, S01
(after the copy-detector fix), regression review2..review12 (only out-of-scope FAILs).
Status of the out-of-scope class (X01, for D-041): sm2 Notification preview_message (Jinja) through run_doc_method -> ((141, 32039.0),) = the company's
invoice count and paid total (bench: [[141, 32039.0]]); Administrator saves and runs a Query Report (module Desk, ref_doctype ToDo) -> the same figures.
Same root as R11-4 (T01) / R11-6 (T02).
Out of scope status: R10-4 (review10 D01) FAIL, R11-1 (review11 L01) FAIL, R11-4 (T01) FAIL, R11-6 (T02) FAIL, R12-4 (review12 P01) FAIL - unchanged.
Verdict for this round's scope: NOT READY (finding 1).
