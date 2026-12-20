# دليل الاستضافة لبرنامج PARIS ERP (HOST-1، قرار D-129)

> **ورق بس.** الملف ده خطة مكتوبة. ما اتأجّرش أي سيرفر، وما اتعملش أي حساب، وما اتدفعش أي فلوس، وما حدّش اتكلّم مع أي شركة.
> التأجير بيحصل **قبل افتتاح فرع باريس بأسبوعين**، بعد ما نراجع الأسعار تاني، و**بموافقة منفصلة من مايكل** (D-129 (4)).
> **مافيش بيانات حقيقية** على السيرفرات غير بعد موافقة مايكل المنفصلة **وبعد ما البروفة الكاملة (القسم 12) تنجح** على السيرفرات الحقيقية.

كتبه: Claude Duet، 20 ديسمبر 2026، على فرع `paris-integ` (ERPNext 16.60.0 / Frappe 16.60.2).
القرارات اللي بيمشي عليها: D-087 (النسخة اليومية)، D-103 (مكانين للنسخ)، D-104 (الرجوع لدقيقة)، D-105 (السيرفر الاحتياطي)، D-106 (شروط مايكل)، D-107 (لو الاحتياطي وقع البيع يكمّل)، D-129 (خطة الاستضافة).
التصميم التفصيلي للحماية: `docs/PARIS_DATA_PROTECTION.md` (الأقسام 1–18). الدليل ده بيقول **إزاي نركّبه على سيرفرات حقيقية**، من غير ما يغيّر التصميم.

---

## 0. الخلاصة في دقيقة (لمايكل)

1. **سيرفر رئيسي مدفوع** عند شركة Hetzner في ألمانيا (نورنبرج): 4 معالجات و8 جيجا ذاكرة، حوالي **9 يورو في الشهر** لو الفئة الرخيصة متاحة، وإلا حوالي **36 يورو**. ده اللي الفروع بتشتغل عليه.
2. **سيرفر احتياطي مجاني** عند Oracle (فئة Always Free، معالج Arm): نسخة حيّة من قاعدة البيانات، بتاخد كل بيعة قبل ما الكاشير يشوف "تم". لو الرئيسي وقع، بنقلب عليه في دقايق **بكود منك أنت بس**.
3. **النسخ الاحتياطية في مكانين ببلاش**: Backblaze B2 (10 جيجا مجاناً) + مكان تاني. **اكتشفنا مشكلة في المكان التاني (Google Drive)**: الطريقة المبنية في البرنامج (حساب خدمة) **مش بتقدر تكتب في درايف جيميل عادي**. شرحها وحلولها في القسم 7. ده محتاج قرار منك.
4. **حاجة لازم تقرّرها: "الحَكَم"** (سيرفر صغير بيمنع إن يبقى فيه سيرفرين رئيسيين في نفس الوقت). التصميم المبني محتاجه. فيه اختيارين، شرحهم في القسم 4.3.
5. **فحص معالج Arm**: كل حاجة في البرنامج بتشتغل على Arm (اتأكدنا من سجلّ الصور الرسمي، والصورة نفسها فيها ERPNext 16.60.0 وFrappe 16.60.2 مبنيين لـ Arm). فيه **فخّ واحد** في ملفات frappe_docker: بتجبر الحاويات على معالج إنتل/AMD، ولازم نغيّرها على سيرفر Oracle (القسم 6).
6. قبل أي بيانات حقيقية: **بروفة كاملة**: نطفي الرئيسي فجأة، نقلب على الاحتياطي، نرجع تاني، ونرجّع البيانات لدقيقة نختارها في موقع جديد، ونتأكد إن الحسابات والمخزون والفواتير والخزنة مظبوطة (القسم 12). وبعدها قائمة "جاهز / مش جاهز" (القسم 13).

---

## 1. القواعد اللي ما بتتكسرش

- **كل الحسابات باسم مايكل** (أو الشركة)، والإيميل والكارت بتاعه. المبرمج بيشتغل بصلاحية مؤقتة بيلغيها مايكل بعد التركيب.
- **مافيش قفل عند شركة واحدة**: كل حاجة مبنية من حاجات مفتوحة المصدر (ERPNext، MariaDB، Docker، Linux). النسخ الاحتياطية مشفّرة بمفتاح مايكل ونقدر نرجّعها على أي سيرفر عند أي شركة (حتى من غير البرنامج: `binlog_logic.py open-chain`، `docs/PARIS_DATA_PROTECTION.md` القسم 7).
- **مافيش أي سرّ في الملف ده ولا في المستودع**: كل كلمات السر والمفاتيح مكتوبة هنا كـ `<...>` بس. بتتكتب على السيرفر نفسه، مش في شات ولا إيميل ولا واتساب.
- **بيانات حقيقية = بعد موافقة مايكل المنفصلة + نجاح البروفة** (D-129 (4)).
- **أي تكلفة جديدة** (زي سيرفر "الحَكَم" لو اتختار مدفوع، أو اشتراك Google Workspace) = **موافقة مايكل**.
- مفاتيح التشفير: المفتاح الخاص بالنسخ متقسّم نصّين (مايكل + بيشوي) على ورق (B1). ما يتحطّش على أي سيرفر.

## 2. قاموس صغير (الكلمات الإنجليزي اللي هتقابلك)

| الكلمة | معناها ببساطة |
|---|---|
| سيرفر / Server | كمبيوتر في مركز بيانات بنأجّره بالشهر وبيفضل شغّال 24 ساعة |
| Hetzner | شركة ألماني بتأجّر سيرفرات رخيصة |
| Oracle Cloud Always Free | عرض مجاني دائم من Oracle (سيرفر Arm محدود)، من غير ضمان |
| Arm / arm64 | نوع معالج (زي معالج الموبايل). سيرفر Oracle المجاني Arm، وسيرفر Hetzner الرخيص إنتل/AMD (اسمه amd64) |
| Backblaze B2 | شركة تخزين ملفات، أول 10 جيجا مجاناً |
| الدومين / Domain | اسم الموقع اللي بتكتبه في المتصفح، زي `erp.<اسمك>.com` |
| DNS | "دليل التليفونات" اللي بيحوّل اسم الموقع لعنوان السيرفر. لما نقلب على الاحتياطي، بنغيّر العنوان في الدليل ده |
| Cloudflare | شركة بتدير الـ DNS مجاناً (وتبيع دومينات بسعر التكلفة) |
| TLS / HTTPS / شهادة | القفل اللي في المتصفح: الكلام بين الموبايل والسيرفر مشفّر. الشهادة مجانية من Let's Encrypt |
| جدار الحماية / Firewall | "البواب": بيقفل كل الأبواب ما عدا اللي إحنا عايزينها (الموقع، وباب الصيانة، وباب النسخة الحيّة للاحتياطي بس) |
| SSH | باب الصيانة اللي المبرمج بيدخل منه للسيرفر، بمفتاح مش بكلمة سر |
| Docker / حاوية | طريقة تشغيل البرنامج في "علبة" جاهزة بنفس النسخة بالظبط على أي سيرفر |
| frappe_docker | العلب الرسمية لتشغيل ERPNext (مثبّتة عندنا على نسخة معيّنة: `cf568a8…`) |
| MariaDB | قاعدة البيانات (الدفتر الكبير اللي فيه كل حاجة) |
| النسخة الحيّة / Replica / Standby | قاعدة بيانات تانية على السيرفر الاحتياطي، بتاخد كل تغيير لحظياً |
| الحَكَم / Witness | برنامج صغير جداً بيضمن إن فيه سيرفر رئيسي واحد بس في أي لحظة |
| الكلب الحارس / Watchdog | برنامج على كل سيرفر قاعدة بيانات: لو فقد الاتصال بالحَكَم، يقفل الكتابة بنفسه |
| PITR / الرجوع لدقيقة | نرجّع البيانات زي ما كانت الساعة 10:41 مثلاً (قبل غلطة)، في موقع جديد |
| binlog / دفتر اليومية | سجلّ بكل تغيير في قاعدة البيانات بالترتيب، بيتشحن مشفّر كل دقيقة لمكانين |
| بروفة / Drill | تجربة كارثة متعمّدة عشان نتأكد إن الإنقاذ شغّال فعلاً |
| bench / site | أداة ERPNext / "الموقع" = نسخة البرنامج بقاعدة بياناتها |

---

## 3. الشكل العام

```
                       الموبايلات والكاشير (HTTPS)
                                  |
                        erp.<DOMAIN>  (DNS عند Cloudflare، مدة الحفظ 60 ثانية)
                                  |
        +-------------------------+--------------------------+
        |  (عادي)                                   (بعد القلب)|
 [A] Hetzner - نورنبرج، ألمانيا                    [B] Oracle Always Free (Arm)
     البرنامج (Docker) + Traefik (HTTPS)               MariaDB db2 = نسخة حيّة (semi-sync)
     MariaDB db1 = الرئيسي                              البرنامج جاهز ومطفي (بيشتغل وقت القلب)
     الكلب الحارس db1                                   الكلب الحارس db2
                                                        نسخة لحظية من دفتر اليومية (stream)
                                                        مراقب خارجي بيبعت إيميل لو A وقع
        |                                                    |
        +---- MariaDB على TLS، الباب 3306 مفتوح بين A و B بس ----+
                                  |
                    [W] الحَكَم (القسم 4.3: على A، أو سيرفر صغير في مكان تالت)

 النسخ المشفّرة (بمفتاح مايكل العام): B1 كل 6 ساعات + بعد آخر وردية، B3 دفتر اليومية كل دقيقة، H2 المرفقات كل دقيقة
        --> المكان 1: Backblaze B2 (أوروبا)      --> المكان 2: القسم 7 (Google Drive محتاج حل)
```

- الأسماء الداخلية: `db1.paris.internal` = A، و`db2.paris.internal` = B (في ملف `/etc/hosts` على كل سيرفر، مش في DNS العام). الشهادة الداخلية بتغطي الاسمين.
- البرنامج على A بيكلّم MariaDB على نفس السيرفر عن طريق `db1.paris.internal` (موجّه لبوابة Docker)، فالتشفير والتحقق من الشهادة شغّالين زي ما اتجرّبوا في B6.

## 4. هنأجّر إيه وليه (D-129)

### 4.1 السيرفر الرئيسي A: Hetzner في ألمانيا
- **المقاس**: 4 vCPU / 8 جيجا (D-129 (1)). ERPNext + MariaDB + 3 فروع في البداية، والمقاس ده بيستحمل براحة، ونقدر نكبّره بعدين من غير ما نعيد التركيب (Rescale).
- **الأول**: الفئة الرخيصة **CX33** (إنتل/AMD، قرص 80 جيجا) في **نورنبرج NBG1**. صفحة Hetzner وقت الكتابة مكتوب عليها "غير متاح حالياً" (القسم 5): لازم نشوف تاني وقت التأجير.
- **لو CX33 مش متاح**: الفئة العادية **CPX32** (4 / 8 / 160 جيجا) في نورنبرج (D-129: "حوالي 35 يورو").
- **بديل تشوفه**: **CAX21** (Arm، 4 / 8 / 80 جيجا، حوالي 11 يورو) في الفئة الرخيصة برضه. ميزته: السيرفرين يبقوا نفس نوع المعالج (Arm) فالصورة واحدة والتجربة واحدة. عيبه: نفس الحالة "غير متاح" وقت الكتابة.
- **ملحوظة**: فالكنشتاين (FSN1) مش ظاهرة في صفحات الأسعار دلوقتي للفئات دي، نورنبرج وهلسنكي بس (لازم يتراجع).

