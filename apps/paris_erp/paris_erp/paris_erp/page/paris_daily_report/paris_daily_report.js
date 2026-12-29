/* T3 DAILY BRANCH REPORT: desk page /app/paris-daily-report (docs/features/T3.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.daily_report.get_daily_report (every rule is the server's: who may read, which branch, no cost). This page only shows
 * what it is given; a refusal is shown as the server's message. */
frappe.pages["paris-daily-report"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v) => esc(format_number(v || 0, null, 2));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "التقرير اليومي للفرع", single_column: true });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	const day = page.add_field({ fieldname: "day", label: "اليوم", fieldtype: "Date", default: frappe.datetime.get_today(), change: () => load() });
	const branch = page.add_field({ fieldname: "branch", label: "الفرع", fieldtype: "Select", options: [""], change: () => load() });
	page.set_primary_action("تحديث", () => load());
	const LEVEL = { red: "red", orange: "orange", info: "blue" };
	const CODES = {
		NOT_YOUR_BRANCH: "هذا الفرع ليس من فروعك.",
		BLIND_COUNT: "التقرير غير متاح للكاشير، ولا للمدير أثناء ورديته المفتوحة.",
		NOT_ALLOWED: "ليست لديك صلاحية التقرير اليومي (المالك يستطيع منحها).",
		ASK_OWNER: "التقرير يحتاج موافقة المالك، وتم إرسال الطلب له.",
		COMPANY_FIGURES: "أرقام الشركة للمالك فقط.",
		BAD_PAYLOAD: "التاريخ غير صحيح (لا يقبل يومًا في المستقبل).",
	};

	function table(head, rows) {
		if (!rows.length) return '<div class="text-muted small">لا يوجد</div>';
		const th = head.map((h) => `<th style="text-align:right">${esc(h)}</th>`).join("");
		const tr = rows.map((r) => "<tr>" + r.map((c) => `<td>${c}</td>`).join("") + "</tr>").join("");
		return `<div style="overflow-x:auto"><table class="table table-sm table-bordered" style="font-size:13px"><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table></div>`;
	}

	function card(title, html) {
		return `<div class="frappe-card" style="padding:10px;margin-bottom:12px"><h5 style="margin-top:0">${esc(title)}</h5>${html}</div>`;
	}

	function branchCard(b) {
		const s = b.sales, d = b.discounts, w = b.drawer;
		let h = `<h4 style="margin:16px 0 8px">${esc(b.branch)} <small class="text-muted">${esc(b.day)}</small></h4>`;
		h += card("التنبيهات", b.alerts.length ? b.alerts.map((a) =>
			`<div style="padding:3px 0"><span class="indicator-pill ${LEVEL[a.level] || "gray"}">${a.level === "red" ? "مهم" : a.level === "orange" ? "تنبيه" : "معلومة"}</span> ${esc(a.text)}</div>`).join("")
			: '<div class="text-muted small">لا توجد تنبيهات</div>');
		h += card("المبيعات", table(["البند", "القيمة"], [
			["عدد فواتير البيع", esc(s.count)], ["إجمالي المبيعات", num(s.total)], ["متوسط الفاتورة", num(s.average)],
			["عدد المرتجعات", esc(s.returns_count)], ["قيمة المرتجعات", num(s.returns_total)], ["صافي المبيعات", `<b>${num(s.net_total)}</b>`],
		]));
		h += card("الخصومات", table(["البند", "القيمة"], [
			["خصم على الأصناف", num(d.lines)], ["خصم على الفاتورة", num(d.invoice)], ["إجمالي الخصومات", `<b>${num(d.total)}</b>`],
			["فواتير بها خصم", esc(d.invoices_with_discount)],
		]));
		h += card("طرق الدفع (صافي بعد الباقي والمرتجع)", table(["طريقة الدفع", "المبلغ"],
			b.payments.rows.map((p) => [esc(p.mode), num(p.amount)]).concat([["الإجمالي", `<b>${num(b.payments.total)}</b>`]])));
		const drows = [];
		w.closings.forEach((c) => c.rows.forEach((r) => drows.push([esc(c.name) + "<br><small>" + esc(c.user) + "</small>", esc(r.mode), num(r.expected), num(r.counted),
			`<span class="${Math.abs(r.difference) > 0.01 ? "text-danger" : ""}">${num(r.difference)}</span>`])));
		let dh = table(["الإقفال", "الطريقة", "المتوقع", "المعدود", "الفرق"], drows);
		dh += `<div>إجمالي الفرق: <b class="${Math.abs(w.difference_total) > 0.01 ? "text-danger" : ""}">${num(w.difference_total)}</b></div>`;
		if (w.open_shifts.length) dh += '<div class="small" style="margin-top:6px">ورديات مفتوحة: ' + w.open_shifts.map((o) => esc(o.name + " (" + o.user + ")")).join("، ") + "</div>";
		h += card("درج النقدية: المتوقع والمعدود", dh);
		h += card("الأصناف الأكثر بيعًا", table(["الصنف", "الكمية", "القيمة"], b.top_items.map((t) => [esc(t.item_name) + "<br><small>" + esc(t.item_code) + "</small>", num(t.qty), num(t.amount)])));
		h += card("أصناف نفدت من المخزن (بيعت آخر 30 يومًا)", table(["الصنف", "الرصيد الحالي"], b.out_of_stock.map((t) => [esc(t.item_name) + "<br><small>" + esc(t.item_code) + "</small>", num(t.actual_qty)])));
		return h;
	}

	function render(r) {
		$body.empty();
		const opts = [""].concat(r.allowed_branches || []);
		if (JSON.stringify(branch.df.options) !== JSON.stringify(opts)) { branch.df.options = opts; branch.refresh(); }
		if (!r.branches.length) { $body.append("<p>لا يوجد فرع لك.</p>"); return; }
		// the owner's remark (24 Dec): a day with no sale says so and offers the last day that had one
		if (r.last_sales_day) {
			const $n = $(`<div class="frappe-card" style="padding:10px;margin-bottom:12px">${esc("مفيش بيع يوم " + r.day + ". آخر يوم فيه بيع: " + r.last_sales_day)}
<button class="btn btn-primary btn-xs" style="margin-inline-start:8px">${esc("افتح يوم " + r.last_sales_day)}</button></div>`);
			$n.find("button").on("click", () => day.set_value(r.last_sales_day));
			$body.append($n);
		}
		if (r.chain) {
			const c = r.chain;
			$body.append(card("إجمالي الفروع المعروضة (" + c.branches + ")", table(["البند", "القيمة"], [
				["عدد فواتير البيع", esc(c.count)], ["إجمالي المبيعات", num(c.total)], ["قيمة المرتجعات", num(c.returns_total)],
				["صافي المبيعات", `<b>${num(c.net_total)}</b>`], ["فرق الأدراج", num(c.difference_total)], ["تنبيهات مهمة", esc(c.red_alerts)],
			])));
		}
		r.branches.forEach((b) => $body.append(branchCard(b)));
	}

	function load() {
		$body.html('<div class="text-muted">جاري التحميل...</div>');
		// 24 Dec (trial): an empty choice is NOT sent at all. jQuery sent branch=null as branch="" and the server rightly refused "" as not
		// his branch, so the page never opened. fetch() also lets the page read the refusal code (Frappe's own 403 handler hides it).
		const q = new URLSearchParams();
		if (day.get_value()) q.set("day", day.get_value());
		if (branch.get_value()) q.set("branch", branch.get_value());
		fetch("/api/method/paris_erp.daily_report.get_daily_report?" + q.toString(), { credentials: "same-origin", headers: { Accept: "application/json" } })
			.then((res) => res.json().catch(() => ({})).then((j) => ({ ok: res.ok, j })))
			.then(({ ok, j }) => {
				if (ok && j && j.message) return render(j.message);
				const text = JSON.stringify((j && (j._server_messages || j.exception || j.exc_type)) || "");
				const code = Object.keys(CODES).find((k) => text.indexOf("[" + k + "]") >= 0);
				$body.html(`<div class="alert alert-warning">${esc(code ? CODES[code] : "تعذر تحميل التقرير.")}</div>`);
			})
			.catch(() => $body.html(`<div class="alert alert-warning">${esc("تعذر تحميل التقرير. اتأكد من النت وجرّب تاني.")}</div>`));
	}
	load();
};
