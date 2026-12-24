# شاشات الموظفين: الصفحات المقفولة (24 ديسمبر 2026)

Source: the phone-size browser test (tests/paris/pages_phone_e2e.py) in owner-lab runs 51614605945 (paris-trial-host 7ce6d34) and
51607591442 (paris-trial-menu c4f8bb3), plus design defect 1 of paris-erp/menu-design.md. Fake data only.

The coordinator's decision: where a page is closed to a role, the link is hidden for now, and this list goes to the owner as one question.
Nothing was opened: role_screens_logic.SCOPE, the DocPerms and every PARIS rule are unchanged, and a hidden page typed by hand is refused
exactly as before. The proof of that is the unchanged runtime attack test tests/paris/f36_runtime_attacks.py, all PASS in paris-features
run 51648333282 (among them workspace_page_cashier_refused, method_search_link_cashier_refused, page_getpage_*_refused and url_*_refused),
and the phone browser pass, which fails on any refused link it opens. tests/paris/test_staff_screens.py, test_the_scope_is_not_widened only
checks that the SCOPE constants are the same.

What "refused today by" means: SCOPE = the simple screen's scope (role_screens_logic.SCOPE, [ROLE_SCOPE]); owner-only = the page's own
fixed rule; BLIND_COUNT = the blind count (blind.py); version = a Frappe/ERPNext mismatch, not a PARIS rule.

## الجدول

