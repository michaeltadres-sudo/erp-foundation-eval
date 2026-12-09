# PARIS ERP: FIFO cost for the supplier claim report (P-09 / SUP-PL) — study from every angle

**Status: STUDY ONLY, NOT APPROVED, NOT IMPLEMENTED.** No code, no CI run, no migration, no setting changed, no real data read. Nothing here is approved for implementation; building it needs Michael's separate approval (D-069 D, D-071, D-072).
**Written:** 9 Dec 2026, by a read-only solution architect / accountant.
**Question (Michael, 9 Dec 13:48, ledger P-09):** switch the supplier-claim cost to FIFO "if it has no other dimensions". Study it from every angle and say plainly whether there are other dimensions that should change the decision.

**Sources read**

| Source | Version | What |
|---|---|---|
| Project docs | `origin/main` @ `cf8ec37` | `PARIS_CHANGE_LEDGER.md` (P-09 row, change-log 9 Dec 13:15–13:48), `PARIS_MASTER_PLAN.md` (D-015, D-025, D-026, D-034, D-035, D-052/D-054, D-069, D-071, D-072, G11) |
| Project docs | `origin/paris-study` @ `4b874d9` | `PARIS_ENTITY_ACTIVITY_DESIGN.md` (sections 1–2, BELLA flows a/b), `PARIS_AI_DESIGN.md`, `PARIS_AI_DESIGN_V3.md` (cost-based rules W-Q1/W-Q3, ageing) |
| `apps/paris_erp` | `origin/paris-audit` @ `65ad347` | `cost_guard.py`, `api/pos.py`, `pricing.py`, `returns.py`, `inventory.py`, `branch.py`, `blind.py`, `hooks.py`, `install.py` |
| ERPNext | tag `v16.60.0` (commit `886ab6a`, public repo, read-only clone) | files cited below, paths relative to `erpnext/` |
| Egyptian standards / tax | web search, 9 Dec 2026 | no official text of Egyptian Accounting Standard No. 2 found; see 2.5 |

**Conventions**

