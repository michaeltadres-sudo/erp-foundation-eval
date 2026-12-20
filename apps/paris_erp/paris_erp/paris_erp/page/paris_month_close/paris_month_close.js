// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F17 (D-083) PRE-MONTH-CLOSE CHECKLIST: desk page /desk/paris-month-close (docs/features/F17.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.month_close.checklist / close_month / reopen_month / explain_cash_difference. Every check is the server's: this page only shows
 * what it is given. A [STEP_UP_REQUIRED] answer is handled by public/js/paris_stepup.js (the code dialog, then the request is sent again once). */
frappe.pages["paris-month-close"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "إقفال الشهر", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_month_close.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_month_close.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	const month = page.add_field({ fieldname: "month", label: "الشهر (YYYY-MM)", fieldtype: "Data", change: () => load() });
	const company = page.add_field({ fieldname: "company", label: "الشركة", fieldtype: "Link", options: "Company", change: () => load() });
	page.set_primary_action("تحديث", () => load());
	let last = null;

	function go(link, branch) {
		const f = Object.assign({}, link.filters || {});
		frappe.route_options = f;
		frappe.set_route("List", link.doctype);
	}

	function explain(name) {
		const d = new frappe.ui.Dialog({
			title: "شرح فرق النقدية " + name,
			fields: [{ fieldname: "text", fieldtype: "Small Text", label: "الشرح (10 أحرف على الأقل)", reqd: 1 }],
			primary_action_label: "حفظ الشرح",
			primary_action: (v) => frappe.call({ method: "paris_erp.month_close.explain_cash_difference", args: { closing: name, explanation: v.text } })
				.then(() => { d.hide(); frappe.show_alert({ message: "تم حفظ الشرح", indicator: "green" }); load(); }),
		});
		d.show();
	}

	function render(r) {
		last = r;
		$body.empty();
		$body.append(`<p>الشهر: <b>${esc(r.month)}</b> (${esc(r.start)} — ${esc(r.end)})${r.ended ? "" : " — الشهر لم ينته بعد"}</p>`);
		if (!r.companies.length) { $body.append("<p>لا توجد بيانات لك.</p>"); return; }
		r.companies.forEach((c) => {
			const $c = $(`<div class="frappe-card" style="padding:12px;margin-bottom:16px"><h4>${esc(c.company)} ${c.closed ? '<span class="indicator-pill green">مقفل</span>' : ""}</h4></div>`).appendTo($body);
			c.lines.forEach((l) => {
				if (!l.available) { $c.append(`<div class="text-muted small">${esc(l.ar)}: غير متاح (الميزة غير مثبتة)</div>`); return; }
				const tag = l.blocking ? '<span class="indicator-pill red">يمنع الإقفال</span>' : '<span class="indicator-pill orange">تنبيه</span>';
				const count = l.error ? '<span class="text-danger">تعذر العد</span>' : `<b>${esc(l.total)}</b>`;
				const $l = $(`<div style="border-top:1px solid var(--border-color);padding:8px 0"><div>${tag} ${esc(l.ar)}: ${count}</div></div>`).appendTo($c);
				(l.by_branch || []).forEach((b) => $l.append(`<div class="small">— ${esc(b.branch || "الشركة كلها")}: ${esc(b.count)}</div>`));
				(l.links || []).forEach((k) => $('<a class="small" style="margin-left:8px">' + esc("فتح " + k.doctype) + "</a>").on("click", () => go(k)).appendTo($l));
				if (l.id === "cash_diff" && l.closings) {
					Object.keys(l.closings).forEach((b) => (l.closings[b] || []).forEach((n) =>
						$('<button class="btn btn-xs btn-default" style="margin:2px">' + esc("شرح " + n) + "</button>").on("click", () => explain(n)).appendTo($l)));
				}
			});
			if (!r.is_owner) return;
			if (c.closed) {
				$('<button class="btn btn-default btn-sm">إعادة فتح الشهر</button>').on("click", () => reopen(c.company)).appendTo($c);
			} else if (r.ended) {
				$('<button class="btn btn-danger btn-sm">إقفال الشهر</button>').on("click", () => close(c)).appendTo($c);
			}
		});
	}

	function close(c) {
		const open = Object.keys(c.open_blocking || {}).filter((k) => c.open_blocking[k] !== 0);
		const fields = open.map((k) => {
			const l = c.lines.find((x) => x.id === k) || { ar: k };
			return { fieldname: k, fieldtype: "Small Text", reqd: 1, label: "سبب التجاوز: " + l.ar + " (10 أحرف على الأقل)" };
		});
		fields.unshift({ fieldtype: "HTML", options: `<p dir="rtl">إقفال ${esc(last.month)} لـ ${esc(c.company)}: لن يستطيع أحد (ولا أنت) تسجيل أي قيد بتاريخ هذا الشهر حتى تعيد فتحه.</p>` });
		const d = new frappe.ui.Dialog({
			title: "تأكيد إقفال الشهر", fields,
			primary_action_label: "إقفال الشهر",
			primary_action: (v) => {
				const w = {}; open.forEach((k) => { w[k] = v[k]; });
				frappe.call({ method: "paris_erp.month_close.close_month", args: { month: last.month, company: c.company, waivers: JSON.stringify(w) } })
					.then((x) => { d.hide(); frappe.show_alert({ message: x.message.status === "already_closed" ? "الشهر مقفل بالفعل" : "تم إقفال الشهر", indicator: "green" }); load(); });
			},
		});
		d.show();
	}

	function reopen(co) {
		const d = new frappe.ui.Dialog({
			title: "إعادة فتح الشهر", fields: [{ fieldname: "reason", fieldtype: "Small Text", reqd: 1, label: "السبب (10 أحرف على الأقل)" }],
			primary_action_label: "إعادة فتح الشهر",
			primary_action: (v) => frappe.call({ method: "paris_erp.month_close.reopen_month", args: { month: last.month, company: co, reason: v.reason } })
				.then(() => { d.hide(); frappe.show_alert({ message: "تم فتح الشهر", indicator: "orange" }); load(); }),
		});
		d.show();
	}

	function load() {
		frappe.call({ method: "paris_erp.month_close.checklist", args: { month: month.get_value() || null, company: company.get_value() || null } })
			.then((r) => { if (!month.get_value()) month.set_value(r.message.month); render(r.message); });
	}
	load();
};
