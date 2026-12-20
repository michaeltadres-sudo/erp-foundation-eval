// PARIS Reconciliation (F8, D-082): read the statement, map its columns, match, show and export the result.
const M = "paris_erp.reconcile.";
const FIELDS = ["date", "ref", "description", "debit", "credit", "amount", "balance"];

frappe.ui.form.on("PARIS Reconciliation", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Read statement"), () => read(frm));
		if ((frm.doc.lines || []).length) frm.add_custom_button(__("Match with our books"), () => call(frm, "run_match"));
		if (frm.doc.status === "Matched") {
			frm.add_custom_button(__("Excel"), () => download(frm, "xlsx"), __("Download"));
			frm.add_custom_button(__("PDF"), () => download(frm, "pdf"), __("Download"));
			frappe.call({ method: M + "report_html", args: { name: frm.doc.name } }).then((r) => {
				frm.get_field("result_html").$wrapper.html(r.message || "");
			});
		} else {
			frm.get_field("result_html").$wrapper.html("");
		}
	},
});

function call(frm, method, args) {
	return frappe.call({ method: M + method, args: Object.assign({ name: frm.doc.name }, args || {}), freeze: true }).then((r) => {
		frm.reload_doc();
		return r.message;
	});
}

function read(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save first."));
		return;
	}
	call(frm, "extract").then((m) => {
		if (m && m.status === "Needs mapping") mapping_dialog(frm, m);
	});
}

function mapping_dialog(frm, m) {
	const rows = m.rows || [];
	const hdr = rows[m.header_row || 0] || [];
	const opts = [""].concat(hdr.map((h, i) => `${i}: ${String(h || "").slice(0, 40)}`));
	const fields = [{ fieldname: "header_row", fieldtype: "Int", label: __("Header row (0 = first)"), default: m.header_row || 0 }];
	FIELDS.forEach((f) => {
		const cur = (m.mapping || {})[f];
		fields.push({ fieldname: f, fieldtype: "Select", label: __(f), options: opts.join("\n"), default: cur === undefined ? "" : opts[cur + 1] });
	});
	const d = new frappe.ui.Dialog({
		title: __("Which column is which?"),
		fields,
		primary_action_label: __("Apply"),
		primary_action(v) {
			const mapping = {};
			FIELDS.forEach((f) => {
				if (v[f]) mapping[f] = parseInt(String(v[f]).split(":")[0], 10);
			});
			d.hide();
			call(frm, "set_mapping", { header_row: v.header_row || 0, mapping: JSON.stringify(mapping) });
		},
	});
	d.show();
}

function download(frm, fmt) {
	const url = `/api/method/${M}export?name=${encodeURIComponent(frm.doc.name)}&fmt=${fmt}`;
	window.open(url);
}

// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_reconciliation.json, put into this script by the server's include
frappe.ui.form.on("PARIS Reconciliation", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_reconciliation.json" %}`));
	},
});