- `[SRC path:line]` = read in the source. `paris_erp` paths are relative to `apps/paris_erp/paris_erp/` on `paris-audit` @ `65ad347`.
- **UNVERIFIED** = not read in code, or cannot be known from code (law, tax, the accountant's view, Sahl internals).
- **Nothing was executed.** Every ERPNext behaviour below is a reading of the code. It stays unproven until the Owner Lab test named in section 6.8 passes on fake data.
- Note on the brief: `inventory.py` on `paris-audit` is the D-041 *access* inventory (who holds which role), not a stock module `[SRC inventory.py:1-2]`. There is no stock-valuation code in `paris_erp` today; the only cost code is `cost_guard.py`.
- Note on the current setting: no file on `main`, `paris-audit`, `paris-trial`, `paris-ci` or `paris-study` sets a valuation method (searched for `valuation_method`, `FIFO`, `Moving Average`, `allow_negative_stock`). So the lab sites run ERPNext's default, which is FIFO (setup wizard `[SRC setup/setup_wizard/operations/defaults_setup.py:32]`, `[SRC setup/setup_wizard/operations/install_fixtures.py:541]`; Company default `[SRC setup/doctype/company/company.json:1000-1005]`). A comment in `cost_guard.py` calls `get_incoming_rate` "the moving-average cost of an outgoing line" `[SRC cost_guard.py:29]`; that wording is only a comment, the lab is FIFO. **This is also UNVERIFIED in a running site** (test FT-01).

---

## 0. ملخص لمايكل (بالمصري البسيط)

1. **الرأي باختصار: اختيار FIFO صح، وأنا موافق عليه.** بس فيه **أبعاد تانية مهمة** لازم تعرفها. ولا واحد فيها بيقول "ارجع عن FIFO"، لكن كذا واحد منهم بيغير **إزاي** نبني تقرير المطالبة.
2. **أهم حاجة: FIFO في ERPNext مابيعرفش "القطعة دي من أنهي فاتورة".** هو بيشيل لكل صنف في كل مخزن طابور فيه (كمية + سعر) بس، من غير رقم الفاتورة. ولو فاتورتين ورا بعض بنفس السعر بيدمجهم. ولو نقلت بضاعة من المخزن للفرع، بيحسب متوسط الدفعات اللي اتنقلت ويدخلها الفرع كدفعة واحدة بسعر واحد. والجرد (تسوية المخزون) بيمسح الطابور كله ويخليه سطر واحد بالمتوسط. يعني: **FIFO بيطلع تكلفة صح في الدفاتر، لكن مايقدرش لوحده يقولك "القطعة دي من فاتورة رقم كذا بتاريخ كذا"** اللي إنت طالبها في نسخة المورد.
3. **الحل اللي بقترحه:** نسيب ERPNext يحسب التكلفة FIFO في الدفاتر، وإحنا نبني جوه البرنامج **"دفتر دُفعات"** (Lot Ledger) بيعيد تمثيل كل حركة بنفس قاعدة FIFO، بس بيشيل مع كل قطعة: رقم فاتورة الشراء وتاريخها والمورد والموسم وسعر المورد. والدفتر ده بيتبع القطعة لما تتنقل من فرع لفرع. وتقرير المطالبة بيتحسب منه. ده نفس اللي ERPNext بيعمله في تقرير "أعمار المخزون" (Stock Ageing)، فالفكرة مجربة.
4. **الحل التاني (أدق بس أتقل): "باتش" لكل فاتورة شراء.** كل فاتورة شراء تعمل رقم دفعة، والبيع ياخد أقدم دفعة أوتوماتيك من غير ما الكاشير يعمل حاجة. ميزته إنه بيشيل رقم الفاتورة جوه ERPNext نفسه. عيبه: أتقل في كل حركة (نقل، مرتجع، جرد)، وأي غلطة في الإعداد بتبوظ الحسابات، ولازم يتقرر لكل صنف **قبل أول حركة** عليه. **ماقترحوش دلوقتي**؛ ممكن نجربه بعدين على موديلات جديدة لمورد واحد.
5. **المتوسط المتحرك (Moving Average) مش مناسب لطلبك:** بيخلط سعر الفاتورة القديمة الغالية بالجديدة الرخيصة، فالخسارة على الدفعة القديمة بتستخبى جزئيًا، وده بالظبط اللي إنت رفضته.
6. **قرار لازم يتاخد قبل التشغيل الحقيقي:** طريقة التقييم على مستوى الشركة **ماتتغيرش** بعد أول حركة مخزن (الكود بيرفض). الحلو إن **التحويل من FIFO لمتوسط مسموح بعدين لكل صنف، لكن العكس ممنوع.** يعني FIFO هو الاختيار اللي يسيبلك باب رجوع.
7. **أبعاد تانية لازم تعرفها:**
   - **الضرايب والتضخم:** في وقت الأسعار بتزيد، FIFO بيطلع ربح أعلى في الدفاتر (لأن التكلفة أقدم وأرخص)، يعني ضريبة دخل أعلى شوية من المتوسط. ولما الأسعار بتنزل العكس. **قبول مصلحة الضرايب والمعيار المصري لـ FIFO: مش متأكد منه (UNVERIFIED)، لازم المحاسب يأكده.** ماقدرتش ألاقي نص رسمي للمعيار المصري رقم 2.
   - **سهل:** كل فرع عندك عليه برنامج سهل لوحده، والنقل بين الفروع بيتسجل "بيع جملة". يعني تكلفة البضاعة في الفرع في سهل = سعر الجملة مش سعر المورد. فالرصيد الافتتاحي **مايتاخدش من تكلفة الفروع في سهل**، لازم يتبني من فواتير الموردين.
   - **الجرد:** لو عملنا الجرد بـ "تسوية مخزون" العادية، طابور FIFO بيتمسح للصنف اللي فيه فرق. اقتراحي: فروق الجرد تتسجل كحركة صرف/إضافة مش تسوية.
   - **البيع بالسالب لازم يفضل ممنوع.** لو اتسمح، تكلفة القطع اللي اتباعت بالسالب بتبقى تقديرية ومش من دفعة حقيقية.
   - **المطالبة لازم تتجمد:** لو اتسجلت حركة بتاريخ قديم (زي فاتورة أوفلاين اتراجعت متأخر)، ERPNext بيعيد حساب التكلفة لكل اللي بعدها. فالتقرير لازم يتطلع بعد ما إعادة الحساب تخلص، وبعد ما يتسلم للمورد يتحفظ نسخة ثابتة منه.
   - **سعر المورد مش هو التكلفة في الدفاتر:** تكلفة FIFO فيها النقل والمصاريف (Landed Cost). المطالبة لازم تكون على **سعر الفاتورة بعد الخصم** بس، إلا لو إنت قررت غير كده.
   - **تعويض نزول السعر والمطالبة ممكن يتحسبوا مرتين على نفس القطعة.** لو المورد وافق يعوضك عن نزول السعر، القطع دي لازم تتحسب في المطالبة بالسعر الجديد، مش القديم.
   - **التحويلات الداخلية وBELLA:** نقل بين فروع نفس الشركة = حركة مخزن مش بيع، فمش بيدخل المطالبة أصلًا. البيع لشركة تانية في المجموعة بسعر جملة = بيع لعميل داخلي، ولازم يتشال من المطالبة، والقطعة تفضل شايلة رقم فاتورة المورد الأصلي.
8. **القرارات المطلوبة منك (التفاصيل في القسم 8):** (أ) FIFO للشركة قبل التشغيل؛ (ب) المطالبة من "دفتر الدفعات"؛ (ج) سعر المورد بدون نقل ومصاريف؛ (د) منع البيع بالسالب؛ (هـ) الجرد كحركات صرف/إضافة؛ (و) التعويض المتفق عليه بيغير تكلفة المطالبة؛ (ز) المرتجع بيرجع لنفس الدفعة اللي اتباع منها؛ (ح) المحاسب يأكد الضرايب.
9. **الحكم:** **نعم فيه أبعاد تانية، لكن ولا واحد فيها يغير قرار FIFO.** هي بتغير التنفيذ: FIFO في الدفاتر + دفتر دفعات للمطالبة + 5 إعدادات لازم تتقفل قبل التشغيل.

---

## 1. What FIFO in ERPNext really does

### 1.1 The mechanism

| Fact | Evidence |
|---|---|
| The valuation method is chosen per item, else per Company (v16 has a Company field "Default Stock Valuation Method", default FIFO, mandatory), else Stock Settings | `get_valuation_method` `[SRC stock/utils.py:525-534]`; `[SRC setup/doctype/company/company.json:1000-1005]`; `[SRC stock/doctype/stock_settings/stock_settings.json:120-123]` |
| The queue is kept **per item code per warehouse**: each new stock ledger entry starts from the previous entry of the same `(item_code, warehouse)` | `process_sle` key `(sle.item_code, sle.warehouse)` `[SRC stock/stock_ledger.py:1166-1183]` |
| A queue is a list of **bins `[qty, rate]`** and nothing else: no purchase invoice, no date, no supplier | `StockBin = list[float]  # [[qty, rate], ...]` `[SRC stock/valuation.py:7]`; `FIFOValuation` docstring "bins of [qty, rate]" `[SRC stock/valuation.py:55-61]`; the queue is stored as JSON text in `Stock Ledger Entry.stock_queue` ("FIFO Stock Queue (qty, rate)") `[SRC stock/doctype/stock_ledger_entry/stock_ledger_entry.json:233-236]`, written at `[SRC stock/stock_ledger.py:1300]` |
| An incoming quantity is appended at the end; **if the last bin has the same rate, the two are merged** | `add_stock` `[SRC stock/valuation.py:78-100]` (merge at line 89) |
| An outgoing quantity (a sale) consumes from the head of the queue (oldest first) | `remove_stock` with `index = 0` `[SRC stock/valuation.py:102-158]`; called from `update_queue_values` `[SRC stock/stock_ledger.py:2092-2137]` |
| **The bins a sale consumed are not stored.** `remove_stock` returns them, but `update_queue_values` discards the return value and keeps only the new queue and the value difference | `[SRC stock/stock_ledger.py:2121-2133]` |
| The cost of the sale line = the value that left the queue; it is written back to `Sales Invoice Item.incoming_rate` (`abs(stock_value_difference) / abs(actual_qty)`) | `update_outgoing_rate_on_transaction` `[SRC stock/stock_ledger.py:1888-1904]`, `update_rate_on_delivery_and_sales_return` `[SRC stock/stock_ledger.py:1946-1952]` |
| The gross profit report takes the buying amount of an `update_stock` invoice from the stock ledger, so it follows the FIFO cost | `get_buying_amount` → `calculate_buying_amount_from_sle` `[SRC accounts/report/gross_profit/gross_profit.py:903-930]` |

### 1.2 What moves between branches on a transfer

A Material Transfer Stock Entry takes its outgoing rate from `get_incoming_rate` with a negative qty `[SRC stock/doctype/stock_entry/stock_entry.py:2187-2195]`. For FIFO that pops the bins from a **copy** of the source queue and returns their **weighted average** `[SRC stock/utils.py:555-566]`. The target warehouse receives one entry at that single rate (`incoming_rate = valuation_rate`, `recalculate_rate = 1`) `[SRC stock/doctype/stock_entry/stock_entry.py:2994-3007]`.

Consequence, worked on fake numbers: the main warehouse holds `[[4, 200], [10, 150]]` (4 pieces left of invoice A at 200, 10 of invoice B at 150). Six pieces go to branch X. Outgoing rate = (4 × 200 + 2 × 150) / 6 = 183.33. Branch X's queue becomes `[[6, 183.33]]`. **From that moment ERPNext no longer knows that 4 of the 6 came from invoice A and 2 from invoice B.** The total value is right; the lot identity is gone. In a chain where goods are received centrally and then distributed, most pieces sold in a branch will have passed through at least one transfer.

### 1.3 How lots mix (all the ways lot identity is lost inside ERPNext)

| Event | What happens to the queue | Evidence |
|---|---|---|
| Two consecutive purchases at the same rate | merged into one bin | `[SRC stock/valuation.py:89-90]` |
| Transfer out of a warehouse that spans two bins | target gets one blended bin | 1.2 |
| Sales return | re-enters at the **original sale's average outgoing rate** (`abs(stock_value_difference / actual_qty)` of the original ledger row), appended at the **end** of the queue, i.e. sold last | `get_rate_for_return` `[SRC controllers/sales_and_purchase_return.py:937-1000]` (select field at 961-966); `recalculate_rate = is_return` `[SRC controllers/selling_controller.py:898]`; `add_stock` appends `[SRC stock/valuation.py:78-100]` |
| Cross-branch return (D-025 #2) | same rate as above (the filter for a sales return does not restrict the warehouse) and the piece enters the **receiving** branch's queue | `[SRC controllers/sales_and_purchase_return.py:1117-1145]`; `i.warehouse = profile.warehouse` `[SRC api/pos.py:1088-1091]` |
| Stock Reconciliation (a count with a difference) | the whole queue of that item-warehouse is **replaced by one bin** `[[qty, rate]]` | `[SRC stock/stock_ledger.py:1250-1268]`; rows whose qty and rate did not change are dropped first `[SRC stock/doctype/stock_reconciliation/stock_reconciliation.py:586-637]` |
| Purchase return to the supplier | removes the bin whose rate equals the returned rate, else the oldest bin | `[SRC stock/valuation.py:126-135]`, flag from `is_return_purchase_entry` `[SRC stock/stock_ledger.py:2143-2150]` |
| Negative stock (if allowed) | a negative bin is kept; the next purchase overwrites it with its own rate | `[SRC stock/valuation.py:92-100, 146-151]` |
| Landed cost voucher on a purchase | the purchase row's `valuation_rate` is recomputed (net rate + taxes in valuation + landed cost) and every later entry of those item-warehouses is reposted | `[SRC controllers/buying_controller.py:782-793]`, `[SRC stock/doctype/landed_cost_voucher/landed_cost_voucher.py:492-535]` |

### 1.4 FIFO is an accounting assumption, not the physical piece

FIFO assumes the oldest piece leaves first. In a clothing shop the customer takes whichever piece is on the rail; a re-ordered model is often hung together with the old one. So "the piece sold came from invoice A" is **an assumption applied consistently**, not a physical fact. For a supplier claim that is acceptable only if the supplier accepts the convention (decision D-F9). No method short of a per-lot label scanned at the till gives the physical truth (1.6).

### 1.5 Does ERPNext FIFO identify "which lot a sold piece came from" well enough for a supplier claim?

**No, not by itself.** It gives the right *cost value* of each sale under the FIFO convention, but:

1. bins carry no purchase invoice number, date, supplier or season (1.1);
2. consumed bins are not stored, they can only be reconstructed by comparing the queue before and after (1.1);
3. lot identity is lost on every transfer that spans two bins, on equal-rate merges, on counts by Stock Reconciliation, and returns come back at a blended rate (1.3);
4. the rate of a bin is the **valuation rate** (includes freight / landed cost and non-recoverable taxes) `[SRC controllers/buying_controller.py:782-793]`, not the supplier's invoice price that a claim must show.

What it *does* give reliably: within one warehouse with no transfers, no counts and no returns, the cost of each sale equals the cost of the oldest remaining purchase(s). That is the rule Michael chose; the claim needs the same rule applied to tagged lots (section 6).

### 1.6 Comparison: FIFO, Moving Average, Batch per purchase lot

Fake example used for all three: model M (one size and colour), supplier S. Invoice A, 1 Mar: 10 pieces at 200. 4 sold at 350 in March. Invoice B, 1 Apr: 10 pieces at 150 (price drop of 50). 6 more sold at 180 in April.

| | FIFO (ERPNext queue) | Moving Average | Batch per purchase lot |
|---|---|---|---|
| Cost of the 6 April sales | 200 each (invoice A pieces) | (6 × 200 + 10 × 150) / 16 = 168.75 | 200 each if the oldest batch is picked |
| Claim on those 6 at 180 | 6 × 20 = 120 (against A's price) | 0 (sale 180 > 168.75): the loss on lot A is **hidden** | 6 × 20 = 120, and the batch carries invoice A |
| Lot identity stored in ERPNext | no (1.5) | no | **yes**: the Batch records `supplier`, `reference_doctype`, `reference_name` `[SRC stock/doctype/batch/batch.json:111-132]`; batch-wise valuation is on by default for a new batch `[SRC stock/doctype/batch/batch.py:200-212]` |
| Survives transfers | blended (1.2) | blended (one average per warehouse) | yes: the bundle moves with the transfer `[SRC stock/doctype/stock_entry/stock_entry.py:3016-3019]` |
| Cashier effort | none | none | none **if** batches are auto-picked: Stock Settings "Auto create Serial and Batch Bundle for outward" (default on) and "Pick Serial / Batch Based On" FIFO `[SRC stock/doctype/stock_settings/stock_settings.json:349-362]`, used for Sales Invoice / POS Invoice `[SRC controllers/stock_controller.py:614-621]`. Physical accuracy then is the same assumption as FIFO; true accuracy needs a per-batch label scanned at the till |
| Stock / back-office effort | normal | normal | every purchase line creates a batch; every transfer, return, count and purchase return carries a Serial and Batch Bundle; counts must be per batch; more documents and more places where a wrong batch breaks the numbers |
| Decide before transactions | company default yes (section 4) | yes, and it is the one-way door | `has_batch_no` cannot be changed on an item with submitted transactions `[SRC stock/doctype/item/item.py:1203-1253]` |
| Fit with `paris_erp` today | the POS API sends no batch; nothing to change | same | the POS API would rely on auto-pick; returns, cross-branch returns, offline sync and the review draft would all have to be tested with bundles; `cost_guard` would need the bundle's rates (`avg_rate`, incoming rate) added to its census |

**Recommendation:** FIFO valuation in ERPNext **plus** a PARIS Lot Ledger for the claim (section 6). Not Moving Average: it defeats Michael's stated goal (P-09 13:48: "a loss on an older dearer lot is never hidden by a later cheaper purchase"). Not Batch now: highest accuracy of identity, but it adds weight to every stock document and to the cashier code before the chain is even live; keep it as a later option for **new** item codes (fashion models are re-coded each season, so a new season's items could start with batches without touching old ones).

---

## 2. Accounting effects

### 2.1 COGS and gross profit volatility

- FIFO cost of sales moves in steps: it stays at the old lot's price until that lot is exhausted, then jumps. Moving Average moves gradually. On a single model the gross margin per sale is therefore more "lumpy" under FIFO (in the example: 200 then 150 instead of 168.75 flat).
- Over a full sell-through of the same purchases, total COGS is the same under both methods; only the timing between periods differs.
- **Inflation dimension (Egypt):** when purchase prices rise, FIFO charges older, cheaper costs to sales, so reported gross profit (and taxable profit) is **higher** than under Moving Average while stock is held; inventory on the balance sheet is closer to current prices. When prices fall (Michael's price-drop case), the opposite: FIFO profit is lower at first. The size of the effect depends on how long stock is held and on the price trend; it was not measured. **The tax consequence is UNVERIFIED** and is for the accountant (D-F8).

### 2.2 Inventory valuation on the balance sheet

FIFO values the remaining stock at the most recent purchase costs. For a season-end with old dear stock left, FIFO keeps that stock at its old cost; any write-down to net realisable value is a separate accounting entry that neither method does automatically (UNVERIFIED whether an Egyptian write-down rule applies; for the accountant).

### 2.3 Consistency with the books kept in Sahl

- The valuation method used by Sahl is **UNVERIFIED** (not in the repo; Sahl was not read).
- As Michael has described, each branch runs its own Sahl, and goods moved between branches are entered as a wholesale sale in the sending branch and a purchase in the receiving one. So a branch's cost in Sahl is the **internal wholesale price**, not the supplier's price, and the sending branch books a "profit" on its own sister branch. Neither can be carried into ERPNext as supplier lot cost, and those internal "sales" must never be imported as sales (they would pollute every margin and the claim).
- Changing method at migration is a change of accounting policy for the first ERPNext year; the comparison with last year's Sahl figures will not be like-for-like. For the accountant (D-F8).

### 2.4 Opening balances migration (at what cost per lot)

- **Stock Reconciliation cannot create a multi-lot opening queue**: it writes one bin per item-warehouse (1.3). A FIFO opening that keeps lots must be posted as **Stock Entries of type Material Receipt with "Is Opening = Yes"** `[SRC stock/doctype/stock_entry/stock_entry.json:530-533]`, one per lot, in purchase-date order (oldest first, so the queue order is right), dated before go-live. **UNVERIFIED** that Material Receipt with `is_opening` posts to the opening account as wanted (FT-22).
- **Which lots make up the opening stock?** Under FIFO, what is left on hand is by definition the **newest** purchases. So per model: take the counted on-hand quantity at go-live and walk the supplier purchase invoices **from the newest backwards** until the quantity is covered; each invoice line used becomes one opening lot (supplier price, invoice number and date, season). This needs the supplier invoices (from Sahl or paper), not the branches' Sahl costs (2.3).
- Branch split: the walk is done for the group; the resulting lots are then allocated to the branches by their counted quantities. Any allocation is an assumption (nobody knows which branch holds which invoice's pieces). Proposal: give each branch its share of every lot pro rata, rounded to whole pieces (D-F10). Simple and neutral.
- Lots whose invoice cannot be found: opening lot with supplier "UNKNOWN", excluded from supplier claims and listed (owner-only) so Michael can complete them by hand.
- Master plan gate **G11 "Sahl data imported and reconciled" is "Not met"** `[DOC PARIS_MASTER_PLAN.md:332]`; this study adds a lot dimension to G11.

### 2.5 Egyptian tax and accounting acceptance of FIFO

**UNVERIFIED.** A search on 9 Dec 2026 found the Financial Regulatory Authority's library of Egyptian Accounting Standards (for example the standards and their amending decrees hosted on fra.gov.eg), but **not the text of Egyptian Accounting Standard No. 2 (Inventories)**, and no official text on the treatment of inventory valuation for income tax. The generally held view that Egyptian standards follow IAS 2 (FIFO or weighted average allowed, LIFO not) was **not** confirmed from an official source here. ERPNext also offers LIFO `[SRC stock/doctype/stock_settings/stock_settings.json:123]`; it must not be chosen. The accountant confirms (a) FIFO is accepted for the books and for tax, (b) a change from Sahl's method is allowed and how it is disclosed, (c) the treatment of an agreed price-drop compensation from a supplier (reduction of cost of the remaining stock, or other income) (D-F8).

### 2.6 Effect on D-034 cost visibility and `cost_guard`

- Who may see costs does not change: D-034 / D-035 (figures by owner grant, blind during shift) and RA-15 (`cost_guard`: purchase cost and valuation only for PUR-VIEW holders) `[SRC cost_guard.py:1-12, 94-104]`. The claim report is owner-only (P-09) and its supplier version leaves only by Michael's action.
- **FIFO adds a cost channel that `cost_guard` does not name.** `Stock Ledger Entry.stock_queue` is a list of purchase costs `[SRC stock/doctype/stock_ledger_entry/stock_ledger_entry.json:233-236]`. `cost_guard.COST_FIELDS` covers Item, Sales / POS Invoice Item, Delivery Note Item, Packed Item only `[SRC cost_guard.py:21-22]`; Stock Ledger Entry is only branch-scoped (`q_stock_ledger_entry`) `[SRC branch.py:209, 266; hooks.py:134]`. PARIS staff never hold Stock User (`NOT_WITH_STAFF`) `[SRC cost_guard.py:91]`, so they probably cannot read the doctype at all — **UNVERIFIED, test FT-25**. And the census regex `CENSUS_WORDS` does not contain `stock_queue` or `fifo` `[SRC cost_guard.py:86]`, so a new whitelisted function that returns a FIFO queue would not be caught by the A2_I09 census unless it also mentions "valuation". Add `stock_queue|fifo|queue` to the census when this is built.
- The PARIS Lot Ledger (section 6) holds supplier prices per lot: it is a cost store and must be owner / PUR-VIEW only on every route (REST, report view, export, print, search), like RA-10 purchase documents (D-052 (4), D-054 B).

---

## 3. Operational effects

| # | Situation | What ERPNext does under FIFO | Effect on the claim | Proposal |
|---|---|---|---|---|
| O-1 | **Offline POS sale, synced later and posted cleanly** | the PARIS API posts it with `posting_date = today()` and the current time `[SRC api/pos.py:652-654]`, so it is **not** backdated; it consumes the queue at sync time | the piece is attributed to the lot at the head of the queue at sync time, not at sale time. Inside one branch over a day this rarely changes the lot | accept; documented |
| O-2 | **Offline sale that failed and became a review draft** | the draft keeps the offline date and time with `set_posting_time = 1` `[SRC api/pos.py:1579-1626]`; when someone submits it later it is **backdated** and ERPNext reposts every later entry of that item-warehouse (`future_sle_exists` → Repost Item Valuation) `[SRC controllers/stock_controller.py:2185-2214, 2823-2860]` | every later sale of that item in that branch may move to another lot; `Sales Invoice Item.incoming_rate` is rewritten by the repost `[SRC stock/stock_ledger.py:1946-1952]` | claim computed only when no repost is pending; issued claims frozen (6.6); Stock Settings "Role allowed to create / edit back-dated transactions" set to an owner-controlled role `[SRC stock/doctype/stock_ledger_entry/stock_ledger_entry.py:408-430]` |
| O-3 | **Cross-branch return** (D-025 #2, D-026 #3) | the return enters the receiving branch at the original sale's cost (1.3), posted today `[SRC api/pos.py:1088-1094]` | the original sale's claim lines must be reversed by link (`return_against` + `sales_invoice_item`), not by FIFO; the returned piece then sits in the receiving branch still tagged with its original lot | Lot Ledger rule R-4 (6.3) |
| O-4 | **Sales return in the same branch** | re-enters at the original's average cost, at the end of the queue | same as O-3 | R-4 |
| O-5 | **Purchase return to the supplier** | removes the bin with the same rate, else the oldest (1.3) | the returned pieces are not sales; they must leave **their own lot** (the `return_against` invoice line), from the warehouse that physically holds them | R-5 (6.3) |
| O-6 | **Internal transfer, same legal entity** (BELLA flow b1, branch to branch) | Stock Entry at cost; lot identity blended (1.2) | not a sale, never in the claim; the Lot Ledger moves the tagged pieces to the target (R-3) | the entity design already recommends Stock Entry at cost for same-entity moves `[DOC PARIS_ENTITY_ACTIVITY_DESIGN.md §2.2 b1]` |
| O-7 | **Internal sale to another legal entity at wholesale price** (BELLA flow a, or PARIS → DONNA in another entity) | a real Sales Invoice to an internal customer and a Purchase Invoice from an internal supplier `[DOC PARIS_ENTITY_ACTIVITY_DESIGN.md §2.1]`; the buyer's FIFO lot is at the transfer price | must be **excluded** from the claim (Michael's rule 2); the buyer's lot is an internal purchase, not a supplier lot. The original supplier lot tag must follow the piece through the invoice pair (`inter_company_invoice_reference` `[SRC accounts/doctype/purchase_invoice/purchase_invoice.json:204-210]`) | R-6 (6.3). Also: never record a same-entity branch move as a sale (the Sahl habit, 2.3) — a server rule refuses a Sales Invoice to an internal customer that represents the same company unless it is ERPNext's internal-transfer path |
| O-8 | **Stock count** | Stock Reconciliation collapses the queue of each item-warehouse with a difference (1.3) | lot tags lost in ERPNext (the Lot Ledger can still apply R-7) | post count differences as Material Issue (shortage) / Material Receipt (surplus) Stock Entries from a PARIS count screen, so the queue stays intact (D-F6); a count surplus is a lot with no supplier, never claimed |
| O-9 | **Negative stock** | allowed only if Stock Settings or the item allows it `[SRC stock/stock_ledger.py:3125-3130]`; with it the queue keeps a negative bin and the oversold pieces are valued at a fallback rate (`get_fallback_rate`: "This should only get used for negative stock") `[SRC stock/stock_ledger.py:2203-2216]` | an oversold piece has no lot; claims on it would be invented | **must stay disallowed** (Stock Settings default off `[SRC stock/doctype/stock_settings/stock_settings.json:166-171]`, and no item override). The PARIS POS already refuses a sale beyond the branch stock (`INSUFFICIENT_STOCK`) `[SRC api/pos.py:611-615]`; desk documents rely on the ERPNext setting (FT-12) |
| O-10 | **Landed costs (freight) on lots** | the purchase valuation rate includes landed cost; later entries reposted (1.3) | the FIFO bin rate ≠ supplier price | the claim uses the supplier's net invoice price, not the valuation rate (D-F3) |
| O-11 | **Discounts on purchase invoices** | line discount and header discount are inside `base_net_amount`, hence inside the valuation rate `[SRC controllers/buying_controller.py:761, 782-793]` | the right supplier price is the **net** rate after both discounts | lot supplier price = `base_net_rate` of the Purchase Invoice Item (after line and header discount, before VAT and landed cost). A later supplier credit for price (debit note without goods) adjusts the lot price in the Lot Ledger; how ERPNext books such a note on valuation is **UNVERIFIED** (FT-18) |
| O-12 | **Multiple suppliers for one model** | one queue per item-warehouse mixes suppliers | each lot keeps its supplier; the claim is per supplier; price-drop compensation only between lots of the **same** supplier | 6.2 |
| O-13 | **Model re-coded, or re-bought** | a new item code has its own queue; a re-buy under the same code is a new bin (or merged if same rate as the last bin) | a re-coded model would escape the price-drop table and the "last purchase price" column | a PARIS "model key" (template + supplier style code) links codes; re-buys are separate lots in the Lot Ledger even at the same price (D-F11) |
| O-14 | **Same item twice on one POS invoice** | FIFO-specific: if a document consumes the same item-warehouse on two lines, ERPNext queues a background repost for it (`repost_required_for_queue`) `[SRC controllers/stock_controller.py:2702-2727]`; the PARIS POS does not merge lines `[SRC api/pos.py:573-588]` | none on the claim; a performance cost (section 5) | merge identical item lines in the POS API when building the invoice, or accept (FT-15) |

---

## 4. Hard constraint: decide before go-live

| Level | Rule in code | Consequence |
|---|---|---|
| Stock Settings default | `cant_change_valuation_method`: refused if **any** non-cancelled stock ledger entry exists for an item without its own method `[SRC stock/doctype/stock_settings/stock_settings.py:181-203]` | after the first stock movement the global default is frozen |
| Company default (v16) | same rule per company (any stock ledger entry of that company for an item without its own method) `[SRC setup/doctype/company/company.py:198-222]` | each legal entity (D-069 A) must have its method set when it is created |
| Item | `valuation_method` is a restricted field once the item has submitted documents `[SRC stock/doctype/item/item.py:1203-1253]` — **except** that a change **to Moving Average is allowed** ("Allow to change valuation method from FIFO to Moving Average not vice versa") `[SRC stock/doctype/item/item.py:1227-1229]` | FIFO → Moving Average stays possible later per item; Moving Average → FIFO is not |
| Item `has_batch_no` | restricted the same way `[SRC stock/doctype/item/item.py:1203-1214]` | batch tracking must be decided per item before its first movement |
| New items | the restriction only applies to items with transactions; a new item code can be given its own method or batches at creation | the "decide before go-live" rule is hard for the company default and for existing items; new season codes keep a door open |

**Conclusion:** FIFO is the reversible choice (an item can later fall back to Moving Average); Moving Average is the one-way door. Set "Default Stock Valuation Method = FIFO" on every Company and in Stock Settings before the first real stock entry, and record it as a go-live checklist item (D-F1). The lab sites are FIFO already by default (FT-01 to confirm).

---

## 5. Performance and risks

### 5.1 Reposting on a busy chain

- Any backdated stock entry, cancellation or landed cost voucher creates a Repost Item Valuation, processed in the background by `run_parallel_reposting` every 15 minutes and `repost_entries` in the hourly maintenance queue `[SRC hooks.py:505-510, 523-526]`; item-based reposting is on by default `[SRC stock/doctype/stock_reposting_settings/stock_reposting_settings.json:58-67]`. This happens under **both** methods; FIFO is not more expensive per entry by design, it stores a JSON queue on every ledger row (`stock_queue`), which is short for clothing (few lots per variant per branch).
- FIFO-only extra: O-14 (same item twice in one document → background repost).
- PARIS sources of backdating: review drafts (O-2), manual desk corrections, landed cost vouchers entered after sales, cancellations. Online and cleanly synced offline sales are posted "now" (O-1), which keeps reposts rare.
- Order of magnitude (estimate, not measured): a repost walks every later ledger row of the affected item-warehouses; with a few hundred sales a day per branch and a few lines per model, a typical repost touches tens to hundreds of rows. A landed cost voucher on a large purchase that was already distributed to all branches touches every branch warehouse of every item on it. Must be measured in the lab (FT-28).
- Option: Stock Reposting Settings "Limit timeslot for Stock Reposting" to run reposts at night `[SRC stock/doctype/stock_reposting_settings/stock_reposting_settings.json:58-61]`; then costs and claim figures are provisional during the day.

### 5.2 Risks

| # | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| RK-1 | Valuation method left at a wrong value at go-live (e.g. a Company created by hand with Moving Average) | low / high, irreversible for existing items | go-live checklist check per Company (FT-02) |
| RK-2 | Claim report read from `incoming_rate`: changes after a repost; blended after transfers; no invoice number | high / high (wrong or disputed claims) | Lot Ledger + frozen snapshots (6.6) |
| RK-3 | Counts by Stock Reconciliation wipe the queue | high if staff use the standard screen | count via Stock Entries (O-8); Stock Reconciliation restricted to the owner / accountant |
| RK-4 | Negative stock enabled "temporarily" to unblock a sale | medium / high | owner-only setting; exceptions report entry when changed (pattern of D-034 logging) |
| RK-5 | Double recovery: price-drop compensation plus a claim on the same pieces at the old price | medium / high (supplier dispute, trust) | effective cost rule R-9 (6.4) |
| RK-6 | Supplier rejects the FIFO convention ("that piece was from my new cheap lot") | medium / medium | the supplier version shows the convention in one line and the invoice per lot; Michael agrees the convention with each supplier (D-F9) |
| RK-7 | Opening lots reconstructed wrongly (missing invoices, Sahl branch costs used by mistake) | high / medium for the first season only | newest-first walk from supplier invoices (2.4); unknown lots excluded and listed |
| RK-8 | Inflation raises FIFO profit and tax | depends on prices | accountant (2.1, D-F8) |
| RK-9 | Lot Ledger and ERPNext COGS diverge and nobody notices | medium / medium | daily tie-out check per item-warehouse of quantity and value (FT-27) |
| RK-10 | New cost channel `stock_queue` / Lot Ledger read by staff | low / high (RA-15 class) | 2.6 census and permission tests (FT-25, FT-26) |

---

## 6. Supplier-claim report design under FIFO

### 6.1 Principle

ERPNext keeps the **books** at FIFO. A PARIS **Lot Ledger** gives each piece its lot. It is a deterministic replay of the stock ledger (quantities, warehouses, timestamps and voucher links only), applying the **same FIFO rule per item per warehouse**, but with tagged lots and with explicit rules where ERPNext blends. ERPNext's own Stock Ageing report already does the same kind of replay: `FIFOSlots` recomputes dated slots from the ledger and carries slots across warehouses on transfers (`transferred_item_details`) `[SRC stock/report/stock_ageing/stock_ageing.py:286-300, 593-600]`. That is the model to copy (inside `paris_erp`, no core change).

A lot = one Purchase Invoice Item line (or one opening lot, 2.4) with: lot id, supplier, purchase invoice number and date, item code, model key, size, colour, season (from the purchase invoice, P-09 rule 4), supplier unit price (`base_net_rate`), quantity received, warehouse received.

Why not simply read `stock_queue` or diff queues: no lot ids (1.5); blended on transfer; collapsed on count; and the report would change silently after every repost.

### 6.2 Data captured at purchase (prerequisites)

| Field | Where | Note |
|---|---|---|
| season (Summer / Winter / …) | Purchase Invoice Item custom field, mandatory, copied to the lot | P-09 rule 4 |
| model key | Item template + supplier style code (custom field) | O-13 |
| supplier unit price | `base_net_rate` | O-10, O-11 |
| landed cost share | kept separately on the lot (owner version only) | D-F3 |

### 6.3 Replay rules (exact matching of each sale to its consumed lot(s))

| Rule | Event | Lot Ledger action |
|---|---|---|
| R-1 | purchase receipt (Purchase Invoice with update stock, or Purchase Receipt) | new lot slot at the end of the `(item, warehouse)` queue; never merged with another lot, even at the same price |
| R-2 | sale (Sales Invoice / POS, `update_stock`) | consume from the head of the queue (oldest first); write one **consumption row** per lot touched: sale invoice, line (`sales_invoice_item`), lot id, qty, lot supplier price, actual net sale price per piece, customer, internal / external flag |
| R-3 | transfer (Stock Entry, same entity) | consume FIFO from the source queue and append **the same lot slots** (not a blend) to the target queue, keeping their original order and lot ids |
| R-4 | sales return (same or cross branch) | **reverse the original consumption rows** of that line (`return_against` + `sales_invoice_item`), quantity for quantity; the returned pieces re-enter the receiving warehouse as slots with their **original lot ids**, appended at the end (mirrors ERPNext's position, 1.3) |
| R-5 | purchase return | remove pieces from **the returned lot** (`return_against` line) in the warehouse of the return; if that warehouse does not hold enough of that lot, take the rest of that lot from the other warehouses only if a transfer was made, else flag "purchase return without lot stock" (owner review) |
| R-6 | inter-entity sale / purchase pair (internal customer / internal supplier) | the selling side consumes FIFO and marks the rows **internal** (never claimed); the buying side receives slots carrying the **original supplier lot id** plus the internal invoice as a second reference |
| R-7 | count difference | shortage: consume FIFO as **shrinkage** (not a sale, never claimed); surplus: slot of lot "COUNT-SURPLUS", no supplier, never claimed |
| R-8 | cancellation of any document | its rows are removed and the affected `(item, warehouse)` queues replayed from that point (the same trigger as an ERPNext repost) |
| R-9 | agreed price-drop compensation (6.4) | the lot's **effective claim price** for the pieces counted in that compensation becomes the new price; pieces sold before the drop keep the old price |

Sale price used: the line's net rate per piece after line and invoice-level discount (`base_net_rate`), without VAT; loyalty redemption and gift cards are means of payment, not price (consistent with the cashier code that books them separately `[SRC returns.py:49-59]`). **UNVERIFIED** how ERPNext spreads the invoice discount into `base_net_rate` for POS invoices with `apply_discount_on = Grand Total` `[SRC api/pos.py:655-656]`; FT-16.

### 6.4 Price-drop compensation table

Trigger: a new Purchase Invoice line of the **same supplier** and the **same model key** at a lower supplier price than an earlier lot of that model that still has pieces.

| Column | Value |
|---|---|
| Model, size, colour | from the lot |
| Old lot | invoice number, date, old price |
| New lot | invoice number, date, new price |
| Remaining old-lot qty at the moment of the new purchase | sum across **all warehouses of the entity** (and, per R-6, pieces passed to another group entity but not yet sold there) of slots of the old lot at the new invoice's posting timestamp |
| Difference | old price − new price |
| Compensation | remaining qty × difference |
| Later outcome (owner version) | of those pieces: sold later (qty, at what price), returned to the supplier, still in stock |
| Status | Proposed → Agreed / Rejected (Michael's action), with the agreed amount and date |

Rules: (a) several drops on one model stack in order (each new cheaper lot compares with every older lot that still has pieces); (b) a price **rise** creates nothing; (c) a drop between **different** suppliers creates nothing; (d) once Agreed, R-9 applies so the same pieces are not claimed again at the old price; (e) the "moment" is the posting timestamp of the new invoice, so a backdated invoice changes the table: computed only when no repost is pending (6.6).

Worked check on the fake example (1.6): at invoice B, 6 pieces of lot A remain → compensation 6 × 50 = 300. If Agreed, the 6 April sales at 180 have effective cost 150 → no further claim. If Rejected, they are claimed at 6 × (200 − 180) = 120.

### 6.5 The two versions

| | Owner version | Supplier version |
|---|---|---|
| Who | owner only (D-034, RA-10/RA-15) | produced and sent only by Michael's action (P-09) |
| Rows | every consumption row of the season's lots, grouped by supplier → model → size / colour → lot | only claimable rows: external sales (retail and external wholesale) with net sale price ≤ effective lot price, returns netted |
| Columns | lot invoice no / date, lot price, **last purchase price beside it** (P-09 13:48), landed cost share, sale price, difference, claim, revenue, margin, branch, customer type, internal rows (shown, marked excluded), shrinkage, compensation status | model, size, colour, quantity, purchase invoice number and date, purchase price, actual sale price (wholesale or loss), difference, claim total; one line stating the convention ("pieces are matched to your invoices oldest first") — **no** revenue, margin, branch, customer or cost-of-other-suppliers column |
| Season | the lot's season, not the sale date | same |
| Returns | netted per original line (R-4) | netted |
| Exclusions | shown with reason | absent |

### 6.6 Freezing and reproducibility

- The report runs only when no Repost Item Valuation is queued or running for the items involved; otherwise it says "provisional".
- Issuing a supplier version stores a **snapshot** (rows, totals, Lot Ledger version, hash, who, when) as an owner-only record; later reposts never change an issued claim; a re-run shows the difference against the snapshot.
- After a season's claims are settled, Stock Settings "Stock frozen up to" `[SRC stock/doctype/stock_settings/stock_settings.json:193-195]` (or a stock closing) can lock the period (D-F7).
- Daily tie-out: per item-warehouse, Lot Ledger quantity = ERPNext `qty_after_transaction`; Lot Ledger value at valuation rates vs ERPNext `stock_value` within a tolerance explained by blended transfers and returns (RK-9).

### 6.7 Edge cases

| # | Case | Expected handling |
|---|---|---|
| E-1 | a sale consumes two lots in one line | two consumption rows, each judged against its own lot price |
| E-2 | a piece of a dear old lot is returned after the new cheap lot arrived | R-4: back to the old lot; the claim row is reversed; if re-sold later, judged against the old lot (or its effective price) |
| E-3 | cross-branch return of a piece the receiving branch never had | R-4 slot created in the receiving branch with the original lot id |
| E-4 | partial return of a multi-lot line | which lot gets the piece back is a convention. **Decision needed** (D-F5); proposal: reverse pro rata to the lots of that line |
| E-5 | same price re-buy from the same supplier | separate lots (R-1); no price-drop row |
| E-6 | sale at exactly the lot price | claimed (P-09 rule 1: "at or below") with difference 0, so the supplier sees it; or hidden? **Decision** (D-F4) |
| E-7 | 100 % discount / gift | sale price 0: claimed only if Michael says so (D-F4) |
| E-8 | lot from an internal supplier (BELLA product bought by PARIS in another entity) | never a supplier claim; BELLA's own costing (section 7) |
| E-9 | opening lot with unknown invoice | excluded, listed (2.4) |
| E-10 | offline draft submitted days later (O-2) | provisional until reposts finish; snapshot rules |
| E-11 | landed cost voucher after sales | valuation changes; supplier price and claim unchanged (D-F3) |
| E-12 | item re-coded mid-season | model key links; lots stay on their item codes |
| E-13 | a purchase invoice cancelled and re-entered | R-8 replay; lot id changes; any snapshot that referred to it is flagged |
| E-14 | sale in an entity other than the one that bought the lot (via R-6) | claimable if external; shows the original supplier invoice |

### 6.8 Test plan (fake data only, Owner Lab / CI, D-072 green lane)

| Id | Test | Pass when |
|---|---|---|
| FT-01 | read the lab site's Stock Settings and Company valuation method | both FIFO |
| FT-02 | try to change the Company / Stock Settings method after one stock entry | refused with the message of 4 |
| FT-03 | Item FIFO → Moving Average with transactions; then back to FIFO | first allowed, second refused (`item.py:1227-1229`) |
| FT-04 | the fake example of 1.6 under FIFO | `incoming_rate` of the April sales = 200; GL COGS matches |
| FT-05 | same example, Lot Ledger | 6 consumption rows on lot A; claim 120 |
| FT-06 | two same-rate consecutive purchases | ERPNext one bin; Lot Ledger two lots |
| FT-07 | transfer spanning two lots (1.2) | ERPNext target one bin 183.33; Lot Ledger target 4 × A + 2 × B |
| FT-08 | sale in the branch after FT-07 | Lot Ledger claim per lot correct; ERPNext cost 183.33; tie-out explains the difference |
| FT-09 | same-branch return of a lot-A piece after lot B arrived | return enters at the original cost at queue end; Lot Ledger reverses the claim row |
| FT-10 | cross-branch return via the PARIS API (with approval) | piece in receiving branch, original lot id, claim reversed |
| FT-11 | purchase return of lot A from a branch that holds mixed lots | Lot Ledger removes lot A only; ERPNext bin chosen by rate recorded |
| FT-12 | desk Sales Invoice beyond stock with negative stock off | refused |
| FT-13 | stock count with a shortage via the proposed Stock Entry route | queue intact; Lot Ledger shrinkage row, no claim |
| FT-14 | stock count via Stock Reconciliation (to document the risk) | queue collapsed to one bin (1.3) |
| FT-15 | POS invoice with the same item on two lines | measure whether a background repost is queued |
| FT-16 | POS invoice with an invoice-level discount | `base_net_rate` per line equals the expected net price |
| FT-17 | landed cost voucher after sales | valuation and COGS change; claim unchanged |
| FT-18 | supplier debit note for price only | how ERPNext books it; Lot Ledger price adjusted |
| FT-19 | review draft submitted with an old posting time | Repost created; report shows "provisional" until done; issued snapshot unchanged |
| FT-20 | price drop, same supplier | compensation row = remaining qty × difference, across all branches |
| FT-21 | price drop, different supplier; price rise | no row |
| FT-22 | opening lots via Material Receipt "Is Opening" oldest-first | queue has the lots in order; opening account used |
| FT-23 | inter-entity sale at wholesale then external sale in the buying entity | first excluded; second claimable with the original supplier invoice |
| FT-24 | same-entity branch move attempted as a sale to an internal customer | refused by the proposed rule (O-7) |
| FT-25 | PARIS cashier / branch manager reads Stock Ledger Entry `stock_queue` by every route (REST v1/v2, getdoc, get_list, report view, export) | refused |
| FT-26 | same staff read the Lot Ledger and the claim snapshots by every route | refused; owner allowed |
| FT-27 | daily tie-out on a 30-day fake data set with transfers, returns and counts | quantities equal; value differences fully explained |
| FT-28 | performance: 10 branches × 300 sales/day for 30 days, then one backdated draft and one landed cost voucher | repost time and Lot Ledger replay time recorded |
| FT-29 | Agreed compensation then later loss sales on the same pieces | no double claim (R-9) |
| FT-30 | partial return of a multi-lot line | follows the rule chosen in D-F5 |

---

## 7. Side effects on other planned features

| Feature | Effect of FIFO + Lot Ledger |
|---|---|
| Leakage hunter "sales below cost" (PARIS AI use case 1; rules W-Q1 zero cost, W-Q3 price below cost `[DOC PARIS_AI_DESIGN_V3.md:392-394]`) | uses `incoming_rate` (FIFO). A model's old-lot pieces are flagged while its new-lot pieces are not; that is consistent with the claim. P-09 says both share calculators: the shared calculator should be the Lot Ledger, so the hunter and the claim never disagree. Alerts on backdated postings must wait for reposts |
| PARIS AI KPIs (margin, GMROI, ageing) | margin per model becomes lumpy at lot boundaries (2.1); ageing today is "first-receipt basis, not FIFO layers" `[DOC PARIS_AI_DESIGN.md:210]`: the Lot Ledger gives real per-lot age for free; the Owner AI must state which cost it uses |
| Markdown decisions (R-15 seasonal markdowns) | with FIFO cost the floor price of an old lot is its own cost, and after a price drop the replacement cost is lower: the owner version shows both (lot cost and last purchase price), which is what a markdown decision needs |
| BELLA costing | manufactured goods take the FIFO cost of the fabric consumed, so BELLA's cost per production run moves with fabric lots; the internal price list "cost + fixed margin" proposed in the entity design `[DOC PARIS_ENTITY_ACTIVITY_DESIGN.md §0 item 7]` should be fixed per season, not recomputed per run, or internal prices will jump. Same-entity supply at cost (flow b1) carries FIFO cost blended (1.2); the internal profit report must use the transfer's own `basic_rate` as the entity design says |
| Branch / activity P&L | branch COGS depends on transfer rates (blended FIFO from the central warehouse); fair, but a branch's margin on a model can differ from another's only because of transfer timing |
| Supplier returns and dues (R-17) | the Lot Ledger gives "what is still in stock of this supplier's invoice X" directly, which helps returns |

---

## 8. Decisions for Michael and verdict

### 8.1 Decisions

| # | Decision | Recommendation |
|---|---|---|
| D-F1 | Valuation method of every Company and of Stock Settings before the first real stock movement | **FIFO** (reversible later per item to Moving Average, not the other way) |
| D-F2 | Source of the claim | **PARIS Lot Ledger** (FIFO replay with lot tags), not ERPNext `incoming_rate`; Batch tracking not now, possible later for new item codes |
| D-F3 | Price used in the claim | supplier's net invoice price after discounts, **without** freight / landed cost and VAT |
| D-F4 | Sales exactly at cost and 100 %-discount pieces | at cost: include with difference 0 (P-09 says "at or below"); gifts: exclude unless you say so |
| D-F5 | Partial return of a sale line that took pieces from two lots | reverse pro rata |
| D-F6 | Stock counts | differences posted as stock issue / receipt entries; standard Stock Reconciliation only by owner / accountant |
| D-F7 | Freezing | issued supplier claims are frozen snapshots; reports only after reposts finish; stock period locked after the season's claims |
| D-F8 | Accountant to confirm | FIFO accepted in Egypt for books and tax; change from Sahl's method; treatment of agreed price-drop compensation; inflation effect on tax |
| D-F9 | Convention with suppliers | tell each supplier that pieces are matched to his invoices oldest first (one line on the supplier version) |
| D-F10 | Opening lots | newest-first reconstruction from supplier invoices; branch split pro rata; unknown invoices excluded |
| D-F11 | Re-coded models | a model key linking item codes of the same supplier style |
| D-F12 | Negative stock | stays **off** everywhere; changing it is owner-only and logged |
| D-F13 | Agreed compensation | changes the claim price of the compensated pieces (no double recovery) |

### 8.2 Verdict

**Are there "other dimensions" that should change the decision? Yes, there are other dimensions; none of them should change the choice of FIFO. Several of them change how the claim must be built.**

The main other dimensions:

1. **FIFO in ERPNext is a cost method, not a lot tracker.** It cannot by itself print the purchase invoice number and date per sold piece, it blends lots on transfers, collapses them on counts and brings returns back at a blended rate. The claim therefore needs a PARIS Lot Ledger (or batches). This is the biggest dimension.
2. **One-way door.** The method must be set before go-live; FIFO is the reversible choice, Moving Average is not.
3. **Supplier price ≠ FIFO valuation** (freight, discounts, taxes): the claim must use the invoice net price.
4. **Instability after backdated entries** (review drafts, landed costs, cancellations): claims must wait for reposts and be frozen once issued.
5. **Counts and negative stock** can silently destroy the FIFO layers: counts as stock entries, negative stock off.
6. **Double recovery** between the price-drop table and the claim: an agreed compensation changes the claim price.
7. **Internal flows**: same-entity moves are never sales (break the Sahl habit); inter-entity wholesale sales are excluded but must carry the original supplier lot.
8. **Tax and inflation**: FIFO raises reported profit when prices rise; Egyptian acceptance UNVERIFIED — accountant before go-live.
9. **Opening balances** must come from supplier invoices (newest first), not from branch costs in Sahl.
10. **A new cost channel** (`stock_queue`, the Lot Ledger) to close under RA-15 / D-034.

Net: **keep FIFO**, add the Lot Ledger and the five settings / rules (D-F1, D-F6, D-F7, D-F12, D-F13) to the go-live checklist, and get the accountant's confirmation (D-F8) before the first real stock movement.

---

## Change log of this file

| Date | Change |
|---|---|
| 9 Dec 2026 | Study written (docs only) for P-09 / SUP-PL after Michael's 13:48 change to FIFO |
