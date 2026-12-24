/* F29 (D-086) OWNER APPROVALS INBOX: desk page /desk/paris-approvals (docs/features/F29.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.approvals.inbox / decide. Every check is the server's and each decision is taken by the document's OWN approve / reject
 * method (the same rules, codes and step-up as on the document itself): this page only shows what it is given. */
frappe.pages["paris-approvals"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const money = (v) => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
	const STATE = { ok: "", not_installed: "غير مركّب بعد", no_access: "غير متاح لك", error: "خطأ في التحميل", owner_only: "للمالك فقط" };
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "صندوق الموافقات", single_column: true });
	const $body = $('<div dir="rtl" class="paris-approvals" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	// the design's navy and orange (paris-erp/menu-design.md)
	$("<style>").text(
		".paris-approvals .pa-card{border:1px solid #E4DED3;border-radius:14px;padding:12px;margin:10px 0;background:#fff;color:#1A1A1A}" +
		".paris-approvals .pa-meta{color:#5F5A52;font-size:13px}.paris-approvals .pa-title{font-size:16px;color:#13294B;margin:2px 0}" +
		".paris-approvals .pa-links{margin-top:8px;display:flex;flex-wrap:wrap;gap:8px}" +
		".paris-approvals .pa-open{min-height:40px;display:inline-flex;align-items:center;padding:0 16px;border:2px solid #13294B;color:#13294B;" +
		"background:#fff;border-radius:10px;font-weight:700;font-size:15px;text-decoration:none}" +
		".paris-approvals .pa-actions .btn{min-height:40px;font-size:15px}.paris-approvals .pa-yes{background:#13294B;border-color:#13294B}" +
		".paris-approvals .pa-hint{display:block;margin-top:6px;color:#5F5A52;font-size:14px}"
	).appendTo(page.main);
	page.set_primary_action("تحديث", () => load());

	function btn(label, fn, cls) {
		return $('<button class="btn btn-sm ' + (cls || "btn-default") + '" style="margin:4px;min-width:90px"></button>').text(label).on("click", fn);
	}

	// only a link of this site (a relative path) is opened, in the same window (so «رجوع» brings the owner back here, also in the
	// program opened from the iPhone home screen); anything else is shown as text. MENU (Michael 24 Dec): it looks like a button.
	function link(href, label, cls) {
		const h = String(href || "");
		if (!h.startsWith("/") || h.startsWith("//") || h.startsWith("/\\")) return "";
		return '<a class="btn btn-sm ' + (cls || "btn-default pa-open") + '" href="' + esc(h) + '">' + esc(label) + "</a>";
	}

	function card(x) {
		// MENU (Michael 24 Dec): the waiting time in days («مستني من 23 يوم», the server's age_text), not in hours
		const age = x.age_text ? "مستني من " + esc(x.age_text) : "";
		const amount = x.amount != null ? "<b>" + esc(money(x.amount)) + "</b> — " : "";
		const $c = $('<div class="pa-card"></div>').html(
			'<div class="pa-meta">' + esc(x.label) + (age ? " — " + age : "") + "</div>" +
			'<div class="pa-title">' + amount + esc(x.title || x.name) + "</div>" +
			(x.branch ? "<div>الفرع: " + esc(x.branch) + "</div>" : "") +
			(x.by ? "<div>الطالب: " + esc(x.by_name || x.by) + "</div>" : "") +
			'<div class="pa-links">' + link(x.link, "فتح المستند") + (x.evidence ? link(x.evidence, "الإثبات", "btn-default pa-open pa-evidence") : "") + "</div>");
		const row = $('<div class="pa-actions"></div>').appendTo($c);
		if (x.can_approve) row.append(btn("موافقة", () => decide(x, "approve"), "btn-primary pa-yes"));
		if (x.can_reject) row.append(btn("رفض", () => decide(x, "reject"), "btn-danger"));
		if (!x.can_approve && !x.can_reject) row.append('<span class="pa-hint">الموافقة أو الرفض على الطلب ده بتتعمل من جوه المستند نفسه: دوس «فتح المستند».</span>');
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
