# AI-2: مراقبة الكاشيرية بالذكاء الاصطناعي (D-127 (2), D-126, D-136)

**لمايكل:** البرنامج بيعدّ لكل كاشير في آخر 28 يوم: الفواتير، والمرتجعات، والفواتير اللي اتلغت، ونسبة الخصم، والأيام اللي فيها فرق
في الدرج، والحاجات الغريبة. وبيقارنه بباقي كاشيرية نفس الفرع. لو حاجة عنده الضعف أو أكتر، بتظهرلك (3 بالكتير) كـ"راجع كذا".
- **ليك إنت بس:** لا مدير الفرع ولا المحاسب ولا أي حد تاني يشوفها، ومفيش حد بيتبلغ.
- **مش اتهام:** الكلام دايماً "راجع"، وأي إجابة فيها كلمة زي "سرق" بتترفض.
- **مقفولة من الأول:** وهي مقفولة بتشوف نفس الحاجات مكتوبة من حسابات البرنامج نفسه، ومفيش حاجة بتتبعت لجوجل.
- **لما تشغّلها:** الأرقام بتتبعت لجوجل والكاشير باسم كود (كاشير-أ)، من غير اسمه ولا تليفونه ولا إيميله، والاسم بيرجع عندك إنت بس.
  وأي رقم مش موجود في البيانات بيرجّع الحسابات العادية.

## Technical
- `ai_cashier_logic.py` (pure: rates, leads vs the other cashiers of the branch, pseudonyms, facts, validator + accusing words, ready lines),
  `ai_cashier.py` (owner-only gate `has_permission`, switch guard, signals from Sales Invoice / items / POS Closing Entry / PARIS Anomaly,
  model through PAI-2's caller, audit log `ai_cashier_watch`, `watch(days=28)` POST).
- PARIS Settings `ai_cashier_watch_enabled` (Check, default 0, permlevel 1); hooks block appended.
- Tests: `test_ai2_logic.py` (10), `test_ai2_static.py` (4), runtime `ai2_runtime_attacks.py` (suite paris_ai2, mocked model).
- Thresholds (MIN_INVOICES 10, twice the others' average, minimum counts) are constants for now; the owner may want them as settings.
- Not built: a button on a screen (TEAM-1 / owner home will show it); no real Gemini call (no key).
