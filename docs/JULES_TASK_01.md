# Task for Jules (Gemini): the "Ask PARIS" page, mobile screen only

You work on the repository michaeltadres-sudo/erp-foundation-eval, starting from the branch **paris-integ**. Put your work on a new branch named **jules-ask-page**. Open a pull request into paris-integ, but do NOT merge it: Claude reviews it and merges it.

## What the project is
PARIS ERP is a Frappe 16 / ERPNext 16 app for a clothing store chain in Egypt. The app lives in `apps/paris_erp`. The owner, Michael, uses it only from his phone. The interface language is **Arabic (right to left)**.

## What to build
A mobile web page at **/ask** called "اسأل باريس" (Ask PARIS):
- a list of fixed questions as big tappable cards;
- tapping one shows its answer;
- no free text box and no AI model.

The answers come from two server methods that **another developer is writing**. You build only the page, against this contract:

```
GET /api/method/paris_erp.ask.questions
  -> {"message": [{"id": "sales_today", "title": "مبيعات النهارده", "needs_branch": true}, ...]}

GET /api/method/paris_erp.ask.answer?question_id=<id>&branch=<optional>
  -> {"message": {"title": "...", "as_of": "2026-12-18 10:15", "text": "<one or more Arabic sentences>",
                  "figures": [{"label": "...", "value": "12,450 ج.م"}, ...], "link": "/app/query-report/..."}}
  errors: HTTP 403 (not allowed) or 417 with {"exc_type": ..., "_server_messages": ...}
```

## Files: ONLY new files under these paths
- `apps/paris_erp/paris_erp/www/ask.html` (a Jinja page that extends the Frappe web template, with `no_cache = 1`)
- `apps/paris_erp/paris_erp/www/ask.py` (get_context only: a Guest user is redirected to /login?redirect-to=/ask; read nothing from the database)
- `apps/paris_erp/paris_erp/public/js/ask.js` and `apps/paris_erp/paris_erp/public/css/ask.css`
- `tests/paris/test_ask_page.py`: a plain Python test, without a running site, that checks:
  - the files exist;
  - there is no inline `<script>` with data;
  - there are no external links (CDN, fonts, analytics);
  - every server call goes only to the two methods above.

## Rules (a pull request that breaks any of them is rejected)
1. Do **not** change any existing file. That includes `hooks.py`, every other `.py` file, the workflows and the docs.
2. No server code that reads or writes data, and no `frappe.whitelist`. The server methods are not yours.
3. No external resources at all: no CDN, no Google Fonts, no tracking. Use system fonts.
4. Show the server's numbers and text exactly as they come. Never compute, round or invent a number in the page.
5. Show every text with `textContent`, never `innerHTML`, because the server text is untrusted.
6. Errors:
   - 403 shows "مش مسموح لك تشوف ده";
   - any other error shows "حصلت مشكلة، جرّب تاني";
   - never show the raw server message.
7. Mobile first:
   - works at a width of 360px;
   - RTL;
   - tap targets of at least 44px;
   - a big readable font;
   - a "رجوع" (back) button on the answer view;
   - shows `as_of` as "آخر تحديث: …";
   - shows `link` as a button "افتح التقرير".
8. When `needs_branch` is true, show a branch picker. Its list comes from `GET /api/method/paris_erp.ask.branches` (`{"message": [{"name": "...", "label": "..."}]}`).
9. Keep it small and readable, with no framework (plain JavaScript) and no build step.

## Done means
- The pull request description lists every file and how to see the page.
- `python3 -m pytest tests/paris/test_ask_page.py` passes.
- The page also opens with the server methods missing: it shows the error text and does not crash.
