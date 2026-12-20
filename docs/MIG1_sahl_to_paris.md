# MIG-1 — نقل البيانات من «سهل» إلى PARIS ERP (D-133 بند 1)

> حالة: **خطة + سكريبتات متجربة على نسخة ببيانات وهمية بس**. مفيش أي بيانات حقيقية اتحملت، ومش هتتحمل غير بموافقتك المكتوبة.

---

## الجزء الأول — بالعربي البسيط (ليك يا مايكل وللمحاسب)

### الفكرة في سطرين
المحاسب يطلّع من «سهل» شوية ملفات Excel (أو CSV): الأصناف، العملاء، الموردين، ورصيد البضاعة في كل فرع.
البرنامج يجرّبهم الأول على **نسخة** من PARIS ERP، ويطلع تقرير فيه كل رقم: اللي اتنقل، واللي اتساب على جنب وليه، والفرق بين سهل وباريس. لو التقرير تمام وانت وافقت، ساعتها بس نحمّل.

### إيه اللي هيتنقل
| من سهل | يروح فين في باريس | ملاحظات |
|---|---|---|
| الأصناف: الكود، الاسم، الباركود، المجموعة، الوحدة | الأصناف | **الكود بيفضل زي ما هو بالظبط** (مثلاً 00123 يفضل 00123 مش 123) |
| المقاس واللون (لو في عمود ليهم + عمود «كود الموديل») | موديل واحد وتحته مقاساته وألوانه | لو مفيش «كود موديل» صريح، الصنف بيتحمل لوحده. **مش هنخمّن المقاس من الاسم** |
| الموسم (صيفي 2026 / شتوي 2026) | موسم الصنف (قرارك D-079) | أي كتابة تانية للموسم بتتحمل من غير موسم وتظهر في التقرير لحد ما تقولنا تبع أنهي موسم |
| سعر البيع (القطاعي) وسعر الجملة | قائمتين أسعار: قطاعي وجملة | سعر التكلفة بيتستخدم لقيمة البضاعة الافتتاحية |
| العملاء ورصيدهم وحد الائتمان والموبايل | العملاء + قيد رصيد افتتاحي | **الرصيد الدائن (العميل ليه فلوس عندنا) بيتحمل زي ما هو، مش بيتصفّر** |
| الموردين ورصيدهم | الموردين + قيد رصيد افتتاحي | نفس الكلام: المورد اللي عليه فلوس لينا بيفضل كده |
| رصيد البضاعة في كل فرع (من سهل الفرع نفسه) | بضاعة أول المدة في مخزن الفرع، بالتكلفة (FIFO) | |
| الفواتير المفتوحة (اختياري) | **مش بتتحمل** — بتتقارن بس بالأرصدة | المسودة والملغاة بتتفصل لوحدها ومش بتتحسب، والمرتجع بينقّص |

### إيه اللي **مش** هيتنقل (في المرحلة دي)
- تاريخ الفواتير القديمة والمبيعات والحركة اليومية والخزن والشيكات والعمولات: بتفضل في سهل للرجوع ليها.
- ملفات النسخة الاحتياطية بتاعة سهل نفسها: إحنا مش بنقرأها، بنقرأ ملفات Excel/CSV بس.
- **البضاعة اللي رصيدها بالسالب**: باريس مابيقبلش رصيد سالب (قرار D-F12). مش هنصفّرها ولا نغيّرها: بتتحط في **قائمة لوحدها** في التقرير بالكمية والقيمة، وتظهر في كل إجمالي، لحد ما تتجرد وتتظبط.
- أي سطر فيه مشكلة (كود متكرر، رقم مكتوب غلط، صنف مش موجود، اسم شكله معادلة Excel...): **مابيتحملش نص نص**. بيتساب على جنب كامل، وجنبه السبب والبيانات زي ما هي في سهل.

