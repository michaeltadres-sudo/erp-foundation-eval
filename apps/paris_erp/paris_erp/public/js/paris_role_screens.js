/* F36 (D-089): on a simple staff screen (frappe.boot.paris_workspace.simple) the desk sidebar, search bar and menus are hidden and every route
 * outside the screen goes back to /desk/paris-home. This is only the view: the server refuses the same routes (paris_erp.role_screens).
 * STAFF SCREENS (24 Dec, owner-lab run 51607591442): the desk draws links of its own outside the sidebar (its phone tab bar: Home, Search,
 * Notifications, Profile; a workspace's or a dashboard's address, ERPNext's /banking). A link whose target this person is refused is taken
 * off the page (frappe.boot.paris_workspace.hide, computed on the server by role_screens_logic.hide_rules); the menu's own bar (#paris-nav) is
 * never touched (its links come from my_menu, already checked by the server). Hidden is not a permission: a hidden address typed by hand is
 * still refused by the server exactly as before. */
(function () {
	"use strict";

	// the pure rule (tested by tests/paris/test_staff_screens.py with node): is this link's target one the rules close?
	function closedPath(href, rules, origin) {
		if (!rules || typeof href !== "string" || !href || href.charAt(0) === "#" || /^javascript:/i.test(href)) return false;
		var base = origin || "http://desk.invalid";
		var u;
		try {
			u = new URL(href, base);
		} catch (e) {
			return false;
		}
		if (u.origin !== new URL(base).origin) return false;
		var path = u.pathname.replace(/\/+$/, "") || "/";
		var urls = rules.urls || [];
		for (var i = 0; i < urls.length; i++) {
			if (path === urls[i] || path.indexOf(urls[i] + "/") === 0) return true;
		}
		var m = /^\/(desk|app)(\/.*)?$/.exec(path);
		if (!m) return false;
		var segs = (m[2] || "").split("/").filter(Boolean).map(function (s) {
			try {
				return decodeURIComponent(s);
			} catch (e) {
				return s;
			}
		});
		if (!segs.length) return false; // /desk: the person's own home (role_screens_logic.boot_screen)
		// a shell whose own name the server refuses to this screen (Frappe's "Build" workspace): every address under it is refused
		if ((rules.heads || []).indexOf(segs[0].toLowerCase()) >= 0) return true;
		var q = segs.indexOf("query-report");
		if (q >= 0) {
			var rep = segs[q + 1];
			return !!(rep && Array.isArray(rules.reports) && rules.reports.indexOf(rep) < 0);
		}
		// review L3: a page only where the desk puts one: /desk/<page>, or /desk/<shell>/<page> where the shell is not a list this person
		// reads (/desk/<doctype>/<name> is a document, which may be named like a page: its link stays)
		var pages = rules.pages || [];
		if (pages.indexOf(segs[0]) >= 0) return true;
		var lists = rules.lists || [];
		if (segs.length > 1 && lists.indexOf(segs[0].toLowerCase()) < 0 && pages.indexOf(segs[1]) >= 0) return true;
		return (rules.workspaces || []).indexOf(segs[segs.length - 1].toLowerCase()) >= 0;
	}
	if (typeof window === "undefined" && typeof module === "object" && module && module.exports) {
		module.exports = { closedPath: closedPath }; // the unit test (node)
		return;
	}

	const ws = () => (window.frappe && frappe.boot && frappe.boot.paris_workspace) || null;
	function simple() {
		const w = ws();
		return !!(w && w.simple);
	}
	function guard() {
		if (!simple() || !frappe.get_route) return;
		document.body.classList.add("paris-simple");
		// the desk's "startup" comes before its router has read the address (frappe.router.route() is async): no route yet is not the
		// home page. Sending him home then turned every opened or reloaded screen (the cashier screen too) into his home; the router's
		// "change", once the address is read, calls this again.
		if (!frappe.router || frappe.router.current_route == null) return;
		const r = frappe.get_route() || [];
		const head = String(r[0] || "");
		// the home page and the workspaces are never this person's start: his screen is. Any other route (a list, form or report a button opens)
		// is decided by the server, which refuses what is outside the screen.
		if (["", "home", "workspaces", "workspace"].includes(head.toLowerCase())) frappe.set_route(ws().home || "paris-home");
	}

	// STAFF SCREENS: take off the page every desk link to a target this person is refused (and keep doing it as the desk draws more)
	function sweep(rules) {
		const origin = location.origin;
		document.querySelectorAll("a[href], frappe-mobile-nav-item[to]").forEach(function (el) {
			if (el.closest("#paris-nav")) return;
			const tab = el.tagName.toLowerCase() === "frappe-mobile-nav-item";
			if (!closedPath(tab ? el.getAttribute("to") : el.getAttribute("href"), rules, origin)) return;
			(el.closest("frappe-mobile-nav-item") || el).remove();
		});
	}
	let watching = false;
	function watch() {
		const ws = window.frappe && frappe.boot && frappe.boot.paris_workspace; // the boot's rules (role_screens.boot_session)
		if (watching || !ws || !ws.hide || !document.documentElement) return;
		watching = true;
		// the person's own lists (the boot's can_read, as the desk itself slugs them): /desk/<list>/<name> is a document, never a page (L3)
		const can = (frappe.boot.user && Array.isArray(frappe.boot.user.can_read) && frappe.boot.user.can_read) || [];
		const rules = Object.assign({}, ws.hide, {
			lists: can.filter(function (d) {
				return typeof d === "string";
			}).map(function (d) {
				return d.toLowerCase().replace(/ /g, "-");
			}),
		});
		let queued = false;
		const run = function () {
			queued = false;
			sweep(rules);
		};
		run();
		if (!window.MutationObserver) return;
		new MutationObserver(function () {
			if (queued) return;
			queued = true;
			(window.queueMicrotask || setTimeout)(run);
		}).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["href", "to"] });
	}

	const css = "body.paris-simple .desk-sidebar, body.paris-simple .layout-side-section, body.paris-simple .sidebar-toggle-btn," +
		" body.paris-simple .navbar .search-bar, body.paris-simple .navbar .dropdown-help, body.paris-simple .body-sidebar-container," +
		" body.paris-simple .navbar .awesomplete{display:none !important}"; // the navbar's search only: a form's Link fields sit in .awesomplete too
	$(document).on("startup", function () {
		watch();
		if (!simple()) return;
		$("<style>").text(css).appendTo("head");
		guard();
		if (frappe.router && frappe.router.on) frappe.router.on("change", guard);
	});
	if (window.frappe && frappe.boot && frappe.boot.paris_workspace) watch(); // the boot is already there: no need to wait for the desk
})();
