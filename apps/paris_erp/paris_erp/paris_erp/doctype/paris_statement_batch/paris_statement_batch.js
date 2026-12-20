// F11 (D-083): the owner's review of a statement batch from his phone. The server decides (STM-APPROVE, the owner's own session and step-up, every
// figure, PDF and customer checked again); this form only shows the preview (approval_preview) and asks.
const paris_stm_esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

frappe.ui.form.on("PARIS Statement Batch", {
	refresh(frm) {
		frm.add_custom_button(__("كشوف العملاء"), () => frappe.set_route("List", "PARIS Customer Statement", { batch: frm.doc.name }));
		if (frm.doc.status !== "Draft") return;
		frm.add_custom_button(__("اعتماد الدفعة"), () => {
			frappe.call({ method: "paris_erp.statements.approval_preview", args: { batch: frm.doc.name }, freeze: true }).then((r) => {
				const p = r.message || { rows: [], problems: [] };
				const rows = (p.rows || []).map((x) => {
					const marks = [];
					if (x.phone_changed) marks.push(__("الموبايل تغيّر"));
					if (x.disabled) marks.push(__("عميل موقوف"));
					if (x.never) marks.push(__("معلَّم: بدون كشف"));
					if (x.pdf_arabic) marks.push(__("الملف لا يعرض الاسم العربي"));
					const bad = marks.length ? ' style="color: var(--red-600)"' : "";
					return `<tr${bad}><td>${paris_stm_esc(x.customer_name)}</td><td dir="ltr">${format_currency(x.closing_balance)}</td>`
						+ `<td dir="ltr">${paris_stm_esc(x.phone_at_generation || "-")}</td><td dir="ltr">${paris_stm_esc(x.phone_now || "-")}</td>`
						+ `<td>${paris_stm_esc(marks.join("، "))}</td></tr>`;
				}).join("");
				const warn = (p.problems || []).length
					? `<p style="color: var(--red-600)">${__("لن تُعتمد الدفعة قبل حل هذه المشاكل")}: ${paris_stm_esc(p.problems.join(", "))}</p>` : "";
				const html = `${warn}<div style="overflow-x:auto"><table class="table table-bordered table-condensed" dir="rtl">`
					+ `<tr><th>${__("العميل")}</th><th>${__("الرصيد الختامي")}</th><th>${__("الموبايل وقت الإصدار")}</th><th>${__("الموبايل الآن")}</th>`
					+ `<th>${__("ملاحظة")}</th></tr>${rows}</table></div>`;
				const d = new frappe.ui.Dialog({
					title: __("اعتماد كشوف الحساب"),
					fields: [
						{ fieldname: "preview", fieldtype: "HTML", options: html },
						{ fieldname: "note", fieldtype: "Small Text", label: __("السبب (مطلوب لغير المالك)") },
					],
					primary_action_label: __("اعتماد"),
					primary_action(v) {
						d.hide();
						frappe.call({ method: "paris_erp.statements.approve_batch", type: "POST", args: { batch: frm.doc.name, note: v.note },
							freeze: true, freeze_message: __("جاري التحقق من الكشوف...") })
							.then((res) => { frappe.msgprint(__("تم الاعتماد: {0} رسالة واتساب في الانتظار (لم يُرسل شيء).", [res.message.messages_queued])); frm.reload_doc(); });
					},
				});
				d.show();
			});
		}).addClass("btn-primary");
	},
});

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_statement_batch.json, put into this script by the server's include
frappe.ui.form.on("PARIS Statement Batch", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_statement_batch.json" %}`));
	},
});