### القواعد اللي اتفقنا عليها (2 ديسمبر) — ومطبّقة في الكود
1. **ممنوع ننضّف أو نغيّر بيانات سهل**: كل خانة بتتحفظ زي ما هي، والكود نص بأصفاره.
2. **المرتجعات والأرصدة السالبة بتفضل** (مش بتتشال ولا بتتصفّر).
3. **المسودة والملغي في حتة لوحدهم**، ومش بيدخلوا في أي إجمالي. حالة مش مفهومة؟ السطر بيتساب على جنب، مش بنخمّن.
4. **مانخمّنش حاجة**: لا مقاس من اسم، ولا موسم من كلمة، ولا بندمج عميلين عشان اسمهم واحد. نفس الاسم في فرعين = عميلين لحد ما انت تقول غير كده. نفس كود الصنف ببيانات مختلفة في فرعين = بيتساب على جنب لحد ما تقرر.

### المحاسب يطلّع إيه من «سهل» وإزاي
> مهم: «سهل» برنامج كمبيوتر (ويندوز)، فالتصدير بيتعمل **من كمبيوتر المكتب أو كمبيوتر الفرع**، مش من الموبايل. انت من الموبايل دورك: تبعت الخطوات دي للمحاسب على واتساب، وتستلم الملفات على Google Drive أو واتساب.
>
> أسماء القوايم جوه سهل **مش متأكدين منها** (مالقيناش شرح مكتوب لشاشة التصدير)؛ انت قلتلنا قبل كده إن سهل بيصدّر Excel (D-080). علشان كده أول خطوة: **ملف صغير تجربة من فرع واحد** نتأكد بيه من الشكل.

**قبل التصدير:**
1. نتفق على **يوم القطع**: آخر اليوم بعد ما المحل يقفل، وقبل أي بيع جديد. كل الملفات تطلع بتاريخ اليوم ده.
2. كل فرع ليه «سهل» لوحده، فكل فرع يطلع ملفاته من جهازه.

**الملفات (لكل فرع)، كل ملف بعمود عنوان في أول سطر:**

| الملف | اسمه | الأعمدة المطلوبة | أعمدة لو موجودة |
|---|---|---|---|
| الأصناف | `items__BR1.csv` | كود الصنف، اسم الصنف | كود الموديل، المقاس، اللون، الموسم، المجموعة، الوحدة، الباركود، سعر البيع، سعر الجملة، سعر التكلفة |
| العملاء | `customers__BR1.csv` | كود العميل، اسم العميل، و(الرصيد) أو (مدين + دائن) | الموبايل، حد الائتمان |
| الموردين | `suppliers__BR1.csv` | كود المورد، اسم المورد، و(الرصيد) أو (مدين + دائن) | الموبايل |
| رصيد البضاعة | `stock__BR1.csv` | كود الصنف، الكمية | اسم الصنف، سعر التكلفة، القيمة |
| الفواتير المفتوحة (اختياري) | `open_invoices__BR1.csv` | رقم الفاتورة، النوع، الحالة، كود الطرف، الباقي | التاريخ |

- `BR1` ده رمز الفرع (حروف إنجليزي كابيتال وأرقام بس)، مثلاً `PARIS1`، `DONNA2`. كل فرع ليه رمز.
- **عمود الكود لازم يكون «نص»** علشان الأصفار اللي على الشمال ماتضيعش. أسهل حل: «حفظ باسم» ← **CSV UTF-8**. لو اتبعت Excel وفيه كود متخزّن كرقم، التقرير بيعلّم عليه (CODE_IS_NUMBER_IN_EXCEL).
- **ما تعدّلش أي حاجة في الملف** (ولا تمسح سطر، ولا تصلّح اسم، ولا تشيل السالب). زي ما طلع من سهل.
- لو الرصيد في سهل بيطلع في عمودين «مدين» و«دائن» تمام، ولو عمود واحد «الرصيد» بإشارة تمام برضه. المهم نعرف معنى الإشارة (السؤال 3 تحت).

