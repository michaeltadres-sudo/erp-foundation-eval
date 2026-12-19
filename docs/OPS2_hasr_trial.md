# تجربة تطبيق الجرد بالموبايل «حصر» (Hasr) في المعمل — 19 ديسمبر 2026

مكتوب لمايكل بالبلدي، والتفاصيل الفنية تحت للمراجع. بيانات وهمية بس، على معمل ERPNext بنفس نسختنا (16.60.0) وعليه برنامج باريس.

## الخلاصة
- «حصر» اتركّب على نسختنا من غير ما يغيّر حاجة في ERPNext، والعدّاد فعلًا ما بيشوفش الكمية اللي في السيستم، وفيه قراية باركود بالكاميرا وشغل من غير نت وعربي.
- لكن طلع فيه **4 مشاكل مع قواعدك**، كلها اتثبتت بتجربة مش بتخمين، فـ**مش هنركّبه زي ما هو**.
- الأحسن: نفضل على الجرد بتاعنا (اللي بيحافظ على طريقة FIFO وبيبلّغك بكل فرق)، ونعمل له **شاشة جرد على الموبايل بالكاميرا** ونستفيد من أفكار «حصر» من غير ما ننقل كوده.

## المشاكل الأربعة
1. **بيبوّظ حساب تكلفة البضاعة (FIFO):** عند الاعتماد بيعمل «تسوية مخزن» بتلم كل الدفعات في سعر متوسط واحد. في التجربة: 20 قطعة (10 بـ50 و10 بـ70)، عدّينا 18. «حصر» خلّى الـ18 كلهم بـ60 وقيمتهم 1080؛ الجرد بتاعنا خرّج القطعتين من الدفعة القديمة وفضلت القيمة 1100 والدفعتين زي ما هما. انت اخترت FIFO، و«حصر» بيكسره.
2. **مش بيبلّغك بالفرق:** فرق قطعتين اتعمد ومفيش ولا تنبيه وصل للمالك (صفر). انت طالب تشوف أي فرق ولو قطعة.
3. **الفروع مش مقفولة على بعض:** مشرف جرد من غير ربط بمخزن معيّن شاف جرد فرع تاني بكمياته وقيمته. و«حصر» بيقفل الفروع بطريقة ERPNext بس، مش بقواعد باريس. كمان مدير الفرع اللي على شاشة الكاشير ما ينفعش ياخد صلاحيات «حصر» (قاعدة عندنا بتمنع أي صلاحية زيادة لحد على شاشة البيع)، فلازم مستخدمين منفصلين للجرد.
4. **مدير النظام (مش انت) بيشوف أرقام المخزن والقيمة:** حتى بعد ما تتحدد انت كمالك، الجرد بتاعنا بيرفض الشخص ده، لكن «حصر» بيوريه الكمية والقيمة. ده بيفتح باب قفلناه.

وكمان: الاعتماد في «حصر» محتاج صلاحية «تسوية مخزن»، فمدير الفرع ما يقدرش يعتمد؛ انت أو حد بصلاحية عالية بس.

## الحاجات الحلوة فيه (ناخد فكرتها)
- قراية الباركود بكاميرا الموبايل (مكتبة zxing، رخصتها Apache-2.0 تنفع نستخدمها).
- العد في مناطق، كل منطقة لعدّاد، والفرق الكبير يتعد تاني بواحد غير اللي عدّه.
- يشتغل من غير نت ويبعت لما النت يرجع من غير ما يعد مرتين.
- أول جرد لفرع فاضي اشتغل (6 قطع اتسجلت بسعر التكلفة 80).

## الرخصة والملكية
- الرخصة GPL-3: تقدر تاخد نسخة كاملة من الكود في حسابك وتنقله لأي سيرفر، ومفيش اشتراك ولا خدمة برا.
- مشروع صغير: شخص واحد تقريبًا، 6 نجوم، اتعمل حديثًا، آخر تحديث 17 ديسمبر.
- لو اتنقل كوده جوه برنامج باريس، شروط GPL تمشي على برنامجك لو بعته لشركات (لازم تدّيهم الكود). عشان كده ناخد الفكرة مش الكود.

## القرار المقترح (محتاج موافقتك)
- «حصر» ما يتركّبش على نسخة التجربة ولا الحقيقية.
- نبني شاشة جرد بالموبايل والكاميرا فوق الجرد بتاعنا، وتتجرب في المعمل على بيانات وهمية.

---

## Technical detail (for the reviewer)
- Source: github.com/mohammedsafaaxp/Hasr, commit 955d281 (2026-12-17), version 1.0.0, GPL-3.0-or-later, declared frappe/erpnext >=15,<17, CI on v15.124 / v16.52.
- Lab: local Docker, frappe_docker cf568a8 with frappe/erpnext:v16.60.0 (frappe 16.60.2), paris_erp from paris-integ-ops1 d302772 installed with
  scripts/app_runtime.sh, enforcement on, TEST dataset loaded (tests/erpnext_load.py, tests/paris/paris_setup.py); hasr installed the same way
  with its frontend built on the host (yarn build). Install clean; hasr hooks: doc_events on Purchase Invoice, Purchase Receipt, Stock Ledger
  Entry (stock freeze) and Stock Reconciliation; no doctype class override, no whitelisted-method override.
- Script: tests/lab/hasr_trial_console.py (bench console) and tests/lab/hasr_http.py (HTTP, D-036). Not a *_runtime_attacks.py on purpose: the CI
  site has no hasr. Output: docs/lab/hasr_trial_checks.txt.
- Proven (CHECK lines): `fifo_lots_kept_after_hasr_count=FAIL` queue [[18, 60]] value 1080 after hasr's Stock Reconciliation vs
  `paris_stocktake_keeps_fifo_lots=PASS` [[8, 50], [10, 70]] value 1100 (F4 Material Issue); `owner_hears_of_the_difference=FAIL` (0 alerts);
  `other_branch_supervisor_reads_count` (a Hasr Supervisor without a Warehouse User Permission reads another branch's system qty and value);
  `http_owner_designated_system_manager_reads_hasr_count` (owner designated: the PARIS route guard refuses the same System Manager on
  PARIS Stocktake Line, control `http_owner_designated_control_paris_stocktake_lines=PASS` 403 COMPANY_FIGURES, but hasr.api.counting.review
  returns 200 with system_qty) — a D-036 bypass if hasr were installed; `branch_manager_can_hold_a_hasr_role=FAIL` (D-032 CASHIER_ROLES);
  approval needs Stock Reconciliation create permission (`branch_manager_approval=FAIL`).
- The `http_no_owner_control_...=FAIL` line is expected: with no owner designated, D-036 does not apply (control only meaningful with an owner).
- Not tested: the phone screens in a browser, offline queue, receiving / transfers / returns modules, upgrades.
