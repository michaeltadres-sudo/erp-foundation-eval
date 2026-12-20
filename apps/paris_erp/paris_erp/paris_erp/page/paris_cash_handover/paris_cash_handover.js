// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F25 (D-085) CASH HANDOVER: desk page /desk/paris-cash-handover (docs/features/F25.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.cash_handover.send / confirm / reject / cancel / my_list / options / pending_list. Every check is the server's (who may
 * send, who may receive, which branch, the amounts): this page only shows what it is given. Open to any signed-in desk user: the server
 * answers each person with his own handovers only.
 * X25 (D-121): "فروق التسليم" lists the confirmed differences: a shortage (عجز) booked on the sender as employee and deducted from his pay, an
 * excess (زيادة) booked to cash over, or not booked yet; the owner's "إعفاء" (waive, with a reason and his step-up code) and "تسجيل الفرق"
 * (book one not booked yet) are the server's decisions too. */
frappe.pages["paris-cash-handover"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const money = (v) => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
	const KIND = { "Main Treasury": "الخزينة الرئيسية", "Owner": "المالك", "Bank Deposit": "إيداع بنكي", "Courier": "مندوب (ناقل نقدية)" };
	const STATUS = { "Pending": "بانتظار التأكيد", "Confirmed": "تم الاستلام", "Confirmed with Difference": "تم الاستلام بفرق",
		"Rejected": "مرفوض", "Cancelled": "ملغى" };
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "تسليم النقدية", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_cash_handover.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_cash_handover.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	page.set_primary_action("تسليم نقدية جديد", () => send());
	page.add_inner_button("كل التسليمات غير المؤكدة", () => pending());
	page.add_inner_button("فروق التسليم", () => differences());
	page.add_inner_button("تحديث", () => load());

	function card(r, buttons) {
		const late = r.late ? ' <span style="color:#c0392b">(متأخر)</span>' : "";
		const age = r.age_hours != null ? "<div>منذ " + esc(r.age_hours) + " ساعة" + late + "</div>" : "";
		const diff = Number(r.difference || 0) ? '<div style="color:#c0392b">الفرق: ' + esc(money(r.difference)) + "</div>" : "";
		return $('<div style="border:1px solid #ddd;border-radius:8px;padding:10px;margin:8px 0"></div>').html(
			"<b>" + esc(r.name) + "</b> — " + esc(money(r.amount)) + "<div>من فرع: " + esc(r.branch) + " (" + esc(r.from_user) + ")</div>" +
			"<div>إلى: " + esc(KIND[r.to_kind] || r.to_kind) + " — " + esc(r.to_user) + "</div><div>الحالة: " + esc(STATUS[r.status] || r.status) + "</div>" +
			age + diff).append(buttons || []);
	}

	function btn(label, fn, cls) {
		return $('<button class="btn btn-sm ' + (cls || "btn-default") + '" style="margin:4px"></button>').text(label).on("click", fn);
	}

	function load() {
		frappe.call({ method: "paris_erp.cash_handover.my_list" }).then((r) => {
			const m = r.message || {};
			$body.empty();
			$body.append("<h4>ينتظر تأكيدي</h4>");
			if (!(m.to_confirm || []).length) $body.append('<p class="text-muted">لا يوجد تسليم ينتظر تأكيدك.</p>');
			(m.to_confirm || []).forEach((x) => $body.append(card(x, [btn("تأكيد الاستلام", () => confirm_(x), "btn-primary"), btn("رفض", () => reject(x), "btn-danger")])));
			$body.append("<h4>أرسلتها (آخر 30 يوماً)</h4>");
			if (!(m.sent || []).length) $body.append('<p class="text-muted">لا شيء.</p>');
			(m.sent || []).forEach((x) => $body.append(card(x, x.status === "Pending" ? [btn("إلغاء", () => cancel(x))] : [])));
		});
	}

	function send() {
		frappe.call({ method: "paris_erp.cash_handover.options" }).then((r) => {
			const o = r.message || {};
			const d = new frappe.ui.Dialog({
				title: "تسليم نقدية جديد",
				fields: [
					{ fieldname: "branch", fieldtype: "Select", label: "من نقدية فرع", reqd: 1, options: (o.branches || []).join("\n") },
					{ fieldname: "amount", fieldtype: "Currency", label: "المبلغ", reqd: 1 },
					{ fieldname: "to_kind", fieldtype: "Select", label: "إلى", reqd: 1, options: (o.kinds || []).join("\n"),
						description: (o.kinds || []).map((k) => esc(k) + " = " + esc(KIND[k] || k)).join(" — ") },
					{ fieldname: "to_user", fieldtype: "Select", label: "المستلم (هو من يؤكد على هاتفه)", reqd: 1,
						options: (o.receivers || []).map((x) => x.user).join("\n"),
						description: (o.receivers || []).map((x) => esc(x.user) + " = " + esc(x.full_name)).join(" — ") },
					{ fieldname: "to_account", fieldtype: "Select", label: "الحساب البنكي (للإيداع البنكي فقط)", options: [""].concat(o.bank_accounts || []).join("\n"),
						depends_on: "eval:doc.to_kind=='Bank Deposit'" },
					{ fieldname: "note", fieldtype: "Small Text", label: "ملاحظة" },
				],
				primary_action_label: "إرسال (لا يُخصم من نقدية الفرع حتى يؤكد المستلم)",
				primary_action: (v) => {
					frappe.call({ method: "paris_erp.cash_handover.send", args: v, freeze: true }).then((x) => {
						d.hide();
						frappe.show_alert({ message: "تم الإرسال: " + esc(x.message.name) + " — بانتظار تأكيد المستلم", indicator: "orange" });
						load();
					});
				},
			});
			d.show();
		});
	}

	function confirm_(x) {
		const fields = [{ fieldname: "amount_received", fieldtype: "Currency", label: "المبلغ المستلم فعلاً (بعد العد)", reqd: 1,
			description: "المبلغ المرسل: " + esc(money(x.amount)) + ". أي فرق يُسجل ويُبلغ المالك." },
			{ fieldname: "note", fieldtype: "Small Text", label: "ملاحظة" }];
		if (x.to_kind === "Bank Deposit") fields.splice(1, 0, { fieldname: "bank_ref", fieldtype: "Data", label: "رقم إيصال الإيداع", reqd: 1 });
		const d = new frappe.ui.Dialog({
			title: "تأكيد الاستلام — " + x.name,
			fields: fields,
			primary_action_label: "تأكيد الاستلام (نهائي)",
			primary_action: (v) => {
				frappe.call({ method: "paris_erp.cash_handover.confirm", args: Object.assign({ name: x.name }, v), freeze: true }).then((r) => {
					d.hide();
					const diff = Number(r.message.difference || 0);
					frappe.show_alert({ message: diff ? "تم الاستلام بفرق " + esc(money(diff)) + " — أُبلغ المالك" : "تم الاستلام", indicator: diff ? "red" : "green" });
					load();
				});
			},
		});
		d.show();
	}

	function reason_dialog(title, label, method, x) {
		const d = new frappe.ui.Dialog({
			title: title + " — " + x.name,
			fields: [{ fieldname: "reason", fieldtype: "Small Text", label: label, reqd: 1 }],
			primary_action_label: title,
			primary_action: (v) => {
				frappe.call({ method: method, args: { name: x.name, reason: v.reason }, freeze: true }).then(() => { d.hide(); load(); });
			},
		});
		d.show();
	}

	function reject(x) { reason_dialog("رفض الاستلام", "السبب (10 أحرف على الأقل) — لا يُسجل شيء في الحسابات ويُبلغ المالك", "paris_erp.cash_handover.reject", x); }
	function cancel(x) { reason_dialog("إلغاء التسليم", "السبب (10 أحرف على الأقل)", "paris_erp.cash_handover.cancel", x); }

	function pending() {
		frappe.call({ method: "paris_erp.cash_handover.pending_list" }).then((r) => {
			const m = r.message || {};
			$body.empty();
			$body.append("<h4>التسليمات غير المؤكدة (الأقدم أولاً) — متأخر بعد " + esc(m.late_hours) + " ساعة</h4>");
			if (!(m.rows || []).length) $body.append('<p class="text-muted">لا يوجد.</p>');
			(m.rows || []).forEach((x) => $body.append(card(x)));
			$body.append(btn("رجوع", () => load()));
		});
	}

	const DIFF = { "Not Booked": "لم يُسجل بعد", "Booked to Employee": "عجز على الموظف (يتخصم من المرتب)", "Booked to Cash Over": "زيادة نقدية",
		"Waived": "إعفاء من المالك (مصروف عجز نقدية)" };

	function differences() {
		frappe.call({ method: "paris_erp.cash_handover.difference_list" }).then((r) => {
			const m = r.message || {};
			$body.empty();
			$body.append("<h4>فروق التسليم (آخر 90 يوماً)</h4>");
			if (!(m.rows || []).length) $body.append('<p class="text-muted">لا يوجد.</p>');
			(m.rows || []).forEach((x) => {
				const kind = x.kind === "shortage" ? "عجز" : "زيادة";
				const buttons = [];
				if (x.can_waive) buttons.push(btn("إعفاء", () => waive(x), "btn-warning"));
				if (x.can_book) buttons.push(btn("تسجيل الفرق", () => book(x), "btn-default"));
				const info = "<div>" + esc(kind) + " " + esc(money(Math.abs(x.difference))) + " — " + esc(DIFF[x.difference_status] || x.difference_status || "") + "</div>" +
					(x.difference_status === "Not Booked" && x.difference_note ? '<div class="text-muted">' + esc(x.difference_note) + "</div>" : "") +
					(x.waive_reason ? '<div class="text-muted">سبب الإعفاء: ' + esc(x.waive_reason) + "</div>" : "");
				$body.append(card(x, buttons).append(info));
			});
			$body.append(btn("رجوع", () => load()));
		});
	}

	function waive(x) {
		const d = new frappe.ui.Dialog({
			title: "إعفاء من العجز — " + x.name,
			fields: [{ fieldname: "reason", fieldtype: "Small Text", reqd: 1,
				label: "السبب (10 أحرف على الأقل) — العجز " + esc(money(x.difference)) + " يتسجل مصروف عجز نقدية بدل ما يتخصم من مرتب " + esc(x.from_user) }],
			primary_action_label: "إعفاء (نهائي)",
			primary_action: (v) => {
				frappe.call({ method: "paris_erp.cash_handover.waive_difference", args: { name: x.name, reason: v.reason }, freeze: true }).then(() => {
					d.hide();
					frappe.show_alert({ message: "تم الإعفاء", indicator: "green" });
					differences();
				});
			},
		});
		d.show();
	}

	function book(x) {
		frappe.confirm("تسجيل الفرق " + esc(money(Math.abs(x.difference))) + " في الحسابات؟", () => {
			frappe.call({ method: "paris_erp.cash_handover.book_difference", args: { name: x.name }, freeze: true }).then(() => differences());
		});
	}

	load();
};