**خطوات للمحاسب (على كمبيوتر الفرع):**
1. افتح «سهل» الخاص بالفرع.
2. افتح تقرير/قائمة **الأصناف** اللي فيها الكود والاسم والأسعار (والباركود والمقاس واللون والموسم لو موجودين) ← تصدير Excel ← احفظه باسم `items__<رمز الفرع>.csv` (CSV UTF-8).
3. تقرير **أرصدة العملاء** (الكود، الاسم، الموبايل، الرصيد أو مدين/دائن، حد الائتمان) ← `customers__<رمز الفرع>.csv`.
4. تقرير **أرصدة الموردين** ← `suppliers__<رمز الفرع>.csv`.
5. تقرير **رصيد المخزن / جرد المخزن** بالكمية والتكلفة يوم القطع ← `stock__<رمز الفرع>.csv`.
6. (اختياري) **الفواتير الآجلة اللي لسه عليها باقي** بالحالة (مرحلة/مسودة/ملغاة) ← `open_invoices__<رمز الفرع>.csv`.
7. اطبع (أو صوّر) **إجماليات سهل نفسه** ليوم القطع: إجمالي قطع وقيمة المخزن لكل فرع، إجمالي أرصدة العملاء، إجمالي أرصدة الموردين. دول اللي هنقارن بيهم.
8. ارفع الملفات في فولدر Drive واحد، وابعت اللينك لمايكل.

### التجربة على النسخة بتمشي إزاي
1. نسخة منفصلة من البرنامج (مش البرنامج اللي هيشتغل بيه الفروع).
2. **تجربة جافة**: البرنامج بيعمل كل حاجة فعلاً جوه النسخة وبعدين بيرجّعها كأنها ماحصلتش، علشان نشوف أي خطأ من غير ما يفضل أي أثر. ويطلع التقرير.
3. لو مفيش خطوة فشلت، ومعاك موافقتك، بيتعمل **التحميل** على النسخة: كل نوع لوحده (الأصناف، العملاء، الموردين، بضاعة كل فرع)؛ لو نوع فشل، بيترجع كله ومايتحملش منه نص.
4. التشغيل مرة تانية **مابيكررش** حاجة: اللي اتحمل قبل كده بيتعد «موجود ومطابق»، واللي مختلف بيظهر في التقرير من غير ما يتغير.
5. **المطابقة**: البرنامج بيقرا من دفاتر باريس نفسها (مش من اللي هو عمله) ويقارن بسهل: قطع وقيمة البضاعة لكل فرع، ورصيد كل عميل، ورصيد كل مورد. أي فرق بيظهر سطر سطر.

### انت تبص على إيه في التقرير
- **«فروق غير مفسرة» لازم تبقى صفر.** لو فيه سطر، يبقى فيه حاجة لازم تتراجع.
- **الإجماليات**: قطع وقيمة كل فرع في باريس = إجمالي سهل المحمّل، وجنبها إجمالي ملف سهل كله (شامل السالب واللي اتساب على جنب). قارنها بالورقة اللي المحاسب طبعها من سهل.
- **الصفوف المتروكة على جنب** وسببها: كل واحد محتاج قرار (نصلّحه في سهل ونصدّر تاني، ولا نسيبه).
- **قائمة البضاعة السالبة**: أصناف لازم تتجرد في الفرع.
- **الفواتير المسودة والملغاة**: للعلم بس.
- **مقارنة الفواتير المفتوحة بالأرصدة**: لو رصيد عميل مش طالع من فواتيره، يبقى فيه دفعة مقدمة أو تسوية — المحاسب يراجعها.

### محتاج موافقتك على إيه
1. **تشغيل التجربة على ملفات سهل الحقيقية** (حتى على نسخة): ماحدش هيعملها غير بموافقتك.
2. **التحميل الحقيقي** وتاريخ القطع.
3. القرارات اللي التقرير هيطلعها: عملاء بنفس الاسم في أكتر من فرع (ندمجهم ولا لأ)، أصناف بنفس الكود وبيانات مختلفة بين الفروع، الحسابات بين الفروع وبعضها، المواسم المكتوبة بشكل مختلف.

