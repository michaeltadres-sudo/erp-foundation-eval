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
					loadPending();
				} catch (e) {
					frappe.msgprint("ماتسجلش.");
				}
			},
		});
		d.show();
	});

	const $pending = $('<div dir="rtl" style="text-align:right;max-width:900px;margin:auto"></div>').prependTo(page.main);

	// the owner approves or rejects here (review 1 #9); anybody else sees nothing of this list
	async function loadPending() {
		let rows;
		try {
			rows = await frappe.xcall("paris_erp.payroll.pending_adjustments", {}, "GET", { silent: true });
		} catch (e) {
			$pending.empty();
			return;
		}
		if (!rows.length) {
			$pending.empty();
			return;
		}
		const kindAr = { Bonus: "مكافأة", Penalty: "خصم" };
		$pending.get(0).innerHTML = `<h5>${esc("مستني موافقتك")}</h5>` + rows.map((r, i) => `<div class="frappe-card" style="padding:10px;margin-bottom:8px">
<b>${esc(kindAr[r.kind] || r.kind)} ${num(r.amount)}</b> ${esc("لـ")} ${esc(r.employee_name)} <span class="text-muted small">${esc(r.month)} ${esc(r.branch || "")}</span>
<div class="small">${esc(r.reason)}</div><div class="text-muted small">${esc("سجّلها")} ${esc(r.recorded_by)}</div>
<button class="btn btn-xs btn-primary" data-ok="1" data-i="${i}">${esc("موافق")}</button>
<button class="btn btn-xs btn-default" data-ok="0" data-i="${i}">${esc("رفض")}</button></div>`).join("");
		$pending.find("button").on("click", function () {
			const r = rows[cint($(this).attr("data-i"))];
			const ok = $(this).attr("data-ok") === "1";
			const send = async (note) => {
				try {
					await frappe.xcall("paris_erp.payroll.decide_adjustment", { name: r.name, approve: ok ? 1 : 0, note: note || "" });
					frappe.show_alert({ message: ok ? "اتوافق عليها" : "اترفضت", indicator: ok ? "green" : "orange" });
				} catch (e) {
					frappe.msgprint("ماتمتش.");
				}
				loadPending();
				load();
			};
			if (ok) {
				frappe.confirm(esc("توافق على " + (kindAr[r.kind] || r.kind) + " " + format_number(r.amount, null, 2) + " لـ " + r.employee_name + "؟"), () => send(""));
			} else {
				frappe.prompt({ fieldname: "note", fieldtype: "Small Text", label: "سبب الرفض", reqd: 1 }, (v) => send(v.note), "رفض");
			}
		});
	}

	async function load() {
		const args = { month: month.get_value() || "" };
		let r;
		try {
			r = await frappe.xcall("paris_erp.payroll.monthly_sheet", args, "GET", { silent: true });
		} catch (e) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("الكشف ده للمالك والمحاسب بس، أو الشهر مش صح (سنة-شهر). مدير الفرع يقدر يسجّل مكافأة أو خصم لموظفين فرعه من الزرار فوق.")}</div>`);
			return;
		}
		const L = r.labels || {};
		const note = (x) => {
			const n = [];
			if (x.no_commission_rule) n.push("مالوش قاعدة عمولة في شاشة البياعين، فعمولته صفر");
			if (x.left) n.push("ساب الشغل قبل الشهر ده، فمالوش مرتب فيه");
			if (x.leaves_this_month) n.push("ساب الشغل في الشهر ده: المرتب كامل في الكشف، القرار عندك");
			if (!x.employee) n.push("بياع مالوش ملف موظف");
			if (!x.piece_mode_mismatch && x.piece_no_rate && x.piece_no_rate.length) n.push("مراحل مالهاش سعر قطعة لسه، فأجرها صفر: " + x.piece_no_rate.join("، "));
			if (x.piece_mode_mismatch) n.push("له أيام قطع متوافق عليها، بس مرتبه الشهر ده شهري، فالقطع مش محسوبة: القرار عندك");
			if (x.pieces_made || x.pieces_defective) n.push(`عمل ${x.pieces_made || 0} قطعة، منهم ${x.pieces_defective || 0} بايظة`);
			return n.map((t) => `<div class="small" style="color:var(--orange-600)">${esc(t)}</div>`).join("");
		};
		const cols = ["employee_name", "salary", "commission_paid", "commission_held", "piece_pay", "bonuses", "penalties", "advance", "net"];
		const head = cols.map((c) => `<th>${esc(L[c] || c)}</th>`).join("");
		const rows = r.rows.map((x) => "<tr>" + cols.map((c) => `<td>${c === "employee_name" ? esc(x[c]) + `<div class="text-muted small">${esc(x.branch || "")}</div>` + note(x) : num(x[c])}</td>`).join("") + "</tr>").join("");
		$body.get(0).innerHTML = `<div class="text-muted small" style="margin-bottom:8px">${esc("العمولة من قاعدة كل بياع في شاشة البياعين، ومحجوز منها " + r.commission_held_percent + "% للمرتجع لآخر الموسم. الكشف بيحسب بس، الصرف عندك.")}</div>
<div style="overflow-x:auto"><table class="table table-condensed"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody>
<tfoot><tr><th>${esc("الإجمالي")}</th>${cols.slice(1).map((c) => `<th>${num(r.totals[c])}</th>`).join("")}</tr></tfoot></table></div>`;
	}
	loadPending();
	load();
};
