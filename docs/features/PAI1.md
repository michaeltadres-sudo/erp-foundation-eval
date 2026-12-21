# PAI-1 — "اسأل باريس" (Ask PARIS), stage 1: fixed questions, no AI model (D-123)

Test build on fake data (TEST repo, paris-features CI). Branch `paris-f-ask`, base `paris-integ` (98e0feb). Code:
`apps/paris_erp/paris_erp/ask.py` (Frappe side: gate, three GET methods, the page), `ask_logic.py` (pure: the nine questions and the
Arabic sentences), `public/html/ask.html` (the phone page), one line appended to `hooks.py` (`page_renderer`). No ERPNext / Frappe core change,
no new doctype, no new setting, no AI model and no outside call (PAI-2, the model, stays pending: it needs Michael's cost approval).

## What it does

A phone page **/ask** with nine fixed questions as big buttons. A tap shows one card: a short Arabic answer, its figures, **آخر تحديث** and,
when the feature has a full screen, **افتح التقرير**. There is no free text box. Every answer is read from the feature's own read function,
called **as the person who asked** (no elevation), so each feature keeps its own rules on top of the Ask PARIS gate.

| # | Question (Arabic) | Source (feature, function) | Branch picker |
|---|---|---|---|
| 1 | مبيعات النهارده | T3 daily report `get_daily_report` (net = sales minus returns) | yes |
| 2 | النواقص واقتراحات الشراء | F22 auto purchase suggestions `get_suggestions` (cost only for a cost reader) | yes |
| 3 | العملاء المتأخرين في الدفع | F7 overdue receivables `overdue_list` | yes |
| 4 | ترتيب الفروع الشهر ده | F33 branch ranking `get_ranking` | yes |
| 5 | البضاعة الراكدة | F19 dead stock `get_alerts` (value only for a cost reader) | yes |
| 6 | توقع الكاش ٣٠ يوم | F26 cash forecast `get_forecast` (company-wide only) | no |
| 7 | الحاجات الغريبة (آخر ٧ أيام) | F15 anomalies `anomaly_list(7 days)`: counts per kind and branch, never the person's name | yes |
| 8 | الموافقات المستنية | F29 approvals inbox `inbox` | yes |
| 9 | هامش الربح الأسبوع ده | F24 margin `get_margin(week)` | yes |
| 10 | مقارنة المبيعات بالفترة اللي فاتت | net sales by the daily report's rule, today / week / month / year against the period before (Michael, 18-19 Dec) | yes |
| 11 | إحنا فين دلوقتي؟ | each branch in one word from the features' own reads; the money picture for the owner only (Michael, 19 Dec) | yes |
| 12 | متوسط الفاتورة والقطع في الفاتورة | T3 daily report `get_daily_report`: sales total / sales invoice count (returns off), pieces = its new top-level `pieces` block (qty of the item rows of non-return invoices); several branches: their totals over their counts, never an average of averages (PAI-3, Michael 18-19 Dec) | yes |
| 13 | الخزنة والمصروفات النهارده | F12 branch expenses: per branch where `expenses.allowed(user, "EXP-VIEW", branch)`, the Posted expenses dated today (count and amount) and the count waiting (Pending Approval); **the cash now (GL balance of `expenses.branch_accounts(branch)`) for the owner only**, each cash account counted once in the total. Every branch refused -> [NOT_ALLOWED] (PAI-3, Michael 18-19 Dec) | yes |
| 14 | مستحقات الموردين الأسبوع ده | **The owner only** (no feature names the dues per supplier; F26's cash forecast reads them company-wide but unnamed): every company's submitted Purchase Invoices still owed, split by their payment schedule exactly as F26 does (`cashflow._schedules` + `cashflow_logic.allocate`), into overdue (due before today) and due from today to 7 days ahead, per supplier; largest first, three by name, the rest counted. Anyone else -> [NOT_ALLOWED] (PAI-4, Michael 18-19 Dec) | no |
| 15 | اقتراحات التحويل بين الفروع | F18 `transfer_suggest.list_suggestions` (Open lines) as the person: its own gate TRS-VIEW (default the owner and the chain-wide stock grant; a branch manager only with the owner's rule, his own branches), then the lines touching the question's branches; three by name (item, from, to, pieces) in the feature's order, the rest counted. A viewer who is not chain-wide reads the other side of a line as "فرع تاني", never its name (PAI-4) | yes |
| 16 | الأكتر والأقل مبيعًا | This week (from Saturday): pieces per item (variant) on the branches the daily report's own gate gives the person (`daily_report.has_permission`), by its own rule (submitted sales invoices, returns off, `_trusted_children` rows); size and colour from the variant's attributes with F23's size / colour words; best three, then the slowest three among the rest. Pieces only: no price, cost or value (PAI-4) | yes |
| 17 | هدف الفرع قصاد المحقق | **The owner only** (PBT: PARIS Branch Target, his own setting in the desk form `/app/paris-branch-target`): each target of the question's branches whose period holds today or ended in the last 7 days; achieved = net sales from its start to today (or its end) by `_period_sales` (the sales comparison's rule), percent, what remains, days left (today counted) and what is needed per day; pieces too when the target has them (item rows of non-return invoices, `_trusted_children`). No target -> a sentence with no figure. Anyone else -> [NOT_ALLOWED]. Not sent to the AI model (Michael 18-19 Dec) | yes |

PAI-3 note: questions 12 and 13 are not in PAI-2's `AI_QUESTIONS` (nothing new is sent to the model until Michael decides).
PAI-4 note: questions 14 to 16 are not in `AI_QUESTIONS` either (14 names suppliers and what the company owes them).

A question whose feature is not installed answers **[NOT_AVAILABLE]**. Every number in the sentence is one of the card's figures (checked by
`ask_logic.text_matches_figures` in the tests); the page writes the server's text as is and computes nothing.

## Who may ask (D-097, action ASK-VIEW, default nobody)

- The owner: always, every branch.
- Anyone else only with an owner's rule **ASK-VIEW = Grant** (whole chain, or per branch for a branch manager). **Ask** refuses with
  [ASK_OWNER] (logged, the owner alerted); **Block** or no rule refuses with [NOT_ALLOWED].
- Fixed out, no rule opens it: Guest; Administrator and a non-accountant System Manager once an owner is designated (D-036, [COMPANY_FIGURES]);
  a cashier; a manager selling in his own open shift (blind count, [BLIND_COUNT]); an impersonation session of the owner (it is not the owner).
- A granted person still meets each feature's own gate: e.g. a branch manager granted Ask PARIS still cannot see margin or the cash forecast;
  an accountant granted Ask PARIS still cannot see the daily report unless the owner granted that report too. Such an answer is refused
  ([NOT_ALLOWED], the feature's own refusal is logged by the feature).
- A branch manager sees only the branches the rule grants: the picker lists only them, any other branch is refused [NOT_YOUR_BRANCH]
  (exact match against the server's own list), and "all my branches" is cut to the granted ones.
- Every refusal by Ask PARIS itself writes one PARIS Audit Log row (`access_refused`, rule ASK-VIEW); the error text carries no figure.

## The page

- Served by a `page_renderer` class (`ask.AskPage`), like the cash forecast page (F26), and **not** by `www/` files as docs/JULES_TASK_01.md
  proposed. Reason: the renderer refuses on the server before any HTML (403 for a person without Ask PARIS, 302 to `/login?redirect-to=/ask`
  for Guest) and sends a strict Content Security Policy with a per-request nonce (no inline code without it, no outside resource,
  `frame-ancestors 'none'`), `no-store`, `X-Frame-Options DENY`, `nosniff`. The page holds no figure.
- If Jules's `www/ask` files are ever merged as well, they would clash with this page (same address) and with `tests/paris/test_ask_page.py`
  (same file name): drop them or rename the test.
- Arabic, right to left, 360px wide, buttons at least 44px, system fonts, a **رجوع** button, text written with `textContent` only, no
  storage on the phone, three GET calls only (`questions`, `branches`, `answer`), same-origin and `no-store`.
- Errors: 403 shows **مش مسموح لك تشوف ده**; anything else **حصلت مشكلة، جرّب تاني**; the server's own message is never shown.
- **افتح التقرير** shows only for a same-site link (starts with `/`, not `//`, no backslash).

## How Michael uses it from his phone

1. Sign in on the phone browser, then open `/ask` on the site (it can be added to the home screen from the browser menu).
2. Tap a question. For questions per branch, pick **كل الفروع** or one branch.
3. Read the card; **افتح التقرير** opens the full screen of that feature; **رجوع** goes back.
4. To let a manager or an accountant use it: add a rule in **PARIS Permission Rule** with action `ASK-VIEW`, decision Grant (a branch
   for a branch manager). The person also needs the rule of each feature he should see.

## Tests

- `tests/paris/test_ask_logic.py` (13, pure): the question list, money format, each answer builder, the anomaly answer never names a person,
  no cost figure without cost input, every number in the text is a figure.
- `tests/paris/test_ask_page.py` (9, pure): files and hook present, RTL phone page, no outside resource, nonce on script and style, no
  innerHTML / eval / storage, only the three GET methods, error words, same-site link check, `ask.py` whitelists exactly three GET-only
  methods with no `allow_guest`, `ignore_permissions`, insert, save or `set_user`.
- `tests/paris/pai1_runtime_attacks.py` (suite `paris_pai1`, real site): the three methods GET-only and the helpers not callable by URL; a
  real sale through the cashier API; the owner gets all nine answers (shape, link, numbers match figures) and the sales figure of branch A
  equals an independent read; answers write nothing (13 doctypes counted); bad input (unknown question, list / dict, missing, unknown or
  wrong-case branch); refusals for a user with no role, an accountant and a branch manager with no rule, a cashier, a System Manager,
  Administrator (D-036), Guest and an impersonation session; the refusal is logged and carries no figure; a Grant rule does not open it to
  a blind manager, a cashier or a System Manager; an Ask rule gives [ASK_OWNER]; a branch manager granted branch A only never sees branch B
  in any answer and is still refused margin and the cash forecast; an accountant granted Ask PARIS still meets the daily report and margin
  gates; the page (owner 200 with CSP nonce and no figure, refused users 403, Guest 302, other paths not handled); HTTP checks when a
  web server is reachable from the console.

## Not done / not tested

- PAI-2 (an AI model answering free questions): not started, needs Michael's cost approval.
- Screenshots: none (no browser in this run).
- A real phone and a real network; real data volumes (each answer runs the feature's full read; the slowest is dead stock).
- The "افتح التقرير" links point at desk pages that exist on the integrated build; on a build without a feature its link would 404.
