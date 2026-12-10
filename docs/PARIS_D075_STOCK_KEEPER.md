# D-075 part 1: per-branch stock keeper (status, branch paris-d075)

## Done (code + unit tests, `tests/paris/test_stock_keeper_logic.py`, 33 pass without a bench)
- Role `PARIS Stock Keeper` (install.ensure_roles) and doctype `PARIS Stock Keeper` (user -> ONE branch warehouse; System Manager perm; owner-only through registry `AC-STOCK-KEEPER`, in ENFORCED).
- `branch.py`: keeper stays `is_restricted` (NOT in CHAIN_WIDE_ROLES). Reads Stock Entry / Material Request that touch his branch (incoming transfer too); create / change / submit only when every
  source is his branch (transfer may go to another branch) or every warehouse is his branch (receipt, request). No cancel, no delete of a submitted document. Stock Reconciliation, Stock Ledger Entry: never.
  Material Request is now scoped by warehouse for every restricted user (it was unscoped for reads).
- `stock_transfer.confirm_receipt` (whitelisted, POST): only the receiving branch's manager or keeper; not the sender; one receiving branch; difference needs a note; logged `stock_receipt_difference`
  (digest label added); server-set custom fields on Stock Entry / Stock Entry Detail (fixtures/custom_field.json).
- Roles: keeper allow-list (`roles._check_keeper_roles`, via User, Has Role, Role Profile, POS Profile listing): no cashier, manager, accountant, Stock / Purchase role. Keeper added to `cost_guard.STAFF_ROLES`.
- No cost: Stock Entry / Detail, Material Request Item, Bin cost fields moved to permission level 2 (cost_guard.COST_FIELDS merge); keeper gets no level-2 read.

## CI must run (not run here: no Frappe in this checkout)
- `migrate` on a test site (new doctype, role, custom fields, Custom DocPerms, Property Setters), then the paris suite + review attack scripts + aggregate/alias scans + census (new whitelisted method `paris_erp.stock_transfer.confirm_receipt`, may need registering in guarded_methods / the A2_I09 census).
- Live attack test (BR1 keeper via REST: read / create / submit a BR2 Stock Entry and Material Request, confirm a receipt into BR2, add a second role, read basic_rate / valuation_rate / stock_value) — the rules are unit-tested; the REST script is not written yet.
- Regression: the existing review2 stock attacks (branch user vs Stock Entry), ERPNext Stock Entry submit by a user without level-2 cost write (rates are computed server-side after permlevel reset; verify).

## Left
- Live attack script; receiving MANAGER cannot list/read the incoming transfer (only confirm by name through the API); correcting books for a shortfall; D-075 chain-wide stock permission (part 2, owner-only grant); permission matrix doc rows; owner-screen UI to assign a keeper.
