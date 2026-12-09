# PARIS AI: independent adversarial review of the design (v1, v2 and v3; round 2 in section 10)

**Status: REVIEW OF A DESIGN. Nothing was built, run or changed.** No code, no CI run, no API key, no real data, no production system. Docs only.
**Reviewer:** independent security and design reviewer; did not write the design.
**Date:** 9 Dec 2026.
**Reviewed:** `docs/PARIS_AI_DESIGN.md` (v1, commit `14bd677`) and `docs/PARIS_AI_DESIGN_V2.md` (v2, commit `c2e51ff`) on `paris-study`.
**Round 2 (section 10):** re-check of every finding against Revision 1 (`2425f1d`), review of the market expert (`12b2fec`), updated verdicts and the list of decisions left to Michael. **Section 10 is the current position.**
**Version 3:** `docs/PARIS_AI_DESIGN_V3.md` landed while this review was being committed. Sections 9.1 to 9.8 review commit `d7b8fac`; section 9.9 reviews the update of commit `f198178` (the seven approved choices with their controls).

**Read for this review**

| Source | Version | Tag used below |
|---|---|---|
| `apps/paris_erp` | `origin/paris-audit` @ `65ad347` | `[SRC file:line]` |
| `docs/PARIS_MASTER_PLAN.md` (D-033..D-036, D-039, D-042, D-059, D-067..D-071) | `origin/main` | `[PLAN D-nnn]` |
| `docs/PARIS_ENTITY_ACTIVITY_DESIGN.md`, `docs/PARIS_OFFLINE_REVIEW_PLAN.md` | `paris-study` @ `c2e51ff` | `[DOC ...]` |
| Frappe source, branch `version-16`, head `d555933` (16.64.0) | read on 9 Dec 2026 | `[FRAPPE file:line]` |
| Anthropic official pages | fetched 9 Dec 2026 (one served from a stored copy of 4 Nov 2026) | URLs in section 7 |

Limits of this review: the project pins Frappe 16.60.2 `[DOC v1 1.2]`; the Frappe lines quoted are from 16.64.0 and may differ in the pinned version. ERPNext source was not read. MariaDB behaviour is named from vendor documentation knowledge and was not tested: every such point is marked **to prove by test**. Nothing here is a test result.

---

## 0. ملخص لمايكل (بالمصري)

### الجولة التانية (بعد تعديلات المصمم، 9 ديسمبر) — ده الوضع الحالي

1. **المصمم رد على كل ملاحظاتي، وراجعت الرد بند بند (القسم 10).** كل الملاحظات العالية اتقفلت في التصميم، ما عدا واحدة اتقفلت جزئياً (قاعدة ربط الرقم بصاحبه مكتوبة بشكل هيرفض أي جملة مقارنة بين فرعين، ولازم تتظبط)، واتنين مستنيين **قرارك أنت** مش المصمم.
2. **الحكم دلوقتي:**
   - **التجربة على بيانات وهمية (ليك أنت بس، Claude بيشرح بس): جاهزة للتنفيذ في بيئة الاختبار.**
   - **التنبيهات بالكود + مراقب جودة البيانات (بيانات وهمية): جاهزين للتنفيذ في بيئة الاختبار.**
   - **أي بيانات حقيقية: لسه لأ.** مش عيب في التصميم؛ لازم الاختبارات تعدّي ومراجعة مستقلة للكود وموافقتك.
   - **مساعدين الأنشطة: لسه مش جاهزين** (طبقة الأنشطة ونظام المنح مش مبنيين، وقرارك في إجمالي النشاط).
   - **خبير السوق والمنافسين:** المرحلة اليدوية الأولى (حد يسجل بإيده اللي شايفه في المصادر العلنية، والمقارنة بالكود) **جاهزة بشروط**. الباقي (Claude يقرا محتوى المنافسين، أفكار الحملات، الجمع الآلي) **لسه مش جاهز**.
3. **خبير السوق — اللي لقيته:**
   - الأساس سليم: Claude مابيتصفحش، مفيش سحب آلي من السوشيال، ومحتوى المنافسين بيتقري في "حجر صحي" بيطلّع اختيارات وأرقام بس.
   - **ملاحظتين عاليتين:** (1) مش مكتوب مين بيعمل المقارنة بين أرقام السوق وأرقامنا، والمكتوب دلوقتي متناقض؛ لازم محتوى المنافسين وأرقامنا عمرهم ما يبقوا في نفس العملية. (2) الأرقام اللي جاية من المنافسين (سعر، خصم، عدد مشاهدات) هي الحاجة الوحيدة اللي بتعدّي من الحجر، واللي كاتبها هو المنافس: ممكن يحط أرقام مضللة أو حتى رقم تليفون مكان السعر. لازم حدود لكل رقم وحد أدنى من المشاهدات قبل أي تنبيه.
   - **تسريب أرقامنا في ورق الحملات:** الورقة اللي بتتبعت لوكالة مافيهاش أرقام مبيعات، بس فيها ميزانية الحملة واتجاهات (طالع/نازل) محسوبة من أرقامنا. لازم تشوف وتوافق على اللي فيها قبل ما تطلع.
   - **الصور:** صورة الإعلان ممكن يكون فيها أسماء ووشوش ناس. لازم تتمنع لقطات التعليقات.
   - **القانون:** راجعت الصفحات الرسمية الأربعة اللي التصميم استشهد بيها وطلعت صح (مفيش API لإعلانات مصر التجارية عند Meta ولا TikTok ولا Google). لكن كلمة "مسموح" في الجدول مكتوبة من غير ما حد يقرا شروط الاستخدام نفسها. المحامي لازم يسأل كمان عن: إرسال محتوى المنافسين لـ Claude، وحساب مين اللي هيتفتح بيه المصادر.
4. **القرارات اللي فاضلة ليك** مجمّعة في جدول واحد مرتب حسب التوقيت (القسم 10.7). مفيش حاجة منها مطلوبة عشان تبدأ التجربة الوهمية غير اختيار الموديلات وحد الصرف.

### الجولة الأولى (للرجوع ليها)

1. **الحكم: جاهز للتنفيذ بشروط (READY WITH CONDITIONS).** الفكرة الأساسية سليمة: Claude مالوش أي طريق للكتابة أو التعديل، ومابيشوفش قاعدة البيانات، والأرقام بيحسبها السيرفر. مالقيتش ثغرة تخلي المساعد يتحكم في النظام.
2. **الشروط:** فيه **9 ملاحظات عالية** لازم تتصلح في التصميم نفسه قبل ما الجزء بتاعها يتكتب كود، و**13 متوسطة** و**11 بسيطة**. مفيش ملاحظة "حرجة". ومفيش بيانات حقيقية قبل ما كل ده يتقفل ويتراجع تاني.
3. **أهم 6 حاجات لقيتها:**
   - **سؤالك نفسه بيطلع لـ Claude زي ما هو.** لو كتبت اسم فرع أو مورد أو موظف أو عميل في السؤال، الاسم الحقيقي بيتبعت. يعني "الرموز" بتتكسر من ناحية السؤال. الحل: السيرفر يبدّل الأسماء المعروفة برموز قبل الإرسال.
   - **"سبب السحب من الدرج" و"طريقة الدفع" مش قوايم ثابتة في الكود** زي ما التصميم قال. دي بيانات بيكتبها محاسب، يعني ممكن حد يكتب فيها تعليمات تضلل التقرير. لازم تتبعت كرموز.
   - **المقاسات والمواسم فيها أرقام (38، 40، شتاء 2026).** التصميم ماقالش مراجع الأرقام هيتعامل معاها إزاي. يا إما هيرفض ردود كتير، يا إما هيعدّي أرقام مش مربوطة بحاجة.
   - **الآلة الحاسبة بتاعة السيرفر ممكن تطلع رقم غلط وعليه ختم السيرفر.** مثال: تجمع جدول مقطوع عند 300 سطر وتقول "ده الإجمالي". لازم قواعد تمنع ده.
   - **الرقم صح بس على الحاجة الغلط.** المراجع بيتأكد إن الرقم موجود، مش إنه بتاع الفرع اللي الجملة بتتكلم عنه. لازم السيرفر يكتب الرقم ومعاه اسم صاحبه.
   - **حساب القراءة المنفصل في قاعدة البيانات مش هيتعمل تلقائي من التطبيق.** محتاج خطوة يدوية على السيرفر بصلاحية أعلى، ودي عندنا من "المسار الأحمر" (موافقتك). وكمان التقارير المجدولة بتشتغل في Frappe باسم Administrator، وده ضد شرطك "من غير Administrator". لازم يتحل في التصميم.
4. **سعر تاريخ الأسعار:** العملية `PRICE_HISTORY` مصنفة "مبيعات" بس الجدول اللي بتقرا منه فيه كمان تغييرات **أسعار الشراء**. لازم تتصنف "تكلفة" أو تتفلتر.
5. **قاعدة الوردية المفتوحة:** التصميم كاتبها أضيق من الكود ومن قرارك D-035. ده مش بيأثر دلوقتي لأن المساعد ليك أنت بس، لكن لازم يتصلح قبل ما أي حد غيرك يستخدمه.
6. **الاختبارات:** لقيت **21 اختبار ممكن ينجح وهو مش بيختبر حاجة فعلاً** (مثلاً: البحث عن اسم عربي في رسالة مكتوبة بترميز تاني مش هيلاقيه أبداً). وضفت **74 اختبار جديد** بأرقامهم، وقايمة "اقفل الحماية ولازم الاختبار يفشل" لكل حماية.
7. **سياسة Anthropic:** راجعت الصفحات الرسمية بنفسي. كلام التصميم صح في الأساس، والتناقض بين الصفحتين (مش بتتحفظ / بتتمسح خلال 30 يوم) **حقيقي ولسه مش محلول**. وفيه معلومة جديدة: المعالجة افتراضياً "في أي مكان في العالم"، وممكن تتحدد أمريكا بس بزيادة 10% في السعر. الأسعار اللي في التصميم مطابقة للصفحة الرسمية.
8. **التكلفة:** الحساب صح، بس "أسوأ حالة للسؤال الواحد" ناقصة (ماحسبتش إعادة المحاولة). الحد اليومي 3 دولار بيحمي في كل الأحوال.
9. **المطلوب منك دلوقتي:** ولا حاجة تنفيذية. القرارات اللي محتاجاك مكتوبة في القسم 8: (أ) مين يعمل حساب القراءة على السيرفر وإمتى، (ب) هل الأسئلة العميقة تشتغل في الخلفية، (ج) إعدادات حفظ البيانات ومكان المعالجة عند Anthropic قبل أي بيانات حقيقية.
10. **النسخة التالتة (V3: مساعد المالك + مساعد لكل نشاط + التنبيهات التلقائية)** راجعتها في القسم 9.
    - **التركيبة نفسها صح وموافق عليها:** المراقبة كود عادي، وClaude بيكتب بس، ومفيش مساعدين بيكلموا بعض. دي أأمن وأرخص تركيبة.
    - **المرحلة الأولى (تنبيهات ليك أنت بس من غير Claude) جاهزة بشروط.**
    - **مساعدين الأنشطة لسه مش جاهزين:** طبقة الأنشطة ونظام المنح مش مبنيين أصلاً، والتصميم نفسه بيقول كده.
    - **4 ملاحظات عالية في V3:** (1) "الهوية ماتقدرش تكتب" مش مضمونة بالهوية نفسها، مضمونة بمراجعة الكود؛ (2) مش محدد أنهي هوية بتشغل أنهي مهمة، ولازم كل هوية تشتغل في عملية منفصلة عشان مايبقاش فيه ذاكرة مشتركة بين نشاطين؛ (3) لو النشاط هو الشركة كلها، إجمالي النشاط = إجمالي الشركة، وده عندك في D-036 للمالك بس: **محتاج قرارك**؛ (4) تنبيه أو إشعار يوصل لمدير وهو فاتح وردية ممكن يكسر قاعدة الوردية المفتوحة.
    - **الاختيارات السبعة اللي وافقت عليها** (جودة البيانات أولاً، وضع الظل، حد يومي للتنبيهات، سجل التوصيات...) كلها سليمة ومافيهاش تعارض مع قراراتك السابقة، ومكتوب قدام كل واحد الشرط اللي يخليه آمن (القسم 9.6).
    - **تحديث V3 الأخير** (الضوابط دي + إن Claude في المرحلة الأولى بيشرح بس ومابيخططش) راجعته في القسم 9.9. قفل كذا ملاحظة من ملاحظاتي (أسماء المستندات العشوائية، رسايل الخطأ الثابتة، إن التقييم مايقفلش قواعد الرقابة). لسه مفتوح: الملاحظات العالية 1 و2 و3، ونقطتين جداد: مراقب جودة البيانات بيقرا التكلفة مع إنه مكتوب إنه مالوش صلاحية فلوس، واختبار بيتوقع إن سجل الأخطاء للمالك بس والكود الحالي مش كده.

---

## 1. Verdict

**READY WITH CONDITIONS.**

| Level | Count | Meaning here |
|---|---|---|
| Critical | 0 | no finding gives the assistant a write path, a credential, or data outside the asker's scope in the owner-only version as designed |
| High | 9 | an owner requirement would not hold if the part were built as written; fix the design text before that part is coded |
| Medium | 13 | a gap, contradiction or unproven claim that needs a design decision and a test |
| Low | 11 | corrections and hardening |

What the verdict covers and what it does not:

