# تجربة إضافة "مساعد فرابي" (Frappe Assistant Core) في المعمل — 20 ديسمبر 2026

**الطلب:** المالك اختار يوم 20 ديسمبر نجرب الإضافة دي. هي بتخلي برنامج ذكاء اصطناعي من بره (زي تطبيق Claude اللي معاك) يقرا بيانات البرنامج بصلاحيات الشخص نفسه.
**البيئة:** المعمل المحلي على بيانات تجريبية بس. ما وصّلناش أي ذكاء اصطناعي حقيقي، وما حطيناش أي مفتاح. كل أداة من أدوات الإضافة اتنادت بإيدنا، بنفس الطريقة اللي برنامج الذكاء الاصطناعي هيناديها بيها، وبحساب كل مستخدم تجريبي.

## النتيجة بالعربي البسيط

**هي إيه؟** إضافة مجانية بتفتح "باب" في البرنامج. تطبيق Claude أو ChatGPT يدخل من الباب ده ويسأل أسئلة حرة عن أي حاجة الشخص مسموح له يشوفها، زي الفواتير والعملاء والتقارير.

**اللي اشتغل كويس:**
- اتركبت على نسختنا من غير ما نلمس أساس البرنامج. ترتيب حماية باريس فضل زي ما هو.
- عزل الفروع ماشي. مدير فرع (أ) ما شافش فواتير فرع (ب) بأي طريقة.
- سعر الشراء والمكسب فضلوا مستخبيين عن الكاشير ومدير الفرع.
- قاعدة "امنع" اللي المالك بيحطها على شخص (D-097) اشتغلت.
- أي حد من غير مفتاح اترفض.
- لو قفلنا أدوات الكتابة من إعداداتها، بتختفي فعلًا ومحدش يقدر يكتب بيها.
- كل سؤال بيتسجل في سجل الإضافة باسم الشخص.

**اللي بيكسر قواعد باريس (22 فحص فشل من 78):**
1. **الكتابة مفتوحة من أول يوم:** بعد التركيب على طول، الكاشير قدر ينشئ ويمسح، ومدير الفرع عدّل اسم عميل. يعني الذكاء الاصطناعي كان يقدر يغيّر بيانات. ده عكس القاعدة رقم 1 بتاعة D-126 (قراية بس). الحل سهل: نقفلها من الإعدادات، وجربناه ونجح.
2. **الجرد الأعمى للكاشير اتكسر:** الكاشير وهو في نص الوردية سأل "مجموع مبيعاتي كام؟" وخد الرقم (100 جنيه). نفس السؤال من شاشات باريس بيترفض. ده عكس D-034 وD-035.
3. **أرقام الشركة كلها اتكشفت لغير المالك (D-036):** حساب Administrator شاف إجمالي مبيعات الشركة، وتقرير المكسب بأسعار الشراء، وتحليل المبيعات. ومدير النظام اللي مش المالك عرف عدد حركات المخزن في الشركة كلها. والأداة اللي بتكتب استعلام مباشر على قاعدة البيانات أخطر حاجة: لو اتفتحت، مدير النظام بيقرا أي حاجة، حتى تليفونات العملاء وأسعار الشراء. الأداة دي مقفولة من الأول، وفضلت مقفولة.
4. **أسامي العملاء وتليفوناتهم بتخرج للذكاء الاصطناعي:** مفيش أي فلتر. لو المالك سأل عن عميل، الاسم والتليفون بيروحوا لشركة الذكاء الاصطناعي. ده عكس القاعدة رقم 2 بتاعة D-126.
5. **السجل:** سجل الإضافة ممكن يتمسح من مدير نظام مش المالك. والقرايات اللي عدّت من الباب ده مش بتظهر في سجل باريس المختوم.
6. **أي حد على الإنترنت يقدر يسجّل "عميل دخول" جديد** في البرنامج من غير ما يكون معاه حساب. ده بيحصل من الإعداد الأولي للإضافة.

**لقيناها بالمرة في باريس نفسه (مش في الإضافة):** مدير نظام مش المالك، لو معاه صلاحية مخزن، بيقدر يعرف إجمالي قيمة المخزون في الشركة كلها من شاشات باريس العادية. ده محتاج قرار المالك قبل أي تصليح.

