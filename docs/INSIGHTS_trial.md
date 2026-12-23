# تجربة إضافة اللوحات الجاهزة (frappe/insights) في المعمل — 19 ديسمبر 2026

**الطلب:** لوحات أرقام للمالك بس (من القايمة المرتبة للميزات الذكية، والمالك وافق عليها يوم 19 ديسمبر الساعة 11:09). اتجرب في المعمل المحلي على بيانات تجريبية.

## النتيجة بالعربي البسيط
- **التشغيل:** الإضافة اشتغلت على نسختنا من غير ما نعدّل حاجة في أساس البرنامج. المالك عمل رسم مبيعات لكل فرع، وفضل خاص بيه.
- **الحماية:** الإضافة بتعدّي من قواعد المالك في 13 فحص، لأنها بتجمع الأرقام بنفسها:
  - الكاشير (لو اتدى دور الإضافة) شاف إجمالي مبيعات فرعه، مع إن الجرد عندنا أعمى.
  - بعد تحديد المالك، مدير النظام اللي مش المالك وAdministrator قروا أرقام الحسابات والمخزون ومبيعات الشركة كلها.
  - رسم المالك لو اتعمل لـ"الكل" بيظهر لمدير الفرع ولمدير النظام.
  - مدير النظام اللي معاه دور الإضافة فتح ملف المالك الخاص.
- **الرخصة AGPL-3.0:** من حق المالك ياخد نسخة منها ويشغلها في أي مكان، ومش محتاجة حساب ولا اشتراك. لكن لو البرنامج اتباع ومعاه الإضافة، لازم كودها وأي تعديل عليها يتسلم للمشتري ولكل اللي بيستخدمها على الشبكة. دي ملاحظة، مش رأي قانوني.
- **التوصية:** منعتمدهاش دلوقتي. لو المالك عاوزها، لازم حارس في برنامجنا يعمل الآتي:
  1. يقفل الإضافة على أي حد غير المالك.
  2. يمنع أي رسم أو لوحة يكون غير "خاص".
  3. يمنع "التشغيل باسم المالك".
  4. يقفل تنبيهات الإضافة.
- **البديل:** "اسأل باريس" بقى فيه 17 سؤال بأرقام المالك، وبيحترم كل القواعد.

## Technical
- Version: frappe/insights develop c1f2c9a2 (19 Dec 2026, 3.50.0-dev, frappe 15 to 17).
- Install notes:
  - sqlglot 30.33 kept, needed by Frappe.
  - mysqlclient reused from the bench.
  - frontend built on the host.
  - desk islands not built.
- Hooks:
  - It hooks User, DocShare, Dashboard, Dashboard Chart and Number Card, and adds 3 Custom Fields.
  - No class or method override, no before_request, no "*" doc_events.
- Scheduler jobs:
  - alerts and data-store sync;
  - hourly imports;
  - weekly cleanup;
  - daily telemetry scan (telemetry off in the lab).
- Outside calls happen only on use: Telegram, preview.frappe.cloud, demo data.
- Site tables go through Frappe's permission queries, so PARIS branch rules hold for rows. Aggregates bypass the per-request guards (D-034 blind, D-036).
- `insights.api.view.*` is callable by Guest.
- Evidence: docs/lab/insights_trial_checks.txt (92 PASS, 13 FAIL = findings). Scripts are tests/lab/insights_trial_run.py and tests/lab/insights_trial_setup_console.py.
- Not done:
  - a guard in paris_erp (waits for the owner's adoption decision);
  - a real phone;
  - Administrator over HTTP (tested in the console).
