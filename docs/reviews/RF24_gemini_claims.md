# RF24 — Gemini (free plan) second opinion on F24 weekly gross margin: claims proven or disproven

Trial of 14 Dec 2026 (Michael chose to try free Gemini as an outside reviewer while the queue's API credit is out, D-111).
Packet: `docs/reviews/RF24_gemini_packet.md` (599a30f). Gemini's answer reached us as a 3-second screen recording from Michael; it was
read from two stills by the coordinator session, so the wording below is that transcription. This is a second opinion only: it does not
replace the D-072 independent review RF24, which stays pending, unless Michael decides otherwise.

## Gemini's answer
- 1 Data leak: none found. 2 Wrong figures: none found. 4 Robustness: none found. 5 Known limits that are bugs: none found.
- 3 Owner's minimum-margin setting, Claim 1 (minor): `margin.py` `validate_settings`: `flt(doc.get(f))` runs before the owner check and
  outside the `try / except ValueError` around `L.norm_threshold`, so a non-numeric `margin_min_percent` (stored value not 0) would raise an
  uncaught ValueError instead of `[BAD_PAYLOAD]`. Gemini said that `limits`, `access_control`, `stepup`, `audit_log`, `settings_read` were
  not shown.

## Claim 1: DISPROVEN
Frappe's `flt()` never raises on a non-numeric string: it returns 0. So the comparison reads 0, which differs from the stored 20, and the
code goes on to the owner check and then to `norm_threshold`, which refuses the value.
Checks added (adddfef, checks only, no code change), run with the stored minimum at 20, paris-features 49182692014 (success):
- `gemini_c1_non_numeric_minimum_by_non_owner_guard_refuses_owner_only_no_valueerror=PASS` (PermissionError `[OWNER_ONLY]`)
- `gemini_c1_non_numeric_minimum_by_owner_guard_answers_bad_payload_no_valueerror=PASS` (ValidationError `[BAD_PAYLOAD]`)
- `gemini_c1_non_numeric_minimum_saved_by_owner_no_valueerror_minimum_unchanged=PASS` (a real `doc.save()` by the owner: `[BAD_PAYLOAD]`,
  stored minimum still 20)
All other F24 checks stayed green in that run. No code change.

## What the trial says about free Gemini
- It read the code: the function, the lines and the order of the calls it described are real, and it said what it could not see.
- Its only claim was wrong, because it assumed a library function (`flt`) raises when it does not.
- "None found" in four areas cannot be judged from this feature alone; a calibration packet with a bug we already know would show whether it
  finds real defects.