### 4.2 السيرفر الاحتياطي B: Oracle Cloud Always Free (Arm)
- **المقاس**: 2 OCPU و12 جيجا ذاكرة (الحد المجاني كله، في سيرفر واحد)، قرص 100–150 جيجا من الـ 200 المجانية (D-129 (2)).
- **المنطقة (Home Region)**: **بتتختار مرة واحدة وقت التسجيل ومش بتتغيّر**، والسيرفرات المجانية بتتعمل فيها بس. شرط D-106: الاحتياطي في مكان جغرافي تاني. اقتراحي: **أمستردام (eu-amsterdam-1)** (بلد تاني غير ألمانيا) أو **فرانكفورت (eu-frankfurt-1)** (مدينة تانية). القرار لمايكل (سؤال مفتوح 3). المسافة بتأثر على كل بيعة (رحلة ذهاب وعودة واحدة)، المتوقع أقل من 15 ملّي ثانية، **لازم يتقاس** في البروفة.
- **D-107 (degrade)**: لو Oracle وقع أو سحب السيرفر، البيع بيكمّل، وبيوصلك تنبيه فوراً، والفترة بتتسجّل "غير محمية". لما يبقى فيه فرع تاني: الاحتياطي ينتقل لسيرفر مدفوع عند Hetzner في فنلندا (D-129 (2)).
- **ضعفه بصراحة**: مجاني = من غير أي ضمان. ممكن "مافيش مكان" وقت الإنشاء، وممكن Oracle تسحب السيرفر لو شافته "عاطل" (القسم 8.2). عشان كده هو احتياطي بس، والنسخ المشفّرة في مكانين هي خط الدفاع الأساسي.

### 4.3 الحَكَم (Witness): لازم قرار من مايكل
التصميم المبني والمجرّب (B4/B6، `docs/PARIS_DATA_PROTECTION.md` القسم 13) فيه 3 قواعد ضد "سيرفرين رئيسيين في نفس الوقت". واحدة منها: **السيرفر الرئيسي بيقفل الكتابة بنفسه لو ما وصلش للحَكَم 20 ثانية** (يعني البيع يقف، حتى في وضع degrade). D-129 ما ذكرش الحَكَم. الاختيارات:

| | **(أ) الحَكَم على السيرفر الرئيسي A نفسه** | **(ب) سيرفر صغير في مكان تالت** (مثلاً Hetzner CX23 في هلسنكي) |
|---|---|---|
| التكلفة | صفر | حوالي 6 يورو في الشهر (تكلفة جديدة = موافقتك) |
| لو الحَكَم وقع | بيقع مع A بس (هما نفس الجهاز)، فالرئيسي عمره ما يقفل نفسه بسبب الحَكَم | الرئيسي بيقفل الكتابة بعد 20 ثانية **والبيع يقف** لحد ما الحَكَم يرجع وانت تدّي الكود. يعني نقطة وقوع زيادة |
| لو A وقع | القلب على B محتاج كودك **و** تأكيدك إن A مطفي فعلاً (تطفيه من تطبيق Hetzner على الموبايل، وبعدين كلمة `FENCED`) | القلب على B بكودك بس، بعد 30 ثانية لوحده |
| لو الشبكة بين A وB اتقطعت وA شغّال | A بيكمّل بيع (عنده الحَكَم). لازم ما تقلبش على B غير بعد ما تطفي A من لوحة Hetzner | A بيكمّل لو شايف الحَكَم |
| مين بيمنع الغلط | انت (لازم تطفي A قبل ما تقول FENCED) | الحَكَم أوتوماتيك + كودك |

**ممنوع**: الحَكَم على سيرفر Oracle المجاني (أو سيرفر Oracle المجاني الصغير التاني في نفس المنطقة): لو Oracle وقع أو سحب السيرفر، الحَكَم يقع، **والرئيسي السليم يقفل البيع**. ده عكس اللي عايزينه.
**اقتراحي** للتجربة على فرع باريس: **(أ)** (من غير تكلفة، ومن غير نقطة وقوع زيادة)، بشرط إن الخطوة "اطفي A من لوحة Hetzner قبل FENCED" تتجرّب في البروفة. **ده قرار أمان، القرار لمايكل** (سؤال مفتوح 2).

### 4.4 الحاجات المجانية
- **الدومين + DNS**: دومين باسم الشركة (سعره حوالي 10 دولار في السنة، القسم 5)، والـ DNS عند Cloudflare مجاناً.
- **النسخ**: Backblaze B2 (10 جيجا مجاناً) + المكان التاني (القسم 7).
- **إيميل التنبيهات** (B6 part ALERT): حساب إيميل بيبعت منه البرنامج تنبيهات ليك (ممكن جيميل بكلمة سر تطبيق). مقفول افتراضياً لحد ما تفعّله.

## 5. جدول الأسعار (**يتراجع تاني قبل التأجير**)

الأسعار من غير ضريبة. كل سطر عليه المصدر وتاريخ القراءة. "لازم يتراجع" = ما قدرناش نتأكد منه كفاية.

| البند | السعر وقت الكتابة | المصدر | التاريخ |
|---|---|---|---|
| Hetzner **CX33** (4 vCPU إنتل/AMD، 8 جيجا، 80 جيجا NVMe، 20 تيرا ترافيك)، نورنبرج / هلسنكي | **8.99 يورو/شهر شامل عنوان IPv4** (8.49 من غير IPv4)، **مكتوب "غير متاح حالياً"** | https://www.hetzner.com/cloud/cost-optimized و https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/ | 20 ديسمبر 2026 |
| Hetzner **CAX21** (4 vCPU **Arm**، 8 جيجا، 80 جيجا) | **10.99 يورو/شهر** شامل IPv4 (10.49 من غيره)، "غير متاح حالياً" | نفس الصفحتين | 20 ديسمبر 2026 |
| Hetzner **CPX32** (4 vCPU، 8 جيجا، 160 جيجا) | **35.99 يورو/شهر في نورنبرج**، 30.49 في هلسنكي، شامل IPv4، "غير متاح حالياً" | https://www.hetzner.com/cloud/regular-performance | 20 ديسمبر 2026 |
| Hetzner **CX23** (2 vCPU، 4 جيجا) للحَكَم لو اخترت (ب) | **5.99 يورو/شهر** شامل IPv4 (5.49 من غيره) | صفحة cost-optimized | 20 ديسمبر 2026 |
| Hetzner نسخ تلقائية للسيرفر / لقطات | "تبدأ من 1.098 يورو/شهر" / 0.0143 يورو لكل جيجا في الشهر (مش محتاجينها، نسخنا عندنا) | صفحة cost-optimized | 20 ديسمبر 2026 |
| آخر تعديل أسعار Hetzner | سرى على الطلبات الجديدة من **15 يونيو 2026** | صفحة price-adjustment | 20 ديسمبر 2026 |
| ملاحظة "غير متاح حالياً" على **كل** الفئات | ممكن تكون حقيقية (نقص أجهزة)، وممكن تكون الصفحة ما اتحمّلتش كاملة عندنا | — | **لازم يتراجع** من الموبايل وقت التأجير |
| ضريبة القيمة المضافة لعميل من مصر | مش واضحة (الأسعار من غير ضريبة؛ ألمانيا 19% للي جوّه أوروبا) | — | **لازم يتراجع** |
| Oracle **Always Free**: Ampere A1 | أول 1,500 ساعة OCPU و9,000 جيجا-ساعة في الشهر = **2 OCPU و12 جيجا**، سيرفر أو اتنين | https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm | 20 ديسمبر 2026 |
| Oracle: القرص | **200 جيجا** إجمالي (قرص التشغيل + أي قرص زيادة)، و5 نسخ أقراص | نفس الصفحة | 20 ديسمبر 2026 |
| Oracle: الترافيك الخارج | **10 تيرا في الشهر** | نفس الصفحة | 20 ديسمبر 2026 |
| Oracle: سحب السيرفر "العاطل" | لو في 7 أيام: المعالج (النسبة 95%) أقل من 20% **و** الشبكة أقل من 20% **و** الذاكرة أقل من 20% (للـ A1) | نفس الصفحة | 20 ديسمبر 2026 |
| Oracle: التسجيل | "أغلب المستخدمين محتاجين رقم موبايل وكارت ائتمان، والكارت مش بيتسحب منه غير لو رقّيت الحساب"؛ 300 دولار تجربة لـ 30 يوم؛ المنطقة الأساسية بس | https://docs.oracle.com/iaas/Content/FreeTier/freetier.htm | 20 ديسمبر 2026 |
| Oracle: باب البريد 25 | مقفول افتراضياً | صفحة resourceref | 20 ديسمبر 2026 |
| Oracle: هل الحساب المرقّى (Pay As You Go) بيتسحب منه السيرفر العاطل؟ | الصفحة الرسمية ما بتقولش | — | **لازم يتراجع** |
| Backblaze **B2** | **أول 10 جيجا مجاناً دايماً**، بعدها **6.95 دولار لكل تيرا في الشهر**؛ التحميل مجاني لحد 3 أضعاف المخزّن؛ عمليات A/B/C مجانية | https://www.backblaze.com/cloud-storage/pricing | 19–20 ديسمبر 2026 |
| B2: هل الـ 10 جيجا من غير كارت؟ | D-103 بيقول "من غير كارت"؛ الصفحة ما بتقولش | — | **لازم يتراجع** |
| Cloudflare **R2** (بديل S3 بنفس الكود، D-103) | **10 جيجا-شهر مجاناً**، بعدها 0.0185 دولار للجيجا/شهر، التحميل مجاني | https://developers.cloudflare.com/r2/pricing/ | 19 ديسمبر 2026 |
| Google Drive API | مجاني ("Standard Tier ... never produces charges")؛ رفع لحد **750 جيجا في اليوم**؛ ملف لحد 5 تيرا | https://developers.google.com/workspace/drive/api/guides/quotas و .../limits | 19 ديسمبر 2026 |
| **Google Drive وحساب الخدمة** | "Service accounts don't have storage quota and can't own files" (القسم 7) | https://developers.google.com/workspace/drive/api/guides/about-shareddrives | 20 ديسمبر 2026 |
| دومين `.com` عند Cloudflare | بسعر التكلفة، **حوالي 10.46 دولار/سنة** (من موقع مقارنة، مش من Cloudflare نفسها) | https://www.cloudflare.com/application-services/products/registrar/buy-com-domains (بتقول "بسعر التكلفة" من غير رقم) | 20 ديسمبر 2026، **لازم يتراجع** |
| Let's Encrypt (شهادة HTTPS) | مجاني | — | — |

**الإجمالي المتوقع للتجربة على فرع باريس** (لو CX33 متاح واخترت الحَكَم (أ)): حوالي **9 يورو/شهر + 10 دولار/سنة للدومين**. لو CX33 مش متاح: حوالي 36 يورو/شهر. لو اخترت الحَكَم (ب): زوّد حوالي 6 يورو/شهر. (D-129 كان متوقّع 8.5 أو 35 يورو: الأرقام قريبة.)

