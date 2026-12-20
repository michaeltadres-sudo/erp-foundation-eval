// F9 / D-083: the bank / InstaPay / wallet statement screen (works on a phone: one button per step, Arabic labels).
// Every button calls a server method that checks who may do it (paris_erp.bank_rec); the screen decides nothing.
const M = "paris_erp.bank_rec.";

function call(frm, method, args, after) {
	return frappe.call({ method: M + method, args: Object.assign({ name: frm.doc.name }, args || {}), freeze: true })
		.then((r) => { if (after) after(r.message); frm.reload_doc(); });
}

function upload(frm) {
	const input = document.createElement("input");
	input.type = "file";
	input.accept = ".csv,.xlsx,.pdf,image/*";
	input.onchange = () => {
		const f = input.files[0];
		if (!f) return;
		if (f.size > 10 * 1024 * 1024) { frappe.msgprint(__("الملف أكبر من 10 ميجا")); return; }
		const reader = new FileReader();
		reader.onload = () => {
			const b64 = String(reader.result).split(",")[1] || "";
			call(frm, "upload", { filename: f.name, content_b64: b64 }, () => call(frm, "extract"));
		};
		reader.readAsDataURL(f);
	};
	input.click();
}

function mapping(frm) {
	const keys = [["date", "التاريخ"], ["in", "إيداع / داخل"], ["out", "سحب / خارج"], ["amount", "المبلغ (عمود واحد)"],
		["balance", "الرصيد"], ["ref", "المرجع"], ["description", "البيان"]];
	const fields = [{ fieldname: "header_row", fieldtype: "Int", label: "رقم سطر العناوين (يبدأ من 0)", default: frm.doc.header_row || 0 }]
		.concat(keys.map(([k, l]) => ({ fieldname: k, fieldtype: "Int", label: l + " - رقم العمود (يبدأ من 0)" })));
	const d = new frappe.ui.Dialog({ title: "تحديد الأعمدة", fields, primary_action_label: "حفظ",
		primary_action(v) {
			const m = {};
			keys.forEach(([k]) => { if (v[k] !== undefined && v[k] !== null && v[k] !== "") m[k] = v[k]; });
			d.hide();
			call(frm, "set_mapping", { header_row: v.header_row || 0, mapping: JSON.stringify(m) });
		} });
	d.show();
}

function show_result(frm) {
	frappe.call({ method: M + "report_html", args: { name: frm.doc.name } }).then((r) => {
		const d = new frappe.ui.Dialog({ title: "نتيجة المطابقة", size: "extra-large", fields: [{ fieldtype: "HTML", fieldname: "h" }] });
		d.fields_dict.h.$wrapper.html(r.message || "");   // escaped by the server
		d.show();
	});
}

function create_entry(frm) {
	const d = new frappe.ui.Dialog({ title: "إنشاء قيد للفرق (مسودة)", fields: [
		{ fieldname: "line_no", fieldtype: "Int", label: "رقم السطر في الكشف", reqd: 1 },
		{ fieldname: "reason", fieldtype: "Small Text", label: "السبب", reqd: 1 },
		{ fieldname: "counter_account", fieldtype: "Link", options: "Account", label: "الحساب المقابل (رسوم / مصروف / إيراد)" },
		{ fieldname: "party_type", fieldtype: "Select", options: "\nCustomer\nSupplier", label: "أو: عميل / مورد" },
		{ fieldname: "party", fieldtype: "Dynamic Link", options: "party_type", label: "الاسم" },
	], primary_action_label: "إنشاء المسودة", primary_action(v) {
		d.hide();
		call(frm, "create_entry", v, (m) => frappe.msgprint(__("اتعملت مسودة {0} {1}: راجعها واعتمدها بنفسك.", [m.entry_type, m.entry])));
	} });
	d.show();
}

frappe.ui.form.on("PARIS Bank Statement", {
	refresh(frm) {
		if (frm.is_new()) return;
		const s = frm.doc.status;
		if (s !== "Reviewed") {
			frm.add_custom_button("رفع الكشف", () => upload(frm));
			if (frm.doc.source_file) frm.add_custom_button("قراءة الكشف", () => call(frm, "extract"));
			if (s === "Needs mapping") frm.add_custom_button("تحديد الأعمدة", () => mapping(frm));
			if ((frm.doc.lines || []).length) frm.add_custom_button("مطابقة", () => call(frm, "run_match"));
		}
		if (s === "Matched" || s === "Reviewed") {
			frm.add_custom_button("عرض النتيجة", () => show_result(frm));
			frm.add_custom_button("تنزيل Excel", () => window.open(`/api/method/${M}export?name=${encodeURIComponent(frm.doc.name)}&fmt=xlsx`));
			frm.add_custom_button("تنزيل PDF", () => window.open(`/api/method/${M}export?name=${encodeURIComponent(frm.doc.name)}&fmt=pdf`));
		}
		if (s === "Matched") frm.add_custom_button("تمت المراجعة", () => frappe.confirm("بعد المراجعة الكشف مايتغيرش. تكمل؟", () => call(frm, "mark_reviewed")));
		if (s === "Reviewed") {
			frm.add_custom_button("تسجيل تاريخ التسوية", () => call(frm, "mark_cleared", {}, (m) => {
				frappe.show_alert(__("اتسجل {0}", [m.cleared]));
				const why = {two_bank_accounts: "حركة بين حسابين بنك / خزنة", before_posting: "تاريخ البنك قبل تاريخ القيد", not_found: "القيد مش مُعتمد"};
				if ((m.flagged || []).length) {
					frappe.msgprint((m.flagged || []).map((f) => `${frappe.utils.escape_html(f.voucher_no)}: ${why[f.why] || frappe.utils.escape_html(f.why)}`).join("<br>"),
						"ماتسجلش تاريخ تسوية لـ");
				}
			}));
			frm.add_custom_button("إنشاء قيد للفرق", () => create_entry(frm));
		}
	},
});

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_bank_statement.json, put into this script by the server's include
frappe.ui.form.on("PARIS Bank Statement", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_bank_statement.json" %}`));
	},
});
