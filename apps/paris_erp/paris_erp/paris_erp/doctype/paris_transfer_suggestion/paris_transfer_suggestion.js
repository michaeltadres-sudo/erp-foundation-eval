// Copyright (c) 2026, PARIS GROUP and contributors
// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_transfer_suggestion.json, put into this script by the server's include
frappe.ui.form.on("PARIS Transfer Suggestion", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_transfer_suggestion.json" %}`));
	},
});
