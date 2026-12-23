# PAI-2 — "اسأل باريس" (Ask PARIS), stage 2: the person's own question, free Gemini API (D-126)

Test build on fake data (TEST repo, paris-features CI). Branch `paris-f-ask-ai`, base `paris-f-ask` (PAI-1, 16c81a3): PAI-2 needs PAI-1's
code; it has its own branch so PAI-1 can be reviewed and merged alone. Code: `apps/paris_erp/paris_erp/ask_ai.py` (Frappe side: switch,
two methods, the page), `ask_ai_logic.py` (pure: what may be sent, the number check, the request), `public/html/ask_ai.html` (phone page
/ask-ai), one field in PARIS Settings (`ask_ai_enabled`), three lines in `hooks.py`, and one same-site button on /ask
("اسأل بالكلام (تجريبي)"). No ERPNext / Frappe core change, no new doctype, no cost (free tier), no real data.

## Michael's rules (D-126, 18 Dec 2026) and where each is enforced

| Rule | Where |
|---|---|
| Off by default; the owner switches it on per site | `ask_ai_enabled` Check, default 0, permission level 1; `ask_ai.validate_settings`: switching ON only by the owner, signed in as himself, with his step-up code when the access guard enforces; OFF always allowed (safe direction); both logged (`ai_switch`, owner sensitivity) |
| Key in the site config only, never in code or logs | `paris_gemini_api_key` (and `paris_gemini_model`, default `gemini-2.5-flash`, checked against `^[a-z0-9][a-z0-9.-]{0,62}$`) read from `frappe.conf`; sent in the `x-goog-api-key` header, never in the URL or body; no stored field; never in a log line |
| Read only, text only | The model gets no tool (no `tools` in the request); `ask_ai.py` has no write call except the audit row (static test) |
| Only figures the program computed; never names, phones, purchase cost, documents | Facts = the labelled figures of the PAI-1 answers this person may read, filtered by `ask_ai_logic.safe_facts`: never a sentence; margin never sent; overdue: count, total, oldest only (no customer names); reorder: counts and branch rows (no supplier names, no purchase value); dead stock: counts (no cost value); any figure with a cost word, an e-mail or a phone-like digit run is dropped. The person's own question is cut to 300 characters, e-mails and phone-like numbers removed |
| Never invents a number | `ask_ai_logic.check_answer`: every number of the answer (Arabic or Latin digits, thousands separators, decimals, %) must be a number of the facts; otherwise the answer is refused and the ready PAI-1 answers shown (logged with the refused numbers). A list marker at a line's start is not a number. Links in the answer are removed |
| Scope: each person sees what his permissions allow | The same gate as /ask (`ask._require_reader`, ASK-VIEW); the facts are built by each feature's own read function as him, narrowed to his branches; a branch he does not have is refused |
| Every question and answer logged | PARIS Audit Log, event `ai_question`, owner sensitivity: the question as sent, mode, reason, the answer shown or refused, the invented numbers, which questions the facts came from |
| Quota / terms / outage | Any exception, a non-200 reply (429 quota), a blocked or cut answer, no key, a bad model id, the switch off: the ready answers with a one-line reason, never an error |

## The page /ask-ai

Same refusal as /ask (403 page, login redirect for Guest), CSP with a per-request nonce, the CSRF token in a meta tag (POST). A question box
(300 characters), a branch picker when the person has more than one branch, the answer as text with "من أرقام البرنامج ... اقتراحات بس،
مفيش حاجة اتعملت", or the ready answers with the reason. No figure in the page itself; every answer written with textContent.

## Tests

- `tests/paris/test_ask_ai_logic.py` (27, pure): digits, the number check, what may be sent, scrubbing, model id, request body, response parsing.
- `tests/paris/test_ask_ai_static.py` (7): methods and gates, no write path or tool, key handling, the switch field, hooks, the page.
- `tests/paris/pai2_runtime_attacks.py` (suite `paris_pai2`): Gemini MOCKED in the console (`ask_ai._post` replaced by a recorder; nothing leaves
  the test machine). Switch (System Manager / accountant / Administrator refused, owner allowed, off allowed and logged); off / no key / bad
  model -> ready, no call; good answer -> ai; key only in the header; no tool; no customer / supplier / contact name, phone or e-mail of the
  site and no cost word in what is sent; branch manager's facts hold his branch only; invented number refused; link removed; outage, 429,
  empty answer -> ready; refused people never reach the model; page 403 / 200. HTTP: the web server has no key, so the owner's POST must fall
  back without an error; GET refused; Guest and System Manager refused.

## Limits (not covered)

- A number written in words is not checked. A name the person types in his own question is sent (phones and e-mails are removed).
- The free tier's terms let Google read the inputs (D-126 accepts this for totals only). No real call to Gemini was made in tests.
- No daily cap per person yet (the free quota is shared by the site); the 429 fallback covers an exhausted quota.
- Not tested: a real phone, a real Gemini key and model, Arabic quality of real answers.
