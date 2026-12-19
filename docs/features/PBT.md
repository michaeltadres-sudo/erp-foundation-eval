# PBT — هدف الفرع (للمالك بس) قصاد المحقق

**إزاي تحط هدف من موبايلك:** افتح البرنامج وادخل على `/app/paris-branch-target` (أو اكتب "PARIS Branch Target" في البحث فوق)، ودوس "جديد".
اختار الفرع، واكتب المناسبة (مثلاً "عيد")، وحط أول يوم وآخر يوم (مثلاً لحد ٦ يناير ٢٠٢٧)، وقيمة الهدف بالجنيه، ولو عايز عدد قطع كمان اكتبه (اختياري)، ودوس حفظ.
بعدها في "اسأل باريس" اختار سؤال **"هدف الفرع قصاد المحقق"** هيقولك كل فرع وصل لكام من الهدف، ونسبته، وفاضل قد إيه، وفاضل كام يوم، ومحتاج يبيع كام في اليوم عشان يوصل.
الهدف ده بتاعك إنت بس: محدش غيرك يشوفه أو يغيره (لا مدير فرع ولا محاسب ولا مدير النظام)، ومينفعش يتعمله مشاركة. فترة الهدف أقصاها ١٢٠ يوم، ومينفعش فرع واحد يبقى له هدفين في نفس الأيام.

Michael, 18-19 Dec 2026 (D-072 adds it). Branch `paris-integ-pai5`.

## The record: PARIS Branch Target
- Fields: branch (Link Warehouse, required), occasion (Data, required), from_date / to_date (required), target_value (Currency, required, > 0),
  target_pieces (Int, optional, >= 0; 0 = no pieces target), note, set_by / set_on (read only, written by the server on every save; a value
  sent by the client is ignored). Name `PBT-#####`.
- Rules (`branch_target_logic.check`, refused with a code): `BAD_BRANCH` (not a PARIS branch: the warehouse must be a non-group warehouse of an
  enabled POS Profile, as Ask PARIS's own branch list), `BAD_OCCASION`, `BAD_DATES` (end before start), `PERIOD_TOO_LONG` (more than 120 days,
  both ends counted), `BAD_TARGET`, `BAD_PIECES`, `OVERLAP` (another target of the same branch shares at least one day; the branch's warehouse
  row is locked during the save so two saves cannot both slip in).
- Owner only (`paris_erp.owner.is_owner`; before an owner is designated the built-in Administrator is the owner, D-033):
  list hook `q_target` (1=0 for anyone else, Administrator included once an owner is designated), document hook `has_permission` (read / write /
  create / delete for the owner; never share, export, print, email), the controller refuses every write by anyone else
  (Administrator skips the permission hooks, not the controller), and `before_request` / `after_auth` refuse every request that names the doctype
  (REST, frappe.client, reportview, export, getdoc, the desk page under /app and /desk) for anyone but the owner. The doctype's role rows (System
  Manager, PARIS Owner: read / write / create / delete, nothing else) only let the hooks decide.
- Never shared (DocShare refused, the owner included), no Version rows (track_changes 0, a Version row of it is refused), no rename. When the
  owner deletes a target, Frappe's Deleted Document copy keeps no figure (the fields are emptied in `after_delete`).
- Every create / change / delete writes ONE PARIS Audit Log row (`branch_target_set` / `branch_target_changed` / `branch_target_deleted`,
  sensitivity owner): branch, occasion, period, the fields changed and a fingerprint of the values before / after. The figures themselves are
  not written there, because the chief accountant reads the audit log and the target is the owner's (see "to confirm" below).
- No new URL method: the desk form is the owner's only screen.

## Ask PARIS: `branch_target` "هدف الفرع قصاد المحقق"
- The owner alone (anyone else, even granted ASK-VIEW: [NOT_ALLOWED]; D-036 people: [COMPANY_FIGURES] at the gate). Branch picker yes; link
  `/app/paris-branch-target` (Frappe 16 redirects it to /desk).
- Shown: every target of the question's branches whose period holds today, or that ended in the last 7 days (a target not started yet is not shown).
- Achieved = net sales of the branch from from_date to min(today, to_date) by `ask._period_sales` (the sales comparison's rule: drawer amount
  of submitted invoices, rounded total else grand total, returns negative). Percent = achieved / target. Remaining = target - achieved. Days
  left = to_date - today + 1 (today counted; 0 once ended). Needed per day = remaining / days left. Pieces (only when target_pieces > 0): the
  daily report's count, item rows (`daily_report._trusted_children`) of submitted non-return invoices of the branch's POS Profiles in the span.
- No target -> one sentence with no figure. Branches of the question without a target are counted ("فروع من غير هدف"), never named.
  Every number in the text is one of the figures (`ask_logic.text_matches_figures`). Not sent to the AI model (PAI-2 `AI_QUESTIONS` unchanged).

## Tests
- Pure: tests/paris/test_branch_target.py (rules, doctype, controller, hooks, module), tests/paris/test_ask_logic.py (the builder).
- Runtime: tests/paris/pbt_runtime_attacks.py (suite paris_pbt), tests/paris/pai1_runtime_attacks.py (pai5_* checks). Lab: docs/lab/pbt_checks.txt.

## To confirm with the owner
- The audit row has no figures (only a fingerprint): if Michael wants the old / new target value in the log, the chief accountant will see it too.
- "Days left" counts today; "needed per day" divides what remains by them (today's sales so far are already in the achieved figure).
