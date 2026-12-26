# Duet thread: where I stopped and what's next

Updated 26 Dec 2026 01:55Z. Usage is near its weekly limit (renews 29 Dec 15:00 Cairo), so work goes one item at a time; read this first if you pick it up.

Order (D-150, coordinator 01:33Z): 1) cancel-rights result (ROLES-1), 2) D-145 item 1 (yesterday's shift closed after midnight), 3) D-148 owner sells, 4) D-149 update button. Then the rest of group A, groups B to E, the D-146 nine, phone selling, held items.

- ROLES-1 step 1: tests only on branch paris-roles @ 14b4746 (tests/paris/cancel_rights_runtime_attacks.py). paris-features run 51873028437 was still running at 01:31Z. Next: read `CHECK cancel_rights` lines, report to the coordinator before choosing a policy.
- Item 1: cause found. api/pos.py `_open_shift(required=True)` refuses a shift opened on another day for every call, close_shift included, and open_shift refuses while one is open, so a branch can't sell the next morning. Plan: close_shift (preview and real) accepts the caller's own shift from an earlier day; an audit row `shift_closed_late` (in the owner's daily exceptions report); the till shows a "close yesterday's shift" button instead of a disabled open form. Tests first, on branch paris-groupA from paris-roles.
- 01:55Z item 1 built on paris-groupA @ 58001f3 (tests f0bd8c2 first: tests/paris/late_close_runtime_attacks.py). Runs dispatched: paris-features 51878368874, paris-pos-ui 51878370706, paris-pos-api 51878372523. Next: read `CHECK late_close` and `CHECK cancel_rights`, fix any FAIL at its cause, then independent review of the item-1 diff (ref 14b4746..paris-groupA). NOT TESTED yet: the till's new "close yesterday's shift" button in a browser (no e2e for it yet).