## 6. فحص معالج Arm (للسيرفر الاحتياطي B)

اتعمل يوم 20 ديسمبر 2026 من سجلّ Docker الرسمي (قراءة قائمة الأنواع لكل صورة)، ولصورة ERPNext نزّلنا نسخة الـ Arm وفتحنا ملفاتها من غير تشغيل.

| المكوّن | بيشتغل على Arm؟ | الدليل |
|---|---|---|
| `frappe/erpnext:v16.60.0` (البرنامج كله: ERPNext + Frappe) | **أيوه** | قائمة الأنواع في السجل: `amd64`, `arm64`. نسخة الـ arm64 من جوّه: `frappe/__init__.py` = **16.60.2**، `erpnext/__init__.py` = **16.60.0**؛ بايثون الـ bench و`mariadb-binlog` و`mariadb-dump` كلهم `ELF 64-bit ARM aarch64` |
| الطباعة PDF جوّه الصورة (`wkhtmltopdf` و`chromium-headless-shell`) | **أيوه** | الملفين موجودين في صورة الـ arm64 ونوعهم `ARM aarch64` |
| تطبيقنا `paris_erp` | **أيوه** (متوقّع، ما اتشغّلش على Arm) | بايثون صافي من غير أجزاء مترجمة (`pyproject.toml`: `dependencies = []`)؛ كل المكتبات اللي بيستعملها (cryptography، pyotp، googleapiclient، pymysql، openpyxl، pypdf) جاية جوّه صورة ERPNext نفسها المبنية لـ Arm. **التطبيقات المتركّبة كلها: frappe، erpnext، paris_erp** (تجربة Hasr ما اتضافتش للمستودع؛ لو اتضافت لازم تتفحص) |
| `mariadb:11.8` | **أيوه** | السجل: `amd64`, `arm64/v8`, ... (ودي نفس النسخة اللي الاختبارات اشتغلت عليها) |
| MariaDB 11.8 من مستودع MariaDB الرسمي على Ubuntu 24.04 Arm (للتركيب على السيرفر نفسه، القسم 9.4) | **غالباً أيوه** | **لازم يتراجع** وقت التركيب. لو مش متاح: نشغّل صورة `mariadb:11.8` (المؤكد إنها Arm) بنفس الإعدادات |
| `redis:8.6-alpine` (ملف frappe_docker) و`redis:6.2-alpine` (ملف الاختبار) | **أيوه** | السجل: `arm64/v8` في الاتنين |
| `traefik:v3.8` (شهادة HTTPS) | **أيوه** | السجل: `arm64/v8` |
| الحَكَم والكلب الحارس والمراقب الخارجي (`paris_witness.py`، `paris_watchdog.sh`، `paris_alert_monitor.py`) | **أيوه** | بايثون 3 وbash وopenssl من نظام Ubuntu نفسه، من غير مكتبات خارجية |
| `python:3.12-slim` (اللي الاختبارات بتستعمله للحَكَم لو صورة ERPNext مش موجودة) | **أيوه** | السجل: `arm64/v8` |
| صورة PARIS (ERPNext + paris_erp) اللي هنبنيها (القسم 9.6) | **أيوه بشرط** نبنيها على سيرفر Arm نفسه | اتبنت وجرّبناها على amd64 هنا (`paris_erp` بيتحمّل وملفات `/assets/paris_erp` موجودة)؛ **ما اتبنتش على Arm** (الجهاز هنا مافيهوش محاكي Arm) |

**فخّ لازم يتصلّح (اتلاقى في الفحص)**: ملف `compose.yaml` في frappe_docker المثبّت (`cf568a8…`) مكتوب فيه `platform: linux/amd64` على 7 خدمات (configurator، backend، frontend، websocket، queue-short، queue-long، scheduler). على سيرفر Oracle ده معناه إنه يحاول يشغّل نسخة إنتل/AMD ويقع ("exec format error") أو يشتغل بطيء جداً بالمحاكاة. **الحل**: ملف إضافي بيقول `platform: linux/arm64` للسبعة (القسم 9.7). مش محتاجين نبني صور Arm بنفسنا لـ ERPNext: النسخة الرسمية موجودة.

**لو حصل أي مشكلة Arm مش متوقّعة** وقت البروفة: (1) نبني الصورة على سيرفر B نفسه، (2) أو نرجع لصورة `mariadb:11.8` في حاوية، (3) أو ناخد الاحتياطي على Hetzner (CX23/CX33 في هلسنكي) بفلوس، بموافقتك.

## 7. مشكلة اتكشفت: المكان التاني للنسخ (Google Drive) **محتاج قرار من مايكل**

**إيه اللي اتبنى**: B1 بيرفع النسخ المشفّرة على Google Drive عن طريق **"حساب خدمة" (service account)** بصلاحية `drive.file` (`apps/paris_erp/paris_erp/backup.py`، `DriveTarget`). ما اتجرّبش على Drive حقيقي أبداً (D-106: أماكن وهمية في الاختبارات).

**المشكلة** (من مستندات جوجل الرسمية، 20 ديسمبر 2026): "Service accounts don't have storage quota and can't own files. Instead, they must upload files and folders into shared drives, or use OAuth 2.0 to upload items on behalf of a human user." يعني **حساب الخدمة مش هيقدر يرفع في درايف جيميل شخصي** (الخطأ المعروف `storageQuotaExceeded`). الـ "Shared drives" موجودة في Google Workspace المدفوع بس.
**ومشكلة صغيرة كمان**: إعدادات النسخ مافيهاش خانة ولا أمر لحفظ مفتاح حساب الخدمة (`drive_credentials` بيتقرا بس). يتحفظ من سطر أوامر المبرمج، بس لازم يتكتب له أمر رسمي ويتجرّب.

**الاختيارات** (القرار لمايكل، سؤال مفتوح 1):

| | المزايا | العيوب |
|---|---|---|
| **(1) Cloudflare R2 بدل Drive** (S3 زي B2، بنفس محوّل S3 الموجود، D-103 ذكره) | محوّل S3 متجرّب؛ 10 جيجا مجاناً؛ شركة مختلفة عن Backblaze | الكود دلوقتي بيقبل S3 في مكان واحد بس (المكان الأول = `Local` أو `Google Drive` بس، 10.2): محتاج **تعديل صغير + اختبارات + مراجعة** يسمح بـ S3 في المكان الأول؛ محتاج كارت عند Cloudflare؛ بيغيّر "Google Drive" في D-103 (موافقتك) |
| **(2) Google Workspace** (اشتراك مدفوع) + Shared drive | الكود يشتغل تقريباً زي ما هو | تكلفة شهرية جديدة (السعر لازم يتراجع)؛ حساب Workspace جديد |
| **(3) تعديل الكود ليرفع باسمك أنت (OAuth)** على درايف جيميل العادي (15 جيجا مجاناً مشتركة مع الإيميل) | مجاني ودرايفك نفسه | مهمة برمجة جديدة + اختبارات + مراجعة؛ لازم توافق مرة من الموبايل؛ مساحة الجيميل مشتركة |

**القرار (مايكل، 20 ديسمبر 2026): R2.** كان اقتراحي: **(1) R2** (أصغر تعديل وأقل مخاطرة: المحوّل نفسه متجرّب)، و(3) بعدين لو عايز نسخة في درايفك انت. التعديل في الحالتين مهمة برمجة منفصلة بتمشي بالاختبارات أولاً والمراجعة المستقلة، قبل البروفة. ولحد القرار: **النسخ ما تتعتبرش "في مكانين"** غير لما المكان التاني يشتغل فعلاً في البروفة.

### 7.1 درايفك انت كمكان **تالت إضافي** جنب R2 (مايكل سأل 20 ديسمبر: "3 برضه مقترح جيد ليه لا")

**رأيي الصريح: ينفع، كمكان تالت زيادة، مش بديل عن R2.** مكانين S3 (B2 + R2) هما الأساس اللي البروفة بتعتمد عليه، والدرايف نسخة زيادة في إيدك انت.

**المزايا:**
- ببلاش، وفي حسابك انت. تشوف الملفات من الموبايل بنفسك من غير ما تعتمد علينا ولا على Cloudflare.
- شركة تالتة مختلفة (جوجل) عن Backblaze وCloudflare، فلو حاجة وقعت عند واحدة يفضل عندك اتنين.
- الملفات مشفّرة قبل ما تطلع من السيرفر (D-103)، فجوجل ولا أي حد يقدر يقرا البيانات من غير المفتاح اللي معاك.

**العيوب:**
- **المساحة**: درايف جيميل المجاني 15 جيجا **مشتركة** مع الإيميل والصور. لو اتملت، النسخ تقف. الحل: نحط عليه نسخة واحدة في اليوم بس، ونحتفظ بآخر 7 أيام، بحد أقصى حوالي 3 جيجا، من غير سجلات الـ5 دقايق (دي تفضل على B2 وR2).
- **الربط ممكن يقف**: الربط بحسابك بيبقى "إذن" بتوافق عليه مرة من الموبايل. جوجل بيوقّفه لو التطبيق اتساب في وضع "تجربة" (الإذن بيخلص كل 7 أيام: لازم نحطه في وضع "تشغيل")، أو لو انت لغيت الإذن من إعدادات حسابك، أو لو ما اتستعملش 6 شهور. المصدر: مستندات جوجل عن OAuth، اتقرت 20 ديسمبر 2026: https://developers.google.com/identity/protocols/oauth2 . علشان كده لازم **تنبيه فوري** لو آخر نسخة على الدرايف اتأخرت (نفس تنبيه التأخير الموجود في B1).
- وقت الموافقة جوجل هيوريك مرة شاشة "التطبيق ده مش متحقق منه" لأنه تطبيقك الخاص؛ ده عادي لاستخدام شخصي، بس لازم تبقى عارفه (لازم يتراجع وقت التنفيذ).
- **لو حساب جيميل بتاعك اتسرق أو اتقفل**، المكان ده يروح معاه. علشان كده ما يبقاش أساسي.
- الملفات اللي بتتمسح بتروح سلة المهملات وبتفضل واخدة مساحة 30 يوم، والكود لازم يفضّيها.
- **شغل برمجة أكبر من R2**: الربط بحساب شخص (OAuth) محتاج كود جديد واختبارات ومراجعة مستقلة، مش مجرد تعديل صغير.

**قرار مايكل (20 ديسمبر 2026 الساعة 2:16 الضهر): "لأ كفاية Cloudflare". الدرايف مش هيتضاف.** كان اقتراحي: R2 الأول، وبعده الدرايف كمهمة برمجة منفصلة، بالاختبارات الأول والمراجعة، وتتجرب في البروفة قبل أي بيانات حقيقية. ما فيش أي حساب هيتربط دلوقتي.

---

## 8. إنشاء الحسابات من الموبايل (لمايكل)

نصايح عامة: استعمل متصفح الموبايل (كروم أو سفاري)، وإيميل الشركة اللي انت ماسكه، وفعّل **التحقق بخطوتين** في كل حساب (تطبيق Authenticator). ما تبعتش أي كلمة سر أو كود لحد. خلّي الحسابات **باسمك**، ولما المبرمج يحتاج يدخل، اعمله **مستخدم/صلاحية منفصلة** أو مفتاح API تقدر تلغيه.

