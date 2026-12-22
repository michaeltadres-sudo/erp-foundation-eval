# AI-3: خطة البضاعة الراكدة بالذكاء الاصطناعي (D-127 (3), D-126, D-136)

**لمايكل:** فوق قايمة البضاعة الراكدة (F19)، البرنامج بيكتبلك خطة قصيرة: سطر لكل صنف (5 بالكتير) فيه تعمل إيه: تنقله لفرع بيبيعه،
تخفّض سعره بنسبة، ترجّعه للمورد، أو تعمله عرض مع صنف بيتباع.
- **مقفولة من الأول:** إنت بس اللي تشغّلها من إعدادات PARIS ("خطة البضاعة الراكدة بالذكاء الاصطناعي"). وهي مقفولة بتشوف نفس الخطة
  مكتوبة من اقتراحات البرنامج نفسه، ومفيش أي حاجة بتتبعت لجوجل.
- **اللي بيتبعت لجوجل لما تشغّلها:** اسم الصنف ومقاسه، والفرع، وعدد القطع، وأيام من غير بيع، واقتراح البرنامج. عمره ما بيتبعت اسم مورد
  ولا زبون ولا تكلفة ولا قيمة.
- **التخفيض تحت الحد بتاعك عمره ما يتقترح:** البرنامج بيحسب على السيرفر إن السعر بعد التخفيض مش أقل من الحد (التكلفة × النسبة بتاعتك)،
  ولو أقل بيكتب "من غير تخفيض" ومابيبعتش النسبة.
- **أي رقم مش موجود في البيانات** = الخطة بتطلع من اقتراحات البرنامج، والمحاولة بتتسجل.
- **اقتراحات بس:** مفيش بضاعة بتتنقل ولا سعر بيتغير. القرار بتاعك على قايمة البضاعة الراكدة زي ما هو.
- **مين يشوفها:** نفس اللي بيشوف قايمة البضاعة الراكدة: إنت كل الفروع، ومدير الفرع فرعه بس من غير ما يعرف الفرع التاني اللي هيتنقل له.

## Technical
- `ai_deadstock_logic.py` (pure: pick_rows, build_facts, markdown_allowed, assert_safe, request_body, parse_lines, check, ready_lines),
  `ai_deadstock.py` (switch guard, facts from `dead_stock.compute` + `view_rows`, floors via `discounts.floors_at`, model through PAI-2's
  `ask_ai._post`, audit log `ai_deadstock`, `plan(branch=None)` POST, gate `dead_stock.has_permission("DSA-VIEW")`).
- PARIS Settings `ai_deadstock_enabled` (Check, default 0, permlevel 1); hooks block appended at the end.
- Tests: `tests/paris/test_ai3_logic.py` (11), `test_ai3_static.py` (4), runtime `ai3_runtime_attacks.py` (suite paris_ai3, mocked model).
- Not built: a button on a screen (the method is ready for the owner home / the management team TEAM-1); no real Gemini call (no key).
