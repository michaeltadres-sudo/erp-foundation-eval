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

### Left / for Michael
- Should Accounts User or Purchase Manager see the list by default (today Accounts Manager only)?
- Should a price **decrease** also alert and need approval (today: up or down)?
- No phone screen yet: the whitelisted methods are ready for one.

### Not tested
- A Purchase Invoice with update_stock in a foreign currency on a landed cost voucher; a background-job submit (the refused attempt's record
  is then enqueued, not flushed in the request); the 07:40 scheduler itself (the function it calls is tested).

### Merge notes
- Copied byte-identical from the F10 branch (also on F9 / F15): `permission_rules.py`, `paris_erp/doctype/paris_permission_rule/*`.
- Appended lines that will conflict with other feature branches (keep both sides): `hooks.py` (end of file; the `flush_asks` insert is
  guarded), `limits.py` and `blind.py` (`SETTINGS_FIELDS +=` line), `install.py` (`LIMIT_DEFAULTS.update`), `paris_settings.json` (three
  fields + section before `limit_change_reason`, `modified` bumped), `paris_settings.py` (one more validate call),
  `fixtures/custom_field.json` (four fields at the end).