### 8.1 Hetzner (السيرفر الرئيسي)
1. افتح https://accounts.hetzner.com واعمل حساب (Sign up) بإيميلك.
2. هيطلب: الاسم، العنوان، رقم الموبايل، **وسيلة دفع** (كارت أو PayPal)، **وممكن يطلب صورة بطاقة / جواز** للتحقق من الهوية قبل ما يفعّل الحساب. (لعملاء من بره أوروبا ده شائع؛ لازم يتراجع وقت التسجيل.)
3. بعد التفعيل: افتح **Cloud Console** واعمل **Project** اسمه `PARIS`.
4. **ما تعملش السيرفر لوحدك**: لما نوافق على التأجير، المبرمج يقولك تختار: النوع (CX33 أو البديل)، المكان (**Nuremberg**)، النظام (**Ubuntu 24.04**)، و"SSH key" (المفتاح العام بتاع المبرمج، نص بيبدأ بـ `ssh-ed25519`، مش سر).
5. في نفس الصفحة فعّل **Firewall** (القسم 9.2) وما تفعّلش "Backups" بتاعة Hetzner (عندنا نسخ أحسن مشفّرة).
6. **الفخاخ**: الأسعار اتغيّرت في يونيو 2026 وممكن تتغيّر تاني؛ الفئة الرخيصة ممكن تبقى "غير متاحة"؛ البريد الخارج على البابين 25 و465 غالباً مقفول للحسابات الجديدة (لازم يتراجع)، فإيميل التنبيهات يستعمل الباب 587.
7. **لما السيرفر يقع**: من تطبيق/موقع Hetzner على الموبايل تقدر تعمل **Power off** (ده بيتعمل في البروفة وفي الاختيار (أ) للحَكَم).

### 8.2 Oracle Cloud Free (السيرفر الاحتياطي)
1. افتح https://cloud.oracle.com/free → Start for free.
2. هيطلب: الإيميل، البلد، الاسم، **رقم موبايل** (رسالة SMS)، **كارت ائتمان** (للتحقق بس؛ ممكن يحجز مبلغ صغير ويرجّعه). كروت مصرية كتير بتترفض: لو اترفض جرّب كارت تاني دولي مفعّل للشراء أونلاين (لازم يتراجع).
3. **المنطقة الأساسية (Home Region)**: **أهم اختيار، ومش بيتغيّر**. اختار اللي اتفقنا عليه (سؤال مفتوح 3: أمستردام أو فرانكفورت).
4. بعد التفعيل: المبرمج يقولك تعمل **Instance**: الشكل **VM.Standard.A1.Flex**، **2 OCPU / 12 GB**، الصورة **Canonical Ubuntu 24.04 (aarch64)**، القرص **150 GB**، والمفتاح العام بتاع المبرمج.
5. **الفخاخ**:
   - **"Out of host capacity"** (مافيش مكان): مشهورة جداً. جرّب Availability Domain تاني، أو بعد ساعات/أيام. **ما تأجّلش ده لآخر أسبوع**: اعمل الحساب بدري (عمل الحساب ببلاش ومش بيأجّر حاجة)، والسيرفر في الأسبوعين اللي قبل الافتتاح.
   - **سحب السيرفر "العاطل"**: لو 7 أيام المعالج والشبكة والذاكرة كلهم تحت 20%، Oracle ممكن تسحبه. السيرفر الاحتياطي ممكن يبان "عاطل". الحل المعروف: **ترقية الحساب لـ Pay As You Go** (بيفضل مجاني طول ما إحنا جوّه الحدود المجانية، بس الكارت يبقى مربوط فعلاً) + **حدّ ميزانية (Budget) دولار واحد بتنبيه**. إن الترقية بتمنع السحب **مش مكتوب في الصفحة الرسمية: لازم يتراجع**. قرار لمايكل (سؤال مفتوح 4).
   - التجربة المجانية (300 دولار / 30 يوم): أي حاجة مش "Always Free" بتتمسح بعدها. **اعمل بس الحاجات اللي عليها علامة Always Free**.
   - الباب 25 للبريد مقفول.
   - صور Ubuntu بتاعة Oracle جاية بقواعد جدار حماية جاهزة (`/etc/iptables/rules.v4`): المبرمج يعدّلها هي (القسم 9.2)، مش يشغّل `ufw` فوقها (لازم يتراجع على الصورة نفسها).

### 8.3 Backblaze B2 (المكان الأول للنسخ)
1. افتح https://www.backblaze.com/sign-up/cloud-storage واعمل حساب بإيميلك.
2. **المنطقة**: اختار **EU Central** (أوروبا). **مش بتتغيّر بعدين**.
3. من القائمة: **Buckets → Create a Bucket**: الاسم مثلاً `paris-backup-<حروف عشوائية>`، **Private**، والتشفير من عندهم مش مهم (نسخنا مشفّرة أصلاً). **ما تفعّلش Object Lock** (البرنامج بيمسح النسخ القديمة حسب جدول الاحتفاظ).
4. **Lifecycle Settings** للـ bucket: **"Keep only the last version of the file"**. السبب: B2 ممكن يحتفظ بنسخ قديمة مخفية من الملفات الممسوحة، وتتحسب من الـ 10 جيجا، وحارس المساحة في البرنامج بيعدّ الملفات الظاهرة بس (لازم يتراجع إزاي B2 بيتعامل مع المسح عن طريق S3؛ الإعداد ده آمن في الحالتين).
5. **Caps & Alerts**: حط حدّ صفر دولار للتخزين والتحميل لو الصفحة بتسمح، عشان ما يتسحبش أي مبلغ بالغلط (لازم يتراجع شكل الصفحة).
6. **Application Keys → Add a New Application Key**: الاسم `paris-erp`، **على الـ bucket ده بس**، صلاحية **Read and Write**. هيظهر لك **keyID** و**applicationKey** **مرة واحدة بس**: ما تصوّرهمش وما تبعتهمش. هيتكتبوا مباشرة في البرنامج (القسم 10.2) وانت قاعد مع المبرمج، أو تحفظهم في مدير كلمات السر.
7. الـ endpoint بيبان في صفحة الـ bucket، شكله `https://s3.eu-central-003.backblazeb2.com` (الرقم بيختلف).

