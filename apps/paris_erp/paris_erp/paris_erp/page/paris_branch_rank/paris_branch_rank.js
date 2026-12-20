// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F33 (D-086) MONTHLY BRANCH RANKING: desk page /desk/paris-branch-rank (docs/features/F33.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.branch_rank.get_ranking. Every check is the server's: the owner gets every branch, a branch manager only his own card and
 * position (no margin, no cost, no other branch); this page only shows what it is given. Open to any signed-in desk user. */
frappe.pages["paris-branch-rank"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const num = (v, d) => (v == null ? "—" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d || 0, maximumFractionDigits: d == null ? 2 : d }));
	const SHOW = [["sales", 2], ["growth_mom", 1, "%"], ["growth_yoy", 1, "%"], ["margin", 2], ["margin_pct", 1, "%"], ["avg_ticket", 2],
		["pieces_per_invoice", 2], ["returns_pct", 1, "%"], ["stocktake_diff_pieces", 0], ["stocktake_value", 2], ["cash_diff", 2],
		["expenses_pct", 1, "%"], ["dead_stock_pieces", 0], ["dead_stock_value", 2], ["attendance_pct", 1, "%"]];
	const NOTES = { STOCKTAKE_NOT_AVAILABLE: "فروق الجرد: غير متاحة بعد", EXPENSES_NOT_AVAILABLE: "المصروفات: غير متاحة بعد",
		DEAD_STOCK_NOT_AVAILABLE: "البضاعة الراكدة: غير متاحة بعد", ATTENDANCE_NOT_AVAILABLE: "حضور الموظفين: غير متاح بعد",
		CASH_HANDOVER_NOT_AVAILABLE: "فروق تسليم النقدية: غير متاحة بعد (فروق إقفال الوردية محسوبة)", DEAD_STOCK_IS_TODAY: "البضاعة الراكدة = قائمة اليوم",
		UNCOSTED_SALES: "بعض المبيعات بدون تكلفة معروفة (خارج مجمل الربح)" };
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "ترتيب الفروع الشهري", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_branch_rank.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_branch_rank.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	const month = page.add_field({ fieldname: "month", fieldtype: "Data", label: "الشهر (سنة-شهر)", change: () => load() });
	page.add_inner_button("تحديث", () => load());

	function card(r, labels) {
		const rows = SHOW.filter(([k]) => k in r).map(([k, d, u]) => "<tr><td>" + esc(labels[k] || k) + '</td><td style="text-align:left">' +
			esc(num(r[k], d)) + (u && r[k] != null ? u : "") + "</td></tr>").join("");
		const pos = '<span style="font-size:20px;font-weight:bold">' + esc(labels.position) + " " + esc(r.position) + " " + esc(labels.of) + " " + esc(r.n) + "</span>";
		return $('<div style="border:1px solid #ddd;border-radius:8px;padding:10px;margin:8px 0"></div>').html(
			pos + "<div><b>" + esc(r.branch) + "</b></div>" + '<div style="margin:6px 0">' + esc(r.summary) + "</div>" +
			'<table class="table table-condensed" style="margin:0">' + rows + "</table>");
	}

	function load() {
		const args = {};
		if (month.get_value()) args.month = month.get_value();
		frappe.call({ method: "paris_erp.branch_rank.get_ranking", args: args }).then((res) => {
			const m = res.message || {};
			const labels = m.labels || {};
			$body.empty();
			$body.append("<h4>" + esc(m.month) + (m.partial ? " — " + esc(labels.partial) : "") + "</h4>");
			if (m.chain_summary) $body.append('<div class="alert alert-info" style="text-align:right">' + esc(m.chain_summary) + "</div>");
			(m.rows || []).forEach((r) => $body.append(card(r, labels)));
			if (!(m.rows || []).length) $body.append('<p class="text-muted">لا توجد بيانات.</p>');
			(m.notes || []).forEach((n) => $body.append('<div class="text-muted small">' + esc(NOTES[n] || n) + "</div>"));
		});
	}
	load();
};
