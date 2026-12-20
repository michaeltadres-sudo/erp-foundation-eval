# EXCH-1 — الاستبدال على شاشة الكاشير (D-130 / D-131، مايكل 20 ديسمبر 2026)

## بالمصري للمالك

**الكاشير بيعمل استبدال إزاي (والنت شغال):**
1. يحط القطع الجديدة في الفاتورة عادي (يمسح الباركود، يختار المقاس واللون، نفس الخصومات ونفس حدودها).
2. يدوس زرار **«استبدال»** فوق، ويكتب أو يمسح رقم الفاتورة الأصلية ويدوس «تحميل».
3. تظهر له أصناف الفاتورة القديمة، وقدام كل قطعة **السعر اللي الزبون دفعه فعلاً** (بعد الخصم، مش سعر القائمة). يكتب عدد القطع الراجعة.
4. البرنامج يحسب الفرق:
   - القطع الجديدة **بنفس السعر**: مفيش فلوس.
   - **أغلى**: الزبون يدفع الفرق (نقدي أو كارت). مفيش أي مبلغ بيطلع من الدرج.
   - **أرخص** (النت شغال بس): الكاشير يختار مع الزبون:
     - **رصيد في المحل** (الاختيار الأول): الباقي يتسجل على رقم موبايل الزبون، ويستعمله في أي شراء بعد كده، ويظهر في الإيصال (الرصيد والكود).
     - **نقدي**: بنفس قواعد المرتجع: الفاتورة الأصلية لازم تكون مدفوعة نقدي، وجوه مدة الاستبدال، ولو المبلغ أكبر من الحد اللي حضرتك حاطه لازم موافقة مدير الفرع (والمدير اللي وافق مايقدرش هو اللي ينفذ).
5. يدوس «تأكيد الاستبدال»: يتعمل مرتجع للقطعة القديمة + فاتورة للجديدة، مربوطين برقم استبدال واحد، والمخزن بيدخل القديمة ويطلع الجديدة.

**البرنامج بيرفض على طول لو:** رقم الفاتورة مش موجود، القطعة مش على الفاتورة، القطعة اترجعت أو اتبدلت قبل كده (في أي فرع)، الفاتورة من فرع تاني، أو مدة الاستبدال خلصت. والخصم على القطع الجديدة له نفس الحدود، والحد الأدنى للسعر اللي حضرتك حاطه لسه محتاج موافقتك.

**من غير نت:** الكاشير يكتب رقم الفاتورة ويمسح كود القطعة الراجعة. مسموح بس **بنفس السعر أو أغلى** والفرق يتدفع؛ مفيش رصيد ولا رد نقدي خالص. الاستبدال يتحفظ على الجهاز، ولما النت يرجع يتراجع بنفس الشروط مرة واحدة. لو طلع فيه مشكلة (فاتورة مش موجودة، قطعة مش عليها، اتبدلت قبل كده، المدة خلصت، جهازين بدلوا نفس القطعة) **مابيضيعش**: بيظهر لمدير الفرع في قائمة المراجعة وفي تقريره اليومي، ولحضرتك في تقرير الاستثناءات. وفيه حد لعدد الاستبدالات من غير نت في الوردية (الافتراضي 5).

**مدير الفرع بيشوف:** طلبات موافقة الرد النقدي الكبير (يوافق أو يرفض)، والاستبدالات اللي ماتسجلتش من غير نت في قائمة المراجعة وفي التقرير اليومي.
**حضرتك بتشوف:** كل استبدال في سجل الاستثناءات (مين، إمتى، الفاتورة، القيمة)، وكل رد نقدي، وكل استبدال اتعلّم للمراجعة. والإعدادات الثلاثة (مدة الاستبدال، العدد من غير نت، حد الرد النقدي) ليك إنت بس، وكل تغيير لازم له سبب ويتسجل.

**محتاج قرارك (اقتراحات مؤقتة):** مدة الاستبدال 14 يوم، وحد الرد النقدي من غير موافقة المدير 500 جنيه. تقدر تغيرهم من إعدادات باريس.

## Technical

### Contract (paris_erp.exchange, all through the PARIS cashier guard `cashier_api()`)
| method | verb | what |
|---|---|---|
| `exchange_lookup(pos_profile, invoice)` | GET/POST | the lines of one sale of this branch: row, item, sold qty, returnable qty, paid per piece; the window. No customer data, no stock |
| `submit_exchange(payload)` | POST | online exchange. payload: `client_uuid` (the exchange id, ≤60 chars, no ':'), `pos_profile`, `original_invoice`, `return_lines` [{row or item_code, qty}], `items` (new lines, as a sale), `payments` (the difference), optional `settle` (`store_credit` default / `cash`), `approval`, `customer_phone`, `customer_name`, the sale's discount keys. An `offline` key is ignored |
| `request_exchange_cash_approval(pos_profile, original_invoice, lines, cash_amount, reason)` | POST | D-131 cash back above the limit: a PARIS Return Approval (lines marked `exchange`, amount = the cash), decided with the existing `decide_return_approval` |
| `store_credit_balance(pos_profile, phone)` | GET/POST | the store-credit card and balance of the customer with this exact mobile |
| `api.pos.sync_offline(batch)` | POST | the existing offline queue; an entry with `"kind": "exchange"` goes to `exchange.sync_one` |

### Design
- **One exchange id.** The return carries `paris_client_uuid = <id>:XR`, the sale `<id>:XS` (the field is unique). A second call with the same id
  (retry, batch synced twice, two requests at once) answers `duplicate` with the same invoices; the existence check is a locking read under the
  original invoice's row lock, so it sees a row another request committed.