### 8.4 الدومين وCloudflare (DNS)
1. لو عندك دومين للشركة: استعمله، واعمل اسم فرعي `erp`. لو مافيش: اشتري واحد (مثلاً من Cloudflare Registrar، القسم 5). محتاج كارت/PayPal.
2. اعمل حساب Cloudflare (https://dash.cloudflare.com/sign-up) وضيف الدومين (Add a domain)، الخطة **Free**. لو الدومين عند شركة تانية، غيّر الـ **Nameservers** عندهم للاتنين اللي Cloudflare هتديهم لك.
3. المبرمج هيقولك تضيف سجل **A** اسمه `erp` يشاور على عنوان سيرفر Hetzner، **TTL = 1 min**، و**Proxy status = DNS only (السحابة الرمادي)**. ليه رمادي؟ لو برتقالي، Cloudflare بتفك التشفير في النص وبتشوف البيانات، وده ضد "كل حاجة في إيدك".
4. **وقت القلب على الاحتياطي** (البروفة أو الحقيقة): انت (أو المبرمج بصلاحية) تغيّر العنوان في السجل `erp` لعنوان سيرفر Oracle. ده بياخد دقيقة.
5. **فخّ مهم**: مفاتيح الدخول بالبصمة/الوجه (passkeys، D-052) مربوطة باسم الموقع. **ما تغيّرش اسم الموقع `erp.<DOMAIN>` بعد التشغيل** وإلا المفاتيح تقف. القلب بيغيّر العنوان بس، مش الاسم، فمفيش مشكلة.
6. فعّل التحقق بخطوتين في Cloudflare: اللي يدخل حسابك يقدر يحوّل الموقع لأي مكان.

### 8.5 المكان التاني للنسخ (حسب قرارك في القسم 7)
- **لو R2**: في نفس حساب Cloudflare: **R2 → Create bucket** (اسم زي `paris-backup2-<عشوائي>`، Location: أوروبا لو متاحة) ثم **Manage R2 API Tokens → Create API token** صلاحية **Object Read & Write** على الـ bucket ده بس. نفس تحذيرات المفاتيح في 8.3. محتاج كارت لتفعيل R2.
- **لو Google Workspace**: حساب Workspace + **Shared drive** اسمه `PARIS Backups`، ومشروع في https://console.cloud.google.com (حساب خدمة + مفتاح JSON)، وتضيف إيميل حساب الخدمة عضو "Content manager" في الـ Shared drive. (والكود محتاج يتعدّل يدعم Shared drives: `supportsAllDrives`، ما اتعملش.)
- **لو OAuth على درايفك**: بيتكتب بعد مهمة البرمجة.

### 8.6 إيميل التنبيهات (اختياري، B6 part ALERT)
- أسهل حاجة: جيميل للشركة (مش إيميلك الشخصي) + **التحقق بخطوتين** + **App password** (من https://myaccount.google.com/apppasswords). الإعدادات: `smtp.gmail.com`، الباب `587`، STARTTLS. كلمة سر التطبيق بتتكتب في البرنامج من شاشة المالك بخطوة التحقق (B6)، مش في شات.
- البرنامج بيبعت لك أنت بس (1–3 عناوين).

---

## 9. تجهيز السيرفرات (للمبرمج، بالأوامر)

> كل الأوامر بتتنفّذ **بعد** موافقة مايكل على التأجير. `<...>` = قيمة بتتكتب على السيرفر وقتها. **الأوامر دي ما اتجرّبتش على سيرفر حقيقي** (اتكتبت من كود المستودع والمستندات الرسمية)؛ أول تنفيذ ليها هو البروفة نفسها.

المتغيرات اللي هنستعملها:
```
DOMAIN=<the owner's domain>          # e.g. paris-example.com
SITE=erp.$DOMAIN                     # the ERPNext site name = the address users open
IP_A=<Hetzner public IPv4>           # primary
IP_B=<Oracle public IPv4>            # standby
REPO_COMMIT=<the approved paris-integ / main commit, 40 hex>
FD_COMMIT=cf568a829790ef658d232daa75457dadf4e1ecc9   # pinned frappe_docker (scripts/demo_up.sh)
```

### 9.1 النظام والمستخدمين ومفاتيح SSH (على A وB، وW لو موجود)
```bash
# as root, first login with the programmer's key
apt-get update && apt-get -y full-upgrade
apt-get -y install unattended-upgrades fail2ban git curl jq rsync python3 openssl chrony
dpkg-reconfigure -f noninteractive unattended-upgrades
timedatectl set-timezone UTC          # servers in UTC; the app shows Cairo time (Africa/Cairo) itself
systemctl enable --now chrony         # correct clocks matter for the witness lease and the 2FA codes
hostnamectl set-hostname paris-a      # paris-b on Oracle

adduser --disabled-password --gecos "" ops
usermod -aG sudo ops
install -d -m 700 -o ops -g ops /home/ops/.ssh
cp /root/.ssh/authorized_keys /home/ops/.ssh/ && chown ops:ops /home/ops/.ssh/authorized_keys
echo 'ops ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ops && chmod 0440 /etc/sudoers.d/ops   # or with a password, as Michael prefers

# SSH: keys only, no passwords, no root password login
cat > /etc/ssh/sshd_config.d/10-paris.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
EOF
systemctl reload ssh

# internal names (both servers): the certificate covers these two names
cat >> /etc/hosts <<EOF
$IP_A db1.paris.internal
$IP_B db2.paris.internal
EOF
```
- على Oracle الصورة جاية بمستخدم `ubuntu`: استعمله بدل `ops`، أو اعمل `ops` بنفس الطريقة.
- **مفاتيح SSH**: مفتاح لكل شخص (المبرمج، ومايكل لو عايز)، ويتشال لما الشخص يمشي. مافيش كلمات سر للدخول.
- **SSH بين السيرفرات**: أداة القلب في الوضع الحقيقي (`PARIS_MODE=host`) بتكتب رقم "الحقبة" (epoch) في `/var/lib/mysql/paris_epoch` على السيرفر التاني عن طريق `ssh root@<host>` (`scripts/paris_replica.sh`، `epoch_set`). يعني لازم مفتاح SSH من سيرفر التشغيل (B، وA للرجوع) لـ root على التاني، مقيّد بعنوان السيرفر التاني بس (`from="<IP>"` في `authorized_keys`). **الوضع ده ما اتجرّبش في CI** (B6.5)؛ بيتجرّب في البروفة.

### 9.2 جدار الحماية (طبقتين: عند الشركة + على السيرفر)

الأبواب المفتوحة بس:

| الباب | A (Hetzner) | B (Oracle) | W (لو منفصل) |
|---|---|---|---|
| 22 (SSH) | من أي مكان (مفاتيح بس + fail2ban)، أو من عنوان المبرمج لو ثابت | نفس الكلام | نفس الكلام |
| 80 و443 (الموقع) | من أي مكان | من أي مكان (عشان الشهادة والقلب) | مقفول |
| 3306 (MariaDB) | من `IP_B` بس + شبكات Docker على A | من `IP_A` بس + شبكات Docker على B | مقفول |
| 7070 (الحَكَم) | لو الحَكَم على A (اختيار أ): من `IP_B` بس (أداة القلب على B) | مقفول | من `IP_A` و`IP_B` بس |
| أي حاجة تانية | مقفول | مقفول | مقفول |

**A: جدار Hetzner (Cloud Console → Firewalls → Create Firewall)**: القواعد اللي فوق كـ "Inbound rules"، وطبّقه على السيرفر. وعلى السيرفر نفسه:
```bash
apt-get -y install ufw
ufw default deny incoming && ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp && ufw allow 443/tcp
ufw allow from $IP_B to any port 3306 proto tcp
ufw allow from 172.16.0.0/12 to any port 3306 proto tcp     # the app containers (Docker bridge networks) -> MariaDB on this host
ufw allow from $IP_B to any port 7070 proto tcp             # only if the witness runs on A (option a)
ufw enable && ufw status verbose
```
ملحوظة: الأبواب اللي Docker بيفتحها (80/443 لـ Traefik) بتعدّي من غير ufw (معروف عن Docker)؛ ده مقبول هنا لأنها أبواب عامة أصلاً، والطبقة الخارجية (جدار Hetzner) هي اللي بتحمي الباقي. MariaDB متركّبة على السيرفر نفسه مش في Docker، فـ ufw بيحميها فعلاً.

**B: Oracle (Networking → Virtual Cloud Networks → Security List)**: Ingress: 22 من أي مكان، 80 و443 من أي مكان، 3306 من `IP_A/32` بس. وعلى السيرفر (صور Oracle بتستعمل iptables مباشرة):
```bash
# keep Oracle's own rules; add ours before the final REJECT line in /etc/iptables/rules.v4:
#   -A INPUT -p tcp -m state --state NEW -m tcp --dport 80   -j ACCEPT
#   -A INPUT -p tcp -m state --state NEW -m tcp --dport 443  -j ACCEPT
#   -A INPUT -s <IP_A>/32 -p tcp -m state --state NEW -m tcp --dport 3306 -j ACCEPT
#   -A INPUT -s 172.16.0.0/12 -p tcp -m tcp --dport 3306 -j ACCEPT
iptables-restore < /etc/iptables/rules.v4 && iptables -L INPUT -n --line-numbers
```
**بعد كل تعديل**: من سيرفر تالت (أو موبايل) جرّب إن 3306 **مقفول** من بره: `nc -vz <IP> 3306` لازم يفشل.

### 9.3 Docker (على A وB)
من مستودع Docker الرسمي (بيدعم amd64 وarm64):
```bash
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" > /etc/apt/sources.list.d/docker.list
apt-get update && apt-get -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
usermod -aG docker ops
docker version && docker compose version
```

### 9.4 MariaDB 11.8 على السيرفر نفسه (A وB)، بإعدادات B3/B4/B6
ليه على السيرفر مش في حاوية؟ لأن أدوات B4/B6 في الوضع الحقيقي مكتوبة على كده: الإعدادات في `/etc/mysql/...`، والكلب الحارس خدمة systemd، والقفل الأخير عن طريق المقبس المحلي (`docs/PARIS_DATA_PROTECTION.md` B6.2، B6.5). الاختبارات اشتغلت على MariaDB **11.8**، فنفس الرقم.
```bash
# official MariaDB repository, pinned to 11.8 (checksum of the setup script: compare with mariadb.com before running)
curl -LsSO https://r.mariadb.com/downloads/mariadb_repo_setup
bash mariadb_repo_setup --mariadb-server-version="mariadb-11.8"
apt-get update && apt-get -y install mariadb-server mariadb-client mariadb-backup
mariadb --version          # must say 11.8.x, and the SAME 11.8.x on A and B

# the repo checkout (scripts only; same commit on A and B)
git clone https://github.com/michaeltadres-sudo/erp-foundation-eval /opt/paris && git -C /opt/paris checkout -q "$REPO_COMMIT"
```
الإعدادات (ملفين):
```bash
# 1) what Frappe needs (same values as frappe_docker overrides/compose.mariadb.yaml)
cat > /etc/mysql/mariadb.conf.d/50-frappe.cnf <<'EOF'
[mariadb]
character-set-server = utf8mb4
collation-server = utf8mb4_unicode_ci
skip-character-set-client-handshake
innodb-snapshot-isolation = OFF
bind-address = 0.0.0.0
innodb_buffer_pool_size = 2G          # A: 2G of 8 GB; B: 4G of 12 GB (measure in the drill)
EOF

# 2) PARIS B3 + B4 + B6 (binary log ROW/FULL/GTID, semi-sync AFTER_SYNC, boots READ-ONLY, TLS required)
#    server_id 1 on A, 2 on B; slow_ms = the owner's "standby slow" time (default 2000, D-107)
cd /opt/paris && scripts/paris_replica.sh cnf 1 2000 > /etc/mysql/mariadb.conf.d/60-paris.cnf     # on B: cnf 2 2000
```
- **ما تركّبش** ملف `paris_binlog.sh cnf` كمان: إعدادات B4 فيها كل إعدادات B3 (`replica_logic.server_cnf`).
- الإعداد بيقول `read_only = ON`: السيرفر بيقوم "قراءة بس" دايماً، ومحدش يكتب غير بعد `init` / `promote` (القسم 10.4).
- الشهادات لازم تكون موجودة قبل إعادة التشغيل (9.5).

### 9.5 الشهادات الداخلية (TLS بين البرنامج وMariaDB وبين A وB)
على جهاز المبرمج (مش على السيرفر)، مرة واحدة:
```bash
mkdir -m 700 paris-tls && cd /path/to/repo
scripts/paris_replica.sh certs ./paris-tls db1.paris.internal db2.paris.internal
# -> ca.pem, server-cert.pem, server-key.pem, ca-key.pem
```
- انسخ `ca.pem` و`server-cert.pem` و`server-key.pem` على A وB في `/etc/mysql/paris-tls/` (المالك `mysql`، المفتاح `0600`).
- **`ca-key.pem` يتحط offline** (فلاشة عند مايكل) ويتمسح من جهاز المبرمج: مش محتاجينه على السيرفرات (B6.5: مكانه قرار لمايكل والمبرمج).
```bash
install -d -m 750 -o mysql -g mysql /etc/mysql/paris-tls
install -m 644 -o mysql -g mysql ca.pem server-cert.pem /etc/mysql/paris-tls/
install -m 600 -o mysql -g mysql server-key.pem /etc/mysql/paris-tls/
systemctl restart mariadb
mariadb -e "select @@server_id, @@read_only, @@log_bin, @@binlog_format, @@gtid_strict_mode, @@require_secure_transport, @@have_ssl"
# expected on A: 1 1 1 ROW 1 1 YES   (read_only=1 until init)
```

### 9.6 صورة البرنامج (ERPNext 16.60.0 + paris_erp)، بتتبني على كل سيرفر
CI بيركّب `paris_erp` وهو شغّال (`scripts/app_runtime.sh`)، وده بيضيع لو الحاوية اتعملت من جديد. للتشغيل الحقيقي بنبني صورة ثابتة **فوق الصورة الرسمية المثبّتة** (مش طريقة frappe_docker "layered" لأنها بتجيب آخر نسخة من فرع 16 مش 16.60.0 بالظبط):
```bash
mkdir -p /opt/paris-image && cd /opt/paris-image
rm -rf apps && mkdir apps && cp -r /opt/paris/apps/paris_erp apps/
cat > Containerfile <<'EOF'
# syntax=docker/dockerfile:1
FROM frappe/erpnext:v16.60.0
USER frappe
WORKDIR /home/frappe/frappe-bench
COPY --chown=frappe:0 apps/paris_erp /home/frappe/frappe-bench/apps/paris_erp
RUN set -e; \
    if ./env/bin/python -c 'import flit_core' 2>/dev/null; then nb=--no-build-isolation; else nb=; fi; \
    ./env/bin/pip install -q --no-deps $nb -e apps/paris_erp; \
    ./env/bin/python -c 'import paris_erp'; \
    ln -sfn /home/frappe/frappe-bench/apps/paris_erp/paris_erp/public /home/frappe/frappe-bench/assets/paris_erp; \
    chmod -R g=u /home/frappe/frappe-bench/apps/paris_erp
EOF
docker build -t paris-erp:"${REPO_COMMIT:0:12}" -f Containerfile .        # on B this builds the arm64 image natively
docker run --rm --entrypoint bash paris-erp:"${REPO_COMMIT:0:12}" -c \
  'cd /home/frappe/frappe-bench && ls -1 apps && ./env/bin/python -c "import paris_erp" && ls assets/paris_erp/js/paris_stepup.js && uname -m'
```
- اتجرّبت هنا (20 ديسمبر) على amd64: البناء نجح، `apps` = erpnext / frappe / paris_erp، و`assets/paris_erp` بيشاور على ملفات التطبيق. **ما اتجرّبتش على Arm** ولا كموقع كامل.
- الصورة بتحتاج إنترنت وقت البناء (بايثون بيجيب `flit_core` من PyPI).
- **نفس الـ commit على A وB دايماً** (ده شرط القلب).

### 9.7 تشغيل البرنامج + الدومين + HTTPS (Traefik / Let's Encrypt)
```bash
git init -q /opt/frappe_docker && cd /opt/frappe_docker
git remote add origin https://github.com/frappe/frappe_docker
git fetch -q --depth 1 origin "$FD_COMMIT" && git checkout -q FETCH_HEAD

# copy the internal CA into the sites volume later; first the env file
cat > /opt/paris-compose.env <<EOF
ERPNEXT_VERSION=v16.60.0
CUSTOM_IMAGE=paris-erp
CUSTOM_TAG=${REPO_COMMIT:0:12}
PULL_POLICY=never
DB_HOST=db1.paris.internal
DB_PORT=3306
LETSENCRYPT_EMAIL=<owner's e-mail>
SITES_RULE=Host(\`$SITE\`)
FRAPPE_SITE_NAME_HEADER=$SITE
EOF
chmod 600 /opt/paris-compose.env
```
- `PULL_POLICY=never`: ملف frappe_docker بيقول `pull_policy: always` افتراضياً، وده هيفشل مع صورة مبنية محلياً.
- على B: `DB_HOST=db2.paris.internal`.

ملف إضافي بتاعنا (اسم MariaDB الداخلي، و**Arm على B**):
```yaml
# /opt/paris-override.yaml  (A and B)
x-db-host: &dbhost
  extra_hosts:
    - "db1.paris.internal:host-gateway"
    - "db2.paris.internal:host-gateway"     # on A only db1 is used; on B only db2: each resolves to THIS host's MariaDB
services:
  configurator: *dbhost
  backend: *dbhost
  websocket: *dbhost
  queue-short: *dbhost
  queue-long: *dbhost
  scheduler: *dbhost
```
```yaml
# /opt/paris-arm64.yaml  (B ONLY: compose.yaml at the pinned commit forces linux/amd64 on these 7 services)
services:
  configurator: { platform: linux/arm64 }
  backend:      { platform: linux/arm64 }
  frontend:     { platform: linux/arm64 }
  websocket:    { platform: linux/arm64 }
  queue-short:  { platform: linux/arm64 }
  queue-long:   { platform: linux/arm64 }
  scheduler:    { platform: linux/arm64 }
```
ملحوظة: `host-gateway` بيوجّه الاسم لبوابة Docker على **نفس السيرفر**، فعلى A الاسم `db1.paris.internal` جوّه الحاويات = MariaDB بتاعة A، والشهادة بتتحقق بالاسم. (على B، `db2.paris.internal` = MariaDB بتاعة B.)

```bash
cd /opt/frappe_docker
FILES="-f compose.yaml -f overrides/compose.redis.yaml -f overrides/compose.https.yaml -f /opt/paris-override.yaml"
# on B add: -f /opt/paris-arm64.yaml
docker compose --project-name paris --env-file /opt/paris-compose.env $FILES config > /opt/paris-compose.yaml
docker compose --project-name paris -f /opt/paris-compose.yaml up -d
docker compose --project-name paris -f /opt/paris-compose.yaml ps
```
- مافيش `compose.mariadb.yaml`: MariaDB على السيرفر نفسه.
- Traefik بيطلب شهادة Let's Encrypt لـ `$SITE` بطريقة HTTP (الباب 80)، فلازم سجل DNS `erp` يكون بيشاور على A الأول (8.4).
- **على B البرنامج بيتبني ويتجرّب ويتطفي** (`docker compose ... stop`)، وما بيشتغلش غير وقت القلب (القسم 12). شهادة HTTPS على B: يا إما بتتطلب وقت القلب بعد ما DNS يتغيّر (دقيقة أو اتنين من غير قفل)، يا إما ننسخ ملف الشهادات من A (حجم `paris_cert-data`، `acme.json`) مع النسخ الدوري في 9.9.

### 9.8 إنشاء الموقع، وTLS لـ MariaDB، والبريد مقفول
على A، بالترتيب ده (TLS الإجباري بيتفعّل بعد ما الموقع يتعمل، لأن `bench new-site` مع `require_secure_transport` ما اتجرّبش):
```bash
# 0) a database admin login for bench (TLS, only from the Docker networks); password typed here, never stored in the repo
sudo mariadb -e "SET GLOBAL require_secure_transport = OFF"         # temporary, local firewall still blocks the outside
sudo mariadb -e "CREATE USER 'paris_admin'@'172.%' IDENTIFIED BY '<admin password>'; GRANT ALL ON *.* TO 'paris_admin'@'172.%' WITH GRANT OPTION;"
sudo mariadb -e "SET GLOBAL read_only = 0"                          # temporary: init (10.4) makes it permanent with the witness
C="docker compose --project-name paris -f /opt/paris-compose.yaml"
$C exec backend bench new-site "$SITE" --mariadb-user-host-login-scope='%' \
   --db-root-username paris_admin --db-root-password '<admin password>' --admin-password '<Administrator password>' \
   --install-app erpnext --install-app paris_erp --set-default
$C exec backend bench --site "$SITE" set-config -p mute_emails 1      # mail OFF (Frappe honours conf.mute_emails)
$C exec backend bench --site "$SITE" execute frappe.utils.password.get_encryption_key > /dev/null   # create the key once, before workers read it

# 1) the app talks to MariaDB over TLS with the certificate verified (B6.3)
docker cp ca.pem "$($C ps -q backend | head -1)":/home/frappe/frappe-bench/sites/paris-db-ca.pem
$C exec backend bench set-config -g db_ssl_ca /home/frappe/frappe-bench/sites/paris-db-ca.pem
$C exec backend bench set-config -g -p db_ssl_check_hostname true
$C restart backend queue-short queue-long scheduler websocket
sudo mariadb -e "SET GLOBAL require_secure_transport = ON"          # the cnf file already says ON after any restart
curl -fsS "https://$SITE/api/method/ping"                            # {"message":"pong"}
```
- **البريد مقفول** (`mute_emails`): ERPNext مش هيبعت أي إيميل لعملاء/موظفين. تنبيهات المالك (B6) طريقها منفصل (`smtplib`)، ومقفولة افتراضياً، وتتفعّل من شاشة المالك بس.
- **دخول Administrator** من السيرفر نفسه أو عنوان في `admin_login_ips` بس (OD-10): ما تحطّش أي عنوان غير لو محتاج.
- `bench backup` و`bench mariadb` الأصليين مع TLS الإجباري محتاجين ملف إعدادات عميل فيه `ssl-ca` (B6.5: ما اتجرّبش). نسخنا (B1) مش معتمدة عليهم، بس لازم يتجرّبوا في البروفة.

### 9.9 البرنامج الجاهز على B + نسخ ملفات الموقع
اللي في قاعدة البيانات بيوصل B لحظياً (النسخة الحيّة). بس **ملفات الموقع** (المرفقات، `site_config.json` اللي فيه مفتاح التشفير، شهادة HTTPS) على A بس (`docs/PARIS_DATA_PROTECTION.md` القسم 15: "attachments/files ... the application server itself ... a separate decision"). عشان القلب يشتغل، B محتاج نسخة منها:
```bash
# on B, every 5 minutes (cron of root), pulled from A over SSH with a key that can only run rsync read-only
# (A: authorized_keys line: from="<IP_B>",command="rrsync -ro /var/lib/docker/volumes/",no-pty,no-port-forwarding ssh-ed25519 ...)
*/5 * * * * rsync -a --delete -e "ssh -i /root/.ssh/paris_pull" root@db1.paris.internal:paris_sites/_data/ /var/lib/docker/volumes/paris_sites/_data/ >> /var/log/paris_sites_pull.log 2>&1
```
- ده **جديد ومش في المستودع ولا اتجرّب**: لازم يتراجع ويتجرّب في البروفة. نتيجته: مرفقات آخر 5 دقايق ممكن تبقى ناقصة على B بعد القلب (وهي موجودة في نسخ H2 كل دقيقة على المكانين).
- `site_config.json` بيحتوي على أسرار (كلمة سر قاعدة البيانات، مفتاح التشفير): المجلد على B لازم يتقفل زي A بالظبط (root بس)، وقرص Oracle مشفّر افتراضياً (لازم يتراجع).
- **بديل أبسط** (لو مايكل عايز): ما ننسخش، ووقت القلب نرجّع الملفات من نسخة H2 الأخيرة. الأبطأ (دقائق أكتر)، والأداة الحالية بترجّع في **موقع جديد** بس. محتاج شغل.

### 9.10 الحَكَم (Witness) والمفاتيح
على السيرفر اللي هيبقى عليه الحَكَم (A في الاختيار (أ)، W في (ب)):
```bash
install -d -m 700 /var/lib/paris-witness
cd /opt/paris
scripts/paris_replica.sh witness-key /var/lib/paris-witness db1 node
scripts/paris_replica.sh witness-key /var/lib/paris-witness db2 node
scripts/paris_replica.sh witness-key /var/lib/paris-witness op-b operator      # the switch-over tool on B
scripts/paris_replica.sh witness-key /var/lib/paris-witness op-a operator      # the switch-over tool on A (switch-back)
# the OWNER's switch-over code: run on a terminal IN FRONT OF MICHAEL; he scans the QR/URI into his authenticator app; never photographed, never sent
scripts/paris_replica.sh witness-enrol /var/lib/paris-witness
```
- كل مفتاح بيتنسخ لسيرفره بس، بطريقة آمنة (scp)، مرة واحدة: `nodes/db1.key` → A في `/etc/mysql/paris-wit.key` (0600 root)، `nodes/db2.key` → B، `operators/op-b.key` → B في `/etc/paris/op.key` (0600). المفاتيح عمرها ما بتتطبع.
- الخدمة:
```ini
# /etc/systemd/system/paris-witness.service
[Unit]
Description=PARIS witness (split-brain guard)
After=network-online.target
[Service]
ExecStart=/usr/bin/python3 -I /opt/paris/scripts/paris_witness.py serve /var/lib/paris-witness 7070 /opt/paris/apps/paris_erp/paris_erp/replica_logic.py
Restart=always
RestartSec=1
User=root
[Install]
WantedBy=multi-user.target
```
```bash
systemctl daemon-reload && systemctl enable --now paris-witness
```
- مدة القفل بعد 5 أكواد غلط: 10 دقايق افتراضياً (`replica_logic.WITNESS_LOCK_S = 600`)؛ ما تحطّش `PARIS_WITNESS_LOCK_S` ولا `PARIS_LEASE_S` في الخدمة (دول للاختبار بس).

---

## 10. طبقات الحماية B1–B4 على السيرفرات الحقيقية

بنفس التصميم والإعدادات اللي اتبنت واتجرّبت في CI (`docs/PARIS_DATA_PROTECTION.md`)، من غير أي تغيير في الكود.

### 10.1 B1: النسخة الكاملة المشفّرة (D-087)
1. مايكل يعمل مفتاحه **على جهازه هو** (`new_owner_key()`، `docs/features/B1.md`): نص عام + نصيبين (له ولبيشوي على ورق). **المفتاح العام بس** بيدخل البرنامج.
2. من شاشة المالك (بخطوة التحقق): تفعيل النسخ، الساعة، 14 يومي / 8 أسبوعي / 12 شهري، كل 6 ساعات + بعد آخر وردية (D-104).
3. مكان S3 (Backblaze B2، اللي اسمه في البرنامج "المكان 2"، 10.2): مفاتيحه بتتحفظ مشفّرة **من كونسول bench بس** (الدالة بترفض أي طلب من الويب أو من مهمة خلفية)، عشان المفتاح ما يعدّيش على الشبكة ولا يتسجّل في تاريخ أوامر الشِل:
```bash
C="docker compose --project-name paris -f /opt/paris-compose.yaml"
$C exec backend bench --site "$SITE" console
# then, inside the console (typed there, not on the shell command line):
#   paris_erp.backup.set_second_target_secrets("<B2 keyID>", "<B2 applicationKey>")
```
   باقي إعدادات النسخ بتتحفظ من شاشة المالك (BKP-SETTINGS + خطوة التحقق).
4. **الحساب الخاص باختبار الاسترجاع**: B1 محتاج دخول مدير قاعدة البيانات (`paris_backup_drill_db_root_user` / `_password` في إعدادات الموقع، `bench set-config`) عشان يعمل موقع مؤقت ويمسحه.
5. الموافقة على Drive (`paris_backup_drive_approved = 1`) **ما تتحطّش** غير بعد قرار القسم 7.

### 10.2 B2: المكان التاني (D-103)
- `target2_type = S3`، `s3_endpoint` = عنوان B2 أو R2 (لازم يبدأ بـ `https://`)، `s3_bucket`، `s3_region` (B2: الجزء اللي في العنوان زي `eu-central-003`؛ R2: `auto`)، `quota2_gb = 8` (D-103: "أقل من 8 جيجا، تنبيه عند 80%").
- **ملحوظة ترتيب**: في البرنامج "المكان 1" = Local / Google Drive، و"المكان 2" = S3. لو اخترت R2 (القسم 7)، يبقى عندنا مكانين S3 والكود الحالي فيه **مكان S3 واحد بس** (`target2`). يعني: المكان 1 = Local على السيرفر نفسه **مش مكان تاني فعلاً**. **ده محتاج يتعالج في مهمة برمجة صغيرة** (S3 كنوع للمكان 1، أو Drive بـ OAuth) قبل ما نقول "مكانين". (سؤال مفتوح 1.)

### 10.3 B3: دفتر اليومية كل دقيقة + الرجوع لدقيقة (D-104/D-106) + H2 المرفقات
1. MariaDB بالإعدادات (9.4) فيها الدفتر شغّال.
2. حساب قراءة الدفتر (`docs/PARIS_DATA_PROTECTION.md` القسم 7 خطوة 2)، على A:
```sql
CREATE USER 'paris_binlog'@'172.%' IDENTIFIED BY '<pw1>' REQUIRE SSL;
CREATE USER 'paris_binlog'@'<IP_B>' IDENTIFIED BY '<pw1>' REQUIRE SSL;       -- the continuous stream on B
GRANT REPLICATION SLAVE, BINLOG MONITOR, RELOAD ON *.* TO 'paris_binlog'@'172.%', 'paris_binlog'@'<IP_B>';
GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON `<site db name>`.* TO 'paris_binlog'@'172.%';
```
```bash
$C exec backend bench --site "$SITE" set-config paris_binlog_db_user paris_binlog
$C exec backend bench --site "$SITE" set-config paris_binlog_db_password '<pw1>'
$C exec backend bench --site "$SITE" set-config paris_binlog_db_host db1.paris.internal      # the PRIMARY, never the standby (B6, R5-01)
```
3. **النسخة اللحظية للدفتر على B** (D-106 (1)): خدمة systemd على B، بتقرا من A على TLS:
```ini
# /etc/paris/binlog-stream.cnf (0600):  [client] host=db1.paris.internal user=paris_binlog password=<pw1> ssl-ca=/etc/mysql/paris-tls/ca.pem ssl-verify-server-cert
# /etc/systemd/system/paris-binlog-stream.service
[Service]
ExecStart=/opt/paris/scripts/paris_binlog.sh stream /etc/paris/binlog-stream.cnf /var/lib/paris/binlog-stream
Restart=always
```
   الملفات دي **مش مشفّرة** (القسم 1 من مستند الحماية)؛ بتتمسح بعد 48 ساعة. بعد أي قلب، `host` في الملف يتغيّر للرئيسي الجديد.
4. مايكل يفعّل "شحن دفتر اليومية" من شاشة المالك (`binlog_ship_minutes = 1`، `binlog_keep_days = 14`، `files_sync_minutes = 1`). أول نسخة كاملة بتبدأ لوحدها.
5. أول أسبوع: نتابع حجم الدفتر والمرفقات مقابل الـ 8 جيجا (التحذير عند 80%).

### 10.4 B4: النسخة الحيّة + الحَكَم + الكلب الحارس + القلب (D-105/D-106/D-107)
أداة القلب في الوضع الحقيقي على B (وA للرجوع):
```bash
# /etc/paris/replica.env (0600) on B
PARIS_MODE=host
PARIS_CNF_DIR=/etc/paris/nodes          # db1.cnf, db2.cnf: 0600 [client] host/port/user/password/ssl-ca of an admin login on each node
PARIS_WITNESS=<witness host>:7070       # option (a): db1.paris.internal:7070
PARIS_WIT_OP_NAME=op-b
PARIS_WIT_OP_KEY=/etc/paris/op.key
PARIS_SITE=<SITE>
```
```bash
# /etc/paris/nodes/db1.repl_host -> "db1.paris.internal" ; db2.repl_host -> "db2.paris.internal"
set -a; . /etc/paris/replica.env; set +a; cd /opt/paris
scripts/paris_replica.sh status db1 db2
scripts/paris_replica.sh init db1            # witness epoch 1, db1 writable (prints how to start its watchdog in host mode)
scripts/paris_replica.sh clone db1 db2       # consistent dump with GTID over TLS, replication REQUIRE SSL, waits for semi-sync ON
scripts/paris_replica.sh status db1 db2      # db1 read_only=0 semi_enabled=1 ... ; db2 read_only=1 slave_io_running=Yes slave_sql_running=Yes master_ssl_allowed=Yes
```
الكلب الحارس على A وعلى B (B6.2)، نفس الملف في الاتنين مع تغيير اسم السيرفر:
```ini
# /etc/systemd/system/paris-watchdog.service   (db1 on A, db2 on B)
[Unit]
Description=PARIS database watchdog
After=mariadb.service
[Service]
Environment=PARIS_WD_DEFAULTS=/etc/mysql/paris-wd.cnf
ExecStart=/opt/paris/scripts/paris_watchdog.sh db1 <witness host> 7070
Restart=always
RestartSec=1
[Install]
WantedBy=multi-user.target
```
- حساب الكلب الحارس المحلي `paris_wd@localhost` بالصلاحيات اللي في B6.2، وملف `/etc/mysql/paris-wd.cnf` (0600). (في وضع الاختبار الأداة بتعمله `wd_setup`؛ في الوضع الحقيقي يتعمل بإيد المبرمج بنفس الأوامر، ومش بيتسجّل في الدفتر: `SET SESSION sql_log_bin = 0`).
- **القفل الأخير** (الكلب الحارس يوقف MariaDB لو مش قادر يقفل الكتابة): شغّال افتراضياً (`PARIS_WD_STOP_LAST_RESORT=1`). **يفضل ولا يتقفل في الإنتاج = قرار لمايكل** (B6.2، سؤال مفتوح 6).
- إعدادات البرنامج للمراقبة (`paris_replica_host`، `paris_replica_monitor_user/password`: حساب بصلاحيات `SLAVE MONITOR, BINLOG MONITOR, REPLICATION MASTER ADMIN` بس) + `point-app db1 db2` (في الوضع الحقيقي بيطبع الأوامر وبتتنفّذ بـ `$C exec backend bench --site "$SITE" set-config ...` ثم `$C restart backend queue-short queue-long scheduler`).
- مايكل يفعّل "السيرفر الاحتياطي" من شاشة المالك، والسياسة **degrade** (D-107)، و`replica_slow_ms = 2000`.

### 10.5 التنبيهات اللي بتطلع بره (B6 part ALERT)
- **من جوّه البرنامج**: إيميل للمالك (مقفول افتراضياً)، يتفعّل من شاشة المالك بخطوة التحقق (`save_alert_settings`، `save_alert_password`) + تجربة `send_test_email`.
- **المراقب الخارجي على B** (يشتغل حتى لو A مات): `scripts/paris_alert_monitor.py` كل دقيقة من cron، بملف `/etc/paris/alert_monitor.ini` (0600)، بالشكل اللي في `docs/PARIS_DATA_PROTECTION.md` القسم 18 (`site_url = https://<SITE>`، `db_host = db1.paris.internal`، `db_ssl_ca = /etc/mysql/paris-tls/ca.pem`، `witness_host`/`witness_port`). أول مرة `--test-mail`. حساب قاعدة البيانات بتاعه: `GRANT SELECT ON <db>.\`tabPARIS Alert Heartbeat\``.
```
* * * * * python3 -I /opt/paris/scripts/paris_alert_monitor.py /etc/paris/alert_monitor.ini >> /var/log/paris_alert_monitor.log 2>&1
```

---

## 11. التشغيل اليومي (مختصر)
- مايكل: بطاقة النسخ في شاشة المالك (آخر نسخة، آخر اختبار استرجاع، "محمي / غير محمي").
- كل شهر لوحده: اختبار استرجاع B1 واختبار الرجوع لدقيقة B3 (موقع مؤقت بيتمسح)، ونتيجتهم بتوصل المالك.
- تحديثات النظام الأمنية تلقائية (9.1). تحديث ERPNext أو PARIS = صورة جديدة على A وB بنفس الـ commit، وبعد مراجعة، وبموافقة مايكل (مش تلقائي).
- كل شهر: بروفة قلب مخطّطة (D-106، القسم 17 من مستند الحماية) أو على الأقل `status` للسيرفرين.

## 12. البروفة على السيرفرات الحقيقية (قبل أي بيانات حقيقية)

**بيانات وهمية بس** (شركة `TEST PARIS GROUP` من `data/generate.py` و`tests/erpnext_load.py`، بعد تعديل العنوان في نسخة من `tests/erp_api.py` من `http://localhost:8080` لـ `https://<SITE>`). بعد البروفة الموقع الوهمي بيتمسح ويتعمل الموقع الحقيقي من جديد (9.8)، وبعدها اختبار استرجاع B1 واحد على الموقع الحقيقي الفاضي.

**بصمة البيانات** (قبل وبعد كل خطوة)، على الرئيسي الحالي:
```sql
SET SESSION group_concat_max_len = 1073741824;
SELECT 'SI', COUNT(*), SHA2(GROUP_CONCAT(name, '|', docstatus, '|', grand_total ORDER BY name), 256) FROM `tabSales Invoice`
UNION ALL SELECT 'PI', COUNT(*), SHA2(GROUP_CONCAT(name, '|', docstatus, '|', grand_total ORDER BY name), 256) FROM `tabPOS Invoice`
UNION ALL SELECT 'GL', COUNT(*), SUM(debit) - SUM(credit) FROM `tabGL Entry` WHERE is_cancelled = 0
UNION ALL SELECT 'SLE', COUNT(*), SUM(stock_value_difference) FROM `tabStock Ledger Entry` WHERE is_cancelled = 0;
```
وفحص التماسك (نفس الفحص اللي بيتعمل بعد كل استرجاع، `binlog.consistency`):
```bash
$C exec backend bench --site "$SITE" console <<'EOF'
import json, paris_erp.binlog as b
print(json.dumps(b.consistency(frappe.conf.db_name), default=str)[:4000])
EOF
```

| # | الخطوة | إزاي | النجاح يعني |
|---|---|---|---|
| 1 | قياس | `status db1 db2`؛ 20 بيعة من موبايل كاشير؛ نقيس زمن البيعة (المسافة A↔B) | `semi_enabled=1`، كل بيعة على B فوراً (`Gtid_IO_Pos`)، الزمن مقبول |
| 2 | **قتل الرئيسي فجأة** | كاشير بيبيع باستمرار؛ مايكل يعمل **Power off** لـ A من تطبيق Hetzner | البيع يقف (متوقع)؛ الإيميل من المراقب الخارجي يوصل خلال دقيقتين |
| 3 | **القلب** | على B: `promote db2 <كود مايكل>` (الحَكَم (ب): بعد 30 ثانية؛ الحَكَم (أ): `promote db2 <كود> FENCED` **بعد** ما مايكل يتأكد إن A مطفي في لوحة Hetzner)؛ `point-app` على B؛ تشغيل البرنامج على B (`$C up -d`، مع `DB_HOST=db2...`)؛ تغيير سجل `erp` في Cloudflare لـ `IP_B` | الموقع شغّال على B خلال **15 دقيقة**؛ البصمة: **كل بيعة الكاشير شاف عليها "تم" موجودة** ومافيش تكرار؛ فحص التماسك PASS |
| 4 | الشغل على B | بيع، مرتجع، صرف خزنة، استلام بضاعة، طباعة PDF، مرفق صورة، دخول بالبصمة | كله شغّال على Arm |
| 5 | **A يرجع** | تشغيل A (بيقوم "قراءة بس" لوحده)؛ `rebuild db1 db2` | أي عملية على A بس **بتتحفظ في ملف للمراجعة**؛ A بقى نسخة حيّة من B؛ "محمي" تاني |
| 6 | **الرجوع (switch-back)** | `request_switchover` (المالك)؛ `fence db2`؛ `promote db1 <كود> FENCED`؛ `rebuild db2 db1`؛ إطفاء البرنامج على B؛ تشغيله على A؛ DNS لـ `IP_A` | البصمة قبل = بعد: **مافيش بيعة ضاعت ولا اتكررت**؛ B3 كمّل من غير فجوة (`source change`، B6) |
| 7 | **الرجوع لدقيقة** | مايكل يختار دقيقة (مثلاً قبل "غلطة" متعمّدة: مسح فاتورة)؛ `start_restore` من شاشة المالك، أو من السطر: `bench --site $SITE execute paris_erp.binlog.run_restore --kwargs "{'target_ts': <UTC epoch>}"` | **موقع جديد** (اسم عشوائي، مقفول للصيانة، الجدولة واقفة)؛ اللي قبل الدقيقة موجود واللي بعدها لأ؛ فحص التماسك PASS: ميزان المراجعة، المخزون مقابل الدفتر، الفواتير والمستحق، **الخزنة**، الترقيم، **المرفقات** |
| 8 | استرجاع من المكان 2 بس | نفس 7 بـ `slot=2` | نفس النتيجة من B2/R2 |
| 9 | مكان نسخ واقع | قطع مفتاح المكان 2 مؤقتاً | تنبيه "متأخر" بعد 15 دقيقة للمكان ده بس؛ يرجع يلحق لوحده |
| 10 | الاحتياطي واقع (D-107) | إيقاف MariaDB على B | البيع **مكمّل**؛ تنبيه فوري؛ فترة "غير محمي" ظاهرة؛ B3 بيشحن من A عادي؛ لما B يرجع ويلحق، الفترة تتقفل |
| 11 | النت بتاع A واقع للحظات | قطع 3306 بين A وB دقيقة (قاعدة جدار مؤقتة) | نفس 10؛ ومافيش سيرفرين رئيسيين |
| 12 | الحَكَم واقع (لو اختيار (ب)) | إيقاف خدمة الحَكَم | A يقفل الكتابة بعد 20 ثانية (متوقع ومكتوب)؛ يرجع بكود مايكل |
| 13 | استرجاع B1 كامل | `paris_erp.backup.run_drill` + فك النسخة بمفتاح مايكل الحقيقي (النصّين) على جهاز تاني | PASS؛ ونقيس **الوقت الحقيقي** للاسترجاع (RTO) |
| 14 | الأدوات الأصلية مع TLS | `bench backup` و`bench mariadb` على A | شغّالين (أو نكتب ملف العميل `ssl-ca`) |

كل خطوة بتتسجّل: الوقت، الأمر، النتيجة، الدليل (لقطة أو سطر). أي فشل = بنصلّح ونعيد البروفة كلها، **مش** نكمّل.

## 13. جاهز / مش جاهز (قبل أول بيانات حقيقية)

**كلهم لازم "أيوه"**. أي "لأ" = مش جاهز.

- [ ] مايكل وافق كتابةً على التأجير والأسعار بعد مراجعتها تاني (القسم 5)، والحسابات كلها باسمه وعليها تحقق بخطوتين.
- [ ] قرار الحَكَم (4.3) اتاخد، واتجرّب في البروفة.
- [ ] قرار المكان التاني للنسخ (القسم 7 و10.2) اتاخد، **والنسخ فعلاً في مكانين مختلفين** (مش Local على نفس السيرفر).
- [ ] نفس الـ commit من الكود على A وB، ومراجعة مستقلة ليه، والاختبارات كلها خضرا عليه.
- [ ] نفس نسخة MariaDB 11.8.x على A وB؛ `require_secure_transport=ON` على الاتنين؛ التطبيق بيتحقق من الشهادة.
- [ ] من بره: 3306 و7070 مقفولين؛ 22 بمفاتيح بس؛ HTTPS بشهادة سليمة.
- [ ] البروفة (القسم 12) نجحت **كلها** بخطوات 1–14، والنتايج متسجّلة.
- [ ] زمن البيعة بين A وB اتقاس ومقبول؛ زمن القلب اتقاس (الهدف أقل من 15 دقيقة)؛ زمن الاسترجاع الكامل اتقاس.
- [ ] مفتاح النسخ الخاص: نصّين على ورق (مايكل وبيشوي)، **واتجرّب** فك نسخة حقيقية بيهم. مفتاح CA الداخلي offline. كود القلب في تطبيق مايكل، واتجرّب.
- [ ] شاشة المالك بتقول "محمي"، وآخر نسخة كاملة وآخر شحنة دفتر في **المكانين** ناجحين.
- [ ] تنبيه المالك وصل فعلاً (إيميل من المراقب الخارجي ومن البرنامج).
- [ ] سيرفر Oracle مش معرّض للسحب (قرار الترقية، سؤال 4) أو مايكل قابل المخاطرة كتابةً.
- [ ] البريد مقفول (`mute_emails=1`)؛ رسايل الواتساب في الطابور بس (مش بتتبعت).
- [ ] الموقع الوهمي اتمسح، والموقع الحقيقي اتعمل نضيف، واختبار استرجاع B1 عليه نجح.
- [ ] مايكل وافق **بشكل منفصل** على إدخال بيانات حقيقية (D-129 (4)).
- [ ] صلاحيات المبرمج المؤقتة (حسابات، مفاتيح) مكتوبة في قائمة، ومايكل عارف يلغيها إزاي.

## 14. أسئلة مفتوحة لمايكل

1. ~~**المكان التاني للنسخ**~~ **اتقرر (مايكل، 20 ديسمبر 2026 الساعة 1:59 الضهر): Cloudflare R2** بدل جوجل درايف. لسه: مهمة برمجة صغيرة تسمح بمكانين S3 (B2 و R2) بالاختبارات أولاً والمراجعة المستقلة، وفتح حساب Cloudflare وتفعيل R2 (محتاج كارت) بموافقته وقت الاستضافة بس.
2. **الحَكَم** (4.3): (أ) على السيرفر الرئيسي ببلاش (اقتراحي للتجربة) ولا (ب) سيرفر صغير بحوالي 6 يورو في الشهر؟
3. **منطقة Oracle** (مش بتتغيّر): أمستردام (بلد تاني، اقتراحي) ولا فرانكفورت؟
4. **ترقية حساب Oracle لـ Pay As You Go** (كارت مربوط، حد ميزانية دولار) عشان يقلّل خطر سحب السيرفر؟ (التأثير مش مؤكد من الصفحة الرسمية.)
5. **الدومين**: عندك دومين للشركة نستعمله؟ ولا نشتري واحد (حوالي 10 دولار في السنة)؟ والاسم الفرعي `erp` مناسب؟
6. **القفل الأخير للكلب الحارس** (يوقف قاعدة البيانات لو مش قادر يقفل الكتابة): يفضل شغّال (اقتراحي: أيوه، أأمن ضد سيرفرين رئيسيين) ولا يتقفل؟
7. **السيرفر الرئيسي**: CX33 (إنتل/AMD) ولا CAX21 (Arm، أغلى بحوالي 2 يورو في الشهر، بس نفس نوع معالج الاحتياطي)؟
8. **نسخ ملفات الموقع لـ B كل 5 دقايق** (9.9) ولا نعتمد على استرجاع المرفقات من النسخ وقت القلب (أبطأ)؟
9. **إيميل التنبيهات**: نعمل جيميل للشركة مخصوص للتنبيهات؟ ولمين يوصل (انت + بيشوي؟)
10. مين **"المبرمج"** اللي هينفّذ التركيب، وهيدخل بصلاحيات مؤقتة إزاي؟

## 15. اللي ما اتجرّبش (بصراحة)

- **ولا أمر في القسم 9 و10 اتنفّذ على سيرفر حقيقي.** الوضع الحقيقي لأدوات B4/B6 (`PARIS_MODE=host`، خدمات systemd، القفل الأخير، الكتابة عن طريق SSH) ما اتجرّبش في CI أصلاً (B6.5).
- صورة PARIS اتبنت على amd64 بس، مش على Arm، ومش كموقع كامل.
- MariaDB 11.8 من مستودعها الرسمي على Ubuntu Arm: ما اتأكدناش إنه متاح.
- `bench new-site` و`bench backup` مع TLS الإجباري.
- Google Drive الحقيقي (والمشكلة في القسم 7 اتكشفت من المستندات، مش من تجربة).
- B2 الحقيقي (الاختبارات استعملت مكان S3 وهمي)، وسلوك المسح والنسخ المخفية.
- نسخ ملفات الموقع لـ B (9.9) جديد بالكامل.
- الأسعار و"غير متاح حالياً" و"من غير كارت" و"الحساب المرقّى ما بيتسحبش" = لازم يتراجعوا.
- زمن البيعة عبر المسافة الحقيقية، وزمن القلب، وزمن الاسترجاع على حجم بيانات حقيقي (`docs/PARIS_DATA_PROTECTION.md` القسمين 4 و17).
