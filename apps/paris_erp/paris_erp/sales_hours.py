"""D-146 (owner, 26 Dec 2026, «حطهم»): SALES BY HOUR and the first charts («البيع بالساعة», /desk/paris-sales-hours). Read only.

get_sales_by_hour(day_from, day_to, branch): the submitted cashier invoices of the branches shown, per hour of the day and per day. The gate
is the daily report's own (daily_report.has_permission: RPT-DAILY-VIEW per branch, the blind count, D-036 company figures), so it shows
nothing the daily report would not. Totals are the invoices' grand totals (returns negative); nothing about what the goods were bought for."""
import frappe
from frappe import _

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import daily_report as DR
from paris_erp import sales_hours_logic as L


@frappe.whitelist(methods=["GET"])
def get_sales_by_hour(day_from: str | None = None, day_to: str | None = None, branch: str | None = None):
    branch = None if branch == "" else branch
    shown, allowed = DR.has_permission(branch=branch)
    try:
        a, b = L.parse_range(day_from or None, day_to or None, str(clock.today()))
    except ValueError as exc:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(exc), title=_("PARIS sales by hour"))
    profiles = B.profiles_of_branches(list(shown))
    rows = []
    if profiles:
        # an offline sale counts at the hour it was made, not the hour it was synced (review 29 Dec, finding 11)
        made = "coalesce(hour(paris_offline_created_at), hour(posting_time))" if frappe.db.has_column("Sales Invoice", "paris_offline_created_at") else "hour(posting_time)"
        rows = frappe.db.sql(f"""select {made} as hour, posting_date as day, is_return, grand_total as total
                                from `tabSales Invoice` where docstatus = 1 and posting_date between %s and %s and pos_profile in %s""",
                             (a, b, tuple(profiles)), as_dict=True)
    hours = L.by_hour(rows)
    return {"from": a, "to": b, "branches": shown, "allowed_branches": allowed, "hours": hours, "busiest": L.busiest(hours),
            "days": L.by_day(rows, a, b)}
