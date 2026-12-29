"""The daily report's empty day (owner remark 24 Dec): on a day with no sale in the branches shown, last_sales_day is the last earlier day
with a submitted sale in those branches; another branch's later sale never counts. Prints CHECK daily_report_empty <name>=PASS|FAIL.
Read only: it creates nothing (it reads the lab's own fake sales)."""
import frappe
from frappe.utils import add_days, getdate

from paris_erp import branch as B
from paris_erp import daily_report as DR


def check(name, ok, detail=""):
    print(f"CHECK daily_report_empty {name}={'PASS' if ok else 'FAIL'} {str(detail)[:240]}".rstrip(), flush=True)


try:
    frappe.set_user("Administrator")
    rows = frappe.db.sql("""select pos_profile, max(posting_date) from `tabSales Invoice` where docstatus = 1 and is_return = 0
                            and ifnull(pos_profile, '') != '' group by pos_profile""")
    if not rows:
        print("INFO daily_report_empty no sales on this site: nothing to check", flush=True)
    else:
        prof, last = rows[0][0], getdate(rows[0][1])
        branch = B.branch_of_profile(prof)
        mine = B.profiles_of_branches([branch])
        days = sorted({getdate(d[0]) for d in frappe.db.sql("""select distinct posting_date from `tabSales Invoice` where docstatus = 1
                                                                 and is_return = 0 and pos_profile in %s""", (tuple(mine),))})
        # CI sells today, so the day after the newest sale is in the future: take the first EARLIER day with no sale in these branches
        # (between two sale days), else the day before the first sale (no earlier sale: none named). Always checks something.
        sold = set(days)
        empty = next((add_days(d, 1) for d in days if add_days(d, 1) not in sold and getdate(add_days(d, 1)) <= getdate()), None)
        if empty and getdate(empty) <= getdate():
            before = max(d for d in days if d < getdate(empty))
            r = DR.get_daily_report(str(empty), branch)
            check("an_empty_day_names_the_last_day_with_a_sale", r.get("last_sales_day") == str(before), f"{empty} {r.get('last_sales_day')} {before}")
        first = add_days(days[0], -1)
        r = DR.get_daily_report(str(first), branch)
        check("an_empty_day_before_any_sale_names_none", r.get("last_sales_day") is None, f"{first} {r.get('last_sales_day')}")
        r = DR.get_daily_report(str(days[-1]), branch)
        check("a_day_with_sales_names_none", r.get("last_sales_day") is None, r.get("last_sales_day"))
finally:
    frappe.set_user("Administrator")
print("INFO daily_report_empty end of script", flush=True)
