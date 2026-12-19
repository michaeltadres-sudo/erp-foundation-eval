# INS1 — لوحات الأرقام (Insights) بتمشي على شاشة صلاحيات المالك (DASH-VIEW)

**بالعربي البسيط:** دلوقتي لوحات الأرقام الجاهزة (إضافة Insights) بقت مقفولة على أي حد غير المالك، ومحدش يقدر يفتحها إلا اللي المالك يديله الإذن بنفسه. المالك يفتح شاشة الصلاحيات، يختار الشخص، ويضيف له إجراء **DASH-VIEW** بـ "مسموح" (ولو عاوز لفرع معين يختار الفرع)، أو "يطلب موافقتك" فتوصله رسالة كل ما الشخص يحاول، أو "ممنوع". ولو شال القاعدة، اللوحات تتقفل تاني على طول. في ناس مقفولة عليهم مهما اتعمل: الكاشير، والمدير وهو بيبيع في ورديته، والزائر من غير دخول، ومدير النظام اللي مش محاسب وAdministrator بعد تحديد المالك. واللي ياخد الإذن بيشوف بس الصفوف اللي صلاحياته العادية بتسمح بيها (مدير الفرع شاف حركات خزنة فرعه بس). ومحدش غير المالك يقدر يخلي رسم أو لوحة تبان للكل، أو يشغلها "باسم المالك"، أو يشارك ملف، أو يغير إعدادات الإضافة، أو يشغل التنبيهات (التنبيهات مقفولة للكل لأنها بتبعت الأرقام برة البرنامج). وملفات المالك الخاصة محدش يفتحها، حتى مدير النظام المحاسب اللي أخد الإذن، إلا لو المالك شاركها معاه بنفسه. **ملاحظة مهمة:** مدير الفرع اللي متسجل على شاشة بيع (نقطة بيع) لسه قاعدة قديمة (D-032) بتمنع إنه ياخد دور الإضافة نفسه، فلو المالك عاوز مدير فرع يستخدم اللوحات فعلاً، محتاج قرار منه يسمح بالدور ده للي معاه DASH-VIEW.

Test build on fake data (TEST repo). Branch `paris-integ-ins1`, base `paris-integ` 33fd9f3. Code: `apps/paris_erp/paris_erp/dash_guard.py`
(Frappe side), `dash_guard_logic.py` (pure rules), lines appended at the end of `hooks.py`. No Frappe / ERPNext core change, no change to the
insights app, no new doctype or field, no whitelisted method. The guard never imports the add-on: with Insights absent nothing changes (CI proves
it on a site without the add-on).

## Who (D-097 action DASH-VIEW, owner only by default)

| Person | Result |
|---|---|
| The owner (designated; Administrator before a designation, D-033) | open |
| A person with the owner's rule DASH-VIEW = Grant (a branch-restricted person: for one of his branches, or a rule with no branch) | open, with his normal row permissions |
| Rule = Ask | `[ASK_OWNER]`, logged, the owner alerted (desk + WhatsApp queued Pending), one alert per hour |
| Rule = Block, or no rule | `[NOT_ALLOWED]`, logged |
| Guest | `[NOT_ALLOWED]` (the add-on's guest methods included) |
| A blind user: a cashier, a manager selling in his own open shift, a user with no PARIS role (blind.is_blind) | `[BLIND_COUNT]`, whatever the rule |
| Administrator / a System Manager who is no accountant, once an owner is designated (D-036) | `[COMPANY_FIGURES]`, whatever the rule |

Same order and same tests as "اسأل باريس" (ask._fixed_out). Every refusal is a 403 with no figure; fixed refusals are recorded in the PARIS Audit
Log (`access_refused`, rule DASH-VIEW) in their own commit.

## Where (per request: `before_request`, and `auth_hooks` for an API key / token request)

- the add-on's pages: `/insights` (and the site's `insights_path`), anything under it, `/_insights`;
- every method named `insights.` (also by the legacy `cmd=` route);
- every route naming a doctype `Insights ...` in any parameter: REST (v1 / v2), `frappe.client.*`, reportview, getdoc, `run_doc_method` (its
  `docs`), `parent` / `parenttype`, `ref_doctype`, `reference_doctype`, `share_doctype`, export, print.

F36's `role_screens.before_request` stays LAST (the same move-to-last block follows the INS1 lines; pure test and runtime check).

## No widening by anybody but the owner (document events)

- Insights Chart v3 / Dashboard v3 (`before_validate` and `validate`): a visibility other than Private, or "run as owner", is `[OWNER_ONLY]`
  unless the owner saves it. (The owner may widen: his choice; then a person he granted DASH-VIEW reads it. Recommendation: keep Private.)
- DocShare of any `Insights ...` document: the owner only (the add-on's share dialog and the "everyone" share included).
- Insights Settings, Insights Team, Insights Data Source v3 (in a request): the owner only.
- Insights Alert: never switched on (Disabled must stay set), for everybody: alerts send figures out by e-mail, Telegram or webhook.
- User (validate) and Has Role saved alone: an Insights role (Insights User / Insights Admin) is added only to the owner or to a person the guard
  lets in. Removing one is always allowed.

## The owner's private content

The add-on treats every System Manager as its admin, who opens every workbook (trial finding). PARIS adds `has_permission` and list conditions on
Insights Workbook / Query v3 / Chart v3 / Dashboard v3 / Folder / Alert, and the same check per request on the add-on's own API (its view methods
check only the add-on's rules): a person who is not the owner is refused a document of the owner's workbook, unless the owner shared that
workbook with him, or (read only) widened the chart / dashboard himself (a chart also through a widened dashboard showing it; a query through an
open chart).

## Tests

- Pure: `tests/paris/test_dash_guard.py` (156; committed before the code, twice: 8f92be4, e798988). Suite: 2799 passed / 1 skipped.
- Runtime (CI, add-on absent): `tests/paris/ins1_runtime_attacks.py` (`paris_ins1`): grant / Ask / Block / no rule / every-branch rule /
  removed for a branch manager; cashier, manager in an open shift and a non-accountant System Manager refused even with a Grant; Administrator
  refused once an owner is designated; accountant System Manager by rule; Guest; unrelated routes open; widening, share, alert, owner-only
  doctypes, Insights roles. Lab run of the same file (add-on installed): 193 PASS / 0 FAIL (`docs/lab/ins1_runtime_lab_checks.txt`).
- Lab over HTTP: `tests/lab/ins1_lab_run.py` + `ins1_lab_setup_console.py` (copies of the trial's scripts, originals untouched): 161 PASS /
  0 FAIL (`docs/lab/ins1_checks.txt`), the trial's 13 FAIL checks among them, now refused.

## Not closed / limits

- D-032: a person listed on a POS Profile (every branch manager with a branch) cannot hold an Insights role at all, so a DASH-VIEW grant alone
  does not let a branch manager use the add-on; the lab forced the role (TEST ONLY) to prove the guard. Letting it in needs an owner decision
  on D-032's allow-list.
- A Python call in a server shell (bench console) is not a route: no request guard sees it (true of every PARIS guard).
- The add-on's own workbook list for an Insights admin: checked in the lab, the owner's workbook was not listed; titles of other people's
  workbooks follow the add-on's rules.
- Desk "Dashboard Chart" / "Number Card" islands of the add-on were not built in the lab (not tested); they call `insights.` methods, which the
  guard covers.
- A person the owner grants and who is not on a sales screen still reads, inside the add-on, every row his normal permissions allow, including
  totals over them (that is what the grant gives). The blind count and D-036 people never get in.
