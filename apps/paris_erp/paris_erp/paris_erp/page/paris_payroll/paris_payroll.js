/* D-146: THE MONTHLY PAY SHEET and bonuses / penalties («كشف المرتبات», /desk/paris-payroll). Arabic, right to left, made for a phone.
 * Server: paris_erp.payroll (who reads: the owner and the accountant; only the owner approves a bonus or a penalty). Read only: it pays nothing. */
frappe.pages["paris-payroll"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v) => esc(format_number(v || 0, null, 2));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "كشف المرتبات", single_column: true });
	const month = page.add_field({ fieldname: "month", label: "الشهر (سنة-شهر)", fieldtype: "Data", default: frappe.datetime.get_today().slice(0, 7), change: () => load() });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:900px;margin:auto"></div>').appendTo(page.main);
	page.add_inner_button("ملف Excel", () => {
		window.open("/api/method/paris_erp.payroll.monthly_sheet_csv?month=" + encodeURIComponent(month.get_value() || ""), "_blank");
	});
	page.add_inner_button("مكافأة أو خصم", () => {
		const d = new frappe.ui.Dialog({
			title: "مكافأة أو خصم",
			fields: [
				{ fieldname: "employee", fieldtype: "Link", options: "Employee", label: "الموظف", reqd: 1 },
				{ fieldname: "kind", fieldtype: "Select", label: "النوع", reqd: 1, options: [{ label: "مكافأة", value: "Bonus" }, { label: "خصم", value: "Penalty" }] },
				{ fieldname: "amount", fieldtype: "Currency", label: "المبلغ", reqd: 1 },
				{ fieldname: "reason", fieldtype: "Small Text", label: "السبب", reqd: 1 },
			],
			primary_action_label: "سجّل",
			primary_action: async (v) => {
				d.hide();
				try {
					await frappe.xcall("paris_erp.payroll.record_adjustment", { employee: v.employee, month: month.get_value(), kind: v.kind, amount: v.amount, reason: v.reason });
					frappe.show_alert({ message: "اتسجل، ومستني موافقة المالك", indicator: "green" });
				} catch (e) {
					frappe.msgprint("ماتسجلش.");
				}
			},
		});
		d.show();
	});

	async function load() {
		const args = { month: month.get_value() || "" };
		let r;
		try {
			r = await frappe.xcall("paris_erp.payroll.monthly_sheet", args, "GET");
		} catch (e) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("الكشف ده للمالك والمحاسب بس، أو الشهر مش صح (سنة-شهر).")}</div>`);
			return;
		}
		const L = r.labels || {};
		const cols = ["employee_name", "salary", "commission_paid", "commission_held", "bonuses", "penalties", "advance", "net"];
		const head = cols.map((c) => `<th>${esc(L[c] || c)}</th>`).join("");
		const rows = r.rows.map((x) => "<tr>" + cols.map((c) => `<td>${c === "employee_name" ? esc(x[c]) + `<div class="text-muted small">${esc(x.branch || "")}</div>` : num(x[c])}</td>`).join("") + "</tr>").join("");
		$body.get(0).innerHTML = `<div class="text-muted small" style="margin-bottom:8px">${esc("العمولة " + r.commission_per_piece + " للقطعة، ومحجوز " + r.commission_held_percent + "% للمرتجع لآخر الموسم. الكشف بيحسب بس، الصرف عندك.")}</div>
<div style="overflow-x:auto"><table class="table table-condensed"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody>
<tfoot><tr><th>${esc("الإجمالي")}</th>${cols.slice(1).map((c) => `<th>${num(r.totals[c])}</th>`).join("")}</tr></tfoot></table></div>`;
	}
	load();
};
