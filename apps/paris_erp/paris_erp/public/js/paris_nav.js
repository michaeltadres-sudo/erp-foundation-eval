/* MENU (Michael 24 Dec 2026, look 2 "شريط ثابت"; his words: "مفيش رجوع للخلف او الصفحه السابقه"). Design: paris-erp/menu-design.md.
 * On every screen of the program: a clear «رجوع» and «الرئيسية», and on the phone the fixed bar at the bottom (الرئيسية، البيع، التقارير،
 * اسأل باريس، القايمة for the owner; each role its own). Also when the program is opened from the iPhone home screen, where there is no
 * browser back arrow: «رجوع» goes back in this tab's history when the previous page is on this site, otherwise to the person's home.
 * - The phone pages (/paris-home, /ask, /paris-cashflow, ...): a strip at the top (رجوع / الرئيسية) and the bar at the bottom. Each page loads
 *   this file with its own CSP nonce; the style below is given the same nonce.
 * - The desk (app_include_js): ONE small fixed element at the bottom (رجوع + the bar on the phone, رجوع + الرئيسية on a computer). No ERPNext
 *   file is changed; nothing of the page is moved but the space the element takes.
 * What the bar lists comes from the server (paris_erp.menu.my_menu): only what this person may already open. This file only draws it, as text;
 * it keeps nothing on the phone. Hidden is not a permission: every target checks its own rules. */
