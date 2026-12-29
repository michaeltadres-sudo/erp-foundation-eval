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
        newest = frappe.db.sql("""select max(posting_date) from `tabSales Invoice` where docstatus = 1 and is_return = 0 and pos_profile in %s""",
                               (tuple(mine),))[0][0]
        empty = add_days(getdate(newest), 1)
        while frappe.db.exists("Sales Invoice", {"docstatus": 1, "is_return": 0, "pos_profile": ["in", mine], "posting_date": empty}):
            empty = add_days(empty, 1)
        if getdate(empty) > getdate():
            print("INFO daily_report_empty the branch sold today: the empty day is in the future, nothing to check", flush=True)
        else:
            r = DR.get_daily_report(str(empty), branch)
            check("an_empty_day_names_the_last_day_with_a_sale", r.get("last_sales_day") == str(getdate(newest)), r.get("last_sales_day"))
            r = DR.get_daily_report(str(newest), branch)
            check("a_day_with_sales_names_none", r.get("last_sales_day") is None, r.get("last_sales_day"))
finally:
    frappe.set_user("Administrator")
print("INFO daily_report_empty end of script", flush=True)
