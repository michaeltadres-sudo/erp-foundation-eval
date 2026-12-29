/* D-146: SALES BY HOUR and the first charts («البيع بالساعة», /desk/paris-sales-hours). Arabic, right to left, made for a phone. Read only.
 * Server: paris_erp.sales_hours.get_sales_by_hour (the daily report's gate: who may read, which branch, no cost). */
frappe.pages["paris-sales-hours"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v) => esc(format_number(v || 0, null, 0));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "البيع بالساعة", single_column: true });
	const today = frappe.datetime.get_today();
	const from = page.add_field({ fieldname: "from", label: "من", fieldtype: "Date", default: frappe.datetime.add_days(today, -6), change: () => load() });
	const to = page.add_field({ fieldname: "to", label: "لحد", fieldtype: "Date", default: today, change: () => load() });
	const branch = page.add_field({ fieldname: "branch", label: "الفرع", fieldtype: "Select", options: [{ label: "كل فروعي", value: "" }], change: () => load() });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);

	async function load() {
		$body.html(`<div class="text-muted">${esc("جاري التحميل...")}</div>`);
		const args = { day_from: from.get_value() || "", day_to: to.get_value() || "" };
		if (branch.get_value()) args.branch = branch.get_value();
		let r;
		try {
			r = await frappe.xcall("paris_erp.sales_hours.get_sales_by_hour", args, "GET");
		} catch (e) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("مش متاح ليك، أو التاريخ مش صح (لحد 62 يوم ومش بعد النهارده).")}</div>`);
			return;
		}
		const opts = [{ label: "كل فروعي", value: "" }].concat((r.allowed_branches || []).map((b) => ({ label: b, value: b })));
		if (JSON.stringify(branch.df.options) !== JSON.stringify(opts)) {
			branch.df.options = opts;
			branch.refresh();
		}
		const total = r.days.reduce((t, d) => t + d.net, 0);
		$body.get(0).innerHTML = `<div class="frappe-card" style="padding:10px;margin-bottom:12px">
<div>${esc("صافي البيع في الفترة:")} <b>${num(total)}</b></div>
<div>${esc("أكتر ساعة بيع:")} <b>${r.busiest === null ? esc("مفيش بيع") : esc(r.busiest + ":00 - " + (r.busiest + 1) + ":00")}</b></div></div>
<div class="frappe-card" style="padding:10px;margin-bottom:12px"><h5>${esc("صافي البيع في كل ساعة")}</h5><div class="pp-hours"></div></div>
<div class="frappe-card" style="padding:10px;margin-bottom:12px"><h5>${esc("صافي البيع كل يوم")}</h5><div class="pp-days"></div></div>`;
		const hours = r.hours.filter((h) => h.invoices || h.returns);
		new frappe.Chart($body.find(".pp-hours").get(0), {
			type: "bar",
			height: 220,
			data: { labels: (hours.length ? hours : r.hours).map((h) => String(h.hour)), datasets: [{ name: "صافي البيع", values: (hours.length ? hours : r.hours).map((h) => h.net) }] },
			colors: ["#13294B"],
		});
		new frappe.Chart($body.find(".pp-days").get(0), {
			type: "line",
			height: 220,
			data: { labels: r.days.map((d) => d.day.slice(5)), datasets: [{ name: "صافي البيع", values: r.days.map((d) => d.net) }] },
			colors: ["#F28C28"],
		});
	}
	load();
};