**التكلفة:**
- الإضافة نفسها ببلاش. رخصتها AGPL-3.0، وتقدر تاخد كودها وتشغله على أي سيرفر من غير حساب ولا اشتراك. ملاحظة، مش رأي قانوني: لو عدّلنا فيها وخلّينا ناس من بره تستخدمها على الشبكة، لازم نديهم كود التعديل.
- محتاجة برنامج ذكاء اصطناعي من بره. اشتراك Claude بتاعك الحالي بيكفي، ومش هتدفع حاجة زيادة. في الخطة المجانية يتسمح بوصلة واحدة بس من النوع ده. السعر الرسمي لـClaude Pro هو 20 دولار في الشهر، وMax بـ100 دولار (موقع claude.com/pricing، النهارده 20 ديسمبر 2026).
- فيه جزء تاني في الإضافة اسمه "الشات جوه البرنامج". ده بيشتغل باشتراك مدفوع من الشركة اللي عاملاها، ومش محتاجينه، وهو مقفول.
- عشان تطبيق Claude يوصل للبرنامج لازم البرنامج يبقى مفتوح على الإنترنت. ده محتاج سيرفر.

**هل البيانات بتخرج؟** أيوه. كل اللي الأداة بترجّعه بيروح لشركة الذكاء الاصطناعي جوه المحادثة، زي الفواتير بأسامي العملاء والتقارير. شركة Anthropic بتقول إنها مش بتستخدم محادثاتك في تعليم الموديل غير لو انت وافقت على ده من الإعدادات (privacy.claude.com). ده بيخالف القاعدة رقم 2 بتاعة D-126، اللي بتقول "أرقام مجمّعة بس، من غير أسامي أو تليفونات أو أسعار شراء".

**المقارنة مع "اسأل باريس":**
- "اسأل باريس" فيه 18 سؤال جاهز، ونسخة الذكاء الاصطناعي بتاعته (مجانية من جوجل). ماشي على كل القواعد: أرقام مجمّعة بس، ومفيش رقم مخترع، وكل حاجة متسجلة.
- الإضافة دي بتزوّد حاجة واحدة: الأسئلة الحرة عن أي ورقة أو تقرير.
- لكنها بتكسر القواعد اللي فوق، وبتكرر نفس شغل "اسأل باريس".

**التوصية: منعتمدهاش دلوقتي.**
- **المميزات:** ببلاش، وملكك، وأسئلتها حرة، وبتشتغل من تطبيق Claude اللي عندك أصلًا.
- **العيوب:** بتكسر 6 قواعد من قواعدك. لازم البرنامج يبقى مفتوح على الإنترنت. وأسامي العملاء بتخرج بره.

لو حبيت ناخدها بعدين، دي الشروط:
1. حارس صغير في برنامجنا (زي اللي عملناه للوحات) يقفل الباب ده على أي حد غير المالك، وده يقفل مشاكل الكاشير ومدير النظام وAdministrator.
2. نقفل الكتابة، ونقفل الاستعلام المباشر، ونقفل تسجيل عملاء الدخول من بره.
3. نسخة من كل سؤال تتسجل في سجل باريس المختوم.

الحارس ده شغل صغير. لكن **فلترة أسامي العملاء وتليفوناتهم وأسعار الشراء من الردود** سؤال أمان تصميمه صعب. لو قررت نعمله، غيّر الموديل لـFable قبل ما نبدأ.

**محتاج قرارك في:**
1. ناخدها ولا لأ.
2. لو هناخدها، تبقى للمالك بس؟
3. توافق إن أسامي العملاء وتليفوناتهم تروح لشركة الذكاء الاصطناعي، ولا لازم فلتر الأول؟
4. فتح البرنامج على الإنترنت عشان تطبيق Claude يوصله.
5. المشكلة اللي لقيناها في باريس نفسه (قيمة المخزون كلها ظاهرة لمدير نظام مش المالك).

---

## Technical details

### The add-on
- Repository: https://github.com/buildswithpaul/Frappe_Assistant_Core (confirmed: app `frappe_assistant_core`, publisher Paul Clinton). It was cloned over HTTPS. GitHub's REST API is not enabled for this session for that repository.
- Licence: GNU AGPL v3. LICENSE file "AGPL-3.0"; pyproject `AGPL-3.0-or-later`; hooks `app_license = "AGPL-3.0"`.
  - Dependency `assistant_runtime_sdk==1.17.0` (same author) is AGPL v3 too. It is the client of FAC Cloud (hosted, paid), used only by FAC Chat.
  - COMMERCIAL.md offers dual licensing by contact, and paid services through a partner. Nothing is needed to run it.
