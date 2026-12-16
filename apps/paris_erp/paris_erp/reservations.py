"""Stock RESERVED in a branch, from every source, in one place (F21 deposits, D-084; F27 online orders, D-085).

A branch's FREE stock for a new reservation or a counter sale is its Bin actual_qty minus everything reserved here. Each source is a parent
doctype whose open rows reserve their child lines in their branch:
- PARIS Deposit (F21): status Open, lines PARIS Deposit Item, branch column `branch`.
- PARIS Online Order (F27): statuses New .. Shipped, lines PARIS Online Order Item, branch column `branch`; counted only where its table exists
  (the F27 branch). MERGE POINT with F27 (docs/features/F21.md): once both are merged, online_orders.register and online_orders.guard_sale should
  read reserved_qty() here instead of their own online-only sum, so an online order cannot take a piece a deposit reserved either (the F21 side
  already counts the online orders).
The queries are fixed text; with lock=True the rows are read FOR UPDATE, so two requests cannot reserve the same last piece."""
import frappe
from frappe.utils import cint

DEPOSIT = "PARIS Deposit"
ONLINE = "PARIS Online Order"


def _deposits(item_code, warehouse, exclude, lock):
    rows = frappe.db.sql("select i.`qty` from `tabPARIS Deposit Item` i join `tabPARIS Deposit` d on d.`name` = i.`parent` "
                         "where i.`parenttype` = 'PARIS Deposit' and d.`branch` = %(w)s and i.`item_code` = %(i)s "
                         "and d.`status` = 'Open' and d.`name` != %(x)s" + (" for update" if lock else ""),
                         {"w": warehouse, "i": item_code, "x": exclude or ""})
    return sum(cint(r[0]) for r in rows)


def _online(item_code, warehouse, exclude, lock):
    if not frappe.db.table_exists(ONLINE):
        return 0
    rows = frappe.db.sql("select i.`qty` from `tabPARIS Online Order Item` i join `tabPARIS Online Order` o on o.`name` = i.`parent` "
                         "where i.`parenttype` = 'PARIS Online Order' and o.`branch` = %(w)s and i.`item_code` = %(i)s "
                         "and o.`status` in ('New', 'Confirmed', 'Packed', 'Shipped') and o.`name` != %(x)s" + (" for update" if lock else ""),
                         {"w": warehouse, "i": item_code, "x": exclude or ""})
    return sum(cint(r[0]) for r in rows)


def reserved_qty(item_code, warehouse, exclude=None, lock=False):
    """Pieces of the item reserved in the warehouse by every source. exclude = (doctype, name): that one document's own reservation is left
    out (its own sale or pickup)."""
    ex_dt, ex_name = exclude if exclude else (None, None)
    return (_deposits(item_code, warehouse, ex_name if ex_dt == DEPOSIT else None, lock)
            + _online(item_code, warehouse, ex_name if ex_dt == ONLINE else None, lock))


def actual_qty(item_code, warehouse, lock=False):
    rows = frappe.db.sql("select `actual_qty` from `tabBin` where `item_code` = %(i)s and `warehouse` = %(w)s" + (" for update" if lock else ""),
                         {"i": item_code, "w": warehouse})
    return float(rows[0][0] or 0) if rows else 0.0


def any_open():
    if frappe.db.table_exists(DEPOSIT) and frappe.db.exists(DEPOSIT, {"status": "Open"}):
        return True
    return bool(frappe.db.table_exists(ONLINE) and frappe.db.exists(ONLINE, {"status": ["in", ["New", "Confirmed", "Packed", "Shipped"]]}))
