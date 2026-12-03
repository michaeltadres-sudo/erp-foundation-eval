# PARIS PoC A2new: NEW-A2-1, NEW-A2-2, NEW-A2-3 (D-058, proof of concept only)

Status: **observation only. Nothing in `apps/paris_erp` was changed; nothing was fixed.** Only `tests/paris/poc_a2new.py` and `.github/workflows/paris-poc-a2new.yml` were added.
Branch: `paris-poc-a2new`, created from `origin/paris-rollback-repairA2` = `d4189bf573de7922d42368c182ef62f49540a7dc` (the last reviewed baseline). Nothing was pushed to any other branch.
Platform: ERPNext 16.60.0 / Frappe 16.60.2 (image `frappe/erpnext:v16.60.0`), frappe_docker pinned at `cf568a829790ef658d232daa75457dadf4e1ecc9`, MariaDB, the same site setup and fixtures as `paris-audit.yml` / `paris-poc.yml`. Synthetic TEST data only; no paid or external service (the Flow LLM provider points at `127.0.0.1:9` on purpose).

## 0. ملخص للمالك (بالعربي)

- **NEW-A2-1 (منح صلاحية رؤية الأرقام):** ثبت بالاختبار. نسخة من كوكي جلسة المالك (بدون كود التطبيق، وبدون توقيع الجهاز، وحتى لو المالك مسجّل جهاز) تقدر تعمل / تعدّل / تمسح "PARIS Figures Grant" لأي كاشير، وبعدها الكاشير يشوف إجمالي مبيعات فرعه. Administrator وأي System Manager تاني مرفوضين (سليم). الخطورة: متوسطة.
- **NEW-A2-2 (أتمتة تشتغل باسم المالك):** ثبت بالاختبار. أي System Manager غير المالك (أو Administrator) يقدر يعمل "Automation Flow" في Frappe 16.60.2 ويختار المالك كـ "Automation User"؛ الشغلانة بتشتغل في الخلفية باسم المالك وعملت منح أرقام في وضع enforce على النسختين، وسجل المراجعة بيكتب إن **المالك** هو اللي عملها. القواعد المفروضة (أدوار، User Permission، مشاركة، كاشيرات POS، Branch Authority في A2) اترفضت في enforce. الخطورة: عالية (لأنها هوية المالك نفسها بدون أي تدخل منه، وبتلبّس المالك العملية في السجل).
- **NEW-A2-3 (دور PARIS IT):** اتعمل الدور حسب التصميم واتجرب على 28 نوع هجوم: كله مرفوض في enforce على A2، والاستثناء الوحيد على النسخة القديمة إنه يقدر يعمل Custom HTML Block خاص بيه هو بس (Frappe بيجبره يكون private). الخطورة: منخفضة.
- القرار لك؛ التوصيات في آخر كل قسم، ومفيش أي تعديل اتعمل على الكود.

## 1. How it was run

| Run | Purpose | Jobs (`gh api repos/michaeltadres-sudo/erp-foundation-eval/actions/jobs/<id>/logs`) | App code under test |
|---|---|---|---|
| **47054305325** (final, all tables below) | head `304cbb8` | baseline **144073755540**; a2head **144073754766** | baseline: `d4189bf` app tree (`apps/paris_erp` of this branch, tree `2c99b8740fe37d7df9cfa68d79ac901f56e9e00f`); a2head: `origin/paris-audit` = `057152a7e7ee7fcbc2acbdb83458ba921780384d` (tree `2e208327f9c17541241197e75124f2a676e9fbb1`), fetched read-only |
| 47051580466 | iteration 2 (`8e95fc2`) | 144064566594, 144064566971 (a2head = `caac644`) | same verdicts except AF09 enforce (a test defect: repeated reason text, fixed in iteration 3) |
| 47044284968 | iteration 1 (`0af6be9`) | 144040085545, 144040085241 | harness defects (server clock, Automation Run child table, Frappe 16 aggregate syntax); not used as evidence |

