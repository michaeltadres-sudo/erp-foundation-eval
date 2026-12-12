/* F36 (D-089): on a simple staff screen (frappe.boot.paris_workspace.simple) the desk sidebar, search bar and menus are hidden and every route
 * outside the screen goes back to /desk/paris-home. This is only the view: the server refuses the same routes (paris_erp.role_screens). */
(function () {
	"use strict";
	const ws = () => (window.frappe && frappe.boot && frappe.boot.paris_workspace) || null;
	function simple() {
		const w = ws();
		return !!(w && w.simple);
	}
	function guard() {
		if (!simple() || !frappe.get_route) return;
		document.body.classList.add("paris-simple");
		const r = frappe.get_route() || [];
		const head = String(r[0] || "");
		// the home page and the workspaces are never this person's start: his screen is. Any other route (a list, form or report a button opens)
		// is decided by the server, which refuses what is outside the screen.
		if (["", "home", "workspaces", "workspace"].includes(head.toLowerCase())) frappe.set_route(ws().home || "paris-home");
	}
	const css = "body.paris-simple .desk-sidebar, body.paris-simple .layout-side-section, body.paris-simple .sidebar-toggle-btn," +
		" body.paris-simple .navbar .search-bar, body.paris-simple .navbar .dropdown-help, body.paris-simple .body-sidebar-container," +
		" body.paris-simple .awesomplete{display:none !important}";
	$(document).on("startup", function () {
		if (!simple()) return;
		$("<style>").text(css).appendTo("head");
		guard();
		if (frappe.router && frappe.router.on) frappe.router.on("change", guard);
	});
})();
