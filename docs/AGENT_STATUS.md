# AGENT STATUS (branch paris-f-supplier-watch)

## F13 SUPPLIER PRICE CHANGE ALERT + SUPPLIER RETURNS AWAITING A CREDIT NOTE (D-083), built by Claude Duet (D-094) from paris-audit f157429

### Done
- **Tests first.** ca21b0d (30 pure tests, red) and 7b133e3 (runtime attack tests, red), then the code in 873a8c4. 3f79b64 fixes a name
  clash inside the new runtime test (an import shadowed the "Purchase Receipt" constant); no check was changed.
- CI paris-features green on 3f79b64 (run 48813795670): unit PASS, `f13_runtime_attacks` 112 checks, 0 failed.
- `supplier_watch_logic.py` (pure): what is compared (per stock unit, company currency, net of discounts, valuation taxes; same foreign
  currency too), strict threshold up or down, basis order (item, supplier code, style), approval fingerprint, ageing of returns, visibility,
  messages without figures, settings ranges.
- `supplier_watch.py` (Frappe side): PARIS Supplier Alert rows (server-written, locked, not shareable, no Version rows); flag and note on the
  Purchase Invoice / Receipt; owner alert + WhatsApp queued Pending on posting; 'require approval' blocks every submit route, refused
  attempts still recorded (after_request flush); approval bound to the figures (edit, quantity, unit, currency, exchange rate, amendment,
  rename void it); Landed Cost Voucher checked while it is on; returns awaiting a credit note (daily 07:40, on demand), debit note link,
  manual match once per voucher; D-097 SUP-ALERT-VIEW / SUP-APPROVE-PRICE / SUP-MATCH-CREDIT / SUP-RUN; fixed guards (cost readers only
  for prices and values, branch scope, cashier out, D-036 route guard for Administrator, four-eyes on approvals).
- Settings `supplier_price_alert_percent` (5), `supplier_price_require_approval` (off), `supplier_credit_note_days` (14): owner only, fresh
  reason, logged, step-up in enforce mode, ranges checked, defaults stored on install / migrate.
- Docs: `docs/features/F13.md`.

### Fable review (11 Dec, static review; every finding tested on the site, then fixed)
- Tests first: 2b37361 / 251ee46 / 21234a8 (12 pure + review_* runtime checks), fixes in 5cf3fd9. CI paris-features green on 0e0b860
  (run 48830636258): unit PASS (42 F13 pure tests), `f13_runtime_attacks` 162 checks, 0 failed. Pre-fix CI run 48827754611 proved:
  payment / self-cancelling / other-company journal entries accepted as credit notes (B3), a cancelled credit note left the return
  Resolved (B2), BAD_PAYLOAD answered
  before the permission, four eyes passed after a colleague's re-save, job arguments carried the rates, currency switch and non-valuation
  charge rises not flagged, figures in an error message, a branch manager given SUP-MATCH-CREDIT reached the voucher check.
- Disproved: B1 (a "return" with +qty and no return_against): ERPNext refuses the invoice at validate and the receipt at submit
  ("quantity must be negative number"); kept as tests; the alert now also checks +qty lines of a return (a receipt draft is flagged).
- Not failing before the fix (tests added as gaps): reference per basis (the hard limit of 500 could not be injected; now one query per
  basis), same-day order, zero-rate last purchase, bulk submit, HTTP-shaped D-036 requests, partial / two debit notes.

### D-099 (Michael: the price note only for people allowed to see cost, per person)
- Tests first 63ea649 (the old open-question check now proves the refusal, D-072; d099_* checks), code 34841ee: D-097 action
  SUP-PRICE-NOTE (default = cost readers = sees_cost; fixed: cashier / branch manager never, owner / Administrator always); the document
  keeps a note without figures + hidden alert-row hashes; `supplier_watch.price_note` + button «سعر المورد»; patch strips old notes.
- CI run 48883967215 on 34841ee: all D-099 checks PASS; 2 old checks failed on reason quality (random TAG of digits left 2 real words): reasons lengthened.
- Not tested: the button itself (JS) in a browser; Version rows written before the change (fake data).

### Left / for Michael
- Should Accounts User or Purchase Manager see the list by default (today Accounts Manager only)?
- Should a price **decrease** also alert and need approval (today: up or down)?
- No phone screen yet: the whitelisted methods are ready for one.
- Creeping rises (several small rises under the percent): compare also with the 90-day lowest / average?
- Approval for a line with no reference (first purchase of an item / code / style from that supplier)?
- A Purchase Manager chain-wide view; closing a return "no credit note due" with a reason (owner only)?
- Gap (D-099): general cost visibility (`cost_guard.sees_cost`) is still a fixed role list, not configurable per person through D-097.

### Not tested
- A Purchase Invoice with update_stock in a foreign currency on a landed cost voucher; a background-job submit (the refused attempt's record
  is then enqueued, not flushed in the request); the 07:40 scheduler itself (the function it calls is tested).

### Merge notes
- Copied byte-identical from the F10 branch (also on F9 / F15): `permission_rules.py`, `paris_erp/doctype/paris_permission_rule/*`.
- Appended lines that will conflict with other feature branches (keep both sides): `hooks.py` (end of file; the `flush_asks` insert is
  guarded), `limits.py` and `blind.py` (`SETTINGS_FIELDS +=` line), `install.py` (`LIMIT_DEFAULTS.update`), `paris_settings.json` (three
  fields + section before `limit_change_reason`, `modified` bumped), `paris_settings.py` (one more validate call),
  `fixtures/custom_field.json` (four fields at the end).
