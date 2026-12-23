# TEAM-1 piece T4 (D-139): the morning message and the urgent notices, queued only, 23 Dec 2026

Branch paris-f-team-t4 (from paris-f-team-t3). Tests first on paris-f-team-t4-red and paris-f-team-t4b-red.

## What it does
- **PARIS Team Message**: one row per event (unique dedup key, design 2.3), written by the team only and read by the owner alone (guarded like the
  cards). It holds the text at the owner's text level, the fixed push text, `push_state = queued` and `wa_state = no_line`.
- **Morning message**: the scheduled morning round writes the day's one row (never «شغّلهم دلوقتي»): greeting, the F20 text (level (a): without
  its dead-stock and stocktake value parts), the top 3 cards (at most 2 per manager; Critical and ST1 never pushed out), the count of the rest and
  what could not be checked; under 1,000 characters by dropping cards from the end. It goes every day, also when all is well.
- **Urgent**: the sweep writes the notices of High and Critical cards still to be told, by the owner's cap (5) and quiet hours (00:00 to 08:00),
  then one merged message; a stocktake difference once per stocktake, outside the cap. A card held at night keeps `needs_notice` and goes in the
  next morning message; it is never dropped.
- **No WhatsApp line is linked** (his decision of 23 Dec: a NEW number, not available yet; his business number is never the sender): no row of the
  WhatsApp queue is written at all, and nothing calls the network. The push itself is piece T5a, after the trial copy.

## Choices against the design, for review
- The event store is a new doctype (the design's T4 row said "one row a day" in the WhatsApp queue; 2.9 "no line, no row" replaced that).
- Critical always goes at once, past the cap and in quiet hours (it is never pushed out). With urgent switched off nothing urgent goes,
  Critical included: the sweep does not run then, so the morning message carries everything.
- Level (a) line = manager and headline only; a card whose existence reveals cost says «حاجة عن التكلفة، على الشاشة». Level (b) adds two figures.
- Any customer or supplier name, phone (Arabic or Latin digits, with separators, or 8 digits together) or e-mail anywhere: the whole message is the
  notice-only text, with the check id logged (never a figure).
- Recipient: the owner alone (design 2.10 default). Before an owner is designated it is Administrator.
- Times: `expires_at` is Cairo time (clock.now()); the T5a sender must call `team_send.pending(clock.now())`.

## Independent review (23 Dec): none High, 6 Medium, Lows
Fixed with tests first: an open snoozed or dismissed card no longer gives «كله تمام»; an expired or sent merged message takes no more cards;
a message error never undoes the round or the sweep; more phone shapes; no «محتاجينك في 0»; a missing F20 part is named; the runtime test
checks held cards before any day pass and on a fake recipient (it never takes a real day's key); A10 by name too.
Left as noted: the push text when cards are open and a check also failed is the "could not check" one (the design's three texts; his choice).
