// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F29 (D-086) OWNER APPROVALS INBOX: desk page /desk/paris-approvals (docs/features/F29.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.approvals.inbox / decide. Every check is the server's and each decision is taken by the document's OWN approve / reject
 * method (the same rules, codes and step-up as on the document itself): this page only shows what it is given. */
frappe.pages["paris-approvals"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const money = (v) => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
	const STATE = { ok: "", not_installed: "غير مركّب بعد", no_access: "غير متاح لك", error: "خطأ في التحميل", owner_only: "للمالك فقط" };
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "صندوق الموافقات", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_approvals.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_approvals.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	page.set_primary_action("تحديث", () => load());

	function btn(label, fn, cls) {
		return $('<button class="btn btn-sm ' + (cls || "btn-default") + '" style="margin:4px;min-width:90px"></button>').text(label).on("click", fn);
	}

	// only a link of this site (a relative path) is opened; anything else is shown as text
	function link(href, label) {
		const h = String(href || "");
		if (!h.startsWith("/") || h.startsWith("//")) return "";
		return '<a href="' + esc(h) + '" target="_blank" rel="noopener">' + esc(label) + "</a>";
	}

	function card(x) {
		const age = x.age_hours != null ? "منذ " + esc(x.age_hours) + " ساعة" : "";
		const amount = x.amount != null ? "<b>" + esc(money(x.amount)) + "</b> — " : "";
		const $c = $('<div style="border:1px solid #ddd;border-radius:10px;padding:10px;margin:8px 0"></div>').html(
			'<div style="color:#666;font-size:12px">' + esc(x.label) + " — " + age + "</div>" +
			"<div>" + amount + esc(x.title || x.name) + "</div>" +
			(x.branch ? "<div>الفرع: " + esc(x.branch) + "</div>" : "") +
			(x.by ? "<div>الطالب: " + esc(x.by_name || x.by) + "</div>" : "") +
			"<div>" + link(x.link, "فتح المستند") + (x.evidence ? " — " + link(x.evidence, "الإثبات") : "") + "</div>");
		const row = $("<div></div>").appendTo($c);
		if (x.can_approve) row.append(btn("موافقة", () => decide(x, "approve"), "btn-primary"));
		if (x.can_reject) row.append(btn("رفض", () => decide(x, "reject"), "btn-danger"));
		if (!x.can_approve && !x.can_reject) row.append('<span class="text-muted">يُقرَّر من شاشته (افتح المستند)</span>');
		return $c;
	}

	function decide(x, decision) {
		const reject = decision === "reject";
		const d = new frappe.ui.Dialog({
			title: (reject ? "رفض: " : "موافقة: ") + (x.title || x.name),
			fields: [{ fieldname: "reason", fieldtype: "Small Text", label: reject ? "سبب الرفض (10 أحرف على الأقل)" : "ملاحظة (اختياري)", reqd: reject ? 1 : 0 }],
			primary_action_label: reject ? "رفض" : "موافقة",
			primary_action(v) {
				d.hide();
				frappe.call({ method: "paris_erp.approvals.decide", type: "POST",
					args: { source: x.source, name: x.name, decision: decision, reason: v.reason || "" } })
					.then(() => { frappe.show_alert({ message: reject ? "تم الرفض" : "تمت الموافقة", indicator: "green" }); load(); });
			},
		});
		d.show();
	}

	function load() {
		frappe.call({ method: "paris_erp.approvals.inbox", type: "GET" }).then((r) => {
			const m = r.message || {};
			$body.empty();
			page.set_title("صندوق الموافقات (" + esc(m.count || 0) + ")");
			if (!(m.items || []).length) $body.append('<p class="text-muted">لا يوجد شيء ينتظر موافقتك.</p>');
			(m.items || []).forEach((x) => $body.append(card(x)));
			const off = (m.sources || []).filter((s) => s.state !== "ok");
			if (off.length) {
				$body.append('<div class="text-muted" style="margin-top:16px;font-size:12px">' +
					off.map((s) => esc(s.label) + ": " + esc(STATE[s.state] || s.state)).join(" — ") + "</div>");
			}
			if (m.reminder_hours) $body.append('<div class="text-muted" style="font-size:12px">تذكير يومي بما ينتظر أكثر من ' + esc(m.reminder_hours) + " ساعة</div>");
		});
	}

	load();
};