(function () {
	"use strict";
	var NO_BACK = /^\/(login|api\/|update-password|logout)/;

	function sameSitePath(url, origin) {
		try {
			var u = new URL(url, origin);
			return u.origin === origin ? u.pathname + u.search : null;
		} catch (e) {
			return null;
		}
	}
	// one same-site rule for every address the bar writes (review L2): a path of this site, never //host or /\host (browsers read both as
	// another site)
	function safe(u) {
		return typeof u === "string" && u.charAt(0) === "/" && u.charAt(1) !== "/" && u.charAt(1) !== "\\";
	}
	function safeHome(h) {
		return safe(h) ? h : "/desk";
	}
	// the desk's own history, in screens (review L5): a route recorded twice (a re-route, a page setting its own address) is one screen, and
	// the desk's start (/desk, Workspaces: a simple screen's /desk is his home) is no screen to go back to
	function deskDepth(routes) {
		if (!Array.isArray(routes)) return 0;
		var seen = {};
		var n = 0;
		routes.forEach(function (r) {
			var k = Array.isArray(r) ? r.join("/") : String(r || "");
			if (!k || /^workspaces?(\/|$)/i.test(k) || seen[k]) return;
			seen[k] = 1;
			n++;
		});
		return n;
	}
	// how «خروج» signs out (review M3), always with Frappe's own sign-out: the desk's (it asks first), else POST /api/method/logout
	function signOutWay(c) {
		return c && c.desk && c.app ? "desk" : "post";
	}
	// "back" (this tab's history) when the previous page is on this site and is not the sign-in page or this same page; else the home address
	function backTarget(c) {
		var home = safeHome(c.home);
		if ((c.deskDepth || 0) > 1) return "back";
		var p = c.referrer ? sameSitePath(c.referrer, c.origin) : null;
		if (p && !NO_BACK.test(p) && p !== c.here) return "back";
		return home;
	}
	var core = { backTarget: backTarget, safe: safe, safeHome: safeHome, sameSitePath: sameSitePath, deskDepth: deskDepth, signOutWay: signOutWay };
	// the unit test (node) only: a page that defines a global `module` must not end the script (review L1, as paris_role_screens.js)
	if (typeof window === "undefined" && typeof module === "object" && module && module.exports) {
		module.exports = core;          // the unit test (node)
		return;
	}
	if (typeof document === "undefined" || window.parisNav) return;

	var script = document.currentScript;
	var NONCE = (script && (script.nonce || script.getAttribute("nonce"))) || "";
	var DESK = !!(window.frappe && /^\/(desk|app)(\/|$)/.test(location.pathname));
	var SVG = ["http:", "", "www.w3.org", "2000", "svg"].join("/");          // the SVG namespace (a name, never fetched)
	var ICONS = {
		back: ["M9 5l7 7-7 7"],
		home: ["M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"],
		pos: ["M3 4h2l2.4 11h10.4L20 7H6", "M9 19.5h.01", "M17 19.5h.01"],
		reports: ["M4 20V10", "M10 20V4", "M16 20v-7", "M21 20H3"],
		ask: ["M4 5h16v11H9l-5 4z", "M8.5 10.5h7"],
		menu: ["M4 6h16", "M4 12h16", "M4 18h16"],
		stock: ["M3 8l9-5 9 5v9l-9 5-9-5z", "M3 8l9 5 9-5", "M12 13v9"],
		money: ["M2.5 6h19v12h-19z", "M12 9.2a2.8 2.8 0 1 0 0 5.6a2.8 2.8 0 1 0 0-5.6"],
		acc: ["M5 3h14v18H5z", "M9 8h6", "M9 12h6", "M9 16h3"],
		sell: ["M4 9l1.5-5h13L20 9", "M4 9v11h16V9", "M4 9h16", "M9 20v-6h6v6"],
		out: ["M14 4h5v16h-5", "M10 8l-4 4 4 4", "M6 12h10"],
	};
	var CSS =
		"#paris-nav{direction:rtl;font-family:system-ui,-apple-system,'Segoe UI',Tahoma,sans-serif;color:#13294B}" +
		"#paris-nav *{box-sizing:border-box}" +
		"#paris-nav svg{width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round;flex:none}" +
		"#paris-nav .pn-top{position:fixed;top:0;left:0;right:0;z-index:60;height:48px;display:flex;align-items:center;gap:8px;padding:4px 10px;" +
		"padding-top:max(4px,env(safe-area-inset-top));background:#13294B;color:#fff}" +
		"#paris-nav .pn-top .pn-sp{flex:1}" +
		"#paris-nav .pn-btn{display:inline-flex;align-items:center;gap:4px;border:1px solid #3B557D;background:#1E3A5F;color:#fff;border-radius:10px;" +
		"min-height:40px;padding:0 12px;font:inherit;font-size:15px;font-weight:700;text-decoration:none;cursor:pointer}" +
		"#paris-nav .pn-btn:focus-visible,#paris-nav .pn-bar a:focus-visible,#paris-nav .pn-tab:focus-visible{outline:3px solid #E8590C;outline-offset:2px}" +
		"#paris-nav .pn-dock{position:fixed;bottom:0;left:0;right:0;z-index:1040;display:flex;background:#fff;border-top:1px solid #E4DED3;" +
		"padding-bottom:env(safe-area-inset-bottom);box-shadow:0 -2px 8px rgba(19,41,75,.08)}" +
		"#paris-nav .pn-bar{display:flex;flex:1;min-width:0}" +
		"#paris-nav .pn-bar a,#paris-nav .pn-tab{flex:1 1 0;min-width:0;min-height:60px;padding:6px 2px 4px;display:flex;flex-direction:column;align-items:center;" +
		"justify-content:center;gap:2px;color:#5F5A52;text-decoration:none;font:inherit;font-size:12px;font-weight:600;line-height:1.2;" +
		"border:0;border-top:3px solid transparent;background:none;cursor:pointer}" +
		"#paris-nav .pn-bar a span,#paris-nav .pn-tab span{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" +
		"#paris-nav .pn-bar a.on{color:#13294B;font-weight:800;border-top-color:#E8590C}" +
		"#paris-nav .pn-tab.pn-back{flex:0 0 58px;color:#13294B;background:#F6F4EF}" +
		"#paris-nav .pn-tab.pn-home{flex:0 0 72px;color:#13294B}" +
		"#paris-nav .pn-tab.pn-out{flex:0 0 58px;color:#9A3412}" +
		// review M2: on a phone Frappe's own tab bar (Search, Notifications, Profile) sits at the bottom below 768px while body has .has-mobile-nav;
		// the dock goes just above it for every person whose desk keeps those tabs (a simple screen's are off or swept: the dock covers that row)
		"@media (max-width:767.98px){body.has-mobile-nav:not(.paris-simple) #paris-nav.pn-desk .pn-dock{bottom:var(--desk-mobile-nav-height,57px)}}" +
		"body.pn-www{padding-top:48px !important}" +
		"body.pn-www>header{top:48px !important}" +
		"body.pn-has-dock{padding-bottom:calc(var(--pn-dock,64px) + 4px) !important}" +
		"body.pn-has-dock #pp-root{bottom:var(--pn-dock,64px)}" +
		"body.pn-has-dock .pp-msg{bottom:calc(var(--pn-dock,64px) + 8px)}" +
		// the cashier screen: its dialogs (fixed, inside #pp-root, z 1029) cover the bar, never the other way round
		"body.pn-pos #paris-nav .pn-dock{z-index:1000}" +
		"@media (min-width:900px){#paris-nav.pn-desk .pn-dock{left:16px;right:auto;bottom:16px;border:1px solid #E4DED3;border-radius:14px;overflow:hidden}" +
		"#paris-nav.pn-desk .pn-bar{display:none !important}#paris-nav.pn-desk .pn-tab.pn-home{display:flex !important}" +
		"#paris-nav.pn-desk .pn-tab{min-height:48px;flex:0 0 76px}" +
		"body.pn-has-dock.pn-desk-body{padding-bottom:0 !important}body.pn-has-dock #pp-root{bottom:0}" +
		"body.pn-pos #paris-nav.pn-desk .pn-dock{display:none !important}" +
		"#paris-nav.pn-www .pn-dock{left:50%;right:auto;width:640px;transform:translateX(-50%);border:1px solid #E4DED3;border-bottom:0;border-radius:14px 14px 0 0}}";

	var state = { home: DESK ? deskHome() : "/desk", bar: [], loaded: false };

	function deskHome() {
		var ws = window.frappe && frappe.boot && frappe.boot.paris_workspace;
		if (ws && ws.screen === "owner") return "/paris-home";
		if (ws && ws.simple) return "/desk/" + (ws.home || "paris-home");
		return "/desk";
	}
	function el(tag, cls, text) {
		var e = document.createElement(tag);
		if (cls) e.className = cls;
		if (text !== undefined && text !== null) e.textContent = String(text);
		return e;
	}
	function icon(name) {
		var s = document.createElementNS(SVG, "svg");
		s.setAttribute("viewBox", "0 0 24 24");
		s.setAttribute("aria-hidden", "true");
		(ICONS[name] || ICONS.menu).forEach(function (d) {
			var p = document.createElementNS(SVG, "path");
			p.setAttribute("d", d);
			s.appendChild(p);
		});
		return s;
	}
	function here() {
		return location.pathname + location.search;
	}
	function goHome() {
		location.assign(safeHome(state.home));
	}
	var left = false;
	function goBack() {
		var depth = DESK && window.frappe ? deskDepth(frappe.route_history) : 0;
		var t = backTarget({ referrer: document.referrer, origin: location.origin, here: here(), home: state.home, deskDepth: depth });
		if (t !== "back") {
			location.assign(t);
			return;
		}
		var screen = location.pathname;
		var tries = 0;
		(function step(n) {
			var before = location.href;
			var landed = null;
			var pop = function () {
				landed = location.pathname;
			};
			window.addEventListener("popstate", pop, { once: true });
			history.go(n);
			setTimeout(function () {
				window.removeEventListener("popstate", pop);
				if (left || document.visibilityState !== "visible") return;          // the page was left (another page is open now)
				if (location.href === before && landed === null) {
					goHome();                                                         // nothing to go back to in this tab
				} else if (DESK && location.pathname === screen && tries < 2) {
					// still this screen: the desk had recorded it twice (one step more), or the screen before it sends the desk back here
					// (it re-routes on opening: step over it, two entries back)
					tries++;
					step(landed !== null && landed !== screen ? -2 : -1);
				}
			}, 900);
		})(-1);
	}
	function csrfToken() {
		var m = document.querySelector('meta[name="csrf-token"]');
		var t = (m && m.getAttribute("content")) || "";
		if (!/^[A-Za-z0-9_-]+$/.test(t)) {
			var e = document.getElementById("pn-csrf");
			t = (e && e.getAttribute("data-t")) || "";
		}
		return /^[A-Za-z0-9_-]+$/.test(t) ? t : "";
	}
	// «خروج» (review M3): Frappe's own sign-out, nothing else; the desk's asks first, the phone pages ask the same here
	function signOut() {
		var app = !!(window.frappe && frappe.app && typeof frappe.app.logout === "function");
		if (signOutWay({ desk: DESK, app: app }) === "desk") {
			frappe.app.logout();
			return;
		}
		if (!window.confirm("تخرج من حسابك على الجهاز ده؟")) return;
		var h = { Accept: "application/json" };
		var t = csrfToken() || (window.frappe && typeof frappe.csrf_token === "string" ? frappe.csrf_token : "");
		if (t) h["X-Frappe-CSRF-Token"] = t;
		var failed = function () {
			window.alert("ما قدرناش نخرجك دلوقتي، جرّب تاني.");
		};
		fetch("/api/method/logout", { method: "POST", credentials: "same-origin", cache: "no-store", headers: h })
			.then(function (r) {
				if (r.ok) location.assign("/login");
				else failed();
			})
			.catch(failed);
	}

	var root, top, dock, bar;

	function css() {
		var s = document.createElement("style");
		if (NONCE) s.setAttribute("nonce", NONCE);
		s.textContent = CSS;
		document.head.appendChild(s);
	}
	function backButton(cls) {
		var b = el("button", cls);
		b.type = "button";
		b.setAttribute("data-pn", "back");
		b.setAttribute("aria-label", "رجوع للصفحة اللي قبلها");
		b.appendChild(icon("back"));
		b.appendChild(el("span", null, "رجوع"));
		b.addEventListener("click", goBack);
		return b;
	}
	function outButton(cls) {
		var b = el("button", cls);
		b.type = "button";
		b.setAttribute("data-pn", "out");
		b.setAttribute("aria-label", "تسجيل الخروج من الحساب");
		b.appendChild(icon("out"));
		b.appendChild(el("span", null, "خروج"));
		b.addEventListener("click", signOut);
		return b;
	}
	function homeLink(cls) {
		var a = el("a", cls);
		a.setAttribute("data-pn", "home");
		a.href = safeHome(state.home);
		a.appendChild(icon("home"));
		a.appendChild(el("span", null, "الرئيسية"));
		return a;
	}
	function build() {
		root = el("div", DESK ? "pn pn-desk" : "pn pn-www");
		root.id = "paris-nav";
		root.setAttribute("dir", "rtl");
		root.setAttribute("lang", "ar");
		if (!DESK) {
			top = el("div", "pn-top");
			top.appendChild(backButton("pn-btn"));
			top.appendChild(el("span", "pn-sp"));
			top.appendChild(homeLink("pn-btn"));
			top.appendChild(outButton("pn-btn"));
			root.appendChild(top);
			document.body.classList.add("pn-www");
		}
		dock = el("div", "pn-dock");
		if (DESK) dock.appendChild(backButton("pn-tab pn-back"));
		bar = el("nav", "pn-bar");
		bar.setAttribute("aria-label", "القايمة");
		dock.appendChild(bar);
		if (DESK) dock.appendChild(homeLink("pn-tab pn-home"));
		if (DESK) dock.appendChild(outButton("pn-tab pn-out"));
		root.appendChild(dock);
		document.body.appendChild(root);
		draw();
	}
	function active(u) {
		var h = here();
		if (u === h) return true;
		var p = u.split("?")[0];
		return u.indexOf("?") < 0 && p !== "/paris-menu" && (location.pathname === p || location.pathname.indexOf(p + "/") === 0);
	}
	function draw() {
		if (!root) return;
		while (bar.firstChild) bar.removeChild(bar.firstChild);
		var items = (state.bar || []).filter(function (b) {
			return b && safe(b.u);
		});
		var hasBar = items.length >= 2;
		items.forEach(function (b) {
			var a = el("a", active(b.u) ? "on" : "");
			a.href = b.u;
			a.setAttribute("data-k", String(b.k || ""));
			if (active(b.u)) a.setAttribute("aria-current", "page");
			a.appendChild(icon(b.k));
			a.appendChild(el("span", null, b.l));
			bar.appendChild(a);
		});
		bar.style.display = hasBar ? "" : "none";
		var home = root.querySelectorAll('[data-pn="home"]');
		for (var i = 0; i < home.length; i++) home[i].href = safeHome(state.home);
		// the desk on the phone: when the bar is there, its own «الرئيسية» is in it
		var dh = root.querySelector(".pn-tab.pn-home");
		if (dh) dh.style.display = hasBar ? "none" : "";
		dock.style.display = !DESK && !hasBar ? "none" : "";
		var on = dock.style.display !== "none";
		document.body.classList.toggle("pn-has-dock", on);
		document.body.classList.toggle("pn-desk-body", DESK);
		document.body.classList.toggle("pn-pos", DESK && /^\/(desk|app)\/paris-pos(\/|$)/.test(location.pathname));
		measure();
	}
	// --pn-dock: what the dock covers from the bottom of the window (above Frappe's own phone tab bar too, M2): the room the cashier screen
	// and the end of a page keep free
	function measure() {
		requestAnimationFrame(function () {
			var on = !!dock && dock.style.display !== "none" && dock.offsetHeight > 0;
			var covered = on ? Math.max(dock.offsetHeight, Math.round(window.innerHeight - dock.getBoundingClientRect().top)) : 0;
			document.documentElement.style.setProperty("--pn-dock", covered + "px");
		});
	}
	function load() {
		if (DESK) {
			var ws = window.frappe && frappe.boot && frappe.boot.paris_workspace;
			if (!ws || !ws.screen) return;          // the full desk of a System Manager: «رجوع» and «الرئيسية» only
		}
		fetch("/api/method/paris_erp.menu.my_menu", { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } })
			.then(function (r) {
				return r.ok ? r.json() : null;
			})
			.then(function (j) {
				var m = (j && j.message) || null;
				if (!m) return;
				state.home = safeHome(m.home);
				state.bar = Array.isArray(m.bar) ? m.bar : [];
				state.loaded = true;
				draw();
			})
			.catch(function () {});
	}
	function start() {
		if (document.getElementById("paris-nav") || !document.body) return;
		if (DESK) state.home = deskHome();
		css();
		build();
		load();
		if (DESK && window.frappe && frappe.router && frappe.router.on) frappe.router.on("change", draw);
		window.addEventListener("pageshow", function () {
			left = false;
			draw();
		});
		window.addEventListener("pagehide", function () {
			left = true;
		});
		window.addEventListener("resize", measure);
		// Frappe shows or hides its own tab bar with a class on body (MobileNav.apply_page_visibility): the dock moves, measured again
		if (DESK && window.MutationObserver) new MutationObserver(measure).observe(document.body, { attributes: true, attributeFilter: ["class"] });
	}
	window.parisNav = { home: goHome, back: goBack };
	if (DESK && window.jQuery) {
		jQuery(document).on("startup", start);          // the desk: once its boot and router are ready
		window.addEventListener("load", function () { setTimeout(start, 1500); });       // in case the desk had started before this file
	} else if (document.body) start();
	else document.addEventListener("DOMContentLoaded", start);
})();
