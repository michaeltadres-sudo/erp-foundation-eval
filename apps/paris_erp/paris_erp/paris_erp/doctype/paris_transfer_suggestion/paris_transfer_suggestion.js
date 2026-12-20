// Copyright (c) 2026, PARIS GROUP and contributors
// HELP-1 (D-133 (2)): the (؟) of this form and the hints of its key fields; the text is help/paris_transfer_suggestion.json, put into this script by the server's include
frappe.ui.form.on("PARIS Transfer Suggestion", {
	refresh(frm) {
		if (window.paris_help) window.paris_help.form(frm, JSON.parse(`{% include "paris_erp/help/paris_transfer_suggestion.json" %}`));
	},
});
