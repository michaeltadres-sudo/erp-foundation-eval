# AGENT STATUS: F28 seasonal customer campaigns (branch paris-f-occasions, base paris-audit d51a473)

## Done
- PARIS Campaign / Recipient / Redemption doctypes; customer opt-out, opt-out time and birthday fields; campaign link on WhatsApp messages.
- Draft → preview → owner approval of the previewed fingerprint (step-up) → queue as Pending WhatsApp messages only → close.
- Segment (branch, category, size, spend, win-back 4 weeks DM-35, birthday), one per mobile, opt-out by customer and by mobile, withdrawal on
  opt-out, opt-in owner-only with a reason, once per customer per campaign (unique key).
- Discount code at the till (cashier API `campaign_code`): limits per customer / total with locking reads, dates, no other discount, online
  only, price floor; uses recorded. Report reached vs bought per branch.
- D-097 actions CAMP-PREPARE / CAMP-VIEW-BRANCH / CAMP-OPTOUT / CAMP-OPTIN (permission_rules.py copied byte-identical from w10); branch scope;
  no export / print / share; D-036 route guard; audit log.
- Phone page /desk/paris-campaigns (Arabic RTL). Docs: docs/features/F28.md.
- D-110 (13 Dec): opt-out kept for every customer (Michael's choice); every queued message and the preview end with the stop line
  (`campaign_logic.message_text`), never cut or doubled. Tests: 4 pure `test_d110_*`, runtime `d110_every_queued_message_ends_with_the_stop_line`.

## Left
- Code field on the cashier screen; birthday entry at the till.
- After F37: route the campaign % through F37's discount spread and caps.
- Before real customers (D-110): legal review of reaching everyone without prior consent; a way to read «وقف» replies and tick the opt-out.

## Merge notes
- api/pos.py `_build_and_submit`: one block after `_resolve_customer` and one `record_use` after submit (F37 changes the same function).
- hooks.py appends only; `after_request.insert(0, flush_asks)` only if absent; custom_field.json appends only.

## Not tested
- The phone page in a real browser (JS checked with node --check only).
- after_auth with an API key / token session; two tills using the last code use at the same moment (locking read in code, not raced in CI).