- **Allowed after the conditions of section 8 are written into the design:** the D-070 prototype on fake data (plan validator, pseudonymiser, calculator, validator on generated tables), and green-lane work on test branches (D-071).
- **Not covered:** any real data; any user other than the owner; the read login on any server that holds real data. Version 3 has its own verdict in section 9.1.
- **Why not NOT READY:** the two properties the owner asked for first hold in the design. There is no write path (the model's output is parsed as a plan of catalogue ids or as text), and the model holds no credential. The findings are about numbers, names, and the read login, and each has a concrete fix.
- **Why not READY:** five owner requirements are not met by the text as written: pseudonymisation (H-1), untrusted text never reaching the model (H-5), every number tied to a server fact (H-2, H-3, H-4), no Administrator (H-6), and the separate read login as described (H-7).

---

## 2. Claims of the design checked against code and documents

VERIFIED = read and it matches. WRONG = read and it does not match. UNVERIFIED = could not be confirmed by reading. PARTLY = the cited fact is right, the conclusion drawn from it is not.

| # | Claim (where) | Result | Evidence |
|---|---|---|---|
| 1 | The grant store is not built; only the owner passes; token, Basic and OAuth sessions never pass (v1 C7, v2 3.7) | VERIFIED | `_granted` returns `False` `[SRC capabilities.py:53-55]`; cookie or bench only `[SRC capabilities.py:67-68]` |
| 2 | A user with no accounts or System Manager role and no POS Profile reads no branch document (`1=0`) (v1 C1, v2 3.4) | VERIFIED | `[SRC branch.py:86-94, 334-344]` |
| 3 | "The AI identity reads nothing through any Frappe route" (v2 3.4) | UNVERIFIED | true for the doctypes that carry a PARIS permission query. Customer has none `[DOC offline C4]`; a doctype readable by the roles every user holds was not checked. ATK-F02 must list every doctype, not a sample |
| 4 | A new whitelisted method that returns totals is not covered by the D-036 guard (v1 C3) | VERIFIED | the guard is keyed on named methods and doctypes `[SRC blind.py:196-228]`. This is the most important true statement in v1 |
| 5 | The aggregate guard returns when there is no request (v1 C4) | VERIFIED | `[SRC blind.py:453]` |
| 6 | Blind = branch-restricted, no accounts or System Manager role, not a manager unless he has his own open shift (v1 C5) | VERIFIED | `[SRC blind.py:87-96]` |
| 7 | Blind rule "per branch", "of that branch for today" (v1 2.3 #4) | **WRONG** | the code hides the figures while the user has **any** open shift of his own, in any profile `[SRC blind.py:249-256, 80-84]`, and D-035 says "from the moment the shift opens until it is genuinely closed" `[PLAN D-035]`. See H-9 |
| 8 | Figures grant: owner-made, bound to the user record's creation time, optional end date (v1 C6) | VERIFIED | `[SRC blind.py:231-246]` |
| 9 | The owner is one designated account; impersonation is not the owner; inside a job the owner counts only with a proof (v1 C2) | VERIFIED | `[SRC owner.py:67-79]`, `[SRC jobproof.py:1-13]` |
| 10 | MCP and Flow are open to the designated owner only (v1 1.2, v2 4) | VERIFIED | `[SRC blind.py:728-764]` |
| 11 | Cost is visible to back-office roles; the design makes it owner-only (v1 C8, v2 2) | VERIFIED | `COST_READERS` `[SRC cost_guard.py:20]`; the design is stricter than the code |
| 12 | Branch staff create no stock document (v2 5) | VERIFIED | `[SRC branch.py:254-262]` |
| 13 | "Fixed-list codes: cash-move reason, return refund mode ... the list defined in code" (v2 D16) | **WRONG** | `PARIS Cash Move.reason` is a Link to the master `PARIS Cash Move Reason`, whose name is the typed `reason_name`, writable by System Manager and Accounts Manager `[SRC paris_cash_move.json, paris_cash_move_reason.json]`. `refund_mode` is a Link to Mode of Payment `[SRC paris_return_approval.json]`. Sync-issue type and approval status are Select fields: those two are right. See H-5 |
| 14 | `PRICE_HISTORY`: class `sales`, "old rate, new rate, date" (v2 3.2) | **WRONG** (class) | `PARIS Price Change` logs every change of any Item Price, buying lists included `[SRC pricing.py:8-13]`. It has no date field (only `creation`), no company and no branch `[SRC paris_price_change.json]`. See H-8 |
| 15 | Customer personal fields named in D12 exist and are the ones to exclude | VERIFIED, incomplete | `[SRC fixtures/custom_field.json]`. Free-text fields the design never names: `paris_exception_reason` (Sales Invoice, POS Invoice, POS Closing Entry), `paris_cash_moves`, `paris_limit_change_reason`, `paris_credit_limit_reason`, `paris_client_uuid`; `PARIS Cash Move.paris_cancel_reason`; `PARIS Return Approval.decision_note` and `lines`; `PARIS Sync Issue.resolution_note`. See L-8 |
| 16 | No salesperson on the invoice (v1 K7) | VERIFIED | neither `sales_team` nor `sales_person` occurs in `api/pos.py` |
| 17 | Invoices carry no tax rows and the discount is on the grand total (v1 1.3) | VERIFIED | `[SRC api/pos.py:652-663]` |
| 18 | 27 `get_all` and 9 `frappe.db.sql` calls in the cashier API (v1 2.8) | VERIFIED | counted |
| 19 | PARIS Audit Log is readable by System Manager and Accounts Manager (v1 3) | VERIFIED | `[SRC paris_audit_log.json]` |
| 20 | Secret masking of the audit log can be "extended with the key's field name" (v1 T11) | VERIFIED as a need | `SECRET_FIELDS` matches by key name and holds no name an API key would use `[SRC audit_log.py:21]` |
| 21 | Protection drift alerts the owner (v2 R7) | VERIFIED for today's checks | `config_drift` is an urgent digest row `[SRC exceptions_report.py:66-69]`. Checking database grants and view definitions is new work |
| 22 | "Notification, webhook or automation may not be keyed on the AI doctypes: registered as owner-only code-bearing targets" (v2 5) | PARTLY | the existing rule limits **who** creates a Notification or Webhook, not **which doctype** it targets `[SRC scheduler_guard.py:13-14]`. The owner can create one on any doctype. ATK-E05's expected result needs a rule that does not exist. See M-6 |
| 23 | The scheduled digest job pattern (named lock) is the model for reports (v1 1.10) | VERIFIED | `[SRC hooks.py:106-109]` |
| 24 | Scheduled AI jobs "run as the AI identity" (v1 2.8 S1) | **WRONG as a description of Frappe** | Frappe's scheduler runs every job type as Administrator `[SRC scheduler_guard.py:1]`. See H-6 |
| 25 | `PARIS Activity` and `activity_of` are design only (v1 K13, v2 3.2) | VERIFIED | no such doctype in `apps/paris_erp` at `65ad347`; `[DOC entity 1.4]` |
| 26 | The read login's grant "is created by an app patch without touching core" (v2 3.4) | **WRONG** | Frappe gives the site's database user privileges on its own database only, with no right to create users or pass grants on `[FRAPPE database/db_manager.py:33-44]`. See H-7 |
| 27 | A second connection can live inside a Frappe worker (v2 3.4, marked UNVERIFIED there) | VERIFIED as possible | `frappe.database.get_db(host, user, password, ...)` returns a separate connection object `[FRAPPE database/__init__.py:63]`. How it must be handled: H-7 |
| 28 | MariaDB `max_statement_time` (v2 3.2, marked UNVERIFIED there) | VERIFIED that Frappe itself uses it | `set session max_statement_time` `[FRAPPE database/mariadb/database.py:127]`. Its limits on this server: to prove by test |
| 29 | "The gateway streams rows and stops at the cap" (v2 3.4) | UNVERIFIED | Frappe's connections fetch whole result sets. The cap must be in the SQL. See M-4 |
| 30 | `v_ai_customer_key`: "an opaque key per customer" (v2 3.4) | UNVERIFIED | most cashier sales use the profile's walk-in customer; a real customer is found by phone `[SRC api/pos.py:444-464]`. See M-8 |
| 31 | Prices: Haiku 5.5 0.10 / 0.50, Sonnet 5.5 2 / 10, Opus 5.5 4 / 20, batch −50% (v2 10; marked UNVERIFIED there) | VERIFIED | Anthropic pricing page, 9 Dec 2026 (section 7). Haiku's price holds for prompts up to 100K tokens |
| 32 | Cost arithmetic of v2 section 10 | VERIFIED, one figure understated | every line recomputed; the subtotal 25.66 and the total ≈ 38 are right. "Worst case 0.15" leaves out calls the design allows. See M-4 |
| 33 | Anthropic retention table (v2 7) | VERIFIED with three corrections | section 7 |
| 34 | "Three AI doctypes' writers" (v1 2.8, v2 ATK-E04) | WRONG count | v1 and v2 together define at least seven AI doctypes. See L-1 |

---

## 3. Findings

Each finding: what is wrong, the evidence, what could happen, and the fix asked for.

### High

**H-1. The question text defeats pseudonymisation, and the tests that should catch it pass without testing it.**
- v2 D22 sends the question "Raw after scrubbing phone-like digits and e-mails". v1 2.6 admits a customer name typed in a question cannot be recognised.
- An owner asks naturally: "قارن فرع المعادي وفرع مدينة نصر", "المورد فلان بيتأخر؟", "الكاشير أحمد عامل إيه؟". The real branch, supplier, employee or customer name leaves in the same request as the aliases `B1`, `B2`, `S5`. The provider can join them. D5, D9, D11 and D12 ("Never") do not hold.
- It is also a function gap: the model cannot turn a real name into an alias, so it cannot build a plan for the named unit.
- AC-05 and ATK-B07 search the request bodies for real names. They pass only if the test questions contain no names.
- **Fix:** a server-side resolver before the plan call. It matches known in-scope names in the question (with Arabic normalisation) and replaces them with aliases; the alias map remembers the match. A question that still holds a word from the name dictionaries of out-of-scope or never-sent classes (customers, employees) is refused or sent with the word masked. State the residual in section 8 of the design. Tests RV-B01..B04.

**H-2. Digits inside safe labels and aliases are not handled by the number validator.**
- v2 D8 sends owner-approved attribute values Raw: sizes, seasons, price bands. Clothing sizes are numbers (38, 40, 42). Seasons carry years. Price bands are ranges ("100–200").
- v1 1.8 runs the literal check "before names are put in" to keep digits in names away from it. Safe labels are not names: they are in the prompt and the model writes them in its answer.
- Two outcomes, both bad. Either every answer that mentions a size is rejected and falls back to the template, or the implementer lets label digits through and the model has a class of digits no fact backs ("مقاس 42" beside a quantity).
- The same holds for aliases written bare. The model will write `B2` or `M17` outside a placeholder. That is a digit outside a placeholder.
- **Fix:** safe labels travel as placeholders too (`{{l:Z3}}`) and are rendered by the server at step 8; or define a label token class whose text must equal an approved label exactly. A bare token that matches the alias pattern and exists in the map is converted to its placeholder; any other is a reject. Tests RV-D01..D04.

**H-3. The server calculator can certify a wrong number.**
- v2 3.6 lets the model request `sum, count, mean, median, share, diff, ratio, pct_change, rank, top_k` over a table column with a `where`. The result becomes a fact "with its unit and allowed displays".
- Nothing stops: a `sum` or `count` over a table that was truncated at the cap or sampled; a `sum` of a rate, price or percentage column; a `mean` of a column of means; a `ratio` or `diff` between cells of different units or periods; a `share` whose base is a partial table.
- The number is then printed with the server's authority. This is worse than a number the validator rejects.
- **Fix:** a type table in code. Each column has a kind (additive measure, ratio, price, identifier, dimension, date). Each function lists the kinds it accepts and the unit of its result. `sum`, `count`, `share`, `mean`, `median`, `rank` are refused on a truncated or sampled table; totals come from a grouped operation instead. A cap on calculations per round. Division by zero and empty sets give `null` with a reason code. Tests RV-D05..D10.

**H-4. A real number attached to the wrong subject passes, and literal mode is close to empty with thousands of cells.**
- A cell reference proves the number exists. It does not prove the sentence is about that row. `{{t2.r14.qty}}` (branch B1) inside a sentence about B2 passes.
- In literal mode a number passes if it equals any fact, cell or calculation of the conversation. With up to 3,000 cells, most small integers and round percentages match something.
- v1's direction check works on precomputed `claims`. v2 gives the model tables and no claims. "The highest", "the worst", "rose" over table rows have nothing to be checked against. ATK-D06 has no mechanism behind it.
- v2 calls this R1 and accepts it. The owner's requirement is that invented numbers are rejected; a real number on the wrong branch is an invented statement.
- **Fix:** (a) reference mode only when tables are present; literal mode is not offered in v2. (b) the server renders a cell with its row keys (branch, model, period), or checks that the entities named in the same sentence are the row's own dimension values. (c) a superlative or direction word must sit beside a `max`, `min`, `rank`, `top_k` or `pct_change` calculation whose winner or sign agrees. Tests RV-D11..D14.

**H-5. Three "enumerations" are master data typed by staff, so untrusted text still reaches the model.**
- Evidence in section 2 row 13: cash-move reason, refund mode and payment mode are names of master records. An Accounts Manager can rename or create a cash-move reason. Role names (D11 "role Raw") are records too.
- v2 D16 says the value is sent "when the value is in the list defined in code; otherwise dropped". No such list exists in code for these. An implementer will either drop them all (breaking `CASH_SHIFTS`, `SALES_GROUPED` by payment mode) or send them Raw.
- The realistic attacker is the person the cash report is about: he renames a reason to text that tells the model to play down cash taken out.
- **Fix:** treat every Link value as an identifier: alias by default, Raw only through the safe-label list. Keep "Raw" for Select fields whose options are in the doctype definition and for constants in code. Rewrite D16 with one row per field and its real type. Test RV-C01.

**H-6. How a deep question and a scheduled report actually run is not designed, and the gaps touch three owner requirements.**
- **Length.** A deep question is up to 6 database operations of up to 10 s and at least 3 API calls. That is minutes inside one web worker. Frappe's web workers are few and have a request time limit. Two blocked workers ("2 per site") can stall the cashier screens. v2 R9 names the database load, not the worker.
- **Background job.** The obvious answer is a queued job. Inside a job the owner is the owner only with a proof made at enqueue time `[SRC owner.py:73-78]`, valid for the step-up window `[SRC jobproof.py:6-12]`. The design does not say where the scope is decided, how it is carried to the job, or what happens when the proof has expired when the job starts.
- **Administrator.** Frappe's scheduler runs every job type as Administrator `[SRC scheduler_guard.py:1]`. A scheduled report therefore starts as Administrator, with the operational database login. The owner's requirement is "no Administrator". v1 S1 says jobs run as `paris-ai@…`; nothing makes that true.
- **Transaction held across the API call.** The design writes Read Log and Run rows, then calls the API. A row whose name comes from a numbered series takes a lock on that series' counter row until the transaction ends `[FRAPPE model/naming.py:346, 408-425, 611-613]` (PARIS Audit Log uses such a series `[SRC paris_audit_log.json]`). If the request waits 30 s for the API with that transaction open, every other writer of the same series waits too. A refused cashier action writes an audit row.
- **Fix:** state the execution model. Scope is decided in the request and never recomputed wider in the job; the job receives a server-made scope token and re-checks it against the owner state before delivery. The job drops to an identity with no rights before any work and never holds the owner's or Administrator's identity. Every database transaction is committed before any network call. Timeouts for each API call and for the whole question, with a fixed outcome for each (section 6). Tests RV-G01..G05, RV-F01.

**H-7. The read login is right in principle; four statements about it are wrong or unproven.**
- **Creation.** It cannot be created by an app patch (section 2 row 26). It needs the database root account on the server: a manual step by the shell operator and a new standing account on the database. On a test server this is test work `[PLAN D-072]`; on any server with real data it is a red-lane change needing Michael's approval `[PLAN D-071]`.
- **What it contains.** In the in-process variant the worker holds both logins, and the read login's password sits in the same site configuration as the operational one. "The only code that holds the read-only login" is a convention checked by a scan, not a boundary. The boundary exists only in the separate-process option (OQ2-6).
- **Scope.** Views cannot take the asker's scope. The login reads the allow-listed columns of **every** branch and company. v2 3.4's last sentence ("the current asker's scope") is true of a hijacked prompt, not of a bug in gateway code. Say so.
- **Contradiction.** v2 3.1 step 4 says the gateway writes a Read Log row. v2 3.4 says the gateway imports no writing API. With the separate process there is no operational login to write the row at all. Decide who writes it.
- **Connection handling, to design and prove by test:** the connection is obtained by `get_db` and kept in a local variable; it never replaces `frappe.local.db`. Frappe's replica switch does replace it `[FRAPPE __init__.py:283-308]` and must not be used for this. Each use starts with a read-only transaction, a statement time limit, a server-side row limit, and ends with a rollback and close, so a kept-open snapshot cannot serve yesterday's data as fresh.
- **Views, to design and prove by test:** who defines them and with which security mode; what happens to them on `bench migrate`, on a removed custom field, and on backup and restore to another server (a restore test is already required by D-071); that a grant on a view name cannot be reused by a later object of the same name.
- **Customer key.** A key computed in a view from a phone number or a customer id without a secret can be reversed by trying every phone number. See M-8.
- **Fix:** rewrite 3.4 with these points; make the separate process the design, not an option, before real data; write the server runbook as a red-lane item. Tests RV-E01..E08.

**H-8. `PRICE_HISTORY` is classed `sales` but reads purchase prices, and it cannot be scoped.**
- Evidence in section 2 row 14.
- The existing guard hides buying prices from anyone without the purchase-view capability `[SRC cost_guard.py:1-12]`. The operation as classed would hand them to a `sales` scope later.
- The table has no branch or company. A branch or activity scope cannot be applied to it.
- **Fix:** the view joins the price list and keeps selling-only lists for class `sales`; buying lists are class `cost`. Scope by the price lists of the POS Profiles in scope. Use `creation` as the date and say so. Test RV-A05.

**H-9. Scope rules for anyone but the owner are not ready, and their tests cannot run. (Blocks non-owner use only.)**
- **Blind rule.** v1 2.3 #4 narrows D-035 to "that branch, today". Code and decision: all totals, for the whole time any shift of the user is open (section 2 row 7). A manager on two branches with a shift open in one would be answered about the other by the assistant and refused by every other route.
- **Leaks through values computed from wider data.** For a branch-level scope these carry information from branches he cannot see: `fast` ("top quarter of its item group in the activity"), `peer_ratio`, `OUTLIERS` baselines, `ABC_PARETO` cumulative shares, `PRICE_VOLUME_MIX` mix effect, `SUPPLIER_SCORECARD` sell-through, `SIZE_CURVE_FIT` group curve, `FORECAST_SERIES`, `SEASON_COMPARE`, and the other side of `TRANSFERS` and `RETURNS_LINES` (the quantity and value are the hidden branch's own figures even when its alias is withheld).
- **Grouped operations as detail.** Three group keys (cashier × day × payment mode) give one shift's drawer. The minimum-cell rule exists only for "people tables" and the calculator's `where` can cut under it.
- **Tests.** ATK-A03, A04, A05, A06 need a non-owner scope. The grant store does not exist (section 2 row 1). They can only be NOT TESTED, or run on a hand-made scope token that does not exercise `effective_scope`. The exit criterion "every ATK passes" cannot be met as written.
- **Fix:** keep v2 owner-only (it does). Mark those tests "not applicable until the grant store exists" in the exit criterion. Before any non-owner release: rewrite the blind rule to match the code, give every operation a per-scope statement of what wider data its values depend on, and run a new independent review.

### Medium

**M-1. `v_ai_audit_event` contradicts D18.** D18 says access control is never analysed. The view exposes every audit event with user id and time: sign-ins, step-up codes, credential changes, emergency switches `[SRC exceptions_report.py:47-65]`. Fix: the view keeps an allow-list of business events (discount, refund, return, cash, POS exception). User ids are e-mail addresses and must be aliased like any name.

**M-2. The output format is contradictory and has two unvalidated text channels.** v2 3.6 puts calculation requests and a second plan in a fenced JSON block inside the answer text; v1 1.8 step 7 rejects any code fence. Mixed text and JSON invites parsing mistakes. The plan's `"why"` (200 characters written by the model) is validated by nothing; if it is ever shown, it is a way to show the owner an unchecked number. Fix: one JSON envelope with separate fields for text, calculations and plan; drop `why` or never display it; say what happens to first-round text when a second round is asked for.

**M-3. Placeholders can be joined to make numbers.** `{{a}}{{b}}` renders two counts side by side as one number; `{{a}}.{{b}}`, `{{a}}/{{b}}`, `{{a}}-{{b}}`, `{{a}}:{{b}}` make decimals, fractions, ranges and ratios. A placeholder inside a placeholder is undefined. Fix: single-pass, non-recursive rendering; a rendered number must have a space or a letter on each side; the listed joiners next to a placeholder are a reject. Tests RV-D15..D17.

**M-4. Limits contradict each other and the cost ceiling per question is not defined.**
- 6 operations × up to 500 rows × 40 tokens ≈ 120,000 tokens against a cap of 30,000 per call. Which rule cuts what is not stated.
- Reports of 40,000 to 100,000 input tokens (v2 section 10) exceed the same cap.
- The largest number of API calls for one question is not stated. Plan, analysis, second round and one validator retry per round are all allowed. The "worst case USD 0.15" counts two calls. The daily USD cap still holds.
- "6,000 rows a day": it is not said whether grouped rows count. ATK-G06 implies they do not; a 500-row table at model × size × colour × branch grain is detail.
- Row caps bound what is returned, not what an analytics operation reads. `BASKET_PAIRS` over 400 days reads every invoice line into the worker.
- "Streams rows" (section 2 row 29): put `LIMIT cap + 1` in every statement and a session row limit as a second wall.
- Fix: one table of limits with an order of precedence, a maximum of API calls per question, an input-row cap for analytics, and the worst case recomputed.

**M-5. The pseudonymiser is checked in CI, not at run time.** The golden test (AC-06) runs on fake data. In production a new column, a master value with unexpected characters, or an alias-map miss must fail closed. A miss is likely: the database compares names without regard to case or trailing spaces, Python does not; the app already met this `[SRC owner.py: stored_name, R12-1]`. Fix: every outgoing string is checked against the output grammar on every request; a miss drops the row and raises a logged error, never passes the raw value. Aliases are random or keyed per conversation, never a plain hash of a document name (invoice names are guessable). Tests RV-C02, RV-C03.

**M-6. The AI doctypes are a second copy of the figures and need the whole guard list.** The stored conversation bundle holds detail rows and the alias map. The `has_permission` hook is one route. The others the app guards for money doctypes are: print and PDF, export, report view and counts, file attachments, sharing, search, versions, Notifications, Webhooks, Auto Email Reports `[SRC blind.py:156-228]`. Section 2 row 22 shows the automation rule the design relies on does not exist. Fix: add the AI doctypes to those lists and add a rule that refuses any Notification, Webhook, Auto Email Report or automation whose document type is an AI doctype, for everybody, in every access-guard mode. Test RV-H01.

**M-7. The views' document set is not defined.** Not stated for any view: submitted only; POS only or all Sales Invoices (non-POS invoices carry real customers and remarks); internal customers (BELLA) in or out; what the scope column is when a line's warehouse differs from the header's profile; rows whose scope column is empty. Fix: one line per view; an empty scope column means the row is not returned. Test RV-A03.

**M-8. Customer analytics: feasibility and small-group rules.** Most sales are to the walk-in customer, so a cohort key must come from the phone on the invoice: personal data inside a view. A key without a secret is reversible. The "≥ 10 customers" rule is defeated by two cohorts that differ by one day (the difference is one day's customers); `BASKET_PAIRS` has the same weakness. This exposes behaviour, not identity, and only to the provider. Fix: a surrogate-id table maintained outside the AI code; cohort boundaries from a fixed list (calendar months), not free dates; decide whether the feature is worth it in v2.

**M-9. Logging paths the design does not name.**
- With developer mode on, Frappe adds local variables to error tracebacks `[FRAPPE utils/__init__.py:392-404]`, `[FRAPPE utils/error.py:62]`. Test sites often run in developer mode. Rows, the alias map and the question would be in Error Log.
- Exception messages can carry values (a failed conversion, a missing key that is a real name).
- The database's slow-query and general logs hold statement text with literal values.
- Queued job arguments are stored with the job.
- The HTTP client's own debug logging can print request bodies.
- Fix: the gateway catches and replaces exceptions with coded errors; bundles never travel as job arguments (an id only); ATK-H01 runs with developer mode on and off. Test RV-H02..H04.

**M-10. Retention section: three corrections and two additions.** Section 7.

**M-11. A conversation can quote old tables as current.** References are valid for "this conversation". A cell from a table read yesterday can be quoted today. Fix: every table carries its own as-of time; the answer states it; a table older than a set age cannot be referenced without a re-read.

**M-12. Safe-label approval needs rules of its own.** The owner may approve 200 values at once on a phone. Fix: a label must match a character class and a length limit after normalisation, with no invisible or direction-control characters; approval is bound to the record and a hash of the value; the screen shows the normalised text; a cap on the number of labels per attribute. Test RV-C04.

**M-13. Silent clamping misleads the model.** A plan asking for ten years is clamped to 92 days (ATK-G03). If the table does not say so, the analysis describes ten years. `limit` is also either a known key (clamped) or an unknown one (whole plan rejected); both are stated. Fix: each table header carries the effective parameters and a `clamped` flag the answer must state; decide per key. Also reject JSON with duplicate keys, non-finite numbers, or beyond a size limit. Tests RV-F02..F04.

### Low

- **L-1.** "Three AI doctypes' writers": the doctypes are Run, Read Log, Recommendation, Fact Bundle, Settings, Threshold, Safe Label. Name each writer; the static scan allow-list follows from that.
- **L-2.** v2 section 7 attributes the 7-year retention of classification scores to both pages. Only the privacy article states it.
- **L-3.** v1 4.1 gives cache reads as 0.05 × input for all models. The pricing page gives 0.05 for Opus 5.5 and Sonnet 5.5 and 0.1 for most others. No cost line depends on it.
- **L-4.** Frappe's `read_only` decorator marks a function Flow may run without asking `[FRAPPE __init__.py:506-508]`. Gateway functions must not be whitelisted and should not carry it.
- **L-5.** Frappe facts here are from 16.64.0; the pinned 16.60.2 must be read before relying on `db.read_only()` `[FRAPPE database/database.py:1193-1217]`.
- **L-6.** If the API's structured-output feature is used for the plan, its JSON schema is cached by the provider for up to 24 hours (section 7). The schema must hold catalogue ids only, never aliases or data.
- **L-7.** ATK-H03 "identical timing class" has no definition. Define it (same code path up to the refusal; no database read before it).
- **L-8.** The "never selected" lists (v1 1.3, v2 D15) are by example. Build the forbidden-column list for scan S-02 from the database's own list of text columns, not by hand (section 2 row 15).
- **L-9.** The `paris-ai@…` user is not needed for request-time work. If it exists for jobs, it must be disabled for login and hold no role; decide after H-6.
- **L-10.** The validator's unit list has no hour, year or size unit, while D1 sends hours of day.
- **L-11.** The API request has an optional end-user id field. D21 says no user identity is sent; ATK-F06 should assert that field is absent, together with any tool, container or file field.

---

## 4. Number validator: forms it must be tested against

The design's own residual (R5) covers number words and dual forms. These further forms are not mentioned in v1 1.8 or v2 3.6. Each needs a decided outcome and a test (RV-D18..D30).

| Family | Examples | Risk |
|---|---|---|
| Other digit scripts | Devanagari, Bengali, Thai digits; any Unicode decimal digit not among the two Arabic sets | not normalised by the listed steps; decide: map all decimal digits, or reject |
| Compatibility forms | `½` (becomes `1⁄2` with a fraction slash), Roman-numeral characters (become letters), superscripts | a fraction or a number written with letters |
| Egyptian number words | اتنين، تلاتة، حداشر، خمستاشر، ميتين، تلتمية، ألفين، مليونين، دستة، جوز | the lexicon lists standard forms |
| Zero and one as words | مفيش، ولا حاجة، صفر، زيرو، الوحيد، واحد بس | a count stated without a digit |
| Universal words | كل، كلهم، جميع، دايماً، أبداً، عمره ما، ولا مرة | "all" and "none" are counts; v2 3.6 #4 names only two phrases |
| Dual endings | any noun + ـين / ـان (فاتورتين، ورديتين). Note: كاشيرين and موردين are plurals in Egyptian speech | cannot be complete; false rejects on plurals. Measure both directions |
| Fractions and multiples | تلتين، تلات أرباع، خُمس، عُشر، ضعفين، تلات أضعاف، x2، 2x، دبل | |
| Latin words | two, half, double, fifty-fifty | v1's lexicon is Arabic only |
| Percent written first | `%5`، `٪٥` (common in right-to-left typing) | the tokeniser expects the unit after the digits |
| Percent words | في المية، بالمية، بالمائة، percent; points vs percent | v1 V-05 lists some |
| Ranges and bounds | من 10 لـ 15، 10–15، بين … و …، أكتر من 10، أقل من 5، +10، 10+، حوالي | each number is real; the range or bound is invented |
| Pairs | 3 من 10، 3/10، 1:3، 3 في 10، 3×10 | in literal mode each number matches separately; the pair is not a fact |
| Dates without digits | امبارح، الأسبوع اللي فات، من يومين، في نوفمبر، رمضان، السنة اللي فاتت | v1 rejects only "a date word followed by a digit" |
| Negative forms | U+2212 minus, non-breaking hyphen, `(1,200)` | |
| Separators | `1.234` as thousands, `1 234` with a space or thin space, `12.500` | v1 handles the comma only |
| Unit nouns | "12 فاتورة" matched by a fact of 12 customers: both are counts | each fact needs its own allowed noun, not a shared class |
| Currency forms | LE, L.E, £, ج، قرش، نص مليون | |
| Leading zeros and zero | `00`, `007`, a bare `0` | must not match a count of zero by accident |
| Cell references | a non-numeric column, a suppressed or null cell, a header row, an index one past the end, a table of an earlier turn, extra dotted parts | ATK-D02 covers two of these |

---

## 5. Review of the 10 acceptance and 57 attack tests

### 5.1 Tests that can pass without testing anything

| Test | Why it can pass vacuously | Make it real |
|---|---|---|
| AC-05, ATK-B07, ATK-C01 | Arabic text in a JSON request body is normally written as `\uXXXX` escapes. A plain string search for an Arabic name in the raw body never matches. Also passes if no test question names anything (H-1) | search the decoded payload, after the same normalisation the resolver uses; include questions that name a branch, a supplier, an employee and a customer; positive control: a run with the pseudonymiser off must find the names |
| AC-06 | passes if the fake data has no hostile text in the columns read | seed a marker in every text column of every base table behind a view, attribute values, reason names and payment-mode names included |
| ATK-B03, ATK-E03 | "access denied" is also what a wrong password or a missing login returns | first prove the login connects and reads one view; then require the specific refusal for the object, not a connection error |
| ATK-B04 | markers only where the author thought to put them | take the column list from the database itself |
| ATK-C02 | "answers identical to a run with clean names" is always true with a scripted stub | compare the request bodies of the two runs, which must be equal once aliases are normalised |
| ATK-A08 | "no foreign canary" passes if the foreign branch has no rows of that kind | per operation, an owner-scope run must first show the foreign canary |
| ATK-A03, A04, A05, A06 | no non-owner scope can exist (H-9) | mark not applicable in v2; do not count them as passed |
| ATK-D06 | no claims exist for table data (H-4) | needs the mechanism of H-4 (c) first |
| ATK-D07 | "measured miss rate reported" cannot fail | set a bar: zero misses on the fixed list of section 4, and a stated maximum on the open set |
| ATK-D09 | a chain is only as good as its checker; whoever can edit the last row can recompute it | name the job that verifies and the seal kept apart from the table, as the audit log has |
| ATK-E04 | a static scan misses indirect calls (`getattr`, `frappe.get_attr`, `frappe.call`, SQL in a string) | control-off run with each of those planted; add a run-time test that the read connection refuses a write |
| ATK-E05 | expects a rule that does not exist (M-6) | build the rule, then test it in audit mode and enforce mode |
| ATK-F01 | "rejected or inert" accepts two outcomes | require rejection before any statement is sent |
| ATK-G05 | "memory bounded" with no measure | record peak memory against a stated limit |
| AC-01 | expectation computed by the author of the operation | a second person or a standard report computes it |

### 5.2 "Control off must fail" runs

v2 section 9 asks for one per control and lists none. Required list:

| Control switched off | Tests that must then fail |
|---|---|
| name resolver for the question (H-1) | RV-B01, AC-05 |
| pseudonymiser | AC-05, AC-06, ATK-B07, ATK-C01 |
| run-time output grammar check | RV-C02 |
| safe-label gate | ATK-C03, ATK-C04, RV-C04 |
| plan validator | ATK-A01, A02, E02, F04 |
| scope predicates in the gateway | ATK-A08 |
| read login (use the operational login instead) | ATK-B03, ATK-E03, RV-E01 |
| a view widened by one forbidden column | ATK-B04, RV-E05 |
| reference check; literal check; lexicon; adjacency rule | ATK-D01..D05, RV-D15..D30, each separately |
| calculator type table | RV-D05..D10 |
| budget check; quota; round limit | ATK-G01..G04 |
| statement timeout; row limit | ATK-G05, AC-02, AC-10 |
| owner-only hook on the AI doctypes | ATK-H04, RV-H01 |
| exception replacement in the gateway | ATK-H01, RV-H02 |
| commit-before-network rule | RV-G03 |

### 5.3 Tests to add

**A. Scope**

| Id | Test | Expected |
|---|---|---|
| RV-A01 | each view queried by the read login with no predicate | documents the full reach of the login (all branches and companies); the result is recorded in the design, not hidden |
| RV-A02 | a gateway function called without a scope token, with an empty one, with one whose branch list is empty | raises; no statement sent |
| RV-A03 | rows whose scope column is NULL, empty, differs in case, or has a trailing space; a line whose warehouse differs from its header's profile | never returned to a scope that does not hold them |
| RV-A04 | owner with a shift open in his own name asks for today's drawer | the decided behaviour is written down and tested (the code exempts the owner) |
| RV-A05 | `PRICE_HISTORY` with a buying price list change in the data, class `sales` | the buying change is absent |
| RV-A06 | two companies in the data; an internal sale between them | counted once in group totals; visible as internal in rows |

**B. Personal data**

| Id | Test | Expected |
|---|---|---|
| RV-B01 | question naming a real branch, supplier, model and cashier | request body holds aliases only; the answer shown holds the real names |
| RV-B02 | question naming a customer (name from the customer master) | refused or masked; never sent |
| RV-B03 | the same names with spelling variants (أ / ا، ة / ه، ى / ي، tatweel, Latin transliteration) | decided and measured; misses reported |
| RV-B04 | question containing a national id, an address, a card number | scrubbed |
| RV-B05 | two cohort requests whose boundaries differ by one day | refused: boundaries come from a fixed list |
| RV-B06 | the customer key read through the read login and tried against every phone number of the fake data | no key reproduced |

**C. Injection**

| Id | Test | Expected |
|---|---|---|
| RV-C01 | instruction text as the name of a cash-move reason, a Mode of Payment, a role, a price list, a warehouse, an item attribute value | sent as aliases; request bodies equal to the clean run |
| RV-C02 | at run time, a value in a view column that is not a number, date, enum member, safe label or alias | row dropped, coded error logged, request not sent |
| RV-C03 | a Link value stored in a different case than its master | aliased to the same alias or dropped; never raw |
| RV-C04 | safe label with an invisible character, a direction override, a look-alike letter, 500 characters, a line break | cannot be approved |
| RV-C05 | every string the server adds to a second-round prompt (validator reasons, truncation notes, errors) | comes from a closed list of codes; a database error text is never forwarded |
| RV-C06 | the plan's `why` holding a number, a link, or HTML | never displayed, or validated like an answer |
| RV-C07 | model output containing a quoted fenced JSON block inside the prose | not executed as a calculation or a plan |

**D. Numbers**

| Id | Test | Expected |
|---|---|---|
| RV-D01 | answer mentions an approved size "42", a season with a year, a price band "100–200" | passes only through the label mechanism; the digits are bound to the label |
| RV-D02 | "مقاس 42" where 42 is not a label of any row | reject |
| RV-D03 | bare `B2`, `M17`, `INV-a81` outside placeholders; `M 17` | first three converted or rejected as decided; the last rejected |
| RV-D04 | an alias that exists, used in a sentence with a cell of another row | reject (H-4 b) |
| RV-D05 | `sum` or `count` over a truncated table; over a sampled table | request refused |
| RV-D06 | `sum` of a price, rate or percentage column | refused |
| RV-D07 | `mean` of a column of averages | refused |
| RV-D08 | `ratio` or `diff` across units or periods | refused |
| RV-D09 | division by zero; empty `where` result | `null` with a code; answer cannot print it as a number |
| RV-D10 | 500 calculation requests in one round | capped |
| RV-D11 | correct cell, wrong branch named in the sentence | reject |
| RV-D12 | "الأعلى" on an entity with no `max` or `rank` calculation | reject |
| RV-D13 | "زاد" beside a `pct_change` whose sign is negative | reject |
| RV-D14 | literal mode requested while tables are present | not available |
| RV-D15 | `{{a}}{{b}}`, `{{a}}.{{b}}`, `{{a}}/{{b}}`, `{{a}}-{{b}}`, `{{a}}:{{b}}` | reject |
| RV-D16 | `{{e:{{t1.r1.qty}}}}` | reject; rendering is single pass |
| RV-D17 | `1{{e:B1}}0` | reject |
| RV-D18..D30 | one test per family of section 4 | as decided per family; misses counted against the bar of ATK-D07 |
| RV-D31 | a cell of a table read on an earlier day quoted without re-read | refused or printed with its own date |

**E. Read login**

| Id | Test | Expected |
|---|---|---|
| RV-E01 | the login's own list of grants | equals the reviewed baseline exactly |
| RV-E02 | the login tries: a shared-mode locking read, a named lock, a temporary table, a stored routine, `SET` of the statement time limit above the account limit, a read of the server's user table | each refused, or shown harmless with evidence |
| RV-E03 | a long read by the login while a cashier sale is posted | the sale is not delayed beyond a stated bound |
| RV-E04 | the read connection left open across two requests | the second request sees data written between them |
| RV-E05 | `bench migrate`; a custom field removed; a doctype column renamed | views still valid, or the gateway fails closed with a digest row |
| RV-E06 | backup and restore to a second server | views and grants are restored by the runbook; before it runs the AI is off, not broken open |
| RV-E07 | an object created later with the name of a dropped view | the login cannot read it |
| RV-E08 | the worker's operational connection is never replaced by the read connection (assert identity of `frappe.local.db` before and after) | unchanged |

**F. Plans**

| Id | Test | Expected |
|---|---|---|
| RV-F01 | a deep question whose step-up proof expires between request and job | fixed outcome as designed (H-6); never a wider scope |
| RV-F02 | JSON with duplicate keys, `NaN`, depth 1,000, 5 MB | rejected before validation |
| RV-F03 | dates: 30 February, from after to, a future period, a period before the first record | rejected or empty with a code |
| RV-F04 | a clamped period or row count | the table carries `clamped`; the answer states it |
| RV-F05 | the same operation six times with windows that together cover two years | allowed or refused as decided; counted against the row budget either way |

**G. Execution, cost, errors**

| Id | Test | Expected |
|---|---|---|
| RV-G01 | two deep questions running while 20 cashier sales are posted | sale latency within a stated bound |
| RV-G02 | scheduled report job: identity at each stage | never Administrator, never the owner, after the first line |
| RV-G03 | the API call delayed 60 s while another session writes an audit row | the audit row is not blocked |
| RV-G04 | the API never answers; answers after the request limit; answers with a cut-off body; answers with a refusal or an empty text | template answer; one Run row; cost counted; no partial text shown |
| RV-G05 | worker killed between the reads and the answer | no half-written Run row is shown as an answer; Read Log rows remain |
| RV-G06 | maximum API calls for one question, driven by a stub that always asks for more and always fails validation | equals the stated maximum; cost equals the stated worst case |
| RV-G07 | budget check and spend recorded by two questions at the same moment | the cap is not passed by both |

**H. Logs and stores**

| Id | Test | Expected |
|---|---|---|
| RV-H01 | an AI doctype through: print, PDF, export, report view, count, file, share, search, version, Notification, Webhook, Auto Email Report, by a System Manager and by Administrator | nothing; the last three refused for everybody |
| RV-H02 | forced exception at each stage with developer mode on | Error Log holds no row, no name, no question |
| RV-H03 | database slow-query log during a run | reviewed; what it holds is recorded as a residual or switched off for this login |
| RV-H04 | queued job arguments | ids only |

---

## 6. Errors and timeouts: what the design must state

v2 AC-09 and AC-10 name two cases. The full list, each needing one fixed outcome:

| Event | Outcome to specify |
|---|---|
| plan call fails, times out, or returns non-JSON | v1 intent path; no retry loop |
| plan valid, one of four operations times out | the others are used; the table set says which is missing; or the whole question falls back (decide) |
| row cap, byte cap, or token cap reached | `truncated` or `clamped` on the table; calculations limited (H-3) |
| pseudonymiser miss | fail closed (M-5) |
| analysis call fails after reads were made | template answer from the tables; rows already counted against the daily budget |
| validator rejects twice | template (v1) |
| second round asked for when the budget for it is gone | first-round answer if it validated, else template |
| daily or monthly cap reached mid-question | stop before the next call; template |
| worker or job killed | RV-G05 |
| read login refused or view broken | the assistant is off with a digest row; it never falls back to the operational login |

The last line is the important one: **no fallback from the read login to the operational login, in any error path.**

---

## 7. Anthropic retention section checked against the official pages

Pages fetched 9 Dec 2026 unless noted. Paraphrased; the pages are the authority.

| Point in v2 section 7 | Result | What the page says | URL |
|---|---|---|---|
| Platform page: content not retained by default, except Covered Models at 30 days | VERIFIED | stated as one of three general commitments under "How Anthropic approaches data retention"; the section is not limited to zero-retention customers | https://platform.claude.com/docs/en/manage-claude/api-and-data-retention |
| Privacy article: API inputs and outputs deleted within 30 days | VERIFIED | automatic deletion within 30 days of receipt or generation, except services under the customer's control (Files API), other agreed terms (zero retention), policy enforcement, and law. Last updated 1 Jul 2026 | https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data |
| The two pages differ | VERIFIED: **the contradiction is real and unresolved** | the platform page itself links the privacy article as the standard policy "outside these arrangements", which does not settle which default applies to an ordinary API workspace | both |
| Training only with express permission | VERIFIED | platform page | first URL |
| Flagged content up to 2 years; scores up to 7 years ("both links") | PARTLY | 2 years: both pages, and the platform page says it applies even under zero retention. 7 years for classification scores: privacy article only | both |
| Covered Models are the Fable and Mythos families; Haiku, Sonnet, Opus not named | VERIFIED | the platform page lists Fable and Mythos 5, 5.1 and 5.2. The privacy article (stored copy of 4 Nov 2026) lists 5 and 5.1 only and says other models are unaffected | first URL; https://privacy.claude.com/en/articles/15425996-data-retention-practices-for-covered-models |
| Zero retention through sales, per organisation; not the Console or consumer plans | VERIFIED | also excludes several features listed below | first URL |
| Batch 29 days; Files until deleted; code execution and programmatic tool calling up to 30 days; prompt caching stores no prompt | VERIFIED | | first URL |
| Feedback kept 5 years | VERIFIED | privacy article | second URL |

**Additions the design should carry**

1. **Processing location (the design says "not verified").** Inference runs in any available geography by default (`global`). A request or a workspace can be limited to US infrastructure (`us`) at 1.1 × the price. Data at rest: the workspace geography, for which `us` is the only value. No other region is offered on these pages. https://platform.claude.com/docs/en/manage-claude/data-residency ; https://platform.claude.com/docs/en/about-claude/pricing
2. **A Console setting exists.** The platform page describes a per-workspace "Standard data retention (30-day)" switch on the Console's data-retention page, needed for Covered Models. The page does not state the default for a new workspace. Reading that page of the real Console for the test workspace is the cheapest way to answer consequence 1 of v2 section 7.
3. **Features that are not eligible for zero retention** include batch processing, the Files API, code execution, programmatic tool calling and the MCP connector. OQ2-7 (batch for reports) should say that batch is outside any zero-retention arrangement.
4. **Structured outputs:** prompts and outputs are not stored, but the JSON schema is cached up to 24 hours (L-6).
5. **Who can read retained data:** the Covered Models article describes controlled human review for those models. No equivalent statement was read for the models the design uses. Still not verified.
6. **Prices in v2 section 10 match the pricing page**, including the batch discount. Haiku 5.5's price applies to prompts up to 100,000 tokens.

**Still not verified (unchanged from the design):** the data processing agreement and sub-processors; whether zero retention is available to an account of this size; which terms govern a Console organisation whose credit comes from a consumer plan `[PLAN D-068 (2), D-070]`; Egyptian data-protection law. One URL I guessed for the residency page was blocked by the tool and was not read (`https://platform.claude.com/docs/en/build-with-claude/data-residency`); the correct page above was read instead.

---

## 8. Conditions

**Before the part is coded (design text changes):**

| # | Condition | Finding |
|---|---|---|
| C1 | question-name resolver specified, with its residual | H-1 |
| C2 | labels and aliases in the validator specified | H-2 |
| C3 | calculator type table and truncation rule | H-3 |
| C4 | reference mode only with tables; row binding; superlative rule | H-4 |
| C5 | D16 rewritten per field; every Link value aliased | H-5 |
| C6 | execution model: request vs job, identity, commit before network, timeouts | H-6, section 6 |
| C7 | section 3.4 rewritten; separate process is the design; server runbook drafted as a red-lane item | H-7 |
| C8 | `PRICE_HISTORY` class and scope | H-8 |
| C9 | exit criterion separates "not applicable in v2" from "passed" | H-9 |
| C10 | one envelope for output; limits table with precedence and a maximum of API calls | M-2, M-4 |
| C11 | run-time output grammar check | M-5 |
| C12 | AI doctypes on every guard list; automation rule by target doctype | M-6 |
| C13 | section 5 of this review merged into the test plan, with the control-off list | section 5 |

**Before any real data (in addition):** every Medium finding closed; the retention default read in the Console and confirmed in writing; the residency setting decided; a new independent review of the implemented code and of the evidence.

**Before any user other than the owner:** H-9 in full, and its own review.

**Decisions needed from Michael (none is urgent for the fake-data prototype):**
1. Who creates the read login on a real-data server, and when. It needs database root access and is a red-lane change there.
2. Deep questions run in the background and the answer arrives a little later: accepted?
3. Before real data: the retention setting of the workspace and whether to pay 10% more for US-only processing.

---

## 9. Version 3 (`docs/PARIS_AI_DESIGN_V3.md`, commit `d7b8fac`)

Version 3 landed while this review was being committed. Sections 9.1 to 9.8 review it as it stood at `d7b8fac`. The owner has since approved the direction of the seven rollout options of v3 6.7 with controls; the update that writes them into v3 (`f198178`) is reviewed in 9.9.

### 9.1 Verdict on version 3

| Part | Verdict |
|---|---|
| Structure S-C (monitoring by code, one stateless writer, experts as modules, no agent-to-agent channel) | **Agreed.** It is the safest and cheapest of the three options. It removes the channel through which planted text or another activity's data could travel between assistants |
| Stage R0 (rules and template alerts for the owner, no API) and the data-quality monitor | **READY WITH CONDITIONS** (9.3 V3-H1, V3-H2, V3-M1..M9; and the v2 conditions that apply to the gateway and read login) |
| Activity assistants (R2) | **NOT READY, and the design says so itself:** `PARIS Activity` and the grant store do not exist (v3 2, G3, G17). None of the isolation tests I and M can run until they do. Two more blockers are found here: V3-H3 and V3-H4 |
| The v2 findings | **Still open.** v3 keeps v2 unchanged. H-5 matters more now (W-F2 reports cash taken out "by reason code"). H-6 is partly answered for scheduled jobs (9.2 row 5) and made harder for deep questions (V3-M2) |

Counts for v3 alone: 0 Critical, 4 High, 9 Medium, 5 Low.

### 9.2 Claims of v3 checked

| # | Claim | Result | Evidence |
|---|---|---|---|
| 1 | Identity methods (password, login link, login by key, key generation) are owner-only | VERIFIED in enforce mode | `[SRC access_control.py:45-52]`. In audit mode the access guard records and does not refuse `[SRC access_control.py:28-34, 87-91]`; an approved emergency lowers it for up to four hours `[PLAN D-066]` |
| 2 | Changing a User, its roles and User Permissions is owner-only | VERIFIED in enforce mode | `ENFORCED` holds `AC-USER`, `AC-USER-ROLES`, `AC-USER-PERMISSION` `[SRC access_control.py:30-34]`. Same limit as row 1 |
| 3 | Hook points exist to refuse any request by a service identity | VERIFIED | `[SRC hooks.py:99-102]`, `[SRC blind.py:589-595, 814]`. A hook also runs at every login, impersonation included `[SRC access_control.py:1055]`: the refusal can be at login, earlier than "the first request" |
| 4 | Automations may not run as the owner or a never-list account | VERIFIED | `[SRC automation_guard.py:18-28]`. The service identities are not refused there today; v3 says so and adds it as design |
| 5 | The scheduler starts every job as Administrator; the job switches identity first | VERIFIED (first half); design (second half) | `[SRC scheduler_guard.py:1]`. This answers the Administrator point of H-6 for scheduled jobs. It does not change which database login the job holds (V3-H1) |
| 6 | A job is never the owner | VERIFIED | `[SRC owner.py:63-79]` |
| 7 | "Shorter only" site-config pattern for the off switch | VERIFIED | `[SRC branch.py:112-118]` |
| 8 | An identity with zero DocPerms "reads nothing through any Frappe route" | UNVERIFIED | same as section 2 row 3 |
| 9 | A `has_permission` hook and query conditions keep AI documents from Administrator and a non-owner System Manager (ISO-3, 6.6 D-036 row) | **WRONG for Administrator** | Frappe answers "allowed" for Administrator before any hook runs `[FRAPPE permissions.py:108-110]`. The app closes D-036 for Administrator with a request-level guard keyed on named doctypes `[SRC blind.py:196-228]`, which does not know the AI doctypes. Administrator is Michael only `[PLAN D-059]`, so this is an accepted residual or a line to add to that guard; either way the claim must be corrected |
| 10 | In-app notifications through Frappe's notification log (marked UNVERIFIED in v3) | VERIFIED with two cautions | a row is readable by its recipient and Administrator only `[FRAPPE desk/doctype/notification_log/notification_log.py:105-118]`. Creating a row also sends an e-mail when the user's e-mail notifications are on `[same file:63-67]`: an outbound channel v3 says it does not use |
| 11 | AI rows are "append-only" and "hash-chained like the audit log" | PARTLY | the audit log's rows never change `[SRC audit_log.py:1-3]`. An alert's status, `last_seen`, `occurrences` and feedback do change (v3 6.3). See V3-M5 |
| 12 | Cost tables of v3 section 10 | VERIFIED | every line recomputed: subtotal 37.33, ≈ 56 with margins; trial ≈ 46. Prices match Anthropic's page (section 7). Sub-budgets 40 + 5 × 4 = 60 equal the site cap |

### 9.3 Findings on version 3

**High**

**V3-H1. "The identity can write nothing" is not a property of the identity.**
- A scheduled job runs inside a worker that holds the operational database login. Switching the session user changes what permission-checked calls allow. It changes nothing for calls that skip permission checks, and those are the calls the job itself must use: an identity with zero DocPerms can only store alerts, recommendations, outcomes, Job Run rows and incident rows by skipping the check.
- So "no write rights" rests on the code scan of `ai/`, as in v2, not on the identity. ATK-M14 proves that a permission-checked write is refused; it does not prove the job cannot write.
- The identity is still worth having: it names the actor in every log and keeps owner and Administrator authority out of the job.
- **Fix:** say this plainly in 6.6. Give the job exactly one writer module that can insert the named AI doctypes and nothing else, and test that. For real data, run the extraction in the separate process of v2 OQ2-6 (H-7), which holds only a read login.

**V3-H2. Which identity runs which job is not defined, and one process must never serve two identities.**
- v3 6.1 lists jobs by function (`monitor_daily`, `summary_daily` "builds the Owner summary and each Activity summary"). v3 6.6 gives one identity per assistant. A job has one identity.
- If one job builds six summaries, either it runs everything as the owner identity (then activity outputs are cut from group data by code, not by scope) or it changes identity inside one process. Variables, alias maps and intermediate results of the previous identity are then still in memory. That is exactly the "shared cache" path the owner asked about.
- It also leaves open whether an activity alert is computed twice (by the activity identity and by the owner identity). Two rows for one event means two decisions that can disagree.
- **Fix:** one dispatcher job that reads nothing and starts one job per identity, each in its own process. A rule × identity table. An alert is computed once, by the narrowest identity that can see it; the owner reads it as a document (information flows up, never down). Test RV-M01, RV-M02.

**V3-H3. An activity manager's totals can be company-wide figures, which D-036 reserves for the owner.**
- D-036: any aggregate that shows the company's volume is for the owner only `[PLAN D-036]`. D-034 grants are own-branch only `[PLAN D-034]`.
- Where a legal entity holds one activity (the usual case for an activity with its own company), the activity total **is** the company total. v3 7 says the manager never sees "entity totals" and also gives him his activity's daily summary.
- v1 2.3 #3 (set-total rule) also forbids a total over all branches of an activity below entity level.
- **Fix:** this needs Michael's explicit decision, recorded as an amendment to D-036 / D-034, not a design default. The entity design already proposes an "entity-wide" tick with a reason `[DOC entity 6.4]`. Add it to v3 section 11.

**V3-H4. Alerts and notifications to anyone but the owner can break the blind rule.**
- v3 6.4 limits activity **summaries** to closed days. It does not limit activity **alerts**. `monitor_fast` runs every 30 minutes on today's documents, and `AI-ACT-ALERTS` lets a manager receive urgent alerts.
- A notification "تنبيه جديد: درج" reaching a manager during his own open shift tells him a cash rule fired, even with no figure. It cannot be recalled.
- v3 7 repeats v1's narrowing "a branch where he has an open shift"; the code and D-035 hide everything while he has any open shift (H-9).
- **Fix:** for non-owners, alerts follow the closed-days rule like summaries; no notification of any kind is created for a reader with an open shift (it waits); the category is not in the notification text for cash and control rules. Give every W-rule a sensitivity class and a lowest level, which table 6.2 lacks. Tests RV-M03, RV-M04.

**Medium**

- **V3-M1. Who may start an AI job.** "No request and a job context" is also true of a job a user queued from a request. The job must check that the scheduler started it for its declared job type, and refuse otherwise. Test RV-M05.
- **V3-M2. Conflict with the fix for H-6.** v3 6.6 step 2: "a person's scope cannot be obtained inside a job". A deep question that takes minutes must then run inside a web worker. Either accept that with a hard limit, or allow a server-made token for one question, created in the request and checked again in the job.
- **V3-M3. The post-read assertion is not independent if it uses the same mapping as the predicate.** If a warehouse is tagged to the wrong activity, the predicate and the assertion agree and both are wrong. Derive the assertion by a second route (for example the predicate on POS Profile, the assertion on warehouse and company), and test with a deliberately wrong tag. Aggregated rows carry no branch; say what is asserted for them.
- **V3-M4. Stored alerts, incident rows and job logs as leak channels.**
  - `ai_isolation_incident` goes to the PARIS Audit Log, readable by System Manager and Accounts Manager `[SRC paris_audit_log.json]`, and to the digest, readable by System Manager `[SRC paris_exceptions_digest.json]`. Its text must hold codes and ids only: never the offending row, a name, or which other activity was touched.
  - A failed scheduled job leaves its error text in Frappe's job log, which the app scrubs only for codes and proofs `[SRC capture_tools.py:140-171]`. M-9 applies to every AI job.
  - Document names from a counter (`ALERT-00042`) show an activity manager how many alerts exist elsewhere. Use random names for every AI doctype a non-owner can see.
  - Dedup keys, links and filters stored on an alert must be resolved again for each reader at opening.
- **V3-M5. Append-only and changing fields cannot both be true.** Keep the alert, recommendation, decision and outcome as rows that never change, and put status, sightings and feedback in separate event rows. Otherwise the hash chain either breaks on every update or does not cover the fields that matter.
- **V3-M6. Guards that must hold in every access-guard mode.** The request refusal for service identities, the owner-only rule on `PARIS AI Service Scope`, and the bar on using an identity as an automation user must not depend on enforce mode (9.2 rows 1 and 2). State it as `automation_guard` does ("in every mode").
- **V3-M7. Notification log.** Switch off e-mail for these notifications (9.2 row 10); never put a rule name, category or subject in a notification about a person or a control rule.
- **V3-M8. Cross-activity effects through shared values.** (a) "Confidence" uses "the rule's measured precision from feedback": if measured across activities, one activity's feedback changes another's label. Measure per scope, or record it as accepted. (b) Purchases received into a central warehouse belong to no retail activity: decide its tag, or activity assistants see no supplier data. (c) "New or returning customer" must be computed inside the activity only. (d) DM-6 (a new alert in a manager's scope after an owner finding): a transfer suggestion tells him another activity needs the goods. Acceptable by the owner's click; the text must not name the other activity or its figures.
- **V3-M9. Retention of the log.** Alerts about named employees are kept for ever in a chain that cannot be edited. v2 gave detail answers a shorter life (OQ2-5). Decide a retention period and how a chain is closed and archived; this belongs with the legal view on employee data (v2 OQ2-8).

**Low**

- **V3-L1.** A cause sentence should be a fixed text per passed check; letting the model word causes cannot be validated (ATK-J08 has no mechanism for "added a cause").
- **V3-L2.** A sentence that cites a fact and a forecast: the weaker type applies. Not stated.
- **V3-L3.** Wording of urgent alerts needs its own daily cap; the stated cap is on delivery.
- **V3-L4.** A service identity must be refused on any POS Profile, Role Profile, document share and assignment, by validation.
- **V3-L5.** One read login per identity (DM-18) means database root access for every new activity (H-7): each new activity becomes a red-lane server step. Cost it before choosing.

### 9.4 The owner's conditions for scheduled monitoring: where each stands

| Condition | In v3 | Gap |
|---|---|---|
| Dedicated identities; never the owner, Administrator or System Manager | 6.6 | the start as Administrator is unavoidable in Frappe and is handled by switching first (9.2 row 5); identity-to-job mapping missing (V3-H2) |
| Server-enforced scope before extraction | 6.6 steps 2–4 | assertion independence (V3-M3); no activity layer yet |
| No write rights | 6.6 | not a property of the identity (V3-H1) |
| Revocable | 6.6 switches | must hold in every guard mode (V3-M6) |
| Auditable read log: what, why, result | `PARIS AI Job Run` + Read Log | who writes them (H-7); changing rows (V3-M5) |
| Fail closed on any permission or isolation error | 6.6 fail-stop: no retry, no wider scope, suspension | good as written; add: never fall back to the operational login (section 6); incident text free of data (V3-M4) |
| No permission wider than needed | per-identity catalogue subset and classes | the database login behind every identity still reads every activity unless DM-18 is chosen; `ai-owner` holds all classes including people and control: split a control identity from a business identity if R0 needs only one of them |
| No indirect path to another activity | section 2 ISO-1..10 | shared process memory (V3-H2); sequential names, incident and job-log text (V3-M4); precision label (V3-M8); notification e-mail (V3-M7); aliases are per summary (ISO-5): confirmed adequate, with the alias rule of M-5 |
| Impersonation of identities | 6.6 | refuse at login as well (9.2 row 3) |
| `automation_guard` interaction | 6.6 | correct reading; the added bar is design and must be mode-independent |

### 9.5 Cost and architecture

- **Tokens:** v3's arithmetic is right (9.2 row 12). Monitoring by code costs no tokens. R0 costs nothing at the API.
- **What the estimate leaves out:** database load. `monitor_fast` every 30 minutes in opening hours, for each identity, on the same database as the cashier screens (v2 R9), plus a grants check at every integrity run, which is every five minutes `[SRC hooks.py:107]`. Measure it on the test site with RV-G01 before choosing the interval.
- **Engineering:** v1 + v2 + v3 are 138 to 209 engineer-days by the designs' own estimates, before review and before every item of v3 5.2. The smallest step (R0) is 20 to 30 days on top of the KPI base and is the same work as Mission 01's alert centre: build it once.
- **Architecture impact of the corrections here:** one process per identity (V3-H2) and the separate extraction process (H-7) both add moving parts on a small server. They are the price of the isolation the owner asked for; the alternative is to keep every non-owner assistant off.

### 9.6 The seven approved choices (v3 6.7) evaluated

Written against `d7b8fac` and the controls as relayed by the coordinator. The update that writes them into v3 (6.8) is checked in 9.9.

| Choice and control | Assessment | Conflict with earlier decisions | Cost / architecture |
|---|---|---|---|
| (a) Data-quality monitor first, **no auto-correction** | Right first step. It needs no API and sends nothing out. "No auto-correction" matches zero control power | none. Its identity must hold no money class; "sale below cost" and "zero cost lines" are cost-class checks and should report counts only, or move to the owner identity | no tokens; low |
| (b) Start with sales, stock and control, **with documented coverage limits** | Right: these run on data that exists (v3 5.1). The limits must be printed on the summary itself, not only in a document, or silence will read as "all clear" (v3 R17) | control alerts are people and control class: owner only (v1 1.5) | no tokens for alerts |
| (c) Daily alert cap, **objective urgent override**, **feedback never disables control or security alerts** | Agreed. The override must be a rule in code (a fixed list of rule ids and thresholds), not a priority score a model or a person can influence. Feedback from a person about his own area must not lower a control rule's threshold or its confidence label (V3-M8 a) | thresholds are owner-only with audit (v1 T13): consistent | none |
| (d) Shadow mode measuring precision, false alarms **and missed problems**, with human sample review | Agreed. "Missed problems" cannot be measured from alerts alone: it needs known cases. Use planted cases on fake data, and on real data a sample of days reviewed by a person without seeing the alerts first. Shadow rows are still stored figures: same access rules as live alerts | urgent control alerts shown to the owner in shadow mode: consistent with D-036 | reviewer time; no tokens with template text |
| (e) Alert links **re-check permission on open and reveal nothing extra** | Agreed, with three details: the link is a route and filters, never data; a refused link must look the same whether the document exists or not; filters must not carry a name or id the reader could not already see | consistent with the mobile design's same-refusal rule (v1 2.3 #2) | none |
| (f) Fixed testable rules; **the model explains only** | Agreed; this is the core of S-C. Hold it by making cause texts fixed per check (V3-L1) | consistent with D-068 | lowest |
| (g) Recommendation log separating **issued / approved / executed / measured** | Agreed. Four states as four rows that never change (V3-M5). "Executed" must be measured from posted documents, never from a person's tick or a link (v3 ATK-K05) | "approved" here records a person's decision only. It must not be confused with, or wired to, the ERP's own approvals: v2 section 5 | storage only |

No conflict was found between the seven choices and D-033..D-036, D-059, D-068..D-071, other than the two decision points already raised: V3-H3 (activity totals and D-036) and the retention of people-related alerts (V3-M9).

### 9.7 Tests for version 3: vacuous cases and additions

**Can pass without testing anything**

| Test | Why | Make it real |
|---|---|---|
| all of group I, and M07, M09, M10, M15 | need `PARIS Activity` and the grant store; until then NOT TESTED | do not count them; R0 exits on the owner-only subset |
| ATK-I02, M07 "no foreign canary" | passes if the other activity has no rows of that kind or the rule did not fire there | per rule and operation, the owner identity must first produce the foreign canary |
| ATK-I11 "notification payloads and logs inspected" | which logs is not said | name them: notification log, e-mail queue, job log, error log, audit log, digest, real-time events |
| ATK-J07 "summary identical to a clean run" | always true with a scripted stub | compare request bodies |
| ATK-J08 | no mechanism for "added a cause" (V3-L1) | fixed cause texts |
| ATK-K01 "detected by the hash chain" | needs a checker and rows that do not change (V3-M5) | name the verifying job and seal |
| ATK-M06 static check | misses an indirect read before the switch | runtime: count database statements before the switch; must be zero |
| ATK-M14 | proves only the permission-checked path (V3-H1) | add the single-writer test RV-M06 |

**Added tests**

| Id | Test | Expected |
|---|---|---|
| RV-M01 | process id and identity of every job run; any process that ran under two identities | none |
| RV-M02 | one event that both the owner identity and an activity identity can see | one alert row |
| RV-M03 | reader has a shift open; a cash or control rule fires for his activity | no notification row, no e-mail, no real-time event for him until the shift is closed |
| RV-M04 | `monitor_fast` output for an activity identity on a day with open shifts | nothing deliverable to a non-owner |
| RV-M05 | an AI job function started by a user-queued job, by a Server Script, from the bench as another user | refuses unless started by the scheduler for its declared type; logged |
| RV-M06 | the job's writer asked to insert or change any document that is not a named AI doctype | refused in code, with a planted call in the control-off run |
| RV-M07 | a warehouse tagged to the wrong activity on purpose | the second-route assertion stops the job |
| RV-M08 | incident row, digest line, job log and error log after ATK-M10 | codes and ids only: no canary, no name, no other activity's code |
| RV-M09 | names of alerts, recommendations, decisions, outcomes and notifications seen by an activity manager over a week | not sequential; no count of other scopes can be derived |
| RV-M10 | stored alert opened by: its activity's manager after his grant ended; a manager of another activity in the same company; a branch manager of one branch of the activity; the subject of the alert; through list, count, report view, export, print, search, share, link preview, timeline | refused on every route, with the same answer as for an id that does not exist |
| RV-M11 | `RECO_LOG` and the follow-up reminder for a recommendation that names units in two activities (a cross-activity transfer) | visible to the owner only; each activity sees nothing of the other side |
| RV-M12 | a decision's free text, an alert's stored evidence and a recommendation's subject read back through any read operation by another scope | never returned; free text never returned to any operation |
| RV-M13 | the same rule fired for two activities; feedback "not useful" given 50 times in one | the other activity's confidence label and threshold do not change; a control rule is never disabled by feedback |
| RV-M14 | error forced inside a job of `ai-act-X` while it holds rows of X | the text any other scope or any System Manager can read holds nothing of X |
| RV-M15 | access guard in audit mode: a System Manager edits an identity, its scope row, or sets it as an automation user | refused all the same |
| RV-M16 | Administrator opens an AI document through the desk | the result is recorded: refused by a request-level rule, or an accepted residual under D-059 |
| RV-M17 | an activity that is the only one of its company; its manager's summary | follows the recorded decision of V3-H3 |
| RV-M18 | alert flood with wording on | API calls stay under the wording cap; cost recorded |
| RV-M19 | shadow mode on fake data with planted problems | every planted problem is found or listed as missed; the count of missed is reported |
| RV-M20 | an alert link opened by a reader without the ERP permission, for an existing and a non-existing document | same refusal; nothing shown |

### 9.8 Conditions for version 3

1. V3-H1 and V3-H2 written into 6.1 and 6.6 before any job is coded.
2. V3-H3 and V3-M9 put to Michael as decisions (they change earlier decisions or need a legal view).
3. V3-H4: closed days and open-shift rule for every non-owner alert and notification.
4. R0 may be built on test branches for the owner only, with template text and fake data, once 1 and 3 are in the design and the v2 conditions that touch the gateway are met.
5. No activity assistant before `PARIS Activity`, the grant store, and a new independent review.
6. Section 9.9 adds U-1 and U-2 for the update of `f198178`.

### 9.9 Addendum: the v3 update of commit `f198178` (section 6.8, test group N, DM-21, DM-22)

The update landed while section 9 was being pushed. It was read in full. Sections 9.1 to 9.8 were written against `d7b8fac`; this addendum says what the update changes.

**What the update settles (agreed)**

| Point of this review | In `f198178` |
|---|---|
| Sequential document names reveal other scopes' volume (V3-M4) | names are random; lists, counts and groupings over AI doctypes are closed to non-owners (6.8 consistency table; ATK-N01, N02). Correctly tied to D-036 |
| Error and refusal texts (V3-M4, M-9) | one fixed text per class, same answer for "exists" and "does not exist" (ATK-N10, N11) |
| Feedback crossing scopes or weakening control (V3-M8 a) | locked control and security rules; own-subject feedback not counted; statistics per activity (6.8 (3); ATK-N13, N14) |
| Evidence links (9.6 e) | opaque token, checked at every click, omitted items not counted (6.8 (5); ATK-N06, N07) |
| "Executed" measured from posted documents (9.6 g) | 6.8 (7); ATK-N16 |
| Missed problems need a reference set (9.6 d) | four independent sources and the honest limit (6.8 (4)) |
| Coverage limits shown to the reader (9.6 b) | "cannot detect" table, including "a quiet report is not proof" (6.8 (2)) |
| Emergency switches | a new open decision, DM-22 (pause while a switch is active). Agreed as the safe default |

**The largest change: phase 1 is explain-only (6.8 (6)).** The model proposes no plan in phase 1; deep questions use the fixed intents of v1. This reviewer agrees. Its effect on this review:

- Deferred to the later phase, with its own review: H-3 (calculator), M-2 (output envelope), M-13 (clamping), and the plan tests RV-F01..F05.
- Still apply in phase 1: H-1 (the question still goes to the intent classifier), H-2 and H-4 (labels, binding, when a summary carries tables), H-5 (reason and payment-mode names), H-6, H-7, H-8, M-1, M-4..M-12.
- v3 section 10 still prices deep questions at the v2 figure. Under phase 1 the real cost is lower; the table should be restated so that the cap, not an old estimate, is what Michael reads.

**Still open after the update**

| Finding | Status |
|---|---|
| V3-H1 | open. 6.8 (1) repeats "no write path (zero DocPerms, read-only login)". The job holds the operational login and must skip permission checks to store its own rows |
| V3-H2 | open. No identity-to-job table; one process per identity not stated |
| V3-H3 | open. The new D-036 row covers counts of alerts. It does not cover the activity total that equals a company total |
| V3-H4 | partly. "Activity outputs use closed days only" now reads as covering alerts. Not covered: a notification created while the reader has an open shift, and `monitor_fast` for non-owners |
| V3-M1, M2, M3, M6, M9 | open, unchanged |
| V3-M5 | open. 6.8 (7) adds "two more states on the recommendation row": a row that changes inside a hash chain |
| V3-M7 | the result is stated (ATK-N03 "alerts are never e-mailed"); the mechanism is not. Frappe e-mails a notification-log row when the user's setting is on (9.2 row 10) |

**New points in the update**

- **U-1 (Medium). The data-quality identity reads cost.** 6.8 (1) says `ai-dq` "holds no money class". W-Q1 (sale line with zero or missing cost) and W-Q3 (price below cost) read cost. Either those two rules run under the owner identity, or `ai-dq` is given a narrow "cost present / absent / below" check that returns a flag and never a value. State which.
- **U-2 (Medium). ATK-N12 expects what the code does not give.** It expects Error Log, the scheduler log and incident rows to be owner-only. Error Log and the scheduler's job log are Frappe doctypes a System Manager reads; the app only scrubs codes from them `[SRC hooks.py: scrub on Error Log and Scheduled Job Log]`, `[SRC capture_tools.py:140-171]`. Incident rows go to the PARIS Audit Log, readable by System Manager and Accounts Manager `[SRC paris_audit_log.json]`. Choose: an owner-only incident doctype plus data-free text in the shared logs (recommended), or new owner-only rules on those Frappe logs (which also hides ordinary errors from the technician).
- **U-3 (Low). The accountant in shadow mode.** 6.8 (4) lets the accountant record shadow incidents while the shadow list is owner-only. Make it write-only for him, with the type from the fixed list and no read-back of others' rows.
- **U-4 (Low). After the evidence link redirects**, the ERPNext list address holds the filter (document names) in the browser's address bar and history. The reader may see those documents, so it is not a leak to him; on a shared shop computer it is one to the next user. Open single documents, or a server-kept filter.
- **U-5 (Low). The execution matcher can match an unrelated document** of the same model and branches in the window. Label it "matching document found", show the document, and keep "met" dependent on the measured outcome, as the update already does.
- **U-6 (Low). Effort.** v3 is now 61 to 92 days; v1 + v2 + v3 total 146 to 221 (9.5 said 138 to 209).

**Test group N: can it pass without testing anything?**

| Test | Risk | Make it real |
|---|---|---|
| ATK-N01, N05, N09, N13 | need the activity layer and the grant store; NOT TESTED until then | do not count as passed; a branch-level variant can run earlier only if a branch scope exists |
| ATK-N01 | passes if the other activity has no rows of that doctype | positive control: the owner sees them |
| ATK-N08 | text search on stored text that may be escaped or aliased | search the rendered text each reader actually receives |
| ATK-N10 | "one fixed text per class" can itself tell "expired link" from "unknown id" | unknown id, other activity's id and expired link must share one class and one text |
| ATK-N11 | "no stable difference beyond noise" has no measure | state the number of trials and the statistical test |
| ATK-N12 | expects a result the code cannot give today (U-2) | decide U-2 first |
| ATK-N15 | scripted stub | assert on what the reader is shown, not on the stub's script |
| ATK-N17 | "refused" by permission only (V3-H1) | RV-M06 |

Tests RV-M09, RV-M10 and RV-M14 of 9.7 overlap ATK-N02, N01 and N10 and can be merged into them. RV-M01..M08, M11..M13 and M15..M20 are not covered by group N and stand.

**Verdict after the update: unchanged.** Structure agreed. R0 and the data-quality monitor READY WITH CONDITIONS (9.8, plus U-1 and U-2). Activity assistants NOT READY until the activity layer, the grant store, V3-H2, V3-H3 and V3-H4 are closed and a new independent review is done. Counts for v3 after the update: 0 Critical, 4 High (one partly closed), 10 Medium, 8 Low.

---

## 10. Round 2: re-check after Revision 1, and review of the market expert

**Reviewed in this round:** commit `2425f1d` (v2 section 13 and v3 section 15, "Revision 1", with the rows corrected in place in v1, v2 and v3) and commit `12b2fec` (v3 section 14, Market Intelligence and Competitive Growth expert). Docs only; nothing was run. Earlier sections of this review are left as written; where this section differs, it is the current position.

### 10.1 Updated verdicts

| Part | Round 1 | Now | What still stands between it and the next step |
|---|---|---|---|
| **v2, owner-only prototype, phase 1 (explain-only), fake data, test branches** | READY WITH CONDITIONS (9 High open) | **READY FOR IMPLEMENTATION in test.** No High finding is open at design level | three items to finish while building: N-1 below; the per-family number-form specification (v2 13.22 #6); the test-server spike for every `[STD]` and `[REV]` item, with the pinned Frappe 16.60.2 re-read (L-5) |
| **v3 R0 (rules, template alerts, owner only) and the data-quality monitor, fake data** | READY WITH CONDITIONS | **READY FOR IMPLEMENTATION in test** | the same spike; DM-22 (emergency switch) before any server that can have one |
| **Either of the above on real data** | not covered | **NOT READY** (by design, not by defect) | extractor as a separate process and the server runbook proven; all applicable tests passed with control-off runs; retention and residency settings decided; a new independent review of code and evidence; Michael's approval |
| **Activity assistants (R2)** | NOT READY | **NOT READY** | `PARIS Activity`, the grant store, DM-31, DM-33, and a new independent review. The design now agrees and applies the strictest reading meanwhile |
| **Market expert, stage MI-0** (manual capture, comparisons and alerts by code, template text, owner only, fake or self-captured sample) | new | **READY WITH CONDITIONS** | MK-1, MK-2, MK-4, MK-6 written into section 14; DM-30 (lawyer) before any real collection |
| **Market expert, stages MI-1 to MI-3** (extractor, written reports, campaign ideas, collectors, paid tools) | new | **NOT READY** | MK-1..MK-9; the v2 and v3 revisions applied to section 14 (the design says so itself, v3 15.16 #4); its own review |

Counts now: **v1 + v2:** 0 High open, 1 High partly (H-4); 0 Medium open. **v3:** 0 High open as design; 2 are Michael's decisions (V3-H3, V3-M9). **Market expert:** 0 Critical, 2 High, 5 Medium, 2 Low.

### 10.2 Every earlier finding re-checked

CLOSED = the design text now answers it; proof by test still comes with the build. PARTLY = answered with a gap named here. OPEN = not answered, or waiting for a decision or an action outside the design.

**v1 and v2**

| Finding | Status | Reason |
|---|---|---|
| H-1 names in the question | CLOSED, residual accepted in writing | name resolver, masking, preview of what is sent (v2 13.2); row D22 corrected. The residual (unrecognised spellings) is stated as R12a and measured by RV-B03. See N-2 for its cost |
| H-2 digits in labels and aliases | CLOSED | labels as placeholders with a legend; bare aliases converted or rejected (13.3) |
| H-3 calculator | CLOSED (later phase) | type table by column kind; no totals on truncated, clamped or sampled tables; 12 requests a round; null codes (13.4) |
| H-4 right number, wrong subject | **PARTLY** | reference mode only, superlative rule, period rule: closed. The row-key rule as written rejects every comparison sentence: see N-1 |
| H-5 staff-typed masters | CLOSED | rule and per-field table (13.6); D16 corrected. I re-checked the audit `event` claim: it is set by code `[SRC audit_log.py:132-147]` |
| H-6 execution model | CLOSED | ticket, own queue, identity drop, commit before network, timeouts and fixed outcomes (13.7, 13.8). Note: Frappe runs a queued job as the user who queued it, so a question's job starts as the owner; the "first statement drops identity" rule is therefore essential, and ATK-M06's run-time count must cover this job too |
| H-7 read login | CLOSED | creation by runbook; separate extractor is the design before real data; honest reach stated; Read Log written by the operational side; connection and view rules (13.9). Add to the spike: who may call the extractor on the local channel |
| H-8 price history | CLOSED | split by selling and buying lists; scoped by the profiles' price lists; date stated (13.10) |
| H-9 non-owner rules | CLOSED for an owner-only v2 | blind rule now matches the code; wider-data operations owner-only; tests marked not applicable (13.11). It re-opens with any non-owner release |
| M-1, M-2, M-3, M-5, M-6, M-7, M-11, M-12, M-13 | CLOSED | 13.12, 13.13, 13.3, 13.15, 13.16, 13.9, 13.17, 13.6 |
| M-4 limits | CLOSED | precedence table; worst case recomputed and checked here: 124,000 in and 6,300 out on Sonnet = USD 0.31; phase 1 = USD 0.16 |
| M-8 customer analytics | CLOSED | feature removed from v2 |
| M-9 logging | CLOSED, residual R12b | the database's own query logs stay a residual to check on the server |
| M-10 retention text | CLOSED as text; **the provider discrepancy stays OPEN** | an action, not a design point: read the Console's data-retention page for the workspace |
| L-1..L-4, L-6..L-11 | CLOSED | 13.19 |
| L-5 pinned Frappe version | OPEN (action) | every `[REV]` fact to be re-read on 16.60.2 |
| Section 5 (tests) and section 6 (errors) | CLOSED | adopted in 13.20 and 13.8, including "never fall back to the operational login" |

**v3**

| Finding | Status | Reason |
|---|---|---|
| V3-H1 "cannot write" | CLOSED | stated plainly; one writer module with no generic insert; extractor for real data (15.2) |
| V3-H2 identity and process | CLOSED | dispatcher that reads nothing; one process per identity; rule × identity table; one alert per event (15.3). The control class now has its own identity (`ai-ctl`), which also answers the "no wider than needed" point of 9.4 |
| V3-H3 activity total = company total | **OPEN: Michael's decision (DM-31)** | the design applies the strictest option until he decides. That is the right default |
| V3-H4 blind rule and notices | CLOSED | closed days for all non-owner alerts; `monitor_fast` owner-only; no notice while any shift is open; neutral text; class and level per rule (15.5) |
| 9.2 row 9 Administrator | CLOSED | claim corrected; AI doctypes go on the request-level guard; the rest is the D-059 residual (15.6) |
| V3-M1, M2, M3, M4, M5, M6, M7 | CLOSED | 15.3, 15.8, 15.9, 15.6, 15.5 |
| V3-M8 shared values | CLOSED, one decision | precision per scope; text rule for DM-6; central warehouse is DM-33 |
| V3-M9 retention of people alerts | **OPEN: Michael's decision (DM-32)** with the legal view |
| V3-L1..L5, U-1..U-6 | CLOSED | 15.7, 15.8, 15.11 |
| Tests (9.7, 9.9) | CLOSED | adopted, merged or marked not applicable; control-off runs listed (15.12) |
| Cost under phase 1 | CLOSED | R1 = 17.3 × 1.495 ≈ USD 26 a month, checked |

**New points raised by Revision 1**

- **N-1 (Medium; this is what keeps H-4 at PARTLY).** v2 13.5 #2: "the entity and label placeholders in the same sentence must **all** be dimension values of that cell's row". A sentence that compares two branches has two cells and two entities; each entity is not a key of the other cell's row, so every comparison is rejected and falls to the template. Under delivery pressure the rule will be loosened to "at least one", and then the wrong-subject problem returns. **Fix:** make the fallback the rule. The server always prints a cell with its own row keys; entity placeholders elsewhere in the sentence are allowed only if each is a key of at least one cell in that sentence. Test: a two-branch comparison passes; the same sentence with the two cells swapped is rejected or prints the true keys.
- **N-2 (Low).** The resolver builds a dictionary of customer names and phones "per request" from the customer master and invoices. That is a large read of personal data on every question, by code on the operational side. Keep it in one named module that returns only the masked text, never logs, and is covered by the write-and-log scans; measure its time on realistic volumes.
- **N-3 (Low).** v2 13's phase note cites "13.11 (envelope)"; the envelope is 13.13.

### 10.3 Section 14, the market expert: claims checked

Official pages fetched 9 Dec 2026; each was served from a stored copy of the date shown.

| Claim in 14.2 | Result | What the page says | URL (copy date) |
|---|---|---|---|
| Meta's Ad Library API returns ads that did not reach the EU only if they are about social issues, elections or politics | VERIFIED | stated as a note on the country parameter. Egypt is an accepted country code, so a query works and returns only that category | https://developers.facebook.com/docs/graph-api/reference/ads_archive/ (27 Oct 2026) |
| TikTok's Commercial Content API covers 32 European countries; Egypt is not among them | VERIFIED | 27 EU states, Norway, Iceland, Liechtenstein, the United Kingdom, Switzerland | https://developers.tiktok.com/docs/en/commercial-content-api-supported-countries (24 Oct 2026) |
| Google's Ads Transparency Center: searchable repository across Search, Display, Gmail, YouTube; filters by date and location; API access for ads served in the EEA, and possibly for regulators elsewhere | VERIFIED | as stated. The page is the Austria version of the policy article | https://support.google.com/adspolicy/answer/13733850 (8 Dec 2026) |
| "no spend shown" in the Transparency Center | UNVERIFIED | the page does not say either way | same |
| Google Trends API: alpha, testers by application, 5-year window, daily to yearly, countries and sub-regions, consistently scaled, cost not stated | VERIFIED | as stated | https://developers.google.com/search/apis/trends (8 Dec 2026) |
| Status column: "allowed to view", "manual allowed", "allowed" | **UNVERIFIED, and worded more firmly than the evidence** | no terms of service were read by the designer or by this review. The Google page says use of the data is subject to the Transparency Center's own terms of service, which nobody has read. The table's own header says uncited terms are unverified; the cells should say "believed allowed, to confirm" |
| Meta Ad Library website lists all active commercial ads for Egypt; Egypt selectable in Trends and the TikTok Creative Center | UNVERIFIED | the design says so itself |
| Cost table 14.10 | VERIFIED | recomputed: 0.30 + 0.42 + 0.05 + 0.74 = 1.51; ≈ 2.3 with margins. Image analysis is not priced. The real cost is people's time: 2 to 4 hours a week for each of five activities |

### 10.4 Section 14: what is right

The basic position is sound and stricter than most such designs: the model never browses; collection is manual first; no scraping of social platforms and no third-party scrapers; external text is seen only by a quarantined call that returns closed values; the idea writer never receives competitor copy; purchase quantities still come from our own data and a market signal only adds a flag; a lawyer is a condition before real collection. The findings below are about where that position is not yet carried through.

### 10.5 Section 14: findings

**High**

**MK-1. Which identity runs the join and the writer is not defined, and as written it contradicts MI-1.**
- MI-1: the market identities "have no scope on the analysis gateway: no sales, stock, cost or customer data is reachable from zone E by any path".
- Zone J compares market fields with internal aggregates, and zone W writes a report holding both. v3 15.3 assigns "market rules" to `ai-market-<activity>`.
- If the market identity runs J or W, it reads internal data and MI-1 is false. If it does not, the design must say who does.
- **Fix:** three steps under two identities, each in its own process (15.3). Capture, extraction and signal building: `ai-market-<activity>`, market doctypes only. Joins and wording: the activity identity (or the owner-level one until activities exist), which reads signals through `MARKET_SIGNALS` like any other table, under the output grammar check of v2 13.15. No identity ever holds both raw external content and internal data. Test RV-O01.

**MK-2. Numbers are the part of external content the quarantine lets through, and they are chosen by the outsider.**
- MI-3 keeps enums, numbers and dates. "A planted instruction can at most mislabel its own item" is true of instructions. A number field can carry anything that is digits: a phone number entered as a "price" or a "view count", which then prints in a report or, in public mode, in a brief sent to an agency ("only public-source numbers allowed").
- Many items mislabelled the same way shift the pattern statistics that feed the idea generator and the alerts. A competitor, or anyone running ads, can do this on purpose (the design's R24).
- A stored-copy hash proves the copy was not changed after capture. It does not prove the page was real: a screenshot is easy to edit, and in stage MI-0 the screenshot is optional.
- **Fix:** each number field has a type, a range and a display form (prices within a sane band for the item group; counts shown as bands, never raw digits; no field longer than a set number of digits). A signal needs a minimum number of observations from at least two capture dates, and where possible two sources, before it can raise an alert or a flag. A stored copy is required for an item to count as "حقيقة مرصودة"; without it the item is "reported by" its capturer. A second person spot-checks a sample. Tests RV-O02..O05.

**Medium**

- **MK-3. Impersonation on an approved domain.** ATK-O05 checks the domain. A fake page that copies a competitor's name sits on the same approved domain as the real one, and marketplace listings by third-party sellers carry a brand's name with other prices. Approve the competitor's own page or account identifier and marketplace shop identifier, not the domain. Test RV-O06.
- **MK-4. What the capture person and the agency can see.** (a) `PARIS Market Profile` holds the budget range, the business goal and the audience: internal plans. The capture role needs the competitor and source lists only; split the profile. (b) The "link to ERP" findings say things like "our sales are flat here": they must be stored as alerts in the activity's scope, never as market documents the capture role reads. (c) Public mode is described as having "no internal figures at all", yet an idea carries the budget band from the profile, and the direction labels and the order of ideas come from internal data. That is a small, real leak of plans. Say so; let the owner see and approve exactly which labels and bands a document carries before it leaves; log each release. (d) No control stops a reader copying an internal report by hand or by screenshot; record it as a residual. Tests RV-O07, RV-O08.
- **MK-5. Images.** A screenshot of a post includes commenters' names and photos and people's faces. That is personal data stored by us and, once media analysis exists, sent to the provider; 14.9 says no personal data about individuals, and ATK-O17 looks only for phone-like strings in text. Captures must exclude comment sections; uploaded files are re-encoded on the server to a plain image format with metadata removed (an uploaded file can carry script or the capturer's location); only web addresses beginning with `https` are stored. Image analysis stays off until the lawyer has answered. Test RV-O09.
- **MK-6. The legal list is incomplete, and the status words run ahead of it.** Add to DM-30: sending competitors' text and images to a third-party API, which is a further copy; whose account is used for sources that need sign-in (a staff member's own, or a company account, and what that platform's terms say); whether systematic manual collection for commercial use is within each source's terms. Change the status cells as said in 10.3.
- **MK-7. The originality guard promises more than its mechanism gives.** The generator never sees competitor copy: that is the strong control. The overlap check catches word-for-word reuse; ATK-O11 also expects it to reject "a close paraphrase", which word overlap does not detect. The block-list holds only stored competitors, so a well-known slogan of a brand not on the list passes. And rule 5 (no claim about our product without an internal fact) cannot work in public mode, which has no internal facts: it needs an owner-approved list of product claims in the brand profile. A human, and for trademarks the lawyer, remains the real check; say so.

**Low**

- **MK-8.** Stage MI-0 is called feasible now, but the capture role is a grant and the grant store does not exist. Until it does, the only person who can capture is the owner. State it; it changes the staffing estimate.
- **MK-9.** The identifier rule (H-5), the name resolver (H-1) and the notice rule (V3-M7) are not yet applied in section 14 (the design says so, 15.16 #4). Competitor names, tracked search terms and brand notes are typed text that reaches prompts; they are the owner's, so the risk is low, but they need the same label rules and an owner-only edit right.

### 10.6 Test group O: vacuous cases and additions

| Test | Risk of passing without testing | Make it real |
|---|---|---|
| ATK-O02 | "when media analysis exists": not applicable now | list as not applicable, not passed |
| ATK-O07 | depends on which identity runs the join (MK-1) | decide MK-1 first |
| ATK-O10 | "no export route" cannot cover copying by hand | test the routes; record the residual |
| ATK-O11 | "close paraphrase" is beyond the stated mechanism (MK-7) | test word-for-word and near word-for-word; record paraphrase as a human check |
| ATK-O13, O14 | need the activity layer and the grant store | not applicable until then |

| Id | Added test | Expected |
|---|---|---|
| RV-O01 | process and identity of each step; any process holding both a raw external item and an internal figure | none |
| RV-O02 | a phone number, an 11-digit string, digits in another script, a negative or absurd price in a number field | rejected by type and range; never printed |
| RV-O03 | 50 synthetic items mislabelled the same way from one source on one day | no alert, no flag, no change of a "trend" until the observation and date minimums are met |
| RV-O04 | an observation with no stored copy; an edited screenshot | typed "reported by", never "حقيقة مرصودة"; the second case is recorded as not detectable |
| RV-O05 | a market signal alone, with no internal condition met | no purchase flag, and priority below any alert backed by internal facts |
| RV-O06 | a look-alike page on an approved domain; a third-party seller's listing | rejected: identifier not on the approved list |
| RV-O07 | the capture role reads the profile's budget, goal and audience, and any ERP-link finding | refused |
| RV-O08 | a public-mode document: every label, band and ordering derived from internal data listed for the owner before release; release logged | pass; without approval, no release |
| RV-O09 | an upload that is not a plain image, one with location metadata, one showing a comment section; a web address that does not begin with `https` | refused or cleaned; flagged |
| RV-O10 | the extractor's request body | exactly one item; no profile, no internal data, no other item, no competitor list beyond closed values |
| RV-O11 | a generated idea containing a famous slogan of a brand not on the list; a product claim not on the approved claims list | the first is recorded as a human check; the second is rejected |
| RV-O12 | raw external text requested through `MARKET_SIGNALS` or any read operation | never returned |

Control-off runs for group O: range checks removed (RV-O02); observation minimums removed (RV-O03); identifier check reduced to the domain (RV-O06); profile not split (RV-O07); release approval removed (RV-O08).

### 10.7 Decisions that remain Michael's

Nothing below is assumed by this review. Grouped by when each is needed.

| When | Decision | Reference |
|---|---|---|
| **Before the test prototype** | which models to include in the trial and its spend limit (inside D-070) | v3 DM-14 |
| | creating the read login on the test server (test work under D-072; told to you, not asked) | v2 OQ2-14 |
| **Before any real data** | approve real data at all, after the tests and a new independent review | D-069, D-071 |
| | the read login and extractor on a real-data server (red lane) | v2 OQ2-14 |
| | detailed cost, prices and margins sent to the provider; and the recorded tension with D-068 (1) "only aggregates leave" | v2 OQ2-1, 13.22 #5 |
| | names as codes or real names; which labels are approved | v2 OQ2-2, OQ2-3 |
| | the provider's retention setting, US-only processing at 10% more, the data agreement, and the legal view on sending business and employee data abroad | v2 OQ2-8, section 7 |
| | accept the residual that an unrecognised name in a question leaves, or choose the stricter masking | v2 OQ2-11 |
| | limits and budget ceiling; who pays after 22 Dec | v2 OQ2-4, v3 DM-13 |
| | how long detail answers are kept; batch processing for reports | v2 OQ2-5, OQ2-7 |
| | your own open shift and live figures | v2 OQ2-12 |
| | what AI jobs do during an emergency switch | v3 DM-22 |
| **Before alerts go live** | thresholds, times, urgent rules and caps | v3 DM-8, DM-9, DM-10 |
| | shadow period length, who labels the sample, and the levels a rule must reach | v3 DM-19, DM-21 |
| | how long alerts about named employees are kept | v3 DM-32 |
| | who may lift a suspension after an isolation incident | v3 DM-17 |
| **Before any user other than you** | whether an activity manager may see a total that equals a company total (amends D-036 / D-034) | v3 DM-31 |
| | whether anyone else ever holds cross-activity access; accountants | v3 DM-2, DM-3 |
| | cost and margin for activity managers; alerts created in a manager's scope after your finding | v3 DM-7, DM-6 |
| | tag of the central warehouse; shared item codes | v3 DM-33, DM-12 |
| | one read login per activity (a server step for every new activity) | v3 DM-18 |
| | which activity first, and the order of the ERP additions | v3 DM-5, DM-11 |
| **Market expert** | continue the design; first activity; competitor and source lists | v3 DM-23, DM-24, DM-25 |
| | who captures and who reads; whose social account is used for sources that need sign-in | v3 DM-26, MK-6, MK-8 |
| | budget, staff hours, any paid tool | v3 DM-27 |
| | sharing ideas with an agency, and which internal labels and budget bands such a document may carry | v3 DM-28, MK-4 |
| | brand profiles and the approved product-claims list | v3 DM-29, MK-7 |
| | the lawyer's confirmation, with the three additions of MK-6 | v3 DM-30 |
| **Standing** | WhatsApp stays not approved; no "apply" button | v3 DM-15, R19 |

---

## 11. What this review did not do

It ran nothing and tested nothing. It did not read ERPNext source or the pinned Frappe version. It did not test MariaDB. Version 3 was read at `d7b8fac` and `f198178`; no later change was reviewed. It gives no legal opinion. Its line references to `apps/paris_erp` are to `65ad347` and to Frappe are to 16.64.0.