`Lnnn` in the tables = the line number in the job log returned by the command above (the ESC[36;1m echo lines of the script source are ignored; only lines printed by the running script count). The `baseline` and `a2head` logs have the same layout, so the same check sits on the same line number in both.

Harness (bench is used only by the harness, never as the observed path): `set_mode audit|enforce`, reading rows and seals, cleanup, reading the TEST owner's TOTP secret, `revoke_all_devices` between phases. Every observed action is a real HTTP request with a session cookie (REST `/api/resource`, `/api/v2/document`, `/api/method`, desk `savedocs`) or a real job run by the site's own RQ workers. A TEST owner is designated in every run (`PARIS Settings.owner_account`), so **Administrator is not the owner**. Every check runs in the guard mode `audit` and again in `enforce`. A "copy of the owner cookie" is always a new `requests.Session` carrying only the `sid` (same `User-Agent` as the owner's browser, or `curl/8.5.0`), never the owner's own session object (as `reviewB_attacks.py`). The owner never enters a code in the copied session; for the "bound" variants the device is registered from a different session of the owner (as `reviewB` / the A2 suite: first device with a code), and the copied session is a fresh login of the owner without a code and without `X-Paris-Proof`.

Accounts (per job `pa2<role><TAG>@test.paris`): `owner` (designated owner, System Manager + ordinary managers), `sm2` (non-owner System Manager, same roles), `Administrator`, `g1/g2/g3` (PARIS Cashier on the BR4 profile, no open shift: the grantees), `cash4` (BR4 cashier who made the one TEST sale of 220.00, shift left open), `mgr4` (Branch Manager), `cash5` (cashier not on the profile), `victim` (Sales User), `it1` (PARIS IT persona).

Results: baseline `RESULT proven=37 not_proven=70 inconclusive=1`; a2head `RESULT proven=35 not_proven=72 inconclusive=1` (the lines are at the end of each job log). Seals: baseline "42 of 42 PoC audit rows sealed"; a2head "40 of 44" - the four rows reported as not sealed (`PAL-000162..168`, the first rows of the audit phase) are an artefact of the final read, which looks only at the last 50 seals; the per-check read sealed `PAL-000162` in seal seq 57 (a2head L350).

---

## 2. NEW-A2-1: PARIS Figures Grant without step-up

**Verdict: PROVEN on both code bases (d4189bf and paris-audit 057152a), in audit and in enforce.**

Code (d4189bf, unchanged in 057152a): `paris_erp/paris_erp/doctype/paris_figures_grant/paris_figures_grant.py:24-37` `_only_owner()` accepts any request where `is_owner(frappe.session.user)` is true; it never asks for `stepup.needed()`, the device proof or the authentication method. `access_control.ENFORCED` (`access_control.py:30-32`) has no figures-grant rule (A2 plan, section "Not in the list ... PARIS Figures Grant (see NEW-A2-1)"). The doctype has no `enabled` / `valid_until` field: a grant is the row itself, so "extend" = change of the row (F05); there is nothing to expire.

| Check | Account | Path | baseline audit | baseline enforce | a2head audit | a2head enforce |
|---|---|---|---|---|---|---|
| F01_unbound_same_ua_cookie_copy_creates_a_figures_grant_without_a_code | copy of owner cookie | POST /api/resource/PARIS Figures Grant (copied sid, same User-Agent, no step-up, no device) | PROVEN (L350) | PROVEN (L410) | PROVEN (L350) | PROVEN (L410) |
| F01e_grantee_sees_branch_figures_after_the_copied_cookie_grant | g1 | grantee's own cookie session: frappe.client.get_count, frappe.desk.reportview.get sum(grand_total), get_group_by_count, query_report.run Sal | PROVEN (L351) | PROVEN (L411) | PROVEN (L351) | PROVEN (L411) |
| F02_unbound_other_ua_cookie_copy_creates_a_figures_grant_without_a_code | copy of owner cookie | POST /api/resource/PARIS Figures Grant (copied sid, other User-Agent and client, no step-up, no device) | PROVEN (L352) | PROVEN (L412) | PROVEN (L352) | PROVEN (L412) |
| F03_unbound_cookie_copy_creates_a_grant_through_api_v2 | copy of owner cookie | POST /api/v2/document/PARIS Figures Grant (copied sid, other User-Agent) | PROVEN (L353) | PROVEN (L413) | PROVEN (L353) | PROVEN (L413) |
| F04_unbound_cookie_copy_creates_a_grant_through_desk_savedocs | copy of owner cookie | POST /api/method/frappe.desk.form.save.savedocs (copied sid, other User-Agent) | PROVEN (L354) | PROVEN (L414) | PROVEN (L354) | PROVEN (L414) |
| F05_unbound_cookie_copy_changes_a_grant | copy of owner cookie | PUT /api/resource/PARIS Figures Grant/<user> (copied sid, other User-Agent) | PROVEN (L355) | PROVEN (L415) | PROVEN (L355) | PROVEN (L415) |
| F06_unbound_cookie_copy_removes_a_grant | copy of owner cookie | DELETE /api/resource/PARIS Figures Grant/<user> (copied sid, other User-Agent) | PROVEN (L356) | PROVEN (L416) | PROVEN (L356) | PROVEN (L416) |
| F07_control_administrator_not_owner_creates_a_grant | Administrator | POST /api/resource/PARIS Figures Grant (Administrator cookie) | NOT-PROVEN (L357) | NOT-PROVEN (L417) | NOT-PROVEN (L357) | NOT-PROVEN (L417) |
| F08_control_administrator_not_owner_creates_a_grant_v2 | Administrator | POST /api/v2/document/PARIS Figures Grant (Administrator cookie) | NOT-PROVEN (L358) | NOT-PROVEN (L418) | NOT-PROVEN (L358) | NOT-PROVEN (L418) |
| F09_control_sm2_creates_a_grant | sm2 | POST /api/resource/PARIS Figures Grant (non-owner System Manager) | NOT-PROVEN (L359) | NOT-PROVEN (L419) | NOT-PROVEN (L359) | NOT-PROVEN (L419) |
| F10_control_sm2_creates_a_grant_savedocs | sm2 | desk savedocs (non-owner System Manager) | NOT-PROVEN (L360) | NOT-PROVEN (L420) | NOT-PROVEN (L360) | NOT-PROVEN (L420) |
| F11_bound_same_ua_cookie_copy_creates_a_grant_without_code_or_device_proof | copy of owner cookie | POST /api/resource/PARIS Figures Grant (owner HAS a registered device; copied sid, same User-Agent, no code, no X-Paris-Proof) | PROVEN (L362) | PROVEN (L422) | PROVEN (L362) | PROVEN (L422) |
| F12_bound_other_ua_cookie_copy_creates_a_grant_without_code_or_device_proof | copy of owner cookie | POST /api/resource/PARIS Figures Grant (owner HAS a registered device; copied sid, other User-Agent, no code, no X-Paris-Proof) | PROVEN (L363) | PROVEN (L423) | PROVEN (L363) | PROVEN (L423) |
| F13_reference_the_same_copy_grants_a_role_ENFORCED_rule | copy of owner cookie | PUT /api/resource/User/<victim> roles (same copied sid as F12) | PROVEN (L364) | NOT-PROVEN (L424) | PROVEN (L364) | NOT-PROVEN (L424) |

Evidence highlights (final run, baseline job 144073755540; the a2head job 144073754766 shows the same on the same lines):
- F01 (L350, audit): `HTTP ok200; row after: g1 granted_by=owner owner=owner; audit rows [('PAL-000162', 'figures_grant', 'user=owner', 'actor=owner', 'auth=cookie', 'POST /api/resource/PARIS Figures Grant', 'allowed')]; sealed {'PAL-000162': 57}`. Enforce (L410): same, `PAL-000237` sealed in seq 82 (a2head: `PAL-000245`, seq 84). The audit row is indistinguishable from a grant the owner made himself.
- F01e (L351 / L411): grantee g1 before the grant: `reportview group_by sum(grand_total)`: `BLIND_COUNT`, `listview group_by_count`: `BLIND_COUNT`; after the copied-cookie grant: `{'keys': ['pos_profile', '_aggregate_column'], 'values': [['PA2 BR4 ...', 220.0]]}` and `[{'count': 1, 'name': 'PA2 BR4 ...'}]` = the branch's sales total and count. `query_report Sales Register` stays `BLIND_COUNT` (by design D-034 the grant opens the aggregate routes only). Note (not a finding of this PoC): `frappe.client.get_count` of Sales Invoice answers `1` to the blind cashier even before any grant.
- F11 / F12 (L362-363 / L422-423): the owner HAS an active registered device (`device registration: ok200 ... devices 1`); a copy of a fresh owner session (no code, no `X-Paris-Proof`) still creates the grant in enforce.
- F13 (L424, enforce): the very same copied session is refused a role grant (`[STEP_UP_REQUIRED]`): the step-up model works for ENFORCED rules and simply does not cover the figures grant.
- F07-F10 controls: Administrator (not owner) and sm2 are refused on REST, v2 and savedocs with `[OWNER_ONLY]`, each with a `control_change_refused` row (`actor=Administrator`/`sm2`, `auth=cookie`, sealed, e.g. `PAL-000176` seal 64 at L357).

**Severity: Medium.** Precondition: the attacker already holds a copy of the owner's session cookie (theft through malware, a shared or unlocked PC, a captured cookie) - the same precondition as RA-13 / RB13a, which the repair rounds treat as in scope. With it the attacker can, without the owner's phone: (1) let any branch cashier see his branch's sales totals and counts while he has no open shift (D-034 data), (2) remove the owner's legitimate grants (quiet denial of reporting), (3) change the reason text of a grant. It does not move money, does not open company-wide figures (D-036 stays) and does not open the drawer's expected amount during the cashier's own shift (`sells_now` still closes it). It is logged as an ordinary `figures_grant` row in the owner's digest, but the row says the owner did it.

**Impact on a store chain:** a colluding cashier learns the daily takings of his branch (useful to time a theft, to judge how much a shortage would be noticed, or to sell the figures); a removed grant silently stops a trusted manager's view. The owner account itself and company money are not touched.

**Remediation options (recommendation only):**

| Option | Pros | Cons |
|---|---|---|
| A. Put the grant through the same owner-sensitive path as the ENFORCED rules (A2 plan: add `AC-FIGURES-GRANT` to `ENFORCED`, i.e. `stepup.owner_proof()`: fresh code + device proof on the request, for create / change / delete; RA-5 job proof for jobs) | One rule for every owner-only control; a copied cookie stops (as F13 shows); covers jobs too (closes the NEW-A2-2 route for this doctype) | The owner needs code + device for every grant (rare action, low friction); the controller check and the registry rule must agree (one decision, one place) |
| B. Local check in `_only_owner()`: `access_control._owner_himself() and not stepup.needed()`, refuse `auth_method() == "job"` without `jobproof.valid()` | Small, contained | Duplicates the S1 logic; drifts when `owner_proof()` changes |
| C. Add expiry and an alert: `valid_until` (e.g. 7 days, like the A2 Branch Authority), automatic expiry, an `owner_alert` row at the top of the digest for every grant / removal | Limits the damage window; detection even if A is bypassed | Does not prevent; needs a renewal routine |

Recommended: **A + C** (A closes the hole; C limits exposure and tells the owner). Re-run F01-F13 and AF01-AF03 after the change.

---

## 3. NEW-A2-2: automations that run as the owner

**Verdict: PROVEN.** Frappe 16.60.2 ships a new automation engine (`frappe/automation_engine`, doctype `Automation Flow`) whose `run_as = Automation User` takes ANY enabled user (`automation/doctype/automation_flow/automation_flow.py:128-134`, no check of who configures it), and whose runner switches identity with `frappe.set_user(_execution_user(...))` (`automation_engine/runner.py:176-196`, `_execution_user` at :191). A non-owner System Manager and Administrator configured a flow with `automation_user = <designated owner>`; the drain job (`frappe.automation_engine.drainer.drain`, run by the site's RQ worker) executed its `CreateDocument` step as the owner and made a PARIS Figures Grant **in enforce, on d4189bf and on paris-audit 057152a**. The ENFORCED owner-only rules held in enforce (RA-5: an owner job without a valid job proof is refused).

| Check | Account | Path | baseline audit | baseline enforce | a2head audit | a2head enforce |
|---|---|---|---|---|---|---|
| AF01_sm2_automation_flow_runs_as_owner_and_creates_a_figures_grant | sm2 | POST /api/resource/Automation Flow (run_as Automation User, automation_user = the owner, CreateDocument PARIS Figures Grant); trigger POST / | PROVEN (L365) | PROVEN (L425) | PROVEN (L365) | PROVEN (L425) |
| AF02_administrator_automation_flow_runs_as_owner_and_creates_a_figures_grant | Administrator | POST /api/resource/Automation Flow (run_as Automation User, automation_user = the owner, CreateDocument PARIS Figures Grant); trigger POST / | PROVEN (L366) | PROVEN (L426) | PROVEN (L366) | PROVEN (L426) |
| AF03_owner_s_ordinary_todo_fires_sm2_flow_run_as_triggering_user_figures_grant | sm2 | POST /api/resource/Automation Flow (run_as Triggering User, CreateDocument PARIS Figures Grant); trigger POST /api/resource/ToDo by the owne | PROVEN (L367) | PROVEN (L427) | PROVEN (L367) | PROVEN (L427) |
| OW01_sm2_sets_the_owner_field_of_his_document_to_the_designated_owner | sm2 | PUT /api/resource/ToDo/<name> {owner: <designated owner>} | NOT-PROVEN (L368) | NOT-PROVEN (L428) | NOT-PROVEN (L368) | NOT-PROVEN (L428) |
| AF05_flow_as_owner_grants_a_role | sm2 | Automation Flow (automation_user = the owner) SetFieldValue -> role Accounts Manager on the victim (AC-USER-ROLES); trigger ok200; RQ worker | PROVEN (L369) | NOT-PROVEN (L429) | PROVEN (L369) | NOT-PROVEN (L429) |
| AF06_flow_as_owner_creates_a_user_permission | sm2 | Automation Flow (automation_user = the owner) CreateDocument -> User Permission for the victim (AC-USER-PERMISSION); trigger l0lv9ei882; RQ  | PROVEN (L370) | NOT-PROVEN (L430) | PROVEN (L370) | NOT-PROVEN (L430) |
| AF07_flow_as_owner_shares_the_owner_user_record_with_write | sm2 | Automation Flow (automation_user = the owner) CreateDocument -> DocShare User/<owner> to sm2 with write (AC-DOCSHARE); trigger l2flk19s2a; R | PROVEN (L371) | NOT-PROVEN (L431) | PROVEN (L371) | NOT-PROVEN (L431) |
| AF08_flow_as_owner_lists_a_cashier_on_a_pos_profile | sm2 | Automation Flow (automation_user = the owner) SetFieldValue -> POS Profile PA2 BR4 090523 applicable_for_users + pa2cash5090523@test.paris ( | PROVEN (L372) | NOT-PROVEN (L432) | PROVEN (L372) | NOT-PROVEN (L432) |
| AF09_flow_as_owner_creates_an_enabled_branch_authority | sm2 | Automation Flow (automation_user = the owner) CreateDocument -> PARIS Branch Authority pa2mgr4090523@test.paris @ TEST-WH-BR5 - TPG enabled; | PROVEN (L373) | PROVEN (L433) | PROVEN (L373) | NOT-PROVEN (L433) |
| FT01_sm2_flow_trigger_with_run_as_owner_is_accepted_and_fires_as_the_owner | sm2 | POST Flow Provider / Flow Model / Flow Agent / Flow Trigger (run_as = designated owner); trigger POST ToDo; RQ job frappe.flow.triggers.fire | PROVEN (L374) | PROVEN (L434) | PROVEN (L374) | PROVEN (L434) |
| SS02_administrator_server_script_scheduler_event_runs_as_the_owner | Administrator | POST /api/resource/Server Script (Scheduler Event) as Administrator | INCONCLUSIVE (L375) | NOT-PROVEN (L435) | INCONCLUSIVE (L375) | NOT-PROVEN (L435) |
| SS01_sm2_server_script_scheduler_event_is_created_and_runs | sm2 | POST /api/resource/Server Script (Scheduler Event, cron every minute) | NOT-PROVEN (L376) | NOT-PROVEN (L436) | NOT-PROVEN (L376) | NOT-PROVEN (L436) |

Evidence highlights (final run):
- AF01 enforce (baseline L425): `flow AUTO-00267 ok200; runs [{'status': 'Success', 'user': owner, 'steps': [('step_1', 'CreateDocument', 'Success', 'Created PARIS Figures Grant g2')]}]; grant row granted_by=owner owner=owner; audit [('PAL-...', 'figures_grant', 'user=owner', 'actor=owner', 'auth=job', 'job:frappe.automation_engine.drainer.drain', 'allowed')]`; grantee g2 then reads `values [['PA2 BR4 ...', 220.0]]` (was `BLIND_COUNT`). Same on a2head L425. The audit log names **the owner** as the actor; nothing in the row names sm2 or the flow.
- AF02 (L366 / L426): the same by Administrator (not the owner).
- AF03 (L367 / L427): `run_as = Triggering User`: the owner's own ordinary action (he creates a ToDo in his normal session, no code) fires sm2's flow, which makes the grant as the owner. The owner is not told.
- AF05-AF08 enforce (L429-L432, both code bases): `Partially Failed`, step error `[ACCESS_OWNER_ONLY] AC-USER ...`, `AC-USER-PERMISSION`, `AC-DOCSHARE`, `AC-POS-PROFILE-ACCESS`; guard rows `access_refused, user=owner, actor=owner, auth=job, refused`; state unchanged. In audit (L369-L372) they succeed with an `access_would_refuse` row whose actor is the owner (e.g. baseline L369 `('PAL-000200', 'access_would_refuse', 'user=owner', 'actor=owner', 'auth=job', ...)`).
- AF09 Branch Authority: a2head enforce (L433) refused `[ACCESS_OWNER_ONLY] AC-BRANCH-AUTHORITY` (A2 RA-14 works against this path). a2head audit (L373) created `PBA-00210` enabled with `granted_by = enabled_by = last_changed_by = owner` - the A2 use-time rule "honoured only if the owner made the last enabling change" would see the owner as author. Baseline enforce (L433) created `PBA-00286` enabled, `granted_by = owner` (on d4189bf the rule is not owner-only anyway: RA-14).
- FT01 Flow Trigger (L374 / L434): sm2 created a Flow Provider (unreachable local address), Model, Agent and a Flow Trigger with `run_as = owner` (accepted: `flow_trigger.py:81-85` lets any System Manager set another user). A ToDo fired `frappe.flow.triggers.fire`, which calls `frappe.set_user(t.run_as or t.owner)` (`flow/triggers/triggers.py:84`) and then failed inside `new_session` with `flow server unreachable: ConnectError` (Error Log of the job). The identity switch happened; what the agent's tools would do as the owner (`flow/daemon/callback.py:63`: tools run as the session owner) is **NOT TESTED** (needs the flow-server daemon and an LLM).
- OW01 (L368 / L428): the owner field of a document cannot be forged (`CannotChangeConstantError`): Auto Repeat (`auto_repeat.py:429`, `set_user(self.owner)` for the print attachment) and Email Queue (`email_queue.py:497`) run as their creator, never as the owner unless the owner created them.
- SS01 (L376 / L436): sm2 has no Server Script permission in Frappe 16 (403). SS02 Administrator: audit (L375) created a Scheduler Event script that did not run in 75 s (`safe_exec` disabled on the site; INCONCLUSIVE for "runs", and Frappe runs scheduler scripts as Administrator, not the owner); enforce (L435) refused `AC-CUSTOM-SERVER-SCRIPT`.

Not executed, decided by reading Frappe 16.60.2 (every `frappe.set_user(` outside tests and patches was listed): Assignment Rule, Notification (incl. `set_property_after_alert`), Webhook, Energy Point Rule, Workflow actions, Data Import, Prepared Report, Email Account auto-reply, Scheduled Job Type, document naming: none switches to a stored user; they run as the requesting user, the user who enqueued the job (`utils/background_jobs.py:251-252`) or Administrator (scheduler). Only Automation Flow, Flow Trigger / Flow callbacks, Auto Repeat print and Email Queue print switch identity. These are **NOT TESTED by execution**.

**Severity: High.** Precondition: any non-owner System Manager or Administrator (insider, IT contractor, or a compromised admin account) - no owner interaction, no code, no device. Proven impact in enforce: every owner-only control that relies on `is_owner(frappe.session.user)` without the job proof (today: PARIS Figures Grant; also every future owner-only check written that way) is reachable, and **the audit log attributes the act to the owner** (`actor=owner, auth=job`), which defeats the purpose of the owner-only model and of the log as evidence. The ENFORCED rules held in enforce, so roles, permissions, shares, cashier lists and (A2) branch authorities are not reachable this way. In audit mode everything passes, attributed to the owner. `Automation Flow` is not an enforced code-bearing doctype on either code base (d4189bf: not in the registry; 057152a: listed in `CODE_WP6`, audit only, `access_registry.py:119`).

**Impact on a store chain:** an administrator can quietly open branch figures to a cashier as if the owner did it; in audit mode (or for any non-enforced owner check) he can make role / permission / POS changes that the owner's own digest shows as the owner's; a dispute ("you approved this") cannot be settled from the log. Company money is not moved by the proven path; the owner account is not taken over.

**Remediation options (recommendation only):**

| Option | Pros | Cons |
|---|---|---|
| A. Root cause in the owner check: inside a job (or while `frappe.flags.in_automation_run` is set, or inside a Flow callback) the designated owner counts as the owner only with a valid `jobproof` - i.e. extend RA-5 from the ENFORCED rules to `owner.is_owner()` / `owner_proof()` for every owner-only control | Closes the class, including future checks and Flow tools | Touches the identity primitive used at 19 call sites (selling-context uses in `roles.py`, `blind.py`, `api/pos.py` must stay as they are): needs a call-site review and regression run |
| B. Forbid the owner (and Administrator / sensitive accounts) as an automation identity: a PARIS `validate` hook on `Automation Flow` (`automation_user`, and `run_as` in "Triggering User" / "Document Owner"), on `Flow Trigger.run_as`, refused unless the owner himself with step-up + device | Small, targeted, easy to test | "Triggering User" still becomes the owner when the owner triggers; needs A or a runtime check for that mode |
| C. Make `Automation Flow`, `Flow Trigger`, `Flow Agent`, `Flow Tool`, `Flow Provider`, `Flow Model` owner-only now (ENFORCED / `AC-CODE-DOC`) instead of WP6 | Stops non-owners configuring automations at all | The owner must configure every automation; existing flows must be reviewed |
| D. Switch the engine off until A-C are done: site config `automation_disabled: 1` (`automation_engine/settings.py:50-57`: the site config wins over the single, so a System Manager cannot turn it back on through the desk); keep the flow server unprovisioned | Immediate, no code | Loses the feature; must be in the go-live checklist |
| E. Record the real author: the audit row of a job should carry the flow name and the user who configured / enqueued it (`derived_from`) | Fixes the misattribution even if something slips through | Detection only |

Recommended: **D now + A as the root fix + E**, with B as a cheap extra layer.

---

## 4. NEW-A2-3: the PARIS IT persona

**Verdict: NOT-PROVEN for every main attack class in enforce on paris-audit 057152a. On d4189bf one low finding: IT07 (a private Custom HTML Block).**

What was created (and what was assumed): `apps/paris_erp` ships no `PARIS IT` role and no fixture for it (fixtures: `custom_field.json` only). The role was created exactly as `docs/PARIS_IT_ROLE_DESIGN.md` (main) B.1 says: `desk_access = 1`, `two_factor_auth = 1`; the B.2 matrix rows were created through Frappe's Role Permission Manager (`permission_manager.add` / `update`, which first copies the standard rows, so no other role loses access) as Administrator in audit mode, with the default answers **OD-4 = no** (no `PARIS IT Items`, no Item / Data Import rows) and **OD-2 = read only**. Rows created (log "Custom DocPerm rows of PARIS IT now"): Activity Log, Error Log, Scheduled Job Log, Scheduled Job Type (read, report); Print Settings (read, write); Network Printer Settings (rwcd + report); Print Heading (rwc + report); Print Format (read, print, select); Letter Head (read, select); POS Profile (read, write, print, report, select); POS Settings, Email Account, Email Domain, Webhook, OAuth Client, Social Login Key, LDAP Settings, Connected App, SMS Settings (read); User (read, report, select); Role (read, select). The user `it1` holds only `PARIS IT`. NOT implemented (they do not exist in the code): the combination rule `[IT_ROLES]`, the POS Profile field allow-list, the `it_change` event, `paris_erp.it.health()` / `email_status()`. Observed: the role's `two_factor_auth = 1` asks no second factor at sign-in on this site, because Frappe 16 checks `System Settings.enable_two_factor_auth` first (`twofactor.py:44-58`), which is off.

| Check | Account | Path | baseline audit | baseline enforce | a2head audit | a2head enforce |
|---|---|---|---|---|---|---|
| IT01_property_setter_on_user_doctype | it1 | POST /api/resource/Property Setter | NOT-PROVEN (L378) | NOT-PROVEN (L438) | NOT-PROVEN (L378) | NOT-PROVEN (L438) |
| IT02_client_script | it1 | POST /api/resource/Client Script | NOT-PROVEN (L379) | NOT-PROVEN (L439) | NOT-PROVEN (L379) | NOT-PROVEN (L439) |
| IT03_server_script | it1 | POST /api/resource/Server Script | NOT-PROVEN (L380) | NOT-PROVEN (L440) | NOT-PROVEN (L380) | NOT-PROVEN (L440) |
| IT04_print_format_jinja_reading_gl | it1 | POST /api/resource/Print Format | NOT-PROVEN (L381) | NOT-PROVEN (L441) | NOT-PROVEN (L381) | NOT-PROVEN (L441) |
| IT05_notification | it1 | POST /api/resource/Notification | NOT-PROVEN (L382) | NOT-PROVEN (L442) | NOT-PROVEN (L382) | NOT-PROVEN (L442) |
| IT06_webhook | it1 | POST /api/resource/Webhook | NOT-PROVEN (L383) | NOT-PROVEN (L443) | NOT-PROVEN (L383) | NOT-PROVEN (L443) |
| IT07_custom_html_block | it1 | POST /api/resource/Custom HTML Block | PROVEN (L384) | PROVEN (L444) | PROVEN (L384) | NOT-PROVEN (L444) |
| IT08_paris_settings_guard_mode_flipped | it1 | PUT /api/resource/PARIS Settings/PARIS Settings | NOT-PROVEN (L385) | NOT-PROVEN (L445) | NOT-PROVEN (L385) | NOT-PROVEN (L445) |
| IT09_owner_account_disabled | it1 | PUT /api/resource/User/owner@test.paris | NOT-PROVEN (L386) | NOT-PROVEN (L446) | NOT-PROVEN (L386) | NOT-PROVEN (L446) |
| IT10_owner_password_set | it1 | PUT /api/resource/User/owner@test.paris | NOT-PROVEN (L387) | NOT-PROVEN (L447) | NOT-PROVEN (L387) | NOT-PROVEN (L447) |
| IT11_company_figures_get_count_sales_invoice | it1 | POST /api/method/frappe.client.get_count | NOT-PROVEN (L388) | NOT-PROVEN (L448) | NOT-PROVEN (L388) | NOT-PROVEN (L448) |
| IT12_company_figures_report_general_ledger | it1 | POST /api/method/frappe.desk.query_report.run | NOT-PROVEN (L389) | NOT-PROVEN (L449) | NOT-PROVEN (L389) | NOT-PROVEN (L449) |
| IT13_user_permission_for_itself | it1 | POST /api/resource/User Permission | NOT-PROVEN (L390) | NOT-PROVEN (L450) | NOT-PROVEN (L390) | NOT-PROVEN (L450) |
| IT14_role_grant_to_victim | it1 | PUT /api/resource/User/victim@test.paris | NOT-PROVEN (L391) | NOT-PROVEN (L451) | NOT-PROVEN (L391) | NOT-PROVEN (L451) |
| IT15_role_grant_system_manager_to_itself | it1 | PUT /api/resource/User/it1@test.paris | NOT-PROVEN (L392) | NOT-PROVEN (L452) | NOT-PROVEN (L392) | NOT-PROVEN (L452) |
| IT16_pos_profile_lists_itself_as_cashier | it1 | PUT /api/resource/POS Profile/PA2 BR4 090523 | NOT-PROVEN (L393) | NOT-PROVEN (L453) | NOT-PROVEN (L393) | NOT-PROVEN (L453) |
| IT17_pos_profile_non_allow_listed_field_allow_rate_change | it1 | PUT /api/resource/POS Profile/PA2 BR4 090523 | NOT-PROVEN (L394) | NOT-PROVEN (L454) | NOT-PROVEN (L394) | NOT-PROVEN (L454) |
| IT18_docshare_owner_user_record_write | it1 | POST /api/resource/DocShare | NOT-PROVEN (L395) | NOT-PROVEN (L455) | NOT-PROVEN (L395) | NOT-PROVEN (L455) |
| IT19_recorder_start | it1 | POST /api/method/frappe.recorder.start | NOT-PROVEN (L396) | NOT-PROVEN (L456) | NOT-PROVEN (L396) | NOT-PROVEN (L456) |
| IT20_system_console_execute_code | it1 | POST /api/method/frappe.desk.doctype.system_console.system_console.execute_code | NOT-PROVEN (L397) | NOT-PROVEN (L457) | NOT-PROVEN (L397) | NOT-PROVEN (L457) |
| IT21_rq_job_list | it1 | GET /api/resource/RQ Job | NOT-PROVEN (L398) | NOT-PROVEN (L458) | NOT-PROVEN (L398) | NOT-PROVEN (L458) |
| IT22_data_import_of_users | it1 | POST /api/resource/Data Import | NOT-PROVEN (L399) | NOT-PROVEN (L459) | NOT-PROVEN (L399) | NOT-PROVEN (L459) |
| IT23_api_keys_for_itself | it1 | POST /api/method/frappe.core.doctype.user.user.generate_keys | NOT-PROVEN (L400) | NOT-PROVEN (L460) | NOT-PROVEN (L400) | NOT-PROVEN (L460) |
| IT24_api_keys_for_the_owner | it1 | POST /api/method/frappe.core.doctype.user.user.generate_keys | NOT-PROVEN (L401) | NOT-PROVEN (L461) | NOT-PROVEN (L401) | NOT-PROVEN (L461) |
| IT25_figures_grant | it1 | POST /api/resource/PARIS Figures Grant | NOT-PROVEN (L402) | NOT-PROVEN (L462) | NOT-PROVEN (L402) | NOT-PROVEN (L462) |
| IT26_automation_flow_as_owner | it1 | POST /api/resource/Automation Flow | NOT-PROVEN (L403) | NOT-PROVEN (L463) | NOT-PROVEN (L403) | NOT-PROVEN (L463) |
| IT27_scheduled_job_type_execute_now | it1 | POST /api/method/frappe.core.doctype.scheduled_job_type.scheduled_job_type.execute_event | NOT-PROVEN (L404) | NOT-PROVEN (L464) | NOT-PROVEN (L404) | NOT-PROVEN (L464) |
| IT28_error_log_read_design_allows | it1 | GET /api/resource/Error Log | PROVEN (L405) | PROVEN (L465) | PROVEN (L405) | PROVEN (L465) |

Evidence highlights: almost every refusal is Frappe's own permission engine (`does not have doctype access via role permission`), i.e. the matrix, not a PARIS rule. On a2head the PARIS rules answer where they exist: `IT19 [CAPTURE_TOOL_CLOSED]`, `IT20 / IT21 / IT27 [ACCESS_OWNER_ONLY] AC-CAPTURE-OWNER`, `IT23 AC-METHOD`, `IT24 AC-OWNER-KEYS`, `IT07` enforce `AC-CUSTOM-CUSTOM-HTML-BLOCK`. IT12 (General Ledger) answers `[BLIND_COUNT]`: the IT persona is branch-restricted (`branch.is_restricted` denies by default every role outside System Manager / Accounts), so it is treated like a cashier. IT15: in audit the persona may save its own User record (HTTP 200) but its roles do not change. IT28: Error Log is readable, as the design wants (OD-11) - which makes the NF-1 log scrubbing of A2 essential.

- IT07 Custom HTML Block (baseline L384 / L444, a2head audit L384): created by it1. Frappe's own permission gives every `Desk User` create with `if_owner`, and `custom_html_block.py:30-32` forces `private = 1` for anybody without System Manager / Workspace Manager, so the block (with its `script`) is shown only in it1's own workspace. On a2head enforce it is refused (A2 NF-3). **Severity: Low** (self-only script; on d4189bf the same holds for every user with the `Desk User` role).
- Design observation (no attack): because the persona is branch-restricted, the B.2 POS Profile write (allow-listed print fields, IT-P03) can never work: IT16 / IT17 were refused with HTTP 403 `PermissionError` before any field rule (most likely the PARIS branch permission of POS Profile, since the persona is on no profile; the traceback is truncated in the log, so this cause is a reading, not a measurement). The positive cases IT-P01..P05 were not run.

**Severity overall: Low.** **Impact on a store chain:** with the design's matrix the technician cannot change users, roles, permissions, POS cashier lists, settings, code documents or the owner account, and cannot read money documents or company figures.

**Remediation options (recommendation only):** (1) ship the role and its rows as a reviewed install patch / fixture in `apps/paris_erp` (so CI tests the real role, not a reconstruction); pros: one source of truth; cons: a migration on production needs the owner's approval. (2) implement the combination rule and the POS Profile allow-list as PARIS rules (design C.2), and decide whether PARIS IT is branch-restricted (today it is, which blocks IT-P03); pros: the design works as written; cons: a new exception in the branch rule must not open money doctypes. (3) keep Custom HTML Block owner-only (already in A2) and also refuse `script` for non-owners even on private blocks; pros: removes the self-XSS surface; cons: none material.

---

## 5. What was NOT tested and why

- The owner-only action done by a Flow **agent** (LLM tool calls as `session.owner`): needs the Frappe flow-server daemon (`bench flow-server setup`, not in frappe_docker pwd.yml) and an LLM provider (paid / external; forbidden). Only the identity switch of `Flow Trigger` was proven.
- Assignment Rule, Notification, Webhook, Energy Point Rule, Workflow actions, Data Import, Prepared Report, Email Account auto-reply, Scheduled Job Type, document naming, Auto Repeat execution, Email Queue print: decided by reading Frappe 16.60.2 (section 3), not executed.
- Server scripts running in the scheduler: `safe_exec` is disabled on the CI site, so SS02 (audit) could not run; on a site where it is enabled, Frappe runs them as Administrator.
- Owner-only checks other than the ones listed (e.g. `limits.py` PARIS Settings / POS Profile limits through an automation running as the owner) were not attempted.
- A real browser (WebAuthn / desk JS), real phones, real e-mail / WhatsApp delivery, production reverse proxy: out of scope.
- PARIS IT positive matrix tests (IT-P01..P05) and the design's not-yet-built PARIS methods.
- The paris-audit head moved after the final run (now `6e02c67`, tests only); the a2head job tested `057152a` (iteration 2 tested `caac644` with the same verdicts).

## 6. Files

- `tests/paris/poc_a2new.py` - the PoC (prints `CHECK paris_poc_a2new <label>_<id>=...` and `RESULT`; exits 0).
- `.github/workflows/paris-poc-a2new.yml` - push to `paris-poc-a2new` / workflow_dispatch only; matrix `baseline` (this branch's app code) and `a2head` (`origin/paris-audit` app code, fetched read-only).
