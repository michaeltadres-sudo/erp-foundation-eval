# PARIS ERP: legal entities, activities and BELLA internal sales — design study (D-069)

**Status: DESIGN READY, NOT IMPLEMENTED (D-067 rule 6).** Study only. No code, no migration, no CI run, no change to any system was made to write it. Nothing here is approved for implementation; each part needs Michael's separate approval after the plan, tests and risks are presented (D-069 D).
**Written:** 9 Dec 2026, by a separate read-only solution architect / accountant.
**Scope:** D-069 (A) legal structure, (B) BELLA internal and external sales, (C) BELLA pay; the retail salesperson commission requirement (R-11); how branch separation (D-025 / D-026) and the blind drawer rules (D-032 / D-035) keep working.

**Sources read**

| Source | Version | How |
|---|---|---|
| Project docs | `origin/main` @ `e07c4e8` | `PARIS_MASTER_PLAN.md` (D-001..D-070), `PARIS_CHANGE_LEDGER.md`, `PARIS_PERMISSION_MATRIX.md`, `PARIS_PERMISSIONS_SCREEN_DESIGN.md`, `PARIS_ARCHITECTURE_AUDIT.md`, `PARIS_MOBILE_FOLLOWUP_DESIGN.md` (activity assumption only) |
| `apps/paris_erp` | `origin/paris-audit` @ `65ad347` | `branch.py`, `access_control.py`, `access_registry.py`, `blind.py`, `cost_guard.py`, `inventory.py`, `api/pos.py`, plus `capabilities.py`, `roles.py`, `install.py`, `hooks.py`, `shift_guard.py`, `cash_difference.py`, PARIS Settings |
| ERPNext | tag `v16.60.0` (public repo, read-only clone) | files cited below, paths relative to `erpnext/` |
| Frappe HR | branch `version-16` @ `5853ecb` | directory listing only (doctype names); no field or code was read |

**Conventions**

