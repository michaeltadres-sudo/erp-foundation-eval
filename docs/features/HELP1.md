# HELP-1 — شرح قصير بالعربي جوه كل شاشة (قرار D-133 (2)، مايكل 20 ديسمبر 2026)

## بالمصري للمالك
- كل شاشة في البرنامج بقى فيها زرار صغير **(؟)**. لما تدوس عليه بيفتح شرح قصير بالعربي المصري: الشاشة دي بتعمل إيه، الخطوات الأساسية،
  وتنبيه واحد مهم، وتحت منه سطر شرح لكل خانة مهمة.
- مفيش لينكات بره البرنامج، ومفيش أي رقم أو اسم من بياناتك في الشرح: ده كلام ثابت بس.
- شاشة الكاشير: الزرار (؟) فوق جنب «مرتجع»، وجوه شباك الاستبدال كمان. الشرح بيفتح حتى لو النت قاطع، ومن غير ما يكلم السيرفر.
- الشاشات اللي اتعملت: شاشة البيع والاستبدال، شاشتي (القايمة بتاعة كل وظيفة)، الرئيسية بتاعتك، الموافقات، اسأل باريس (الجاهز وبالكلام)،
  الجرد (شاشة العد على الموبايل وسجل الجرد)، اقتراحات النقل بين الفروع، اقتراحات أوامر الشراء، التقرير اليومي وتقارير المصروفات والمديونيات
  والموسم والمورد، إعدادات باريس وإعدادات النسخ الاحتياطي، وباقي الشاشات (تسليم النقدية، التالف، الحضور، ترتيب الفروع، الحملات، إقفال الشهر،
  ملخص الصباح، السلف، توقع الكاش، الالتزامات، العربون، طلبات الأونلاين، تسوية الشحن، الشيكات، المصروفات، مطابقة البنك وكشوف الحساب).
  المجموع 39 شاشة.
- لو عايز تغير كلمة في أي شرح: كل شاشة ليها ملف لوحده (`apps/paris_erp/paris_erp/help/<اسم الشاشة>.json`)، قول للمساعد يعدله بس.
- اللي ماتعملش له شرح لوحده: السجلات الداخلية (سجل المراجعة، النسخ، الأجهزة...) والقوايم الصغيرة اللي بتظبطها مرة (أسباب الخصم، بنود المصروفات،
  المواسم)، والمستندات اللي بتشتغل عليها من شاشتها (تسليم النقدية، التالف، طلبات الموافقة): الشرح على الشاشة نفسها.

## Technical
Base `paris-integ` 91103ab (exchange, shift and stocktake phone screen already merged), branch `paris-integ-help1`. Tests first (c01172b, 638ea5c),
code b210b6f, 0f3de67.

- **One file per screen**: `apps/paris_erp/paris_erp/help/<key>.json` = `{screen, kind, target, title, lines (2-4), warning, fields}`;
  `fields` = 1-6 `{label, hint[, fieldname]}` (a form's hint names a real field and becomes its description when it has none). 39 files:
  11 desk pages (every folder of `paris_erp/page`), the exchange dialog, 7 public pages (every file of `public/html`), 4 query reports (every
  folder of `paris_erp/report`), 15 PARIS forms, and the purchase suggestion drafts (Purchase Order with `paris_auto_po`).
- **Rules on the text** (`paris_erp.help_text.problems`, tests): Arabic, one line each, no link / path / HTML / template mark / placeholder, no
  English word but PARIS, at most 2 digits per file (numbers are written in words); every «label» a line quotes is a real label of that screen's code.
- **Desk pages, forms, reports**: each script has two server-side includes, resolved by Frappe's `render_include` when it serves the script
  (Page.load_assets, FormMeta, query_report.get_script): `// {% include "paris_erp/public/js/paris_help.js" %}` (the helper; its first line is a
  comment, so the rest is live code) and ``JSON.parse(`{% include "paris_erp/help/<key>.json" %}`)``. No `/assets` file is used: a runtime install
  serves none (the lab answers 404 for every app asset), and the cashier page script, kept offline by the desk (localStorage) and the service
  worker, now holds its help, the exchange help and the helper. Only hook added: `doctype_js["Purchase Order"]` (help on the program's drafts only).
- **Helper** `public/js/paris_help.js`: `panel / button / page / form / report`; text only (`textContent`, no innerHTML), `dir="rtl" lang="ar"`,
  no server call, defined once per desk.
- **Public pages**: the HTML holds `{{PARIS_HELP}}` (in the body); the page's own renderer calls `help_text.inject(...)` before the nonce
  replacement: a `<details>` element (opens with no script), every text `html.escape`d, styled by a `<style nonce="{{NONCE}}">`. CSP unchanged.
- Cashier: `#pp-help-btn` in the header, `#pp-ex-help` in the exchange dialog. Hooks: `role_screens.before_request` still last (checked).

Forms covered: PARIS Stocktake, Transfer Suggestion, Branch Expense, Cheque, Settings, Backup Settings, Deposit, Online Order, COD Settlement,
Employee Advance, Obligation, Bank Statement, Reconciliation, Statement Batch, Campaign; Purchase Order (marked drafts only). Left out on purpose:
logs and system rows (audit log, backups, binlog, file segments, owner devices / recovery, anomalies, alerts, heartbeats, WhatsApp queue), setup
lists (expense categories, discount and cash-move reasons, seasons, permission rules, commission rules, discount caps) and documents worked from
their own page (cash handover, damaged lot, discount / return approvals, cash moves).

Tests: `tests/paris/test_help1_static.py` (167: discovery, shape, text rules, labels exist, wiring, helper, node parse and run of every rendered
script), `tests/paris/help1_runtime_attacks.py` (45 checks on a site: every page / form / report script as Frappe serves it carries its help
and the helper, every public page rendered by its renderer carries exactly the static block, hooks, Guest), `tests/paris/pos_ui_e2e.py` new
step U21 (cashier (؟) offline: RTL, the file's text, no link, no request while opening; no existing check changed).
