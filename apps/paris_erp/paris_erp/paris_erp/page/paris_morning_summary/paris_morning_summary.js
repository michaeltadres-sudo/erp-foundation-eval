// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F20 MORNING OWNER SUMMARY: desk page /app/paris-morning-summary (docs/features/F20.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.morning_summary.preview (the owner's alone; every rule is the server's). This page only shows what it is given. */
frappe.pages["paris-morning-summary"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "ملخص الصباح للمالك", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_morning_summary.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_morning_summary.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:640px;margin:auto"></div>').appendTo(page.main);
	page.set_primary_action("تحديث", () => load());
	page.set_secondary_action("الإعدادات", () => frappe.set_route("Form", "PARIS Settings"));
	const CODES = { OWNER_ONLY: "ملخص الصباح للمالك فقط.", COMPANY_FIGURES: "أرقام الشركة للمالك فقط.", MSUM_SETUP: "إعدادات ملخص الصباح غير صحيحة؛ صححها من الإعدادات." };

	function load() {
		$body.html('<div class="text-muted">جاري التحميل…</div>');
		frappe.call({ method: "paris_erp.morning_summary.preview", type: "GET" }).then((r) => {
			const m = r.message || {};
			const names = {};
			(m.metrics || []).forEach((x) => { names[x.id] = x.label; });
			const s = m.settings || {};
			const time = `${String(s.hour).padStart(2, "0")}:${String(s.minute).padStart(2, "0")}`;
			let h = `<div class="frappe-card" style="padding:10px;margin-bottom:12px"><h5 style="margin-top:0">الرسالة كما ستُحفظ في طابور واتساب</h5>`
				+ `<pre dir="rtl" style="white-space:pre-wrap;font-size:14px;background:#f7f7f7;padding:8px;border-radius:6px">${esc(m.text)}</pre></div>`;
			h += `<div class="frappe-card" style="padding:10px;margin-bottom:12px">`
				+ `<div>الحالة: <b>${s.on ? "يعمل" : "متوقف"}</b> — الموعد كل يوم ${esc(time)} (توقيت القاهرة)</div>`
				+ `<div>اليوم: ${m.queued_today ? "تم وضع رسالة اليوم في الطابور (" + esc(m.queued_today) + ")" : "لم تُوضع رسالة اليوم بعد"}</div>`
				+ `<div>رقم موبايلك في حسابك: ${m.phone_on_file ? "موجود" : '<span class="text-danger">غير موجود؛ أضفه في حسابك</span>'}</div>`
				+ `<div>البنود المختارة: ${(s.picks || []).map((p) => esc(names[p] || p)).join("، ") || "لا شيء"}</div>`
				+ ((m.skipped || []).length ? `<div class="text-muted small">بنود غير متاحة على هذا النظام الآن (لن تظهر في الرسالة): ${(m.skipped || []).map((p) => esc(names[p] || p)).join("، ")}</div>` : "")
				+ `<div class="text-muted small">الرسالة لا تُرسل الآن: تنتظر قرار واتساب الرسمي.</div></div>`;
			$body.html(h);
		}).catch(() => {
			const msg = (frappe.last_response && frappe.last_response._server_messages) || "";
			const code = (String(msg).match(/\[([A-Z_]+)\]/) || [])[1];
			$body.html(`<div class="text-danger">${esc(CODES[code] || "تعذر عرض الملخص.")}</div>`);
		});
	}
	load();
};