### أسئلة ليك
1. **أنهي فرع نبدأ بيه؟** (اقتراحنا: فرع باريس، علشان جرده هو اللي جاي)
2. **تاريخ القطع** امتى؟
3. في «سهل»: الرصيد الموجب للعميل معناه **هو عليه فلوس لينا** والموجب للمورد معناه **إحنا علينا فلوس ليه**؟ (ده اللي البرنامج فارضه دلوقتي)
4. سهل عندكم بيطلّع **المقاس واللون** في عمود لوحدهم؟ وفي **كود موديل** يجمع المقاسات؟ ولا كل مقاس صنف لوحده باسمه؟
5. **الأصناف واحدة في كل الفروع بنفس الكود؟** ولا كل فرع ليه أكوادة؟
6. لما فرع بيبعت بضاعة لفرع تاني بتتسجل «بيع جملة» — يعني **الفرع التاني عميل عند الأول بحساب**؟ لو أيوه، الحسابات دي هتظهر كعملاء، ومحتاجين قرارك: تتنقل ولا تتقفل في سهل الأول؟
7. محتاج **سعر الجملة** يتنقل؟ وفي أسعار تانية في سهل (عرض، موظفين)؟
8. البرنامج اللي عندكم هو «سهل للمخازن والمحلات» (getsahl.com) ولا «سهل» تاني؟ ورقم الإصدار؟

---

## Part 2 — technical design