- `[SRC path:line]` = read in the source named. For `paris_erp` the path is relative to `apps/paris_erp/paris_erp/` on `paris-audit` @ `65ad347`.
- **UNVERIFIED** = not read in code, or cannot be known from code (law, tax, the accountant's view, Frappe HR internals).
- **Nothing was executed.** Every ERPNext behaviour below is a reading of the code, not a test result. A statement marked `[SRC]` is still unproven until the Owner Lab test named in section 8.3 passes.
- `OQ-n` = open question for Michael (section 8.2). `T-n` = test in the outline (section 8.3).

---

## 0. ملخص للمالك (مايكل)

1. **ده تصميم على الورق بس.** مفيش كود اتكتب ولا حاجة اتغيرت في أي نظام. مفيش حاجة تتنفذ قبل موافقتك.
2. **الكيان القانوني = شركة في النظام.** كل كيان قانوني (سجل تجاري وبطاقة ضريبية) يبقى "شركة" مستقلة في ERPNext: دفاتر مستقلة، مخازن مستقلة، فواتير باسمه، ومحاسب يشوف شركته بس.
3. **النشاط = طبقة فوق الشركة.** PARIS و DONNA و BELLA و Kids و Home Wear كل واحد "نشاط". النشاط الواحد تابع لشركة واحدة بس. والشركة الواحدة ممكن يبقى تحتها أكتر من نشاط. كده التصميم يمشي مع الحالتين: نشاط له كيان لوحده، وأنشطة مشتركة في كيان واحد.
4. **أنا مافترضتش أي نشاط تابع لأي كيان.** ده أول سؤال محتاج إجابتك (جدول في القسم 8.2): كل نشاط تابع لأنهي كيان قانوني؟
5. **بيع BELLA الداخلي بيتحدد حسب العلاقة القانونية:**
   - **لو BELLA والنشاط المشتري في كيانين مختلفين:** ده بيع حقيقي. فاتورة بيع من BELLA وفاتورة شراء عند النشاط، وحساب "مستحق من / مستحق إلى" بين الشركتين، وربح عند BELLA. موضوع ضريبة القيمة المضافة والفاتورة الإلكترونية على الفواتير دي **لازم المحاسب يأكده**، أنا ماقدرش أأكده من الكود.
   - **لو الاتنين في نفس الكيان:** ده قانونًا مش بيع. البضاعة بتتنقل بالتكلفة من غير فاتورة ولا ربح في الدفاتر. بس بنسجل "سعر داخلي" على ورقة التوريد، علشان تقرير الإدارة يوريك BELLA كسبت كام من كل نشاط، من غير ما نلخبط الدفاتر الرسمية.
6. **شاشة واحدة للتوريد الداخلي.** الموظف بيعمل "أمر توريد داخلي" بنفس الطريقة في الحالتين، والنظام هو اللي يختار المعالجة المحاسبية الصح حسب الكيانات. لو نشاط اتنقل لكيان تاني بعدين، شغل الموظفين مايتغيرش.
7. **سعر التحويل:** اقتراحي قائمة أسعار داخلية واحدة لـ BELLA مبنية على "التكلفة + نسبة ربح ثابتة" (أو سعر الجملة ناقص خصم المجموعة)، وأنت اللي توافق على أي تغيير فيها. الميزة: واضحة وثابتة وسهل تدافع عنها قدام الضرايب. العيب: محتاجة تكلفة مظبوطة لكل موديل، ولو التكلفة غلط السعر يبقى غلط.
8. **تكلفة الموديل:** قماش وإكسسوار من قائمة المواد، وأجر القطعة لكل مرحلة (قص، خياطة، تشطيب...) يدخل في التكلفة كمبلغ ثابت للقطعة. ERPNext فيه ده جاهز.
9. **العمولات (BELLA والمحلات بنفس النظام):** لكل موظف قاعدة: نسبة من مبيعاته أو مبلغ ثابت على القطعة. العمولة على مبيعاته هو بس. المرتجع بيخصم من العمولة. ERPNext بيحسب نسبة بس ومفيش فيه "مبلغ على القطعة"، فده محتاج بناء. البائع في المحل بيتسجل على الفاتورة منفصل عن الكاشير.
10. **أجر القطعة للعمال:** المشرف يسجل كل يوم كل عامل عمل كام قطعة في أنهي مرحلة، والنظام يحسب الأجر آخر الشهر ويبعته للمرتبات. الربط مع برنامج المرتبات (Frappe HR) **لسه مش متأكد** لحد ما يتسطب في بيئة التجربة.
11. **الصلاحيات:** مدير النشاط يشوف نشاطه بس. محاسب الكيان يشوف شركته بس. وأنت بس اللي تشوف المجموعة كلها مجمعة. ده بيتركب على شاشة الصلاحيات المتفق عليها (PERM-UI) بإضافة خانة "النشاط". **ملاحظة مهمة:** النهارده أي محاسب في النظام بيشوف كل الفروع وكل الشركات، وده لازم يتعدل قبل ما يبقى فيه أكتر من كيان.
12. **تقرير المجموعة ليك:** ERPNext بيجمع الشركات في تقرير واحد، لكن **مابيشيلش** المبيعات الداخلية ولا الربح اللي لسه جوه المخزون. يعني لو BELLA باعت لـ PARIS بضاعة ولسه ماتباعتش للزبون، الربح هيبان مرتين. ده محتاج تقرير نبنيه.
13. **الفصل بين الفروع والدرج الأعمى مكملين زي ما هما.** التصميم مابيلمسش شاشة الكاشير غير في إضافة اختيار "البائع".
14. **المخاطر الأساسية:** أسئلة الضرايب المصرية (محتاجة المحاسب)، تعقيد الصلاحيات (كل تقرير جديد لازم يعدي اختبار تسريب)، وكروت الهدايا والنقاط لو المحلات في أكتر من كيان.
15. **الحجم التقريبي:** من 41 لـ 63 يوم شغل مهندس للبنود كلها، غير المراجعة المستقلة وغير شغل المرتبات والضرايب. ده تقدير بعد قراءة الكود مش وعد.
16. **المطلوب منك:** إجابة 17 سؤال في القسم 8.2. أهمهم OQ-1 (الأنشطة والكيانات) و OQ-2 (الضرايب مع المحاسب) و OQ-4 (سعر التحويل).

---

## 1. The model

### 1.1 Three layers

| Layer | What it is | ERPNext object | Who is scoped to it |
|---|---|---|---|
| **Group** | PARIS GROUP: everything Michael owns | a parent Company with `is_group = 1` as a reporting node (section 7) | the owner only (D-036) |
| **Legal entity** | one commercial register / tax card; issues invoices, owns stock, employs people, files taxes | **Company** | the entity accountant |
| **Activity** | a business line: PARIS, DONNA, BELLA, Kids, Home Wear, future ones | **PARIS Activity** (new doctype in `paris_erp`) | the activity manager |
| **Branch** | a shop, a factory floor, a warehouse | today: the warehouse of a POS Profile `[SRC branch.py:1-20]` | branch manager, cashier |

This is D-068 (6) made concrete: Activity is a layer over one core; one ERPNext Company per legal entity.

### 1.2 Why Legal Entity = Company

ERPNext binds the legally relevant objects to exactly one Company, in code:

| Object | Bound to Company by | Source |
|---|---|---|
| Every GL entry's account and cost centre | refused if they belong to another company | `[SRC accounts/doctype/gl_entry/gl_entry.py:251,264]` |
| Warehouse, and every stock ledger entry | `Warehouse.company`; `validate_warehouse_company` on each stock ledger entry | `[SRC stock/doctype/warehouse/warehouse.json]`, `[SRC stock/utils.py:589]`, `[SRC stock/doctype/stock_ledger_entry/stock_ledger_entry.py:102]` |
| Cost centre tree | `Cost Center.company` | `[SRC accounts/doctype/cost_center/cost_center.json]` |
| POS Profile | `POS Profile.company` | `[SRC accounts/doctype/pos_profile/pos_profile.json]` |
| Employee | `Employee.company`, mandatory | `[SRC setup/doctype/employee/employee.json]` |
| Tax identity | `Company.tax_id`; `Sales Invoice.company_tax_id` | `[SRC setup/doctype/company/company.json]`, `[SRC accounts/doctype/sales_invoice/sales_invoice.json]` |
| BOM, Work Order, Job Card | `company` field on each | `[SRC manufacturing/doctype/bom/bom.json]`, `work_order.json`, `job_card.json` |

Shared across companies (no company field): Customer, Item, Price List, Sales Person `[SRC selling/doctype/customer/customer.json, stock/doctype/item/item.json, stock/doctype/price_list/price_list.json, setup/doctype/sales_person/sales_person.json]`. Per-company settings hang off them as child rows: Item Default (accounts, default warehouse), Customer Credit Limit, Party Account `[SRC stock/doctype/item_default/item_default.json, selling/doctype/customer_credit_limit/customer_credit_limit.json, accounts/doctype/party_account/party_account.json]`.

Consequence: a Stock Entry cannot move stock between two legal entities; the stock ledger refuses a warehouse of another company. A movement between entities must be a sale and a purchase. This matches D-069 (B).

### 1.3 Rule: an activity belongs to exactly one legal entity

**One company can hold several activities. One activity never spans companies.**

Justification: an activity's invoices, stock, staff and bank accounts each have one legal owner. If a "brand" really trades through two entities (say a DONNA shop inside entity X and another inside entity Y), that is two PARIS Activity records, joined for reporting by an optional `activity_group` (brand) field. Allowing one activity to span entities would make "the activity's P&L" a mix of two legal books and would make every permission check ambiguous (which accountant sees it?).

### 1.4 PARIS Activity (doctype proposal, `paris_erp` only)

| Field | Type | Rule |
|---|---|---|
| `activity_code` (name) | Data | short, fixed: `PARIS`, `DONNA`, `BELLA`, `KIDS`, `HOME` |
| `activity_name`, `activity_name_ar` | Data | display |
| `company` | Link Company, mandatory | **cannot change once any transaction exists** (moving an activity to another entity is a planned migration, section 8.1 R-9) |
| `activity_type` | Select: Retail / Manufacturing / Wholesale / Other | drives defaults only |
| `activity_group` | Data (optional) | brand roll-up when a brand uses two entities |
| `cost_center` | Link Cost Center (group node), mandatory | must belong to `company` |
| `internal_price_list` | Link Price List | for a supplying activity (BELLA) |
| `status`, `valid_from` | | Active / Closed |

Created and changed by the designated owner only, through the same guard as other security masters (a new row in the access registry `[SRC access_registry.py:44 _ACCESS]`), because an activity defines who can see what.

**Tagging the masters, deriving the transactions.** A `paris_activity` Link (custom field shipped as a `paris_erp` fixture, no core change) on **Warehouse, POS Profile and Cost Center only**. A transaction's activity is derived by one server function `activity_of(doc)`: POS Profile, else warehouse, else cost centre. Users never type an activity on a transaction, so it cannot be mis-tagged at the till.

Validation hooks (new): `Warehouse.company`, `POS Profile.company`, `Cost Center.company` must equal `PARIS Activity.company`; a POS Profile's warehouse and cost centre must carry the same activity as the profile.

### 1.5 Accounting carrier for the activity: cost centre tree first, accounting dimension as the upgrade path

| | A. Cost-centre tree (recommended for phase 1) | B. Accounting Dimension "PARIS Activity" |
|---|---|---|
| Shape | Company → activity group cost centre → branch leaf cost centre | a Link to PARIS Activity added to every accounting doctype |
| ERPNext support | cost centre is mandatory on every P&L GL entry `[SRC accounts/doctype/gl_entry/gl_entry.py:178]`; financial statements filter by a cost centre including its children `[SRC accounts/report/financial_statements.py:798-800]` | dimension doctype creates custom fields on about 40 doctypes `[SRC accounts/doctype/accounting_dimension/accounting_dimension.py:138-170, hooks.py:611]`; per-company default, "mandatory for P&L / balance sheet" `[SRC accounts/doctype/accounting_dimension_detail/accounting_dimension_detail.json, gl_entry.py:195-208]`; optional automatic balancing entry per dimension `[SRC accounts/general_ledger.py:73-106]` |
| Fit with `paris_erp` today | already used: the cashier code posts the POS Profile's cost centre on cash differences, cash moves and gift-card entries `[SRC cash_difference.py:151, paris_erp/doctype/paris_cash_move/paris_cash_move.py:81, api/pos.py:1385]` | partly anticipated: the cash-difference entry already copies any dimension set on the POS Profile `[SRC cash_difference.py:134-152]` |
| Advantages | no new field on transactions; nothing new for the guards to protect; accountants know it | explicit tag on every GL line; can be forced on balance-sheet accounts; activity balance sheet possible |
| Disadvantages | balance-sheet lines usually carry no cost centre, so an activity **balance sheet** is not available from GL alone (stock and cash by activity come from warehouse and POS Profile instead) | a new editable field on about 40 doctypes: `shift_guard` field lists `[SRC shift_guard.py:34-42]`, the upgrade gate and every `paris_erp` API that creates documents must learn it; values are global, so a company check must be added in `paris_erp` |

**Recommendation:** A now. Move to B only if the Owner Lab shows one of these: activity-level balance sheets are needed inside a shared entity, cost centres get mis-assigned in practice, or two activities must share one branch (OQ-13). B is a standard ERPNext feature, so the move needs no core change.

### 1.6 One company holding several activities (worked shape, names illustrative only)

```
PARIS GROUP (Company, is_group, reporting node)
├── Entity X (Company)                      <- one legal entity, two activities
│   ├── cost centres:  X → PARIS → {shop 1, shop 2},  X → KIDS → {shop 3}
│   ├── warehouses:    shop 1 [PARIS], shop 2 [PARIS], shop 3 [KIDS]
│   └── POS Profiles:  one per till, each tagged with its activity
└── Entity Y (Company)                      <- one legal entity, one activity
    ├── cost centres:  Y → BELLA → {factory, finished goods, wholesale}
    └── warehouses:    fabric, WIP, finished goods [BELLA]
```

Which activity sits in which entity is **not assumed** anywhere in this document (OQ-1).

A parent company in ERPNext gives its chart of accounts to a child created under it (`existing_company = parent_company`) `[SRC setup/doctype/company/company.py:704-706]`. One chart for all entities is what makes consolidation and eliminations workable; recommended.

---

## 2. The four BELLA flows

### 2.0 One user document, treatment chosen by the legal relationship

**PARIS Internal Supply** (new doctype, `paris_erp`): supplying activity, receiving activity, receiving warehouse, lines (item, qty, internal price from the supplier's internal price list), status (Draft → Sent → Received → Closed), return rows.

On submit the server compares `supplier_activity.company` with `receiver_activity.company`:

- **different** → flow (a): Sales Invoice and Purchase Invoice pair;
- **same** → flow (b): stock transfer at cost, internal price kept on the supply document.

Staff use one screen in both cases. If Michael later moves an activity to its own entity, the users' work does not change, only the accounting behind it. This is the direct answer to D-069 (B): the internal sale is not assumed to be a plain transfer; the treatment follows the legal relationship.

### 2.1 Flow (a): BELLA → an activity in a **different** legal entity

**Setup (ERPNext standard)**

- An internal Customer that represents the buying company, allowed to transact with BELLA's company; an internal Supplier that represents BELLA's company, allowed to transact with the buying company `[SRC selling/doctype/customer/customer.json: is_internal_customer, represents_company, companies; buying/doctype/supplier/supplier.json]`.
- Only one enabled internal customer may represent a given company `[SRC selling/doctype/customer/customer.py:280-306]`. So the buyer is identified at **entity** level; the buying **activity** is identified by the receiving warehouse.
- The price list used must have both Buying and Selling ticked, or the inter-company mapping refuses `[SRC accounts/doctype/sales_invoice/sales_invoice.py:3017-3026]`.
- Party Account rows give each internal party its own receivable / payable account ("Due from entity X", "Due to BELLA entity") `[SRC accounts/doctype/party_account/party_account.json]`.

**Documents**

| Step | In BELLA's company | In the buyer's company | ERPNext link |
|---|---|---|---|
| Order (optional) | Sales Order | Purchase Order | `inter_company_order_reference` `[SRC selling/doctype/sales_order/sales_order.py:2265, buying/doctype/purchase_order/purchase_order.py:1098]` |
| Goods | Delivery Note | Purchase Receipt | `inter_company_reference` `[SRC stock/doctype/delivery_note/delivery_note.py:1382, delivery_note.json, purchase_receipt.json]` |
| Invoice | Sales Invoice | Purchase Invoice | `inter_company_invoice_reference`, written on both sides at submit `[SRC accounts/doctype/sales_invoice/sales_invoice.py:596, 2833; accounts/doctype/purchase_invoice/purchase_invoice.py:972]` |

Short form recommended for phase 1: Sales Invoice with Update Stock, mapped to a Purchase Invoice with Update Stock.

What ERPNext does and does not do:

- The counterpart is **mapped, not created automatically**. `make_inter_company_purchase_invoice` is a mapping function called from a button `[SRC accounts/doctype/sales_invoice/sales_invoice.py:3045, sales_invoice.js:533]`. No code path was found that submits the purchase side by itself. PARIS Internal Supply must create the draft Purchase Invoice and put it in front of the receiving side to confirm quantities (which doubles as the goods-received check).
- The mapping sets the supplier and company, copies the **rate** unchanged, switches pricing rules off on the purchase side, does not copy income / expense accounts, cost centre or warehouse (the buyer's own defaults apply), and clears item tax templates of the other company `[SRC accounts/doctype/sales_invoice/sales_invoice.py:3054-3270]`.
- Both sides must use the same currency `[SRC controllers/accounts_controller.py:1070-1085]`.
- Between different companies `is_internal_transfer()` is false (it is true only when the represented company equals the billing company) `[SRC controllers/accounts_controller.py:3281-3295]`, so both documents post as an ordinary sale and an ordinary purchase.

**GL effect** (perpetual inventory; TP = transfer price, C = BELLA's cost, VAT if applicable). These are ERPNext's ordinary sale and purchase postings; the account names are placeholders. Exact accounts to be confirmed in the lab (T-A1).

BELLA's company:

| Dr | Cr | Amount |
|---|---|---|
| Due from entity X (receivable) | | TP + VAT |
| | Intercompany sales (income) | TP |
| | VAT payable | VAT |
| Intercompany cost of goods sold | | C |
| | Finished goods stock | C |

Buyer's company:

| Dr | Cr | Amount |
|---|---|---|
| Stock (receiving warehouse) | | TP |
| VAT recoverable | | VAT |
| | Due to BELLA entity (payable) | TP + VAT |

Settlement: Payment Entry on each side, or a periodic netting by a pair of Inter Company Journal Entries, which ERPNext links and forces to equal totals `[SRC accounts/doctype/journal_entry/journal_entry.py:356-372, 1816]`.

Recommended: separate accounts "Intercompany sales", "Intercompany COGS", "Due from / Due to group companies" in the shared chart. They make the eliminations of section 7 a matter of account selection.

**VAT and e-invoice: UNVERIFIED for Egypt.** ERPNext 16.60.0 ships no Egypt regional module (`erpnext/regional/` holds Australia, Italy, South Africa, Turkey, UAE, United States only) `[SRC regional/]`. The Phase 2 study already recorded that there is no official ETA module and that a community app exists `[docs/PHASE2_PLAN.md section 3]`. Whether a sale between two related entities must carry VAT, must be issued as an e-invoice, and at what value, are questions of Egyptian tax law for the accountant (OQ-2). The design only guarantees that the inter-entity sale is a real Sales Invoice of the selling entity, so whatever e-invoice route is later chosen for BELLA's external invoices can apply to it.

**Unrealised profit in group reporting.** While the buyer still holds BELLA's goods, the group as a whole has not earned BELLA's margin: group stock is overstated by (TP − C) × quantity on hand, and group sales include a sale to itself. ERPNext does not handle this between different companies: the only "unrealized profit / loss" logic applies to same-company transfers and only to the tax amount `[SRC accounts/doctype/sales_invoice/sales_invoice.py:2027-2045]`, and the consolidated reports contain no elimination logic (section 7). It must be built (section 7.2).

### 2.2 Flow (b): BELLA → an activity in the **same** legal entity

Legally there is no sale: one entity moves its own goods. No invoice, no receivable, no revenue, no VAT document (the VAT point is still for the accountant to confirm, OQ-2).

| Option | Mechanics | Advantages | Disadvantages |
|---|---|---|---|
| **b1. Stock Entry (Material Transfer) at cost + internal price on PARIS Internal Supply (recommended)** | transfer from BELLA finished goods to the activity's warehouse; optionally two-step through an in-transit warehouse (`add_to_transit`, `outgoing_stock_entry`) `[SRC stock/doctype/stock_entry/stock_entry.json]`. GL: nothing when both warehouses share a stock account; otherwise Dr stock (receiver) / Cr stock (BELLA) at cost | the oldest and simplest ERPNext stock path; `paris_erp` branch guards already know Stock Entry `[SRC branch.py:208-215 WAREHOUSE_FIELDS]`; the internal price never touches ERPNext valuation; legal books stay clean | internal profit is visible only in PARIS reports, not in ERPNext standard reports; the internal price lives in a PARIS doctype that must be protected like a price |
| b2. ERPNext "internal transfer": Delivery Note (or Sales Invoice with Update Stock) to the internal customer that represents the **same** company | `is_internal_transfer()` is true `[SRC controllers/accounts_controller.py:3281]`; target warehouse mandatory `[SRC controllers/stock_controller.py validate_in_transit_warehouses]`; **no income entry** `[SRC accounts/doctype/sales_invoice/sales_invoice.py:2057-2059]`, **no receivable** `[SRC sales_invoice.py:1967]`; stock leaves and arrives at the incoming (valuation) rate `[SRC controllers/selling_controller.py:804-812, get_sle_for_target_warehouse]`; the document rate is reset to the valuation rate unless Stock Settings "Allow internal transfers at user-defined rate" is on `[SRC controllers/selling_controller.py:814-832, stock/doctype/stock_settings/stock_settings.json]`; pricing rules switched off `[SRC controllers/accounts_controller.py:1172-1178]`; status "Internal Transfer" `[SRC sales_invoice.py:2675]` | a native customer-style document and print; price list pricing works | one global stock setting changes behaviour for all companies; this code path has many special cases (returns, serial / batch bundles, rounding) and is younger; with the setting off the document shows cost as the "rate" to whoever reads it; only one internal customer per company, so the receiving activity is still known only from the warehouse |
| b3. Management entries in a separate Finance Book | post "internal sales / internal cost" Journal Entries to a non-default finance book; GL entries carry `finance_book` and statements filter by it `[SRC accounts/doctype/gl_entry/gl_entry.json, accounts/report/financial_statements.py:802-817]` | internal profit inside ERPNext reports without touching the legal book | more entries to keep in step with transfers and returns; behaviour of every report with a second book is **UNVERIFIED** |

**Recommendation: b1.** Stock moves at cost in the legal books; the supply document carries the internal transfer price; the activity P&L for management is a PARIS report that adds, per activity and period:

- to BELLA: internal revenue = Σ qty × internal price, internal cost = Σ qty × cost at transfer (`Stock Entry Detail.basic_rate` `[SRC stock/doctype/stock_entry_detail/stock_entry_detail.json]`);
- to the receiving activity: cost of goods restated at internal price for the pieces it sold, and the unsold remainder shown as "internal profit still in stock".

So the "internal profit dimension" is a reporting dimension (supplier activity → receiver activity) held on PARIS Internal Supply lines, not a GL posting. Honest limit: the legal trial balance of a shared entity will never show BELLA's internal profit; only the PARIS management report does. If Michael wants internal profit inside the ledger itself, b3 is the route and needs its own lab test (T-B3).

b2 stays as a lab comparison (T-B2), because if it behaves as read it removes one custom doctype's job.

### 2.3 Flow (c): BELLA → external customer

Standard ERPNext selling in BELLA's company: Sales Order → Delivery Note → Sales Invoice → Payment Entry (or Sales Invoice with Update Stock). No `paris_erp` POS involvement unless BELLA also has a counter sale.

| Dr | Cr | Amount |
|---|---|---|
| Customer receivable | | price + VAT |
| | Sales (external) | price |
| | VAT payable | VAT |
| Cost of goods sold | | C |
| | Finished goods stock | C |

Points that matter for PARIS:

- The salesperson is recorded in the invoice's Sales Team table; the customer's default sales team is copied onto the transaction `[SRC accounts/party.py:188-196]`. This is the source of BELLA commissions (section 5).
- Credit control per company exists (Customer Credit Limit rows per company) `[SRC selling/doctype/customer_credit_limit/customer_credit_limit.json]`.
- Today a user who is not on a POS Profile reads no Sales Invoice without a POS Profile and may create no stock document `[SRC branch.py:86-95, 254-262, 311-327]`. BELLA sales and store staff therefore cannot work under the present rules unless given a chain-wide role, which would show them every entity. Activity-scoped rules for non-POS documents are required first (section 6.3).
- VAT and e-invoice for BELLA's external sales: per BELLA entity's registration, **UNVERIFIED** (OQ-2).

### 2.4 Flow (d): returns and price differences

| Case | Different entities (a) | Same entity (b) |
|---|---|---|
| Goods go back to BELLA | BELLA: Sales Invoice with `is_return`, `return_against` (credit note). Buyer: Purchase Invoice with `is_return` (debit note). ERPNext does **not** require or create the counterpart for returns: the inter-company reference check is skipped for a return `[SRC controllers/accounts_controller.py:1044-1046]`. PARIS Internal Supply must create both and keep them linked | reverse Stock Entry at cost; a return row on the supply document reverses the internal price |
| Value of the returned stock | BELLA takes the goods back at the original cost of the sale (`get_rate_for_return`) `[SRC controllers/selling_controller.py:836-840, controllers/sales_and_purchase_return.py:937]`; the buyer's stock falls at its own valuation. Any difference stays in the buyer's books; **UNVERIFIED by test** (T-D1) | no value effect beyond the transfer |
| Price too high after invoicing | BELLA credit note without stock; buyer debit note. Effect on the buyer's stock value when the goods are still on hand is **UNVERIFIED** (T-D2) | edit nothing: a new adjustment row on the supply document (history kept) |
| Price too low | BELLA: Sales Invoice with `is_debit_note` ("Is Rate Adjustment Entry") `[SRC accounts/doctype/sales_invoice/sales_invoice.json]`; buyer: matching purchase adjustment, **UNVERIFIED** (T-D2) | adjustment row |
| Retail customer returns a BELLA item to a shop | ordinary POS return in the shop's entity (existing rules, D-025); the shop then decides whether to send it back to BELLA by the rows above | same |
| Effect on group figures | intercompany sales, receivable / payable and unrealised profit are recomputed from documents, so a return corrects itself in the elimination report | internal profit report recomputed |
| Effect on commission | negative commission rows (section 5.3) | none unless internal sales earn commission (OQ-6) |

Rule for both: a price difference is never fixed by editing a submitted document. It is a new linked document with a reason, in line with the project's audit rules.

---

## 3. Transfer pricing

| Option | How the price is set | Advantages | Disadvantages |
|---|---|---|---|
| 1. Actual cost | BELLA's valuation at transfer | no unrealised profit; trivial | BELLA shows no profit on internal work; between two legal entities a sale at cost to a related party may be challenged by the tax authority (**UNVERIFIED**) |
| 2. Standard cost | BOM cost per model, fixed per season | stable; isolates BELLA's efficiency | still no margin; variances need explaining |
| 3. **Cost plus a fixed margin** | BOM cost × (1 + m), m approved by the owner per season | simple, consistent, documentable; BELLA's margin is known and identical for every group buyer | needs reliable model cost; a wrong BOM gives a wrong price |
| 4. Wholesale list less a group discount | BELLA's external wholesale price list minus d % | closest to a market price; easiest to defend as arm's length | external prices move with negotiations; the retail activities' margins swing with them |
| 5. Negotiated per order | manager to manager | flexible | no policy, no audit trail, disputes; not recommended |

**Recommendation.** One written policy, one **internal price list** owned by BELLA and approved by the owner:

- **Different legal entities:** option 3 or option 4, chosen once with the accountant (OQ-4) and applied the same way to every related buyer. The point is consistency and a document trail, because related-party pricing between separate taxpayers is the case tax rules care about. The Egyptian requirements (arm's-length rule, documentation, thresholds) are **UNVERIFIED** and belong to the accountant.
- **Same legal entity:** the same internal price list, for comparability of activity results only. It has no legal or tax effect because nothing is posted.

Mechanics in ERPNext:

- A Price List "BELLA internal" with Buying and Selling both ticked (needed by the inter-company mapping, section 2.1).
- Item Price rows per model. For cost-plus, a PARIS job proposes prices from the active BOM's cost; the proposal goes through the existing price-change approval doctype (PARIS Price Change exists on `paris-audit`) and is applied only after the owner's approval.
- Price changes take effect by date; a supply line stores the price it used.
- Who may see the internal price list: BELLA's activity manager, the receiving activity's manager (his purchase price), the entity accountants and the owner. Cashiers and branch staff do not (it is a buying price for the retail side; the existing Item Price rule already hides non-selling price lists from them `[SRC cost_guard.py:1-14, hooks.py:150-151]`).

---

## 4. Costing: BOM + operations + piece-rate labour into model cost

Scope note: the full manufacturing study and the one-model BELLA trial are a separate D-069 (C3) deliverable. This section covers only what transfer pricing and wages need.

**What ERPNext provides**

| Need | ERPNext | Source |
|---|---|---|
| Material cost per model | BOM items, valued at valuation rate, last purchase rate or price list (`rm_cost_as_per`) | `[SRC manufacturing/doctype/bom/bom.json]` |
| Stages (cutting, sewing, finishing, ironing, packing) | BOM Operations, each linked to an Operation and a Workstation | `[SRC manufacturing/doctype/bom_operation/bom_operation.json]` |
| Labour as **time** | `hour_rate` × `time_in_mins` | same |
| Labour as an **amount per piece** | BOM Operation `cost_per_unit` with `set_cost_based_on_bom_qty`: operating cost = cost per unit × BOM quantity. Or BOM level: `fg_based_operating_cost` with `operating_cost_per_bom_quantity` | `[SRC manufacturing/doctype/bom/bom.py:1118-1140]` |
| Model cost | `total_cost = operating_cost + raw_material_cost − secondary_items_cost` | `[SRC manufacturing/doctype/bom/bom.py:1110]` |
| Who did how many pieces at which stage | Job Card Time Log: `employee`, `operation`, `completed_qty`, `process_loss_qty` | `[SRC manufacturing/doctype/job_card_time_log/job_card_time_log.json]` |
| Labour into finished-goods value | the manufacture Stock Entry takes the work order's actual operating cost, else the planned one, else the BOM's | `[SRC stock/doctype/stock_entry/stock_entry.py:5435-5461]` |
| Account credited when labour is absorbed into stock | `Company.default_operating_cost_account` exists | `[SRC setup/doctype/company/company.json:908]`; exact wiring **UNVERIFIED** (T-C2) |

**Design**

1. Each stage is a BOM Operation with **cost per unit = the standard piece rate of that stage** for that model. Standard model cost = materials + Σ stage rates + (optional) an overhead rate per piece.
2. Finished goods enter stock at materials consumed + operating cost. With piece rates the operating cost per piece is known and stable, so model cost does not depend on timing people.
3. Workers on a monthly salary are absorbed through the same standard stage rate (or an hourly rate where a stage is not piece-paid). Their real pay will differ from what was absorbed.
4. **Monthly reconciliation (must be built as a report):** labour absorbed into stock (credits on the operating-cost account) against labour actually paid (piece-rate wages + production salaries from payroll). The difference is a labour variance shown per activity. To make them meet in one place, the piece-rate salary component should post its expense to the same account that absorption credits; the Frappe HR side of this is **UNVERIFIED**.
5. Garment variants (colour × size): one BOM per model where consumption is the same, separate BOMs only where material use really differs. How ERPNext 16 handles BOMs for item variants in bulk is **UNVERIFIED** and belongs to the manufacturing study.
6. BELLA's cost fields are sensitive. The existing cost rule covers Item, Sales Invoice Item, POS Invoice Item, Delivery Note Item and Packed Item `[SRC cost_guard.py:21-22 COST_FIELDS]`. BOM, Work Order, Job Card and Stock Entry Detail (`basic_rate`, `valuation_rate`, `amount`) are not covered. Today no PARIS role reads them (the cashier role has no Stock or Manufacturing permission `[SRC install.py:82-93 CASHIER_PERMS]`), so this is a requirement for the new roles of section 6, not a present leak.

---

## 5. Commissions and piece-rate wages

### 5.1 What ERPNext gives for commissions

| Feature | Source |
|---|---|
| Sales Person master: tree, `employee` link, `commission_rate`, targets | `[SRC setup/doctype/sales_person/sales_person.json]` |
| Sales Team rows on Sales Invoice, POS Invoice, Sales Order, Delivery Note and Customer: person, allocated %, allocated amount, commission rate, incentives | `[SRC selling/doctype/sales_team/sales_team.json, accounts/doctype/sales_invoice/sales_invoice.json, accounts/doctype/pos_invoice/pos_invoice.json]` |
| Calculation: eligible amount = Σ net amount of lines with `grant_commission`; incentive = allocated amount × rate %; allocations must total 100 % | `[SRC controllers/selling_controller.py:283-317]` |
| The row's rate is taken from the Sales Person master, and on a return from the original invoice's row | `[SRC controllers/selling_controller.py:356-371]` |
| Report: Sales Person Commission Summary (submitted documents) | `[SRC selling/report/sales_person_commission_summary/sales_person_commission_summary.py]` |
| Sales Partner commission (% on the invoice) is a different thing: for outside agents, not employees | `[SRC controllers/selling_controller.py:258-290]` |

**Gaps against Michael's rules**

| Rule (D-069 C, R-11) | ERPNext | Gap |
|---|---|---|
| Per employee: percentage **or** fixed amount per piece | percentage only | fixed per piece must be built |
| Own sales only | supported if each sale carries exactly one person at 100 % | a rule, not a build |
| Returns reduce commission | a return's eligible amount is negative, so its incentive is negative; whether the return inherits the original Sales Team rows automatically is **UNVERIFIED** (T-K3) | make it explicit in PARIS |
| Retail salesperson separate from the cashier | the tables exist on Sales Invoice | the PARIS cashier API does not set a sales team today (R-11); the Sales Team fields are already in the cashier's protected field list `[SRC shift_guard.py:39]` |
| Pay through payroll | nothing in ERPNext (HR and payroll were removed from ERPNext in v14 `[SRC patches/v14_0/remove_hr_and_payroll_modules.py]`) | hand-off to Frappe HR, **UNVERIFIED** |
| Rate history, approval, period statement, hold-back | none | build |

### 5.2 Design: one commission engine for BELLA and retail

**Attribution (who sold).** ERPNext's Sales Team rows stay the record of who sold, so standard reports keep working.

- BELLA external sales: the customer's assigned salesperson, copied from the Customer (section 2.3); one row at 100 %.
- Retail: the cashier picks the salesperson from the employees assigned to **that branch**; the API writes one Sales Team row at 100 %. The salesperson need not be a system user at all (an Employee with a Sales Person record), which adds no login and no new access. One salesperson per invoice in phase 1; per line only if Michael needs it (OQ-7).
- After submit the attribution cannot be changed (existing `shift_guard` protection); a correction is an owner- or manager-approved, logged action.

**PARIS Commission Rule** (new doctype): employee / sales person, activity, basis (**Percent of net sales** | **Fixed amount per piece**), rate, optional item group, optional hold-back %, valid from / to, approved by. A change is a new row with a new start date; old rows are never edited. Approval by the owner, or by a holder of a new capability if Michael wants to delegate (section 6).

**PARIS Commission Entry** (new doctype, append-only ledger): written by the server when a sale is submitted. One row per invoice line and salesperson: invoice, line, activity, branch, employee, qty, net amount, a snapshot of the rule used, commission amount.

- A return writes **negative** rows that point to the original rows and use the **original** rule snapshot, so a later rate change cannot distort a return. This mirrors ERPNext's own choice for returns `[SRC controllers/selling_controller.py:356-360]`.
- A cancelled invoice writes reversal rows. Rows are never edited or deleted.
- ERPNext's own `incentives` figure is not used for pay, because it cannot express an amount per piece.

**PARIS Commission Statement** (per employee, per month): Σ entries − hold-back + released hold-back = payable. Approved → handed to payroll as one line. A negative month is carried forward or deducted (OQ-6).

**Policy options that need Michael's choice (OQ-6):** commission earned on invoice or on collection (BELLA sells on credit); a hold-back percentage against returns, released at season end; whether BELLA's internal supply to group activities earns commission (the default in this design is **no**: "own sales" means sales to outside customers).

**Controls**

- A cashier crediting a friend: the salesperson list is limited to the branch's own staff; the daily exceptions report gets a line for unusual shares; attribution locked after submit.
- Blind drawer: a commission total is a function of sales. Commission entries and statements are new aggregates, so they are added to the blind and figures rules: closed to a user with an open shift (D-035), closed to branch staff without a figures grant (D-034), and group totals are the owner's (D-036). Leak tests are mandatory before any screen shows them (P1).

### 5.3 Piece-rate wage capture

**Per worker pay mode** (custom field on Employee): Monthly salary | Piece rate (D-069 C). A worker has one mode at a time; mixed pay is OQ-8.

**PARIS Piece Rate** (new doctype): operation (stage), optional model or item group, rate per piece, valid from, approved by the owner. Same history rule as commission rules.

**Capture: who did how many, at which stage**

| Option | Source of truth | Advantages | Disadvantages |
|---|---|---|---|
| J. ERPNext Job Card time logs | `employee`, `operation`, `completed_qty` per log `[SRC manufacturing/doctype/job_card_time_log/job_card_time_log.json]` | native; the same record drives production progress and cost | built around start / stop times per worker and refuses overlapping times for one employee `[SRC manufacturing/doctype/job_card/job_card.py:480-520]`; heavy for a sewing floor where a supervisor writes counts at day end |
| L. PARIS Production Log (new) | date, work order / model, stage, employee, good qty, rejected qty, entered by, approved by | matches how a floor counts; simple on a phone | a second record next to the Job Card; must be reconciled to work order quantities |

**Recommendation:** try J in the one-model BELLA trial. Adopt L only if the floor cannot keep Job Cards, and then L becomes the single source and feeds the Job Card quantities, never two independent sources.

**Controls (either option):** the person who records is not the worker; a supervisor approves; Σ good quantity per stage ≤ work order quantity plus an allowance; rejected and rework pieces follow a written rule (OQ-8); rates only by owner approval; entries lock when the month's statement is approved.

**PARIS Wage Statement** (per worker, per month): Σ qty × rate snapshot. Approved → payroll.

**Payroll hand-off: UNVERIFIED until Frappe HR is installed in the test environment (D-069 C2).** The `version-16` branch of Frappe HR contains doctype folders named `additional_salary`, `employee_incentive`, `salary_component`, `salary_structure_assignment`, `payroll_entry`, `salary_slip`, `employee_advance` (directory listing only). The intended design is one **Additional Salary** per employee and month for the component "Piece-rate wage" and one for "Sales commission", created from the approved statements, so that payroll stays the only place that pays and posts. Whether Additional Salary accepts this, how it posts, and how advances and deductions interact were **not read** and must be proven in the lab (T-P1..T-P3). Payroll runs per company because Employee belongs to one company (section 1.2); staff shared between entities are OQ-9.

---

## 6. Permissions

### 6.1 What exists and what conflicts with the new model

| Fact today | Source | Effect on this design |
|---|---|---|
| Branch = the warehouse of a POS Profile; a user's branches = the profiles that list him | `[SRC branch.py:1-20, 62-64]` | unchanged for retail; BELLA has no POS Profile, so it needs activity scoping |
| Everyone is branch-restricted except System Manager, **Accounts Manager, Accounts User** and Administrator, who are chain-wide | `[SRC branch.py:26, 81-95]` | **conflict:** an accountant of one entity would read the branch documents of every entity. Must become "entity-wide" |
| Branch-restricted users create no stock document; they read only documents that carry one of their POS Profiles | `[SRC branch.py:254-262, 311-327]` | BELLA staff cannot work without new rules (section 6.3) |
| Capability checks already accept a scope with `company`, `branch`, `pos_profile`, `doctype`; the grant store is **not built** (`_granted` returns False; only the owner passes) | `[SRC capabilities.py:7, 53-55]` | the cheapest moment to add `activity` to the scope is now, before the store exists |
| PERM-1, PERM-UI and the mobile design all assumed **Activity = Company** | `[docs/PARIS_PERMISSION_MATRIX.md assumption A1; docs/PARIS_MOBILE_FOLLOWUP_DESIGN.md assumption A1]` | superseded by D-068 (6) / D-069 (A): their "activities" field must become two fields |
| Company-wide figures are the owner's only | `[SRC blind.py:106-152]`, D-036 | with several companies there are two levels: entity-wide and group-wide; both stay owner-only unless he grants entity level |
| Cost visible only to the owner and back-office roles | `[SRC cost_guard.py:20 COST_READERS]` | role-based and global; must become entity- or activity-scoped |
| PARIS Settings is a single document: one cash-out shift limit, one gift-card maximum for the whole site | PARIS Settings JSON (`issingle = 1`) on `paris-audit` | per-activity limits need a per-activity override, or stay global by decision |

### 6.2 The three scopes

| Role | Sees | Never sees | How |
|---|---|---|---|
| **Activity manager** (`PARIS Activity Manager`, new role; named in earlier plans, not in code) | his activity: its branches, sales, stock, internal supply to or from it, its commission and wage statements if granted | other activities, even in the same entity; the entity's ledger; BELLA's cost if he manages a buying activity; group figures | grants scoped by activity (6.3) |
| **Entity accountant** (Accounts User / Manager limited to one Company) | every accounting, buying and stock document of his company, across its activities | other companies; group consolidation; another entity's side of an inter-company invoice beyond the linked document's name | Frappe User Permission on Company (standard mechanism; its exact reach was **not re-read in this study**) plus the `paris_erp` change of 6.3 |
| **Owner** | everything, consolidated, with eliminations | — | designated owner account (existing) |

Unchanged: cashier and branch manager (branch-restricted, blind count), PARIS IT never-list, non-owner System Manager refused the figures.

### 6.3 Changes needed in `paris_erp` (design, not built)

1. **Scope gets two linked fields.** A grant row names an **activity** (Link PARIS Activity); the company is derived from it and stored, never typed, so the two cannot disagree. Branches must belong to the activity. This replaces the single "activities = Company" field of PERM-1 section 4.1 and PERM-UI section 6.
2. **`branch.is_chain_wide` becomes entity-aware.** Accounts roles stop being chain-wide by role alone; they are wide inside the companies they are permitted for. Until a user has an explicit company, the safe default is none (fail closed, D-051).
3. **Activity scoping for non-POS documents.** New `permission_query_conditions` and `has_permission` rules for Sales Order, Delivery Note, non-POS Sales Invoice, Purchase documents, Stock Entry, Work Order, BOM, Job Card and the new PARIS doctypes, keyed on `activity_of(doc)`. The pattern is the existing warehouse rule (`q_by_warehouse`, `has_permission_by_warehouse`) `[SRC branch.py:227-251]`, generalised from "the user's branches" to "the warehouses of the user's activities".
4. **Stock-document guard.** `guard_stock_document` today refuses every stock document to anyone branch-restricted. It needs a narrow allowance: holders of a stock capability inside their activity, and the server flow of PARIS Internal Supply.
5. **Cost and price visibility.** Extend the cost field list to Stock Entry Detail, BOM, Work Order and Job Card cost fields, and scope cost readers by activity. A buying activity's manager sees the internal price he pays, not BELLA's cost.
6. **Both sides of an inter-entity pair.** Each side's staff read only their own document. The link field shows the other document's name; opening it is refused by the company rule. To be proven by a leak test (T-S4).
7. **The cashier API.** It never checks whether a customer is an internal one. An internal customer of the same company on a POS sale would turn the invoice into an "internal transfer" in ERPNext (section 2.2, b2). The API should refuse internal customers outright. From code reading only; to be proven by test before it is treated as a finding (T-S6).
8. **New aggregates.** Activity P&L, internal profit, eliminations, commission and wage statements are new reports. Each must be added to the figures rules and pass the canary leak tests before release (P1).

### 6.4 How it reuses PERM-UI

PERM-UI (D-060 / D-061, design approved, not built) is one owner screen, one grant per person, child rows = capability + scope + limit + expiry. This design changes its content, not its shape:

| PERM-UI element | Change |
|---|---|
| Scope chips on the person page | entity (derived) → **activity** → branches |
| Templates (positions, D-061) | add: Activity manager, Entity accountant, BELLA salesperson, Factory supervisor, Store keeper |
| Capability catalogue | add (all default off): activity sales figures; activity P&L; internal supply create / receive / approve; internal price list view; production cost view; piece-count entry; piece-count approval; commission rule approval; commission and wage statement view / approve |
| "Company-wide figures" tick with a reason (G6) | two ticks: **entity-wide** and **group-wide**; group-wide for anyone but the owner is the rare exception that tops the monthly review |
| G6 "new branches never join a grant automatically" | **conflict to decide (OQ-11):** an activity manager is naturally "whole activity, including shops opened later". Recommended: an explicit "whole activity" tick, with a digest line whenever a new branch joins someone's scope by it |
| Separation-of-duties table | add: the person who enters piece counts cannot approve them; the person who approves a commission rule cannot be paid by it; the creator of an internal supply cannot confirm its receipt; an entity accountant holds no cashier management (existing D-056 rule kept) |
| "What he really sees" preview | computed by the same `activity_of` and scope code as enforcement |
| Never-list | unchanged |

Order of work: PERM-UI phase 1 should be built with the activity field from day one. Building it on "Activity = Company" and migrating later would mean rewriting every grant.

---

## 7. Owner group reporting

### 7.1 What ERPNext gives

| Report | What it does | Limit |
|---|---|---|
| Consolidated Financial Statement | sums the companies under a group company in the company tree, by account; reporting-currency handling | **no eliminations**: the report file contains no inter-company or elimination logic (search of the file for "elimin", "inter company" and "internal": no result; in the rest of `erpnext/` the word "elimin" occurs only in asset-depreciation reports and chart-of-accounts templates); inter-company sales, receivables, payables and unrealised stock profit are simply added `[SRC accounts/report/consolidated_financial_statement/consolidated_financial_statement.py:756-800]` |
| Consolidated Trial Balance | several companies side by side and summed | same `[SRC accounts/report/consolidated_trial_balance/consolidated_trial_balance.py]` |
| Consolidated receivable / payable reports | group-level ageing | include inter-company balances `[SRC accounts/report/consolidated_accounts_receivable, consolidated_accounts_payable]` |
| P&L / balance sheet filtered by cost centre (with children) | activity P&L inside one company | P&L only; balance-sheet lines mostly carry no cost centre `[SRC accounts/report/financial_statements.py:798-800]` |
| Dimension-wise Accounts Balance | only if option B of 1.5 is adopted | `[SRC accounts/report/dimension_wise_accounts_balance_report]` |
| Inter Company Journal Entry | linked pair with equal totals | a posting tool, not a report `[SRC accounts/doctype/journal_entry/journal_entry.py:356-372]` |

The company tree needs a parent company. In ERPNext a group company is still a Company with its own ledger; whether PARIS GROUP is a legal entity or only a reporting node is OQ-3. As a reporting node it carries no transactions.

### 7.2 What must be built (`paris_erp` reports, owner only)

1. **Group activity view.** One page: every activity across all entities, sales, gross profit, expenses, result; drill to entity and branch. Source: GL by cost-centre subtree per company, grouped by PARIS Activity.
2. **Inter-company reconciliation.** For each pair of entities: "due from" on one side against "due to" on the other, and intercompany sales against intercompany purchases, with the unmatched documents listed (a Sales Invoice whose Purchase Invoice is still a draft, a return made on one side only). This is the control that keeps eliminations honest.
3. **Eliminations.** Remove, at group level: intercompany sales against intercompany cost of sales / purchases; due from against due to. Made easy by the dedicated accounts of section 2.1.
4. **Unrealised profit in stock.** For BELLA-made items still held by another entity at period end: quantity on hand × (transfer price − BELLA cost). Practical method: BELLA's intercompany margin ratio per item for the period, applied to the buyer's closing quantity of that item. An exact per-lot figure would need batch tracking of every supply and is not recommended at the start. The method is an accounting policy for the accountant to accept (OQ-2).
5. **Same-entity internal profit.** The management report of section 2.2: BELLA's internal revenue and margin by receiving activity, and how much is still in the receivers' stock.
6. **Presentation.** Three columns per line: sum of entities, eliminations, group. Every number traceable to documents. No manual elimination journals in phase 1; if the accountant requires posted eliminations, they go in a separate elimination company or finance book (later decision).

All of these are owner-only aggregates under D-036 and pass the leak tests before release.

---

## 8. Risks, open questions, test plan

### 8.1 Risks

| # | Risk | Severity | Mitigation |
|---|---|---|---|
| R-1 | Egyptian VAT, e-invoice and related-party pricing rules for inter-entity sales are not verified | High | accountant's written answer (OQ-2) before any build of flow (a) |
| R-2 | Entity accountant sees other entities, because Accounts roles are chain-wide in `branch.py` | High once a second company exists | change 6.3 (2) and leak tests before a second company is created anywhere but the lab |
| R-3 | New reports and doctypes leak figures across activity or entity (P1) | High | every new aggregate goes through the figures rules and canary tests; no report without them |
| R-4 | Group figures double-count BELLA's margin if eliminations are missing or wrong | Medium | reconciliation report first (7.2 point 2), eliminations second |
| R-5 | The counterpart Purchase Invoice is never confirmed, so the two entities' books disagree | Medium | PARIS Internal Supply status, ageing of unconfirmed receipts in the daily digest |
| R-6 | Gift cards, loyalty points and cross-branch returns are tied to one company in the cashier API `[SRC api/pos.py:412, 627, 644, 889]`, while D-026 (4) says customers and gift cards are shared across the chain | Medium, only if shops sit in more than one entity | OQ-10; if shared across entities, each redemption creates an inter-entity balance that must be designed |
| R-7 | Commission or piece-count fraud (attribution to a friend, inflated counts) | Medium | two-person rules, branch-limited lists, locks, exception lines (5.2, 5.3) |
| R-8 | Wrong BOM cost gives wrong transfer prices and wrong unrealised profit | Medium | owner-approved prices per season; variance report (section 4) |
| R-9 | An activity is later moved to another legal entity | Medium | planned migration: close the old activity record, open a new one in the new company, transfer stock by an inter-entity sale; history stays with the old record |
| R-10 | ERPNext's same-company internal transfer path behaves differently from this reading or changes in an upgrade | Low with b1 (not used) | b2 only as a lab comparison; upgrade gate (D-039) |
| R-11 | Frappe HR cannot take the statements as designed | Medium | prove in the lab before building statements' hand-off (T-P1) |
| R-12 | Scope creep: this design touches permissions, POS, stock, manufacturing, payroll and reporting at once | High | build in the packages of section 9, each with its own approval, tests and independent review |

### 8.2 Open questions for Michael

| # | Question | Why it matters | Recommendation / default |
|---|---|---|---|
| **OQ-1** | For each activity (PARIS, DONNA, BELLA, Kids, Home Wear): which legal entity is it in? Please list the legal entities and tick the activities under each | decides which internal sales are flow (a) and which are flow (b); nothing was assumed | none; needed first |
| **OQ-2** | With the accountant: for a sale between two of your legal entities, is VAT charged, is an e-invoice required, and at what value? Is a transfer between activities of the same entity outside VAT? Which entities are VAT / e-invoice registered? Is the unrealised-profit method of 7.2 acceptable? | legal and tax correctness of flows (a) and (b) | none; accountant's written answer |
| OQ-3 | Is there a holding company, or are the entities separately owned by you and your partners? Is the group view management-only? | consolidation basis; partners' shares in each entity | treat the group as a reporting node |
| **OQ-4** | Transfer price policy: cost plus a fixed margin, or wholesale price less a group discount? One price for all activities? | BELLA's profit, retail margins, tax position | cost plus a fixed margin, one list, owner-approved per season |
| OQ-5 | Do buying entities pay BELLA in cash per invoice, or run a current account settled monthly? | settlement documents | current account, monthly netting |
| OQ-6 | Commission: earned on invoice or on collection? Do BELLA salespeople earn on internal sales to group activities? Hold-back percentage against returns and when is it released? What if a month is negative? | commission engine rules | on invoice; no commission on internal supply; hold-back configurable; negative carried forward |
| OQ-7 | Retail: one salesperson per invoice or per piece? Can the cashier also be the salesperson? Fixed per piece or percentage for shop staff? | cashier screen change | one per invoice; cashier may sell only if you allow it per person |
| OQ-8 | Piece rate: per stage only, or per stage and model? Are rejected or reworked pieces paid? Who records the counts? Can a worker be on salary plus piece rate? | rate table and capture | per stage and model; rejected not paid; supervisor records, another approves; one mode per worker |
| OQ-9 | Do any employees work for two entities (accountants, drivers, store keepers)? Who pays them? | payroll per company; cost recharge | paid by one entity, recharged by inter-company entry |
| OQ-10 | If shops end up in different entities: are customers' loyalty points and gift cards valid across them? | inter-entity liabilities at every redemption | valid within one entity only, until designed |
| OQ-11 | Should an activity manager's access include shops opened later in his activity automatically? May a buying activity's manager see BELLA's internal price list? | PERM-UI G6 conflict | explicit "whole activity" tick; yes to his own purchase prices, no to BELLA's cost |
| OQ-12 | One accountant per entity, or one accountant for several? Does a chief accountant read all entities? | entity scoping | named companies per accountant; group view stays yours |
| OQ-13 | Can one shop sell goods of several activities (for example Kids items inside a PARIS shop)? If yes, does the sale belong to the shop's activity or the product's? | decides cost-centre tree (1.5 A) versus accounting dimension (1.5 B) | the shop's activity; goods arrive by internal supply |
| OQ-14 | Stock moves between two retail branches must keep working. If the two branches are in different entities, that move is a sale. Is that acceptable, or must such branches share an entity? | flow choice for branch-to-branch transfers | same activity → same entity, so ordinary transfers stay transfers |
| OQ-15 | Do BELLA's own outlets and external wholesale offices belong to the BELLA activity? | activity boundaries, commission scope | yes |
| OQ-16 | May anyone other than you approve commission rules, piece rates and internal prices? | new capabilities | you only at the start |
| OQ-17 | Opening balances: will each entity start from its own closing figures in the current books? | go-live data per company | yes, per entity, signed off by the accountant |

### 8.3 Test plan outline (Owner Lab / isolated test site, fake data only)

Fixture: two companies under a group company; entity X with two retail activities, entity Y with BELLA; distinct canary amounts per branch, activity and entity (P1). Each test reports name, PASS / FAIL / NOT TESTED, environment, evidence, untested limits. Local tests prove logic only, not production behaviour.

| ID | Test | Proves |
|---|---|---|
| T-M1 | activity with a warehouse, POS Profile or cost centre of another company is refused | 1.3, 1.4 |
| T-M2 | `activity_of` for every transaction type; a document mixing two activities' warehouses | 1.4 |
| T-A1 | inter-entity Sales Invoice → Purchase Invoice: links both ways, rate equal, GL of both companies as in 2.1 | flow (a) |
| T-A2 | price list without Buying + Selling is refused; currency mismatch refused | setup rules |
| T-A3 | counterpart left in draft appears in the reconciliation report and digest | R-5 |
| T-A4 | cancel one side, then the other; double creation of the counterpart refused | integrity |
| T-B1 | same-entity supply by Stock Entry: no income, no receivable; stock at cost; internal price only on the supply document | flow (b1) |
| T-B2 | same flow through ERPNext internal transfer, with the arm's-length setting off and on: GL, valuation, what the reader sees | comparison b2 |
| T-B3 | management entries in a second finance book excluded from the default statements | option b3 |
| T-C1 | external BELLA sale with the customer's salesperson copied | flow (c) |
| T-C2 | manufacture with per-piece operations: finished-goods value = materials + stage rates; account credited | section 4 |
| T-D1 | inter-entity return: both documents, stock values on both sides, reconciliation back to zero | flow (d) |
| T-D2 | price increase and decrease after invoicing, both entities, goods still in stock and already sold | flow (d) |
| T-D3 | same-entity return and price adjustment rows | flow (d) |
| T-K1 | commission percentage and fixed per piece; rule change by date does not alter past entries | 5.2 |
| T-K2 | own sales only: a second person on the invoice is refused in phase 1 | 5.2 |
| T-K3 | full and partial return, return after payout, cancelled invoice: negative rows with the original rule; whether ERPNext copies Sales Team rows to a return | 5.2 |
| T-K4 | cashier cannot pick a salesperson of another branch; attribution cannot change after submit; offline sale keeps its salesperson through sync | controls |
| T-K5 | commission figures hidden from a user with an open shift and from staff without a grant | D-034 / D-035 |
| T-W1 | piece counts: recorder ≠ worker, approver ≠ recorder, total ≤ work order quantity, lock after statement | 5.3 |
| T-P1..P3 | Frappe HR in the test site: statement → Additional Salary → salary slip → GL; advances; a negative commission month | payroll hand-off |
| T-S1 | activity manager: lists, single documents, reports, exports, prints, counts, search, REST v1 / v2 for another activity of the same entity show no canary | 6.2 |
| T-S2 | entity accountant: the same routes for another company | 6.2, R-2 |
| T-S3 | cashier and branch manager behaviour unchanged: full existing regression (P3), blind count included | no regression |
| T-S4 | each side of an inter-entity pair cannot open the other side's document | 6.3 (6) |
| T-S5 | BELLA cost fields invisible to a buying activity's manager on every route | 6.3 (5) |
| T-S6 | POS sale to an internal customer: current behaviour recorded, then refusal | 6.3 (7) |
| T-S7 | grant with an activity of another company, or a branch outside the activity, refused; revocation immediate | PERM-UI |
| T-G1 | consolidation with eliminations: seeded inter-entity sales, part sold on, part in stock; group profit equals the hand-computed figure | section 7 |
| T-G2 | group and entity-wide reports refused to everyone but the owner, including a non-owner System Manager | D-036 |
| T-R1 | concurrency: two receipts of one supply; a return during receipt | integrity |
| T-R2 | failure and rollback: error after the Sales Invoice and before the Purchase Invoice leaves no half-made pair | integrity |
| T-U1 | upgrade gate: the cited ERPNext functions still exist with the same behaviour on a version change | D-039 |

Independent review of the final diff against these criteria before any merge, as for every round.

---

## 9. Effort estimate

Basis (inspected, D-067 rule 8): `apps/paris_erp` on `paris-audit` @ `65ad347` is about 12,500 lines of Python and 72 test files; `branch.py` is 488 lines carrying 18 list rules and two document rules; the capability registry exists but the grant store does not; the cashier API (`api/pos.py`, 1,725 lines) has no salesperson, activity or internal-customer handling; nothing for manufacturing, payroll or consolidation exists in `paris_erp`.

Unit: engineer working days, including writing the tests first and making them pass. Not included: independent review time, Michael's approvals, the accountant's answers, Frappe HR study, any Egypt tax or e-invoice work. These are estimates from reading the code, not promises.

| Package | Content | Depends on | Days |
|---|---|---|---|
| E1 | PARIS Activity doctype, master tagging, `activity_of`, company validations, cost-centre tree set-up script | OQ-1 | 3–5 |
| E2 | Entity and activity scoping: accounts roles entity-wide, activity rules for non-POS documents, stock-guard allowance, cost scope, PARIS doctypes, leak tests | E1; PERM-UI phase 1 built with the activity field (its own estimate in its design) | 8–12 |
| E3 | PARIS Internal Supply for both treatments, internal parties and price list, counterpart creation, returns, price adjustments, digest lines | E1, E2, OQ-2, OQ-4 | 8–12 |
| E4 | Group reporting: activity view, inter-company reconciliation, eliminations, unrealised profit, same-entity internal profit, owner-only guards | E1, E3 | 6–10 |
| E5 | Commissions: rule, entry ledger, salesperson on the cashier API and screen including the offline payload, returns, statement, hold-back | E1, OQ-6, OQ-7 | 7–10 |
| E6 | Piece-rate: rate table, capture (Job Card or production log), wage statement, labour variance report | manufacturing study and one-model trial, OQ-8 | 6–9 |
| E7 | Owner Lab fixture: two entities, three activities, canaries, one BELLA model | Owner Lab (D-069 C1) | 3–5 |
| | **Total** | | **41–63** |
| later | Payroll hand-off for E5 and E6 | Frappe HR installed and studied in the test site | 2–3 each, **UNVERIFIED** |

Suggested order: E7 and E1 → E2 → E5 (retail value soonest, no legal questions) → E3 → E4 → E6. Flow (a) of E3 does not start before OQ-1 and OQ-2 are answered.

---

## 10. What this document does not do

- It does not decide which activity is in which entity.
- It does not state Egyptian tax or e-invoice rules.
- It does not replace the manufacturing study, the Frappe HR study or the PERM-UI design; it gives each the constraints that come from the entity and activity model.
- It changes no earlier decision. Where it meets one (PERM-UI rule G6; D-026 (4) on shared gift cards; the "Activity = Company" assumption of PERM-1 and the mobile design), the conflict is listed as an open question, not resolved here.
