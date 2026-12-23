# WA-FREE (D-140; D-141 priority 4): the program's internal alerts on WhatsApp through a free gateway

Branch `paris-f-wa-free` (from paris-integ). Tests first: `paris-f-wa-free-red` (a3e6a23), review tests `paris-f-wa-free-r1-red`; code 920ef0c,
review fixes 9b742ac. Fake data only. **Nothing leaves the server**: the only gateway is the test gateway `mock`; the real free gateway is
added only after Michael confirms which one, and only from a NEW number (never his business number, D-140 / team decision 1).

## What it does
- Rides on the PARIS WhatsApp Message queue. Only rows the program's own code marks `wa_route = internal`, for one person, with a once-only
  key; customer rows (invoices, statements, campaigns) keep an empty route and are never touched. A hand-made, re-addressed, edited or
  re-queued internal row is refused (`WA_LOCKED`). The F20 morning summary is the first producer; the team's messages join in TEAM-1's turn.
- Recipients (`PARIS WA Recipient`, no role reads it): the owner or a branch manager agrees HIMSELF (`my_consent`, his Egypt mobile; not
  while impersonated; the owner is told of every consent with the last 3 digits); he stops himself (`my_stop`), or with the stop link at the
  end of every message (opens in the program signed in, works only for its own person; a link preview stops nothing), or the owner stops him.
- Owner-only settings (off by default; his own session and the step-up; logged by field name): on/off, gateway, daily cap (default 20),
  link-only text, the gateway account id and token (Password field, encrypted; entered by him only).
- The minute sender: owner on + gateway + consent + not stopped + account enabled and still owner or branch manager + Egypt mobile + under
  the cap. A failed try waits 1, 5, 15 minutes, then gives up; the owner gets the program's own notification (once a day per reason, no
  figures). An alert a day old expires. Risks note for Michael in plain Arabic: `wa_free_logic.RISKS_AR`.

## Independent review (23 Dec): 2 High, 5 Medium, 6 Low
Fixed: H1 the settings were writable by any System Manager (permlevel alone); H2 the stop link's write was not committed on a GET and a
signed-out phone got a 403; M3 (partly) consent while impersonated, owner not told; M4 a person whose role or account changed kept
receiving; M5 status/text of an internal row editable; M7 test problems (wrong expected reason, a check that passed for the wrong guard,
test recipients left active, cap and link-only checks that could flake); L9 expiry; L10 one notice per reason a day.
Open, for the real gateway (not built, waits for Michael's confirmation of the provider):
- M3 rest: prove the person owns the number (a code sent to it before the consent counts); tell the old number on a change.
- M6: link-only stays off by default, because team decision 2 (23 Dec) chose "the problem and its size" in the text, and the risks note
  tells him the gateway reads it; he can switch link-only on.
- L8: a crash between the send and the "Sent" mark can send once more; the real gateway must honour the once-only key (the row name).
- L13: the other owner alerts (advances, approvals, anomalies, attendance) still queue plain rows and are not sent here.
