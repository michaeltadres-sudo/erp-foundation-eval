# خارطة طريق PARIS ERP على ERPNext: أولويات مايكل (28 نوفمبر 2026)

دي أهم النقط بكلام مايكل. مفيش هنا أي التزام بتاريخ. أي حاجة مدفوعة محتاجة موافقته.

## 1. المتابعة الكاملة من الموبايل (أهم نقطة)
- لوحة لصاحب الشغل: صفحة ويب على الموبايل تتحط على الشاشة الرئيسية (PWA). فيها مبيعات كل فرع لحظيًا، والدرج، والتنبيهات، والمخزون، والعجز.
- صفحات ERPNext بتفتح على الموبايل، بس شكلها شكل كمبيوتر. عشان كده صفحة صاحب الشغل هنعملها إحنا ومخصوصة للموبايل.

## 2. تقارير دورية وتنبيهات على الموبايل والواتساب
- تقارير:
  - يومية: قفلة كل فرع، والمبيعات، والمرتجع، والخصومات، والعجز.
  - أسبوعية وشهرية.
- تنبيهات لحظية في الحالات دي:
  - خصم كبير.
  - بيع تحت سعر الجملة.
  - عجز في الدرج.
  - مرتجع كبير.
  - موديل بيبيع كويس وقرّب يخلص.
- القنوات:
  - إشعارات في صفحة صاحب الشغل: مجانية.
  - الواتساب: مايكل كان عايز يجرب Green-API قبل كده. الخدمة الفعلية وتكلفتها محتاجين موافقته.

## 3. موقع العملاء
- مربوط بقاعدة بيانات البرنامج: نفس الأصناف والأسعار والرصيد. طلب الموقع بيتحول لفاتورة في فرع.
- **لسه ما اتحددش** إيه اللي يظهر على الموقع وإيه لأ (التكلفة، سعر الجملة، كميات الرصيد...). ده هيتحدد مع مايكل قبل البناء.
- **قياس اللبس على العميل (Virtual try-on) نقطة مهمة.**
  - محتاج خدمة ذكاء اصطناعي خارجية، ليها تكلفة، وجودتها لازم تتجرب الأول.
  - نبدأ بتجربة على صور وهمية، ونعرض التكلفة قبل أي ربط.
- اتجاه تصميم الموقع اللي اتختار قبل كده: "حيوي وشبابي".

## 4. تقارير الذكاء الاصطناعي والبرنامج كـ"فريق إداري كامل"
مايكل مش عايز برنامج يسجّل بيانات وبس. عايز فريق إداري لكل قسم، يتابعه من نفسه من غير ما يطلب:
- **المبيعات:** أداء الفروع، والموديلات الأكثر والأقل بيعًا، والمقاسات والألوان.
- **المخزون والمشتريات:** البضاعة الراكدة، واقتراحات التحويل بين الفروع، وإيه اللي محتاج يتطلب تاني.
- **المالية:** ربحية كل فرع، والدرج، والعجز، والآجل، والمستحق للموردين.
- **الموظفين:** أداء كل بياع والتارجت.
- **المخاطر:** الخسائر، وأنماط الكاشير، والمرتجع العالي، والديون اللي عدّت الحد.
- **التطوير:** إيه اللي بيخلي الفرع يكسب، وإمتى ينفع نفتح فرع جديد، والجاهزية لفتحه من غير ما الأمور تفلت.

قاعدة فنية:
- كل الأرقام بتيجي من قاعدة البيانات (SQL)، والذكاء الاصطناعي بيكتب الشرح والتوصية بس.
- أي تقرير أو تنبيه فيه رقم مش موجود في البيانات بيترفض.

خدمة الذكاء الاصطناعي ليها تكلفة شهرية، وبتتعرض على مايكل ويوافق عليها قبل الربط.

## ترتيب الشغل (اقتراح، ومايكل يغيّره)
1. شاشة الكاشير، وتسجيل العجز. الاتنين شغالين دلوقتي.
2. المشتريات والاستلام السريع، والصلاحيات، والتحويل بين الفروع، والطباعة، ونقل بيانات سهل.
3. صفحة صاحب الشغل على الموبايل، والتقرير اليومي، والتنبيهات اللحظية. الكل مجاني جوه البرنامج.
4. تشغيل تجريبي في فرع واحد. محتاج قرار السيرفر وتكلفته.
5. التقارير الذكية والفريق الإداري، قسم قسم.
6. الموقع، وبعده قياس اللبس بعد ما نجرب تكلفته وجودته.

## Additional requirements (28 Nov 2026), assess only: do not implement without Michael's approval
Run the assessment after the current cashier work and its tests finish. Do not interrupt anything running.

**Critical for the cashier:**
1. **Fast exchange:**
   - original invoice, returned piece, replacement piece, stock;
   - price difference: pay the extra or refund the difference when allowed;
   - payment method, drawer, discounts, return and exchange policy;
   - audit trail, preventing duplicates, accounting entries, restrictions and approvals.
2. **Salesperson separate from the cashier:**
   - one or more salespeople per invoice;
   - targets and commissions;
   - performance reports, with returns affecting the salesperson;
   - responsibility for discounts, attribution history, permissions.
   - The cashier is never counted as the salesperson unless explicitly assigned.

**Important for the ERP:**
3. **Branch expenses** (rent, electricity, salaries, operating, other): categorised per activity and branch, used for real profitability.
4. **Reserving an item from another branch:**
   - who owns the reservation, expiry, status, preventing duplicates;
   - transfer, cancellation, notifications, stock allocation;
   - permissions and audit trail.
5. **Backup and disaster recovery:** automatic, stored independently of the main server, with restoration actually tested and documented. A backup is not counted reliable until its restoration has been tested.

**Future:**
6. Seasonal markdown intelligence, with price changes across branches under control.
7. Reprinting price labels when the price changes, kept in sync with the system price.
8. Supplier returns, settlements and payment due dates.
9. WhatsApp marketing consent: recording consent, opting out, and stopping marketing messages after withdrawal.

**Deliverable of the assessment:**
- For each requirement: exists / partial / missing, with evidence.
- Architectural conflicts.
- What would force a redesign of the cashier screen, the invoice structure, stock movements or the accounting logic.
- Priorities and a technical impact assessment.
- A recommendation: should exchange and salesperson go into the cashier screen before it is finalised?

## Cashier decisions: Michael approved the proposed defaults (28 Nov 2026, 06:20)
1. Credit limit for a new customer = 0. No credit sales until a manager sets a limit for that customer.
2. Sync issues and drafts awaiting review: the branch manager reviews them daily, and Michael sees a summary (inside the daily report).
3. Discount limit by role: the cashier gets a lower limit and the branch manager a higher one. The figures are settings the owner can change.
4. Reasons for taking cash out are a fixed list (expense, change float, cash deposit, ...), each mapped to an account.
5. Loyalty points require a customer name and phone number. A walk-in customer without a name does not earn points.
6. Gift cards — expiry, and whether a return can be refunded onto a card: **provisional** until the accountant's opinion. For now, no expiry, and a return goes back to the original payment method.

**Still pending:** the accountant's opinion on the cash-difference account (currently Indirect Expenses) and on how gift cards are recorded (currently a Bank-type liability account). These are provisional and must be confirmed before live operation.
