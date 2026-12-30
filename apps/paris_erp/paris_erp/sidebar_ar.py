"""D-145 item 11 and trial remark T2 (26 Dec): the desk's own sidebar of the PARIS ERP module, as the owner and every full-desk person see it.
Frappe computes it from the module's doctypes and names each row by the doctype's English name, the program's internal records too. Here:
the internal ones leave the sidebar and the rest carry Arabic names. Only the view (pure, no Frappe): every document keeps its own
permission, and nothing is added. tests/paris/test_group_d_sidebar.py fails when a new doctype has neither an Arabic name nor a place in
INTERNAL."""

# the program's own records, never a page for a person to open from the sidebar
INTERNAL = frozenset({
    "PARIS Advance Deduction", "PARIS Alert Heartbeat", "PARIS Approval PIN", "PARIS Attendance Close", "PARIS Audit Log Access",
    "PARIS Audit Seal", "PARIS Backup Run", "PARIS Bank Voucher Claim", "PARIS Binlog Segment", "PARIS Branch Authority",
    "PARIS Campaign Recipient", "PARIS Campaign Redemption", "PARIS Emergency Approver", "PARIS Emergency Request", "PARIS Exceptions Digest",
    "PARIS Figures Grant", "PARIS File Segment", "PARIS Gift Card Entry", "PARIS Import Preset", "PARIS Import Run", "PARIS Owner Device",
    "PARIS Owner Recovery", "PARIS Protection Gap", "PARIS Statement Batch", "PARIS Stock Chain Grant", "PARIS Stocktake Count",
    "PARIS Stocktake Line", "PARIS Sync Issue", "PARIS Update Request",
})

LABELS = {
    "PARIS Anomaly": "الحركات الغريبة", "PARIS Attendance": "الحضور", "PARIS Attendance Branch": "حضور الفروع", "PARIS Audit Log": "سجل الحركات",
    "PARIS Backup Settings": "إعدادات النسخة الاحتياطية", "PARIS Bank Statement": "كشوف البنك", "PARIS Branch Expense": "مصروفات الفروع",
    "PARIS Campaign": "العروض للزباين", "PARIS Cash Handover": "تسليم الفلوس", "PARIS Cash Move": "حركات الدرج",
    "PARIS Cash Move Reason": "أسباب حركات الدرج", "PARIS Cheque": "الشيكات", "PARIS COD Settlement": "تحصيل شركات الشحن",
    "PARIS Commission Rule": "قواعد العمولة", "PARIS Customer Statement": "كشوف حساب الزباين", "PARIS Damaged Loss Account": "حساب خسارة التالف",
    "PARIS Damaged Lot": "التالف", "PARIS Damaged Warehouse": "مخازن التالف", "PARIS Deposit": "العربون والحجز",
    "PARIS Discount Approval": "موافقات الخصم", "PARIS Discount Cap": "حدود الخصم", "PARIS Discount Reason": "أسباب الخصم",
    "PARIS Employee Advance": "سلف الموظفين", "PARIS Expense Category": "أنواع المصروفات", "PARIS Expense Budget": "ميزانية مصروفات الفروع", "PARIS Promotion": "عروض الكاشير", "PARIS Pay Rate": "مرتبات الموظفين", "PARIS Pay Adjustment": "المكافآت والخصومات", "PARIS Piece Rate": "أسعار القطعة", "PARIS Production Log": "قطع العمال اليومية", "PARIS Team Card": "كروت فريقك", "PARIS Team Card Event": "تاريخ كروت فريقك", "PARIS Team Run": "مراجعات فريقك", "PARIS Gift Card": "كروت الهدايا",
    "PARIS Obligation": "الالتزامات", "PARIS Online Order": "طلبات الأونلاين", "PARIS Overdue Alert": "تنبيهات الآجل المتأخر",
    "PARIS Permission Rule": "الصلاحيات", "PARIS Price Change": "تغييرات الأسعار", "PARIS Reconciliation": "مطابقة الحسابات",
    "PARIS Return Approval": "موافقات المرتجع", "PARIS Sales Target": "أهداف البيع", "PARIS Season": "المواسم", "PARIS Season Pack": "ملف الموسم",
    "PARIS Settings": "إعدادات باريس", "PARIS Shortage Claim": "مطالبات النقص", "PARIS Stock Keeper": "أمناء المخازن", "PARIS Stocktake": "الجرد",
    "PARIS Supplier Alert": "تنبيهات أسعار الموردين", "PARIS Transfer Suggestion": "تحويلات الفروع", "PARIS WhatsApp Message": "رسائل الواتساب",
}
SECTIONS = {"Reports": "التقارير", "Pages": "الصفحات", "Dashboards": "لوحات الأرقام", "Home": "الرئيسية"}


def arabic_sidebar(items):
    """The module sidebar's rows: internal doctypes dropped, ours named in Arabic, the module's home and section titles in Arabic. A new
    list; the rest untouched."""
    if items is None:
        return None
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append(it)
            continue
        if it.get("link_type") == "DocType" and it.get("link_to") in INTERNAL:
            continue
        x = dict(it)
        if x.get("link_type") == "DocType" and x.get("link_to") in LABELS:
            x["label"] = LABELS[x["link_to"]]
        elif x.get("type") == "Section Break" or (x.get("link_type") == "Workspace" and x.get("label") == "Home"):
            x["label"] = SECTIONS.get(x.get("label"), x.get("label"))
        out.append(x)
    return out
