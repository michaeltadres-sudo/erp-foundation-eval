/* D-146: PRICING BY PROFIT PERCENTAGE («تسعير بنسبة ربح», /desk/paris-margin-pricing). Owner only (the server refuses anybody else: it shows the cost).
 * Server: paris_erp.margin_pricing. Arabic, right to left, made for a phone. Nothing changes until he confirms and writes a reason. */
frappe.pages["paris-margin-pricing"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v) => (v == null ? "—" : esc(format_number(v, null, 2)));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "تسعير بنسبة ربح", single_column: true });
	const receipt = page.add_field({ fieldname: "receipt", label: "فاتورة الاستلام", fieldtype: "Select", options: [], change: () => load() });
	const percent = page.add_field({ fieldname: "percent", label: "نسبة الربح على التكلفة %", fieldtype: "Float", default: 50, change: () => load() });
	const round = page.add_field({ fieldname: "round", label: "قرّب لأعلى لحد", fieldtype: "Select", options: ["1", "5", "10"], default: "5", change: () => load() });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	let last = null;

	page.set_primary_action("طبّق الأسعار الجديدة", () => {
		if (!last) return;
		const n = last.rows.filter((r) => r.changes).length;
		if (!n) {
			frappe.msgprint("مفيش سعر هيتغير.");
			return;
		}
		frappe.confirm(esc("هيتغير سعر " + n + " صنف في قايمة " + last.price_list + ". متأكد؟"), () => {
			const d = new frappe.ui.Dialog({
				title: "سبب التغيير",
				fields: [{ fieldname: "reason", fieldtype: "Small Text", label: "اكتب السبب (يتسجل)", reqd: 1 }],
				primary_action_label: "طبّق",
				primary_action: async (v) => {
					d.hide();
					try {
						const r = await frappe.xcall("paris_erp.margin_pricing.apply_price_plan", { receipt: last.receipt, percent: last.percent,
							round_to: String(last.round_to), price_list: last.price_list, reason: v.reason });
						frappe.show_alert({ message: esc("اتغير سعر " + r.changed + " صنف"), indicator: "green" });
						load();
					} catch (e) {
						frappe.msgprint("ماتغيرش حاجة.");
					}
				},
			});
			d.show();
		});
	});

	async function load() {
		last = null;
		if (!receipt.get_value()) return;
		const args = { receipt: receipt.get_value(), percent: percent.get_value() || 0, round_to: round.get_value() || "5" };
		let r;
		try {
			r = await frappe.xcall("paris_erp.margin_pricing.price_plan", args, "GET");
		} catch (e) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("مش متاح، أو النسبة مش صح (من 0 لـ 500).")}</div>`);
			return;
		}
		last = r;
		const rows = r.rows.map((x) => `<tr${x.changes ? ' style="font-weight:bold"' : ""}><td>${esc(x.item_name || x.item_code)}</td><td>${num(x.cost)}</td>
<td>${num(x.current_price)}</td><td>${num(x.new_price)}</td></tr>`).join("");
		$body.get(0).innerHTML = `<div class="text-muted small" style="margin-bottom:8px">${esc("قايمة الأسعار: " + r.price_list + ". الصف التقيل سعره هيتغير.")}</div>
<table class="table table-condensed"><thead><tr><th>${esc("الصنف")}</th><th>${esc("التكلفة")}</th><th>${esc("السعر دلوقتي")}</th><th>${esc("السعر الجديد")}</th></tr></thead>
<tbody>${rows}</tbody></table>`;
	}

	frappe.xcall("paris_erp.margin_pricing.receipts", {}, "GET").then((list) => {
		receipt.df.options = (list || []).map((x) => ({ label: x.name + " - " + (x.supplier_name || "") + " - " + x.posting_date, value: x.name }));
		receipt.refresh();
		if (list && list.length) receipt.set_value(list[0].name);
		else $body.html(`<div class="text-muted" style="padding:20px">${esc("مفيش فواتير استلام.")}</div>`);
	}, () => $body.html(`<div class="text-muted" style="padding:20px">${esc("الشاشة دي للمالك بس.")}</div>`));
};
