# AI-1 — ملخص الصباح بالذكاء الاصطناعي (AI morning brief, D-127 (1), D-126 rules, D-136)

## بالعربي (لمايكل)

**بيعمل إيه:** ملخص الصباح اللي بيتجهز لك كل يوم على الواتساب (F20) يتضاف تحته جزء صغير: **أهم 3 حاجات تعملها النهارده بالكتير**،
مكتوبة بالعامية. الذكاء الاصطناعي (Gemini المجاني من جوجل) بيكتبها من أرقام البرنامج نفسه بس:

- مبيعات امبارح لكل فرع قصاد نفس اليوم الأسبوع اللي فات؛
- الأصناف اللي قربت تخلص (رصيدها يكفي أسبوع أو أقل بسرعة البيع الحالية)؛
- المرتجعات والخصومات لو أكتر من ضعف متوسطها اليومي، وفروق الأدراج، والحالات غير المعتادة.

**الأمان:**
- مقفول من الأول. **إنت بس** اللي تشغله (من إعدادات باريس: "Morning summary: AI suggestions (free Gemini)")، وبالكود الإضافي بتاعك،
  وكل تشغيل أو قفل بيتسجل. القفل مسموح لأي حد مسؤول (ده الاتجاه الآمن).
- اللي بيروح لجوجل أرقام مجمعة بس: **مفيش** اسم زبون ولا مورد ولا تليفون ولا سعر شرا. الكاشير بيروح بكود (زي "كاشير-أ")، واسمه بيرجع
  في الرسالة اللي بتوصلك إنت بس بعد الفحص.
- **أي رقم** في كلام الذكاء الاصطناعي لازم يكون من أرقام البرنامج. لو كتب رقم من عنده، الكلام كله بيترفض والملخص بيوصلك زي ما هو من غير
  الجزء ده. ونفس الكلام لو النت وقع أو الحصة المجانية خلصت أو مفيش مفتاح.
- الذكاء الاصطناعي ما يقدرش يعمل أي حاجة في البرنامج: اقتراحات كلام بس، وإنت اللي تقرر.
- الرسالة **بتتحط في الطابور بس** (معلقة) زي الملخص بالظبط؛ مفيش إرسال لحد ما يتاخد قرار الواتساب الرسمي.
- مدير الفرع اللي إنت مدّيه صلاحية "اسأل باريس" يقدر يطلب الملخص ده لفرعه هو بس (من غير واتساب).
- كل مرة بتتسجل في سجل المراجعة (حساسية المالك)، من غير المفتاح.

**المميزات:** يوفر وقتك الصبح ويشاور على أهم حاجة. **العيوب:** جوجل في الخطة المجانية ممكن تقرا الأرقام المجمعة (أسماء الفروع والأصناف
وأرقام المبيعات، من غير أسماء ناس)؛ والاقتراحات ممكن تبقى عادية أو غلط في التقدير (الأرقام بس هي اللي مضمونة)؛ ولما الرد ييجي فيه رقم غلط
الجزء ده بيختفي اليوم ده.

## Technical

Branch `paris-f-ai-brief`, base `paris-integ`. Code: `apps/paris_erp/paris_erp/ai_brief.py` (Frappe side), `ai_brief_logic.py` (pure),
one field in PARIS Settings (`ai_brief_enabled`), five lines at the end of `hooks.py` (the PARIS Settings validate / on_update hooks; no
before_request hook, so `role_screens.before_request` stays last), and a few lines in `morning_summary.run` (F20). No new doctype, no
ERPNext / Frappe core change, no cost (free tier, test only), no real data.

| Rule (D-126 / D-127 / task) | Where |
|---|---|
| Off by default, owner switches it on, logged | `ai_brief_enabled` Check, default 0, permlevel 1; `ai_brief.validate_settings` (owner himself, step-up when the access guard enforces; off always allowed); `on_update_settings` logs `ai_brief_switch` (owner sensitivity) |
| Facts computed deterministically | `ai_brief.collect`: F20's own `f_sales` (yesterday vs the same weekday a week earlier), the daily report's `sales_block` / `discount_block` for returns and discounts of yesterday and their daily average over the 28 days before, submitted POS Closing Entries (counted - expected, trusted child rows) per branch and per cashier, F22's own `auto_po.branch_data` (no supplier, no cost) for items with at most one week of cover, F15's PARIS Anomaly rows of yesterday (cost rules left out) |
| Aggregates only; no names, phones, cost; cashiers by pseudonym | `ai_brief_logic.build_facts` (labelled text values; pseudonyms "كاشير-أ" kept beside the facts, never sent), `assert_safe` refuses a fact holding a customer / supplier / user / employee / sales person name, a phone, an e-mail or a cost word -> fallback `unsafe_facts` |
| At most 3 actions, plain Egyptian Arabic | system rules in the request; `parse_actions` keeps the first 3 lines, list markers and links removed, each cut to 220 characters |
| Numbers validator | `ai_brief_logic.check` = PAI-2's `check_answer` on the kept actions against the facts as sent; else fallback `number` (logged with the invented numbers) |
| Names put back after | `unmask` (longest pseudonym first) on the checked actions only |
| Output: a section of the F20 message, queued only | `morning_summary.run` appends the section to the owner's queued PARIS WhatsApp Message (Pending, owner only). Switched off, the message and the F20 audit row are exactly as before (runtime check) |
| Scoped by the receiving user | owner: every branch; anybody else through `ask.viewer` (ASK-VIEW grant, his granted branches only); `my_brief` (POST) is gated by `ask._require_reader` and `ask._branch` |
| Logged, key never shown | PARIS Audit Log event `ai_brief` (owner sensitivity): mode, reason, the model's text with pseudonyms, actions, invented numbers. The key is PAI-2's (`ask_ai._config`, site config only, header only) |
| Fallback without AI | off, no key / bad model id, no facts, unsafe facts, outage, non-200 (429 quota), blocked / empty answer, invented number, any exception in `morning_summary._ai_part`: no AI part |

Tests: `tests/paris/test_ai1_logic.py` (pure, 19), `tests/paris/test_ai1_static.py` (7), `tests/paris/ai1_runtime_attacks.py` (suite
`paris_ai1`; the model is a recorder, no call leaves the machine).

Known limits
- The model call (timeout 25 s) runs inside F20's once-a-day lock and transaction; an outage costs at most that once a day.
- A number written in words is not checked (PAI-2's validator limit). Branch labels and item labels are sent (they are not personal);
  a label that holds a person's name makes the whole AI part fall back (`assert_safe` is substring-based, so a short name can also cause a
  false fallback).
- The queued section is only for the owner (F20 is owner-only); a branch manager's brief is on request (`paris_erp.ai_brief.my_brief`),
  with no page and no WhatsApp yet.
- Sending, real data and the paid tier wait for the owner's decisions (D-067 / D-068, D-127).