### Where the code is
- `apps/paris_erp/paris_erp/migration/sahl_logic.py` — pure rules (reading, mapping, validation, plan, reconciliation, report). No Frappe.
- `apps/paris_erp/paris_erp/migration/sahl_import.py` — the Frappe side, run as **Administrator in `bench --site <COPY> console`**; nothing is whitelisted.
- `apps/paris_erp/paris_erp/migration/fake_sahl.py` — the FAKE Sahl-like files (same bytes as `tests/fixtures/mig1/`).
- Tests: `tests/paris/test_mig1_sahl.py` (pure, 43 tests), `tests/paris/mig1_runtime_attacks.py` (suite `paris_mig1`, 41 checks on a real site; lab evidence `docs/lab/mig1_checks.txt`).
- Relation to F6 (the owner's import wizard, `data_import.py`): MIG-1 reuses F6's file reader (`import_logic.read_table_numbered`, .xlsx without any package, size / XML-bomb limits, no formula evaluated) and its number / date parsing, but applies the stricter 2 Dec rules (held rows instead of "first wins", negative stock kept in a register, parties keyed by branch + Sahl code, idempotent markers, reconciliation). F6 stays the owner's screen for small later imports.

### Running it
```python
from paris_erp.migration import sahl_import as M
cfg = {
  "batch": "SAHL-2026-12-31",              # letters/digits/._- ; written on every opening entry (idempotency marker)
  "cutover_date": "2026-12-31",
  "sources": {"PARIS1": {"warehouse": "Paris Store - PG", "label": "فرع باريس"}},   # one per branch code in the file names
  "price_lists": {"retail": "Standard Selling", "wholesale": "PARIS Wholesale"},
  "create_missing_price_lists": False,      # True only on a copy
  "uom_map": {"قطعة": "Nos"}, "default_uom": "Nos",
  "season_map": {},                         # e.g. {"شتا 26": "Winter 2026"} — only the owner's own answers
}
M.dry_run(folder="/path/exports", config=cfg)                       # rolled back; report in sites/<site>/mig1_reports/
M.commit(folder="/path/exports", config=cfg, approved_by="Michael, WhatsApp 2026-12-.. 'وافقت'")
M.reconcile_site(folder="/path/exports", config=cfg)                # read-only comparison any time later
```
Commit guards (`sahl_logic.may_commit`): Administrator only; setup load mode on (D-032 (5), the go-live line); a non-empty approval text; a clean dry run of exactly the same files + configuration (SHA-256 fingerprint, `files_hash`). Every dry run and commit is a PARIS Audit Log row (event `sahl_migration`).

### Mapping to ERPNext
| Sahl | ERPNext | Rule |
|---|---|---|
| item code | `Item.name` = `item_code` (text) | never changed; a code that is a number in an .xlsx is flagged |
| model code + size / colour | template `Item` (has_variants, name = model code, item_name = model code, attributes `PARIS Size` / `PARIS Color` as in F6) + variant `Item` (variant_of) | only from an explicit model column; mixed attributes / duplicate size+colour / model code that is also an item → held |
| season | `Item.paris_season` (`Summer YYYY` / `Winter YYYY`, D-079) | exact 'صيفي/شتوي YYYY' or the owner's `season_map`; unknown or missing in PARIS → loaded without a season + warning |
| group, unit | `Item Group` (created if missing), `stock_uom` via `uom_map` | unknown unit → held |
| barcode(s) | `Item Barcode` | bad characters, a barcode on two codes, or already on another item of the site → held |
| retail / wholesale price | `Item Price` on the two configured selling price lists | negative → held |
| cost (stock file, else items file with a warning, else 0 with a warning) | `Stock Entry` Material Receipt, `is_opening`, one per branch, against *Temporary Opening*, valuation FIFO (D-079, study D-F10) | one FIFO lot per item and branch at Sahl's cost |
| stock qty | as above | < 0 → negative register (not loaded, in every total); 0 → listed; fractional → held; unknown / held item → held |
| customer / supplier | `Customer` / `Supplier` named `SAHL-<BRANCH>-C|S-<code>`, name exactly as in Sahl; `Contact` for a plausible mobile | parties of two branches are never merged; same name in two branches → warning |
| balance | `Journal Entry` Opening Entry (`is_opening`), party vs *Temporary Opening*, `user_remark` = `MIG1 <batch> opening <party>` | sign kept: customer + = debit, − = credit; supplier + = credit, − = debit |
| credit limit | `Customer Credit Limit` | negative → held |
| open invoices | not loaded | posted ones summed per party (returns −|amount|) and compared with the balance file; drafts and cancelled listed apart; unknown status / type held |

### Steps, all-or-nothing, idempotency
`apply_plan` runs `items` (all branches' item files together), `customers`, `suppliers`, then `stock <BRANCH>` for each branch, each inside its own savepoint; a failing step is rolled back whole and reported; the stock steps are skipped when `items` failed. In commit mode a finished step is committed, so a run can be resumed by running again. An existing Item / Item Price / Customer / Supplier / opening JE (found by its marker) / opening Stock Entry (marker in `remarks`) is never created twice nor changed: counted as `same` or listed as `different`.

### Reconciliation (independent reads)
After the run (inside the rolled-back savepoint for a dry run) `_actual()` reads the site, not the run's own list: per configured branch warehouse every item's `sum(actual_qty)` and `sum(stock_value_difference)` from `tabStock Ledger Entry`; per Sahl party (loaded or held) `sum(debit-credit)` (customers) / `sum(credit-debit)` (suppliers) from `tabGL Entry`. `sahl_logic.reconcile` lists every difference (pieces, value with 0.01 tolerance, each party) as *unexplained*, and every negative / held row as *explained*, with totals: loaded vs PARIS vs the whole Sahl file. Output: Markdown (Arabic) + JSON per run.

### What was tested (fake data only)
- Pure: 43 tests (`tests/paris/test_mig1_sahl.py`); the whole pure suite 2686 passed, 1 skipped.
- Lab: new separate site `mig1.localhost` (ERPNext 16.60.0 / Frappe 16.60.2, paris_erp as in the lab containers + only `migration/`), 41/41 checks, three runs on the same copy (each run its own code suffix).
- CI: `paris-features` runs `mig1_runtime_attacks.py` on its throwaway site with all other suites.

### Not tested / limits
- No real Sahl file has been seen: the column names are aliases (Arabic / English) of the documented layout; the first real sample may need new aliases (a code change of one list, tested).
- Sahl's own export menus are not documented anywhere we could find (sources below); the accountant's steps are generic until a sample is checked.
- Not loaded on purpose: invoice-wise opening (aging per invoice), history, treasuries / bank, cheques, salespeople.
- Big files: each file ≤ 20 MB / 50,000 rows (F6 reader limits); one Stock Entry per branch — a branch with tens of thousands of lines has not been timed.
- Reversal of a committed batch is not built (it runs on a copy before go-live; the copy is rebuilt instead). The F6 wizard has a reversal for its own runs.
- Run on the production site: never without Michael's approval; the guards check the setup load mode, not the site's name.

### Sources (looked up 20 Dec 2026)
- «سهل للمخازن والمحلات» (JustAgain, Cairo): https://getsahl.com/ and its learning pages https://getsahl.com/learn — topics include opening stock, customers / suppliers with opening balances, stock count, reports; no written page on exporting. The learning series on YouTube says it follows version 16.98. Whether this is the Sahl the shops use is question 8.
- D-080 (11 Dec 2026, Michael): Sahl exports to Excel (.xlsx).