- **Row locks.** The shift row (`_open_shift`), then the original Sales Invoice row (`SELECT ... FOR UPDATE`), then a locking read of every posted
  return of its lines in any branch (`_returned_qty(lock=True)`): two devices exchanging the same piece are serialised and the second is refused
  `ALREADY_RETURNED` (proven over HTTP with two simultaneous requests).
- **Price of the returned piece** = original line `net_amount / qty` (line discount and the invoice discount folded into the line counted). ERPNext's
  own return (`make_sales_return`) is used; its grand total must equal that value within 0.05 or the exchange is refused `EXCHANGE_VALUE`.
- **Store credit = the existing gift card ledger** (PARIS Gift Card + PARIS Gift Card Entry, `gift_card.add_entry`, row locks, ledger/balance check,
  liability account of the "Gift Card" payment method). No new doctype. A store-credit card is a PARIS Gift Card named `SC-` + 12 random characters,
  bound to the customer (one per customer; the Customer row is locked before it is found or made). The return pays its value onto it (Gift Card
  payment row, negative) and the new sale takes min(N, R) back (Gift Card payment row); what is left is the store credit. A later sale pays with it
  through the normal gift card path, which now also refuses an `SC-` card for another customer (`STORE_CREDIT_OTHER_CUSTOMER`). Gift card rows are
  readable by the owner, accountants and branch managers only (the cashier: PermissionError).
- **Cash back (D-131)**: the return puts only N on the card and pays R − N in the till's cash mode. Refused for a sale with an open debt or loyalty
  points redeemed (`EXCHANGE_LOWER_NOT_ALLOWED`, also for store credit), and cash for a sale not paid in cash only (`EXCHANGE_CASH_NOT_CASH_SALE`).
  Above `exchange_cash_limit` a PARIS Return Approval of this sale, this branch, these lines, covering the amount, decided by someone else, used once.
- **New lines** go through the ordinary `_build_and_submit` (prices from the server, at the offline time on sync; F37 caps, approvals and the owner's
  floor; stock; salespeople). Its new internal argument `exchange` (never from a payload) adds the card payment after the total is known. A
  `gift_card` key in an exchange payload is dropped. An unpaid difference is refused (`EXCHANGE_UNPAID`) even when the customer has credit.
- **Offline**: equal-or-higher only (`EXCHANGE_LOWER_OFFLINE`), and any of `settle`, `cash_back`, `refund_mode`, `refund`, `approval` or a negative
  payment refuses it (`NO_CASH_OUT_OFFLINE` / `NO_CASH_OUT`). Time checks as an offline sale. Limit per shift: offline exchanges posted in the shift
  (`EXCHANGE_OFFLINE_LIMIT`, default 5). A failing one: savepoint rolled back, then a Draft Sales Invoice of the new lines (not posted), a PARIS Sync
  Issue type "Exchange" with the payload, and an audit row `exchange_sync_flagged` (branch set): the branch manager's daily report alert
  `EVENT_exchange_sync_flagged`, his Sync Issue list, and the owner's exceptions. A resent batch finds the same issue.
- **Permissions (D-097)**: `EXC-EXCHANGE`, `EXC-CASH-BACK`; default Grant to every cashier of the till (as a return); the owner's rule can Ask or Block.
- **Logged**: `exchange` (every exchange: ids, values, lines, direction, offline), `exchange_cash_back`, `exchange_sync_flagged`.
  Every row is complete in the owner's exceptions report (review 5 N03 / audit H02): employee, branch, transaction, action, before, after, reason,
  timestamp. The reason is the cashier's note, else what happened ("استبدال <id> على فاتورة <invoice>: ..."; a cash back adds its approval's reason or
  that it was within the owner's limit); a flagged offline exchange has before "made offline on the till" / after "not posted: waits for the branch
  manager's review" with the code and the review draft. Checks `owner_report_has_every_exch1_row`, `owner_report_exch1_rows_complete`.
- **Owner settings** (PARIS Settings, owner only, a fresh reason, logged as limit changes): `exchange_window_days` (14), `exchange_offline_limit` (5),
  `exchange_cash_limit` (500). The bootstrap carries the window and the offline limit to the till.
- **Screen**: button «استبدال» (the new pieces are the current cart), lookup online, scan of the returned pieces offline (cached list price as the
  safe estimate), store credit first, approval request, offline queue entry `kind: "exchange"` on the existing IndexedDB queue; the screen counts its
  own offline exchanges of the shift against the limit.

### Finding fixed on the way
`exceptions_report.row()` failed with AttributeError for the whole day when a `permission_rule` audit row (its `after` is the decision text) had no
amount: the owner's daily exceptions report could not open on a day the owner changed a permission rule. Proven by the runtime suite, fixed in
`_after_amount` (check `owner_exceptions_survive_a_permission_rule_row`).

### Not covered / limits
- The screen dialog is not browser-tested here (no browser in this environment); CI paris-pos-ui runs the existing screen checks only.
- An offline exchange with a negative payment gets no review draft (ERPNext refuses such a draft); its Sync Issue keeps the whole payload.
- A cross-branch exchange is refused (a cross-branch return with approval, then a sale, still works).
- Offline the screen does not know what was paid: it asks the new pieces to cost at least the cached list price of the returned ones (stricter
  than the server for a discounted piece). If a list price was lowered after the sale, an exchange can pass the screen and be flagged at sync.
- Test hygiene: the runtime suite disables its own TEST items when its checks are done, because later suites take "the first priced item by code"
  and the TEST-EXCH1 items sort first (this changed f17's choice and, through it, f22's daily purchase run; see docs/AGENT_STATUS.md).
