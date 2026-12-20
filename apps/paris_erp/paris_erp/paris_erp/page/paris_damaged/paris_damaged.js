// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F31 (D-086) DAMAGED / DEFECTIVE GOODS: desk page /desk/paris-damaged (docs/features/F31.md). Arabic, right to left, made for a phone.
 * Server: paris_erp.damaged.record / list_lots / decide / write_off / monthly_report. Every check is the server's: this page only shows what it
 * is given (values only when the server sends them). A [STEP_UP_REQUIRED] answer is handled by public/js/paris_stepup.js (the code dialog). */
frappe.pages["paris-damaged"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const M = "paris_erp.damaged.";
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "البضاعة التالفة", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_damaged.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_damaged.json" %}`));
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	const status = page.add_field({ fieldname: "status", label: "الحالة", fieldtype: "Select",
		options: ["", "Recorded", "Claimed from supplier", "To sell as defective", "Written off"], change: () => load() });
	page.set_primary_action("تسجيل قطعة تالفة", () => record());
	page.add_inner_button("التقرير الشهري", () => report());
	page.add_inner_button("تحديث", () => load());
	let reasons = [];

	function photoBase64(file) {
		return new Promise((resolve, reject) => {
			const r = new FileReader();
			r.onload = () => resolve(String(r.result).split(",")[1] || "");
			r.onerror = reject;
			r.readAsDataURL(file);
		});
	}

	function record() {
		const d = new frappe.ui.Dialog({
			title: "تسجيل قطعة تالفة أو معيبة",
			fields: [
				{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: "الصنف", reqd: 1 },
				{ fieldname: "qty", fieldtype: "Int", label: "الكمية", reqd: 1, default: 1 },
				{ fieldname: "branch", fieldtype: "Link", options: "Warehouse", label: "الفرع", reqd: 1 },
				{ fieldname: "reason", fieldtype: "Select", label: "السبب", reqd: 1, options: reasons.map((x) => x.value).join("\n"),
					description: reasons.map((x) => esc(x.value) + " = " + esc(x.ar)).join(" — ") },
				{ fieldname: "supplier", fieldtype: "Link", options: "Supplier", label: "المورد (إذا لم يكن مسجلاً على الصنف)" },
				{ fieldname: "notes", fieldtype: "Small Text", label: "ملاحظات" },
				{ fieldname: "photo_html", fieldtype: "HTML" },
			],
			primary_action_label: "تسجيل ونقل إلى مخزن التالف",
			primary_action: async (v) => {
				const f = d.$wrapper.find("input.paris-dmg-photo")[0];
				if (!f || !f.files || !f.files[0]) { frappe.msgprint("الصورة مطلوبة"); return; }
				const b64 = await photoBase64(f.files[0]);
				frappe.call({ method: M + "record", args: Object.assign({}, v, { photo_b64: b64, filename: f.files[0].name }), freeze: true })
					.then((r) => { d.hide(); frappe.show_alert({ message: "تم التسجيل: " + esc(r.message.name), indicator: "green" }); load(); });
			},
		});
		d.fields_dict.photo_html.$wrapper.html('<label>صورة القطعة (إلزامية)</label><input class="paris-dmg-photo form-control" type="file" accept="image/*" capture="environment">');
		d.show();
	}

	function decide(lot, decision) {
		const fields = [{ fieldname: "note", fieldtype: "Small Text", label: decision === "Write off" ? "سبب الإعدام (10 أحرف على الأقل)" : "ملاحظة", reqd: decision === "Write off" ? 1 : 0 }];
		if (decision === "Sell as defective") fields.unshift({ fieldname: "price", fieldtype: "Currency", label: "سعر البيع كمعيب", reqd: 1 });
		if (decision === "Claim from supplier") fields.push({ fieldname: "notify_supplier", fieldtype: "Check", label: "إرسال تنبيه واتساب للمورد (يوضع في قائمة الانتظار فقط)" });
		const titles = { "Claim from supplier": "مطالبة المورد", "Sell as defective": "بيع كمعيب", "Write off": "إعدام (شطب) على حساب الخسائر" };
		const d = new frappe.ui.Dialog({
			title: titles[decision] + " — " + lot.name,
			fields: fields,
			primary_action_label: "تأكيد القرار (لا يمكن تغييره)",
			primary_action: (v) => {
				const args = decision === "Write off" ? { method: M + "write_off", args: { name: lot.name, reason: v.note } }
					: { method: M + "decide", args: { name: lot.name, decision: decision, price: v.price, note: v.note, notify_supplier: v.notify_supplier ? 1 : 0 } };
				frappe.call(Object.assign(args, { freeze: true })).then(() => { d.hide(); frappe.show_alert({ message: "تم حفظ القرار", indicator: "green" }); load(); });
			},
		});
		d.show();
	}

	function render(r) {
		reasons = r.reasons || [];
		$body.empty();
		if (!r.lots.length) { $body.append("<p>لا توجد قطع تالفة لك.</p>"); return; }
		r.lots.forEach((x) => {
			const value = r.values_shown && x.value != null ? ` — القيمة: <b>${esc(format_currency(x.value))}</b>` : "";
			const price = x.sell_price ? ` — سعر البيع كمعيب: ${esc(format_currency(x.sell_price))}` : "";
			const seal = x.sealed ? "" : ' <span class="indicator-pill red">تم التعديل خارج النظام</span>';
			const $c = $(`<div class="frappe-card" style="padding:10px;margin-bottom:10px">
				<div><b>${esc(x.name)}</b> <span class="indicator-pill ${x.status === "Recorded" ? "orange" : "green"}">${esc(x.status_ar)}</span>${seal}</div>
				<div>${esc(x.item_name || x.item_code)} × ${esc(x.qty)} — ${esc(x.branch)}</div>
				<div class="small">السبب: ${esc(x.reason_ar)} — المورد: ${esc(x.supplier)}${value}${price}</div></div>`).appendTo($body);
			if (r.is_owner && x.status === "Recorded") {
				[["Claim from supplier", "مطالبة المورد"], ["Sell as defective", "بيع كمعيب"], ["Write off", "إعدام"]].forEach(([k, label]) =>
					$(`<button class="btn btn-xs ${k === "Write off" ? "btn-danger" : "btn-default"}" style="margin:2px">${label}</button>`).on("click", () => decide(x, k)).appendTo($c));
			}
		});
	}

	function report() {
		const d = new frappe.ui.Dialog({
			title: "التقرير الشهري للتالف",
			fields: [{ fieldname: "month", fieldtype: "Data", label: "الشهر (YYYY-MM)", default: frappe.datetime.get_today().slice(0, 7) }, { fieldname: "out", fieldtype: "HTML" }],
			primary_action_label: "عرض",
			primary_action: (v) => frappe.call({ method: M + "monthly_report", args: { month: v.month } }).then((r) => {
				const m = r.message;
				const rows = m.rows.map((x) => `<tr><td>${esc(x.branch)}</td><td>${esc(x.reason_ar)}</td><td>${esc(x.supplier)}</td><td>${esc(x.qty)}</td>${m.values_shown ? `<td>${esc(format_currency(x.value))}</td>` : ""}</tr>`).join("");
				d.fields_dict.out.$wrapper.html(`<table class="table table-sm" dir="rtl"><tr><th>الفرع</th><th>السبب</th><th>المورد</th><th>الكمية</th>${m.values_shown ? "<th>القيمة</th>" : ""}</tr>${rows}</table>
					<p>الإجمالي: ${esc(m.total.qty)} قطعة${m.values_shown ? " — " + esc(format_currency(m.total.value)) : ""}</p>`);
			}),
		});
		d.show();
	}

	function load() {
		frappe.call({ method: M + "list_lots", args: { status: status.get_value() || null } }).then((r) => render(r.message));
	}
	load();
};
