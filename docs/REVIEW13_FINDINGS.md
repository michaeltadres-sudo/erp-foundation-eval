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