| الدور | الصفحة | بتعمل إيه | مقفولة بإيه النهارده | لو اتفتحت، هيشوف بيانات جديدة؟ |
|---|---|---|---|---|
| مدير الفرع | التقرير اليومي (paris-daily-report) | مبيعات فرعه النهارده | SCOPE | أيوه: أرقام مبيعات فرعه هو بس. وهيفضل مقفول عليه وهو فاتح وردية بيع بنفسه (العدّ الأعمى) |
| مدير الفرع | التالف (paris-damaged) | يسجّل قطعة تالفة ويشوف التالف | SCOPE | أيوه: التالف في فروعه، بالكميات بس من غير قيمة |
| مدير الفرع | قفل الشهر (paris-month-close) | قايمة اللي ناقص قبل ما الشهر يتقفل | SCOPE | أيوه: سطور فروعه بس (مسودات، ورديات مش مقفولة، فروق نقدية محتاجة تفسير). القفل نفسه للمالك بس |
| مدير الفرع | ترتيب الفروع (paris-branch-rank) | كارت فرعه في ترتيب الشهر | SCOPE | أيوه: كارت فرعه بس (مبيعات، نمو، مرتجعات). مفيش فرع تاني ولا تكلفة ولا هامش |
| مدير الفرع | الحضور (paris-attendance) | كشف حضور موظفين فرعه وورديته | SCOPE | أيوه: حضور وغياب موظفين فرعه، وتصحيح يوم لموظف (مش لنفسه) |
| مدير الفرع | الحملات (paris-campaigns) | عروض الزباين | SCOPE، والقايمة بتديها للمالك بس | أيوه: الحملات وعدد اللي وصلهم العرض. الأفضل تفضل مقفولة |
| مدير الفرع | صندوق الموافقات (paris-approvals) | طلبات مستنية المالك يوافق عليها | owner-only: قاعدة ثابتة "حساب كاشير مايدخلش صندوق المالك"، والمدير في المعمل معاه دور الكاشير كمان. من غير دور الكاشير القرار للمالك (الإذن APR-VIEW، الافتراضي مقفول) | أيوه: طلبات الموافقة المستنية المالك |
| مدير الفرع | الملخص الصباحي (paris-morning-summary) | ملخص الصبح | SCOPE، والقايمة بتديه للمالك بس | أيوه: أرقام الفروع كلها. الأفضل يفضل مقفول |
| مدير الفرع، كاشير، محاسب | البحث (/desk/search) | البحث في البرنامج | SCOPE (صفحة من Frappe) | لأ: البحث العام أصلاً مابيرجّعش حاجة لصاحب الشاشة البسيطة |
| مدير الفرع، كاشير، محاسب | الإشعارات (/desk/notifications) | تنبيهاته | SCOPE (صفحة من Frappe) | تنبيهاته هو بس |
| مدير الفرع، كاشير، محاسب | الملف الشخصي (/desk/profile) | بياناته وإعداداته | SCOPE (صفحة من Frappe) | بياناته هو بس. ملحوظة: على الموبايل مفيش زرار خروج غير هنا، ودي مقفولة من قبل التعديل ده |
| كاشير | الحضور (paris-attendance) | يسجّل حضوره وانصرافه | SCOPE | حضوره هو بس (ATT-SELF). محتاجها عشان يسجّل حضور |
| بائع | الحضور (paris-attendance) | يسجّل حضوره وانصرافه | SCOPE | حضوره هو بس. (مفيش بائع في المعمل، فاتقرا من الكود بس) |
| كاشير | أدوات بناء النظام (/desk/build/...: ToDo، Event، Tag، Report، Dashboard، Workspace، Module Def ...) | إعدادات وأدوات Frappe | SCOPE: "Build" اسم مساحة عمل، وكل عنوان تحتها مقفول على الشاشة البسيطة | مهامه ومواعيده هو، والباقي إعدادات نظام. الأفضل تفضل مقفولة |
| محاسب | الصفحة الرئيسية للحسابات في ERPNext (/desk/accounts/accounting) | اختصارات وأرقام الحسابات | SCOPE: كل مساحات عمل ERPNext مقفولة على الشاشة البسيطة | أيوه: كروت أرقام الشركة كلها، والاختصارات لقوايم هو بيقراها أصلاً |
| محاسب | لوحة الحسابات (/desk/accounts/dashboard-view/Accounts) | رسوم بيانية للحسابات | SCOPE (صفحة dashboard-view) | أيوه: رسوم الشركة كلها (إيرادات، مصروفات، أرصدة البنوك) |
| محاسب | التالف (paris-damaged) | تقرير التالف | SCOPE | أيوه: التالف بالكميات، والقيم لمن يقرا التكلفة بس |
| محاسب | قفل الشهر (paris-month-close) | قايمة اللي ناقص قبل القفل | SCOPE | أيوه: القايمة كلها (MCL-VIEW مفتوح للمحاسبين). القفل نفسه للمالك |
| محاسب | الحضور (paris-attendance) | كشف الحضور الشهري واعتماده للمرتبات | SCOPE | أيوه: كشف حضور الفروع، واعتماد الشهر للمرتبات |
| محاسب | تقارير ERPNext اللي مش في قايمته (أرباح وخسائر، ميزانية، حسابات الموردين الدائنة، ميزان طرف، تدفق نقدي، مجمّع، تحليل ربحية، انحراف الموازنة) | القوايم المالية | بعضها مقفول بفلاتر شاشته (Accounting Dimension، Party Type) وبعضها ماتجرّبش على شاشته | أيوه: القوايم المالية للشركة |
| محاسب (والكل) | مطابقة البنك (/banking) | شاشة البنك الجديدة في ERPNext | version: صفحة ERPNext 16.60.0 بتطلب من Frappe دالة (frappe.translate.get_boot_translations) مش موجودة في Frappe 16.60.2، فبترجع خطأ 417 لأي حد، المالك كمان. مش قاعدة من بتاعتنا | لأ. الحل: نستنى نسخة متوافقة، أو نضيف من عندنا دالة صغيرة ترجّع نفس الترجمات اللي البرنامج بيبعتها أصلاً (مفيهاش بيانات) |
| أمين المخزن (في المعمل معاه دور ERPNext "Stock User" بس) | شاشته البسيطة (/desk/paris-home) | أزرار شغله اليومي | مالوش دور شاشة من أدوار باريس، فالشاشة بترفضه (frappe.only_for). دلوقتي بتظهر له جملة واضحة بدل الخطأ | أيوه، لو اتدّاله دور "PARIS Stock Keeper" (قرار D-075): أزرار الجرد والتحويلات بتاعته |
| أمين المخزن | كروت أرقام ورسمة مساحة "المخزون" في ERPNext (/desk/stock) | إجمالي الأصناف وقيمة المخزون في كل مخزن | BLIND_COUNT: كروت الأرقام والرسوم مقفولة على موظفين الفروع | أيوه: قيمة المخزون في المخازن. الصفحة نفسها بتفتح دلوقتي من غير الكروت والرسمة |
| أمين المخزن | لوحة المخزون (/desk/stock/dashboard-view/Stock) | رسوم المخزون | BLIND_COUNT | أيوه: نفس الأرقام كرسوم |

## اتصلّح من غير ما يتفتح حاجة

- /desk: صاحب الشاشة البسيطة بيروح على شاشته (paris-home) بدل صفحة البرامج اللي مقفولة عليه.
- صندوق الموافقات: الرابط بيسأل نفس قاعدة الصندوق، فمابيظهرش لحد هيترفض. الصندوق نفسه ماتغيرش.
- أمين المخزن من غير دور شاشة: جملة عربي واضحة بدل خطأ 403.
- مساحة "المخزون": بتفتح من غير الكروت والرسمة لمن هي مقفولة عليه.

## السؤال للمالك

مين محتاج أنهي صفحة من الجدول؟ المقترح من التصميم (العيب 1): مدير الفرع ياخد التقرير اليومي والتالف وقفل الشهر وترتيب الفروع والحضور؛ المحاسب ياخد التالف وقفل الشهر والحضور؛ الكاشير والبائع ياخدوا الحضور. وكمان: هل المدير يفضل معاه دور الكاشير (وقتها صندوق الموافقات يفضل مقفول عليه)، وهل أمين المخزن ياخد دور "PARIS Stock Keeper".