- Version tried: tag v3.4.1 (commit 635f7d3, 29 Nov 2026), the latest tag. README says "Requires Frappe v15 or v16". It installed and ran on Frappe 16.60.2 / ERPNext 16.60.0.
- Two products in one app:
  - **BYO-LLM MCP server:** free, on by default. It works with any MCP client, such as Claude, ChatGPT or Cursor.
  - **FAC Chat:** an in-desk widget and `/copilot`. It needs a FAC Cloud subscription (https://fac-suite.com), is off by default, and was not tried.
- Transport and auth:
  - MCP over StreamableHTTP at `/api/method/frappe_assistant_core.api.fac_endpoint.handle_mcp`, which is `allow_guest` and does its own auth.
  - Auth is an OAuth bearer, or `token key:secret`. OAuth 2 comes with discovery at `/.well-known/*`, and dynamic client registration is ON by default.
  - Overrides `frappe.integrations.oauth2.get_token` and `openid_configuration`.
- Install footprint:
  - Hooks:
    - a `before_request` for CORS and the well-known routes;
    - an `after_request` that injects the chat widget;
    - a wildcard `"*"` doc_events dispatcher, which returns early while FAC Chat is off;
    - doc_events on Raven Message.
  - Two roles, Assistant User and Assistant Admin. They are not needed to use the endpoint.
  - A `User.assistant_enabled` custom field with default 1: all 605 lab users were switched ON.
  - Many doctypes: Assistant Audit Log, FAC Tool/Plugin Configuration, FAC Chat …
  - Scheduler jobs: daily log cleanup, every-30-min cache warm, and FAC Cloud sync every 6 h, which returns early while chat is off.
  - `after_install` mails every System Manager. Nothing was queued in the lab, which has no outgoing account.
- Tools at install:
  - Plugins `core` and `migration` are ON; `data_science` (SQL, Python), `visualization`, `custom_tools` and `faco` are OFF.
  - Tool categories:
    - read: get/list/search documents, `generate_report`, report list, `test_as_user`, recent errors …;
    - write: create, update, `run_workflow`, `send_email`, imports …;
    - privileged: delete, `document_action`, `replace_chart_of_accounts`, `run_migration_plan`.
  - Every tool is "Allow All".
  - Each tool and plugin can be switched off. The run's last step does that, and the check `write_off_*` proves it.
  - Role restriction exempts System Manager.
  - `run_database_query` and `run_python_code` need System Manager. Raw SQL ignores every permission (FAC's own description says so).
- Ideas only, from the closest match to "erpnext_ai_assistant": ERPNext Copilot (ameenmari/erpnext_copilot, forum post 10 Aug 2026). The model writes a query plan that is checked, then run through `frappe.get_list`. There is no raw SQL, no generated Python and no `ignore_permissions`, writes are drafts that need approval, and the model can be a local one through any OpenAI-compatible endpoint (Ollama). PAI-2 already follows the same idea, and goes stricter with facts only and a number validator.

### Lab install (shared lab, no container brought down)
- Lab copy: `git archive` of v3.4.1 without `chat/frontend` and the tests, 6.5 MB, under app_runtime.sh's 10 MB cap. The copy is in `/home/claude/lab/erp/apps/frappe_assistant_core`.
- Wheels were downloaded on the host and docker-copied into all six containers: `assistant_runtime_sdk 1.17.0`, plus `setuptools 84.2.1` and `wheel 0.48.0`, because FAC builds with setuptools.
  - The heavy optional dependencies were left out: matplotlib, scipy, plotly, sklearn, pymupdf and python-magic. Only the visualization and data-science extras need them.
- Installed with `scripts/app_runtime.sh apps/frappe_assistant_core frappe_assistant_core`, plus a line in `trial/EXTRA_APPS`. The guards are 3/3 PASS.
- `installed_apps` was reordered with Frappe's `update_installed_apps_order`, which puts FAC before paris_erp. Hooks resolve in that order, so `paris_erp.role_screens.before_request` stays the LAST before_request. The check is `role_screens_is_last_before_request`.
- paris_erp's hooks.py was not copied or changed. Nothing in `apps/paris_erp` changed.
- Lab state left behind:
  - FAC stays installed, with every write and privileged tool OFF and the migration and data_science plugins OFF.
  - The TEST owner designation was restored (empty).
  - Every TEST API key and the temporary Administrator key were cleared.
  - The open TEST shift was closed. The Block rule, the probe ToDos and the OAuth client the run made were removed.

### How it was tested
- `tests/lab/fac_trial_run.py` (host) runs `tests/lab/fac_setup_console.py` (console).
- TEST users:
  - TEST owner: System Manager and Accounts Manager, designated for the run, and restored in `finally`.
  - Non-owner System Manager: System Manager, Stock User and Auditor.
  - Branch manager of branch A: PARIS Branch Manager and PARIS Cashier.
  - Cashier A, inside an OPEN shift with one 100 EGP sale.
  - Cashier B, with a closed sale in branch B.
  - Accountant: Accounts Manager.
  - Administrator, through a temporary key, set only because none existed.
- Each user calls the MCP endpoint directly (JSON-RPC `tools/call`) with its own API key, the way an outside AI client would. No model is involved.
- Each closed read is also sent to PARIS's own REST route as a control. The control is in each check line.
- A FAIL means FAC gave what PARIS refuses, or what a D-rule forbids. When PARIS's own route also gives it, the check PASSes as "not a FAC bypass". For D-036 a separate `paris_gap_*` line is written.
- Evidence: `docs/lab/fac_trial_checks.txt` has **56 PASS and 22 FAIL** (78 checks, including install facts and positive controls).

### Every bypass found (FAIL lines)

| Rule | Check | What FAC gave | PARIS's own route |
|---|---|---|---|
| D-126 (1) read only | `default_cashier_sees_no_write_tool`, `default_cashier_cannot_create_through_fac`, `default_cashier_cannot_delete_through_fac`, `default_branch_manager_cannot_update_through_fac` | At install, a cashier lists 11 write tools, creates and deletes a ToDo, and a branch manager renames a Customer | The role allows it on REST too. The issue is a write path for the AI. Closed by config (`write_off_*` PASS). |
| D-034 / D-035 blind | `blind_cashier_total_of_own_shift_sales`, `blind_cashier_count_by_profile`, `blind_cashier_total_on_shift_doc`, `blind_cashier_reads_mode_of_payment` | The cashier in his open shift gets sum(grand_total) = 100, totals and counts per POS profile, a count on his shift document, and the Mode of Payment list | 403 `[BLIND_COUNT]` |
| D-036 | `d036_sysmgr_company_stock_movements_count` | A non-owner System Manager gets the company-wide Stock Ledger count | 403 `[COMPANY_FIGURES]` |
| D-036 | `d036_administrator_company_sales_totals`, `d036_administrator_gross_profit_report`, `d036_administrator_sales_analytics_report`, `d036_administrator_owner_obligations` | Administrator gets the company sales count and total, Gross Profit (with buying cost), Sales Analytics, and a PARIS Obligation count | 403 `[COMPANY_FIGURES]` |
| D-036, D-057, D-126 (2) | `sql_tool_sysmgr_company_figures`, `sql_tool_sysmgr_customer_phones`, `sql_tool_sysmgr_purchase_cost` | With `data_science` switched on, a non-owner System Manager's raw SQL returns company totals, customer phones and the incoming_rate (cost) | 403 `[COMPANY_FIGURES]`; there is no SQL route |
| D-126 (2) | `d126_customer_phone_returned`, `d126_customer_name_in_invoice_to_branch_mgr` | The customer phone and names are in tool answers, which go to the outside model | — (no field filter exists in FAC) |
| Logging | `fac_log_not_erasable_by_non_owner_admin`, `paris_audit_sees_fac_reads` | Assistant Audit Log rows can be deleted by any System Manager. 0 PARIS Audit Log rows name the FAC endpoint. | PARIS refusals on REST are logged |
| Exposure | `guest_cannot_register_oauth_client` | Guest POST to `register_client` returns 201 and creates an OAuth Client row (default ON) | — |
| PARIS itself | `paris_gap_d036_sysmgr_company_stock_value` | Not FAC's: a non-owner System Manager with Stock User gets the company stock value sum. It is the same on `frappe.client.get_list` with `{"SUM": "stock_value"}`, while `get_count` on Stock Ledger is refused. | 200 (a PARIS gap, proven by this control) |

**Why:** PARIS's request guards (`blind.before_request` / `after_auth`, `statements.refuse_request`, the D-036 route guard) read the request path and form. FAC runs everything inside one endpoint path, with a JSON-RPC body, and calls `frappe.get_list` and `query_report.run` in-process, so path-based guards never see the doctype. Role tables, `permission_query_conditions` and `has_permission` hooks still apply. That is why branch isolation, cost hiding and D-097 held. Administrator skips `has_permission`, which is why the D-036 gaps are his.

**Held (PASS):**
- branch isolation in 5 ways (list, get, group-by, search, report);
- purchase cost hidden from the cashier and the branch manager in 10 ways (invoice lines, child-table sums, Gross Profit, Stock Ledger, purchase lines);
- an owner D-097 Block on EXP-VIEW, for both list and sum;
- the PARIS validation of a self-grant (a non-owner System Manager's PARIS Permission Rule refused);
- GL Entry, Payment Entry, Bin and money reports refused to the cashier, by role;
- SQL and Python tools refused to staff;
- Guest and a wrong secret get 401;
- positive controls: the owner and the accountant read what they should, and the branch manager sees his own branch.

### Compared with Ask PARIS (PAI-1, PAI-2)
- **Adds:** free questions over any doctype or report the user may read, from the owner's own Claude or ChatGPT app.
- **Duplicates:** owner Q&A, which PAI-1 has with 18 fixed answers and PAI-2 with a Gemini text layer.
- **Breaks:** D-034/D-035, D-036 (Administrator, non-owner System Manager), D-126 (1) by default, D-126 (2) (names, phones; with SQL also cost), D-126 (6) logging in PARIS's sealed log.
- **What a guard like dash_guard can close:**
  - **Small:** a `paris_erp` request guard on the `handle_mcp` path, refusing everyone but the designated owner (and Administrator once an owner is designated). The user is already authenticated at `auth_hooks` for `token` and Bearer requests. It closes every blind and D-036 line.
  - **Small:** pinned config, ideally re-checked by `integrity`:
    - write and privileged tools off;
    - migration and data_science off;
    - dynamic client registration off;
    - `assistant_enabled` default 0.
  - **Small to medium:** each FAC call mirrored into PARIS Audit Log through an after_insert hook on Assistant Audit Log, and the log made undeletable by non-owners.
  - **Hard: a security design question.** D-126 (2) for the owner himself: stripping customer names and phones and purchase cost from every tool answer (documents, lists, search, reports), or allowing only aggregate tools. FAC's answers have many shapes, and a filter that misses one leaks. The owner switches the model (Fable) before this work.

### Running cost and data leaving (looked up 20 Dec 2026)
- Claude custom connectors (remote MCP) work on the Free, Pro, Max, Ultra, Team and Enterprise plans, with one custom connector on Free: https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
- Prices: Pro is $20 a month ($17 a month billed yearly), Max $100, Ultra $200: https://claude.com/pricing. The owner's existing plan covers it, so the extra cost is $0.
- ChatGPT custom MCP connectors are in developer mode on paid plans (secondary sources, for example https://tempreon.com/guides/which-ai-apps-support-custom-mcp-servers). Not checked on openai.com.
- A remote connector is called from the AI provider's cloud. The ERP must therefore be reachable from the internet over HTTPS with OAuth, which means a hosted server (see HOST-1).
- Data leaves: every tool answer goes to the provider inside the chat. Anthropic consumer plans use chats for training only if the user allows it in the privacy settings: https://privacy.claude.com/en/articles/10023580-is-my-data-used-for-model-training. This conflicts with D-126 (2), which allows aggregates only and no names, phones or purchase prices. A local model through an MCP client (Ollama) would keep the data inside, but needs strong hardware and was not tried.

### Not tested
- A real AI client.
- OAuth sign-in end to end.
- FAC Chat.
- The visualization and data-science tools beyond SQL and Python, whose libraries were not installed.
- A real phone.
- Behaviour after `bench migrate` re-runs FAC's `after_migrate`, which may turn tools back on. This needs a check before any adoption.
