# PAI-3b: أسئلة جديدة في "اسأل باريس" (D-136)

## بالعربي لمايكل

زوّدنا في صفحة "اسأل باريس" أربع أسئلة جديدة، وسؤال "الأكتر والأقل مبيعًا" بقى تختار له الفترة:

1. **كشف حساب عميل**: تكتب اسم العميل أو كوده وتختار الفترة (الشهر ده، الشهر اللي فات، آخر تلات شهور، السنة دي).
   يطلعلك: رصيد أول المدة، الفواتير، المرتجعات، المدفوعات، التسويات، الرصيد آخر المدة، وقد إيه منه متأخر عن ميعاده.
   - مين يشوفه: إنت، والمحاسبين، ومدير الفرع **لعملاء فرعه بس** (العميل اللي كل فواتيره من فرعه).
   - مدير الفرع لو كتب عميل فرع تاني، بيطلعله "مش لاقي العميل ده"، نفس الكلام كأن العميل مش موجود، عشان ما يعرفش إنه موجود.
   - لو فيه أكتر من عميل بنفس الاسم، بيطلعلك أكوادهم تختار منهم.
   - رقم موبايل العميل عمره ما بيظهر، ولا ينفع تدوّر بيه.
2. **كشف حساب مورد**: نفس الفكرة للمورد: المشتريات، المرتجعات للمورد، المدفوع له، والرصيد، والمتأخر.
   - مين يشوفه: إنت والمحاسبين اللي مسموح لهم يشوفوا أسعار الشراء بس. مدير الفرع والكاشير لأ.
3. **أصناف عليها رصيد ومتباعتش**: لكل فرع، الأصناف اللي عليها بضاعة وما اتباعش منها ولا قطعة في الفترة اللي تختارها
   (الشهر ده، الأسبوع ده، آخر تلات شهور)، وأكبرهم رصيد بالمقاس واللون. **قطع بس، من غير أي سعر أو تكلفة.**
4. **البياعين قصاد التارجت**: كل بياع باع كام قطعة من التارجت بتاعه الشهر ده أو الشهر اللي فات، والنسبة.
   - القيمة بالجنيه بتظهر بس للي البرنامج أصلًا بيوريه القيم. **العمولة مش بتظهر هنا.**
   - مدير الفرع يشوف بياعين فرعه بس.
5. **الأكتر والأقل مبيعًا**: بقى تختار الفترة (الأسبوع ده، النهارده، الشهر ده، الشهر اللي فات، السنة دي). الأسبوع ده فضل زي ما هو.

الكاشير ممنوع من كل ده. وكل الأسئلة دي **بتقرا بس**، ما بتغيرش أي حاجة.

**الذكاء الاصطناعي (جيميني):** الأسئلة الجديدة دي **مش بتتبعت لجيميني خالص** لحد ما تقرر إنت. وكمان لقينا ثغرة صغيرة
واتقفلت: لو حد كتب في سؤاله اسم عميل لازق فيه حرف "و" (زي "ونور")، كان الاسم ممكن يوصل لجيميني. دلوقتي الاسم بيتشال قبل ما السؤال يطلع.

### محتاجين رأيك في
- هل الأسئلة الجديدة (أو أرقامها الإجمالية بس، من غير أسماء) تتبعت لجيميني؟ دلوقتي: لأ.
- كشف حساب المورد: إنت والمحاسبين اللي بيشوفوا أسعار الشراء. لو عايزه ليك إنت بس قول.

## Technical notes

- Questions (ask_logic.QUESTIONS, after `branch_target`): `customer_statement`, `supplier_statement` (needs_branch False), `no_sales`,
  `salesperson_target` (needs_branch True). `answer(question_id, branch, party, period)`: `period` only for `ask_logic.PERIOD_CHOICES`
  (first = default), `party` only for `ask_logic.PARTY`; anything else is 417 `BAD_PERIOD` / `BAD_PARTY`. `questions()` keeps its shape
  (`id`, `title`, `needs_branch`); the page holds a static copy of the period and party options (the server checks again).
- customer_statement: gate `statements._viewer` (STM-VIEW + D-036) as the person; visibility for a branch-scoped person or a branch-limited
  question: `statements._branch_of_customer` over every company must be one branch of the scope (F11's rule). Figures: `statements._compute`
  per company, summed. Lookup (`ask._find_party`): exact name and exact code together (two parties of one name are both listed by code), else
  a name that holds the text (3 characters or more); never a phone. No-party: a prompt with no figure (the old "every question" loops stay green).
- supplier_statement: `v["chain"]`, not branch-restricted, `cost_guard.sees_cost` (PUR-VIEW). GL rows of the supplier, `ask_logic.supplier_figures`
  (F11 mirrored: credit - debit), overdue = outstanding of submitted non-return purchase invoices due before the period end, capped by the balance.
- no_sales: `daily_report.has_permission` as the person decides the branches; Bin.actual_qty > 0 and no item row (`daily_report._trusted_children`)
  of a submitted non-return invoice of the branch's POS Profiles in the period. Reads no value.
- salesperson_target: `sales_team.sales_team_report(month, branch)` as the person; rows narrowed to the question's branches; values only when
  `values_shown`; commission keys are not read.
- AI: the four are not in `ask_ai_logic.AI_QUESTIONS`. `name_windows` also looks up each word run without a one-letter prefix of its first word
  (و ف ب ل ك), proven needed by `paris_pai3b ai_sends_no_party_name_or_phone_2/3` in the lab; MAX_WINDOWS 400 -> 800.
- Tests: tests/paris/test_ask_pai3b_logic.py, test_ask_pai3b_static.py, pai3b_runtime_attacks.py (suite `paris_pai3b`); lab results in
  docs/lab/pai3b_checks.txt.
- Known limits: a customer whose code is exactly another customer's name is reached by that code only when its own name is not the same text
  (then both are listed); a statement covers every company summed; `no_sales` counts items just received as idle too (no age rule: F19's dead
  stock alert keeps the age rules).
