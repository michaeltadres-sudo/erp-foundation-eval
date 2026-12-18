"""Sales / stock / sell-through by season and item group (F1, D-076). The season is the item's season (set from the purchase line, P-09 rule 4).
Stock value (a cost) is a column only for users who see cost (PUR-VIEW, cost_guard.sees_cost); the report's roles exclude branch staff."""
import frappe

from paris_erp import branch
from paris_erp import season_logic as L
from paris_erp.cost_guard import STAFF_ROLES, sees_cost


def execute(filters=None):
    filters = filters or {}
    cost = sees_cost()
    frappe.only_for(("System Manager", "Accounts Manager", "Accounts User"))
    if set(frappe.get_roles()) & set(STAFF_ROLES):        # first real run: a branch manager who also holds Accounts User is chain-wide by role, yet staff never run this report
        frappe.throw("Not permitted", frappe.PermissionError)
    if branch.is_restricted():        # M4 (RF1): the raw SQL below ignores branch scope, so only chain-wide users run it
        frappe.throw("Not permitted", frappe.PermissionError)
    args = {"season": filters.get("season") or None, "item_group": filters.get("item_group") or None}
    # constant SQL text (B1 RF2, gate no_sql_built_from_variable_text): optional filters are bound parameters, stock_value is always read and dropped below for non-PUR-VIEW users
    sales = frappe.db.sql(
        """select i.paris_season as season, i.item_group, sum(sii.stock_qty) as qty, sum(sii.base_net_amount) as amount
           from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent join `tabItem` i on i.name = sii.item_code
           where si.docstatus = 1 and (%(season)s is null or i.paris_season = %(season)s) and (%(item_group)s is null or i.item_group = %(item_group)s)
           group by i.paris_season, i.item_group""", args, as_dict=True)
    stock = frappe.db.sql(
        """select i.paris_season as season, i.item_group, sum(b.actual_qty) as qty, sum(b.stock_value) as value
           from `tabBin` b join `tabItem` i on i.name = b.item_code
           where (%(season)s is null or i.paris_season = %(season)s) and (%(item_group)s is null or i.item_group = %(item_group)s)
           group by i.paris_season, i.item_group""", args, as_dict=True)
    if not cost:
        for x in stock:
            x.pop("value", None)             # the cost never reaches the report builder for a user without PUR-VIEW
    rows = L.build_report(sales, stock)
    if not cost:
        for r in rows:
            r.pop("stock_value", None)
    return L.columns(cost), rows
