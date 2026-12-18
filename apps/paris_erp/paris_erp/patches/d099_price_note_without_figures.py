"""F13 D-099: a purchase document's supplier price note no longer carries the old / new price (shown only through supplier_watch.price_note to the
people the owner allows). Documents flagged before this change: their note is replaced by the note without figures (no Version row is written).
Their price button shows nothing until the document is saved again (the keys of its alert rows were not stored then)."""
import frappe


def execute():
    note = "تنبيه سعر مورد: سعر مختلف عن آخر شراء من نفس المورد. السعر القديم والجديد يظهر لمن له صلاحية رؤية التكلفة (زرار سعر المورد)."
    for dt in ("Purchase Invoice", "Purchase Receipt"):
        if not frappe.get_meta(dt).has_field("paris_price_alert_note"):
            continue
        for name in frappe.get_all(dt, filters={"paris_price_alert_note": ["is", "set"]}, pluck="name"):
            frappe.db.set_value(dt, name, "paris_price_alert_note", note, update_modified=False)
