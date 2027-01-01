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
	// the desk's own history, in screens (review L5; re-review N2: the stamps below decide «رجوع» now, this count is no longer asked): a
	// route recorded twice (a re-route, a page setting its own address) is one screen, and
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
	// re-review N2 of fb17d26: the desk's own history, entry by entry. Each desk entry of this tab carries a stamp in history.state: pn, how
	// many entries just behind it, in a row, are pages of this site this tab showed (its own desk entries, and the page of this site a desk
	// document was opened from). Frappe's own pushState / replaceState keep it (a replace keeps the entry's stamp, a push counts one more), so
	// «رجوع» steps back only while the entry it lands on is one of them, never onto another site's page (the history.go(-2) hop could), and
	// goes to the person's home when there is none. Nothing is kept on the phone: the stamp lives in the tab's own history.
	function stampOf(st) {
		return st && typeof st === "object" && typeof st.pn === "number" && st.pn >= 0 ? st : null;
	}
	// a state with this stamp (a copy); a state that is not an object (a string ...) cannot carry one and is left as it is (an unstamped entry)
	function carry(s, stamp) {
		if (!stamp) return s;
		if (s === null || s === undefined) s = {};
		else if (typeof s !== "object" || Array.isArray(s)) return s;
		var o = {};
		for (var k in s) if (Object.prototype.hasOwnProperty.call(s, k)) o[k] = s[k];
		o.pn = stamp.pn;
		return o;
	}
	// `steps` entries back from this one are all pages of this site this tab showed
	function canStep(st, steps) {
		var s = stampOf(st);
		return !!s && s.pn >= steps;
	}
	// the first entry of a desk document: one page of this site behind it when it was opened from one (not the sign-in page, not itself)
	function firstBack(referrer, origin, here) {
		return backTarget({ referrer: referrer, origin: origin, here: here, home: "/", deskDepth: 0 }) === "back" ? 1 : 0;
	}
	// owner-lab 51700813931: after a step back the tab is still on this screen. How many entries more to step from the current one (cur) so
	// the step leaves it, or 0 when that entry is not a stamped page of this site this tab showed (then «رجوع» goes home, never nothing):
	// the desk recorded this screen twice (landed on it again, or no entry was seen): one more; the entry landed on re-routes here on opening
	// (a simple screen's /desk sends him to his home, one push or more): every entry pushed since it, and it, are stepped over, counted by
	// the stamps (each push counts one more), so any number of re-route pushes is passed in one hop
	function hopSteps(cur, landed, landedPath, screen) {
		var c = stampOf(cur);
		if (!c) return 0;
		var k = 1;
		if (landedPath !== null && landedPath !== undefined && landedPath !== screen) {
			var l = stampOf(landed);
			k = l && c.pn >= l.pn ? c.pn - l.pn + 1 : 2;
		}
		return canStep(c, k) ? k : 0;
	}
	// «رجوع» on the desk: back while the entry before is a page of this site this tab showed; else the person's home
	function deskBackTarget(c) {
		return canStep(c.state, 1) ? "back" : safeHome(c.home);
	}
	// the stamps on a history object (the desk's window.history; a stand-in in the unit test); first: the first entry's count (firstBack)
	function installStamps(H, first) {
		if (!H || H.__pnStamps || typeof H.pushState !== "function" || typeof H.replaceState !== "function") return null;
		var push = H.pushState;
		var rep = H.replaceState;
		var stampedOnce = false;
		function stamp() {
			if (stampOf(H.state)) return H.state;
			// the document's first entry: what it was opened from; a later entry that lost its stamp (a state that could not carry one): none
			var n = stampedOnce ? 0 : first === 1 ? 1 : 0;
			stampedOnce = true;
			rep.call(H, carry(H.state, { pn: n }), "");
			return H.state;
		}
		H.pushState = function (s, t, u) {
			var from = stampOf(stamp());
			return push.call(H, carry(s, { pn: from ? Math.min(from.pn + 1, 1000) : 0 }), t, u);
		};
		H.replaceState = function (s, t, u) {
			var keep = stampOf(H.state);
			return rep.call(H, carry(s, keep ? { pn: keep.pn } : null), t, u);
		};
		H.__pnStamps = true;
		return { stamp: stamp };
	}
	// re-review N5: the sales still waiting on this device (the cashier screen's queue, status "pending")
	function unsentCount(q) {
		return Array.isArray(q)
			? q.filter(function (e) {
					return !!e && e.status === "pending";
			  }).length
			: 0;
	}
	var core = { backTarget: backTarget, safe: safe, safeHome: safeHome, sameSitePath: sameSitePath, deskDepth: deskDepth, signOutWay: signOutWay,
		carry: carry, canStep: canStep, firstBack: firstBack, deskBackTarget: deskBackTarget, hopSteps: hopSteps, installStamps: installStamps,
		unsentCount: unsentCount };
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
		me: ["M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M4 21a8 8 0 0 1 16 0"],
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
		"#paris-nav .pn-tab.pn-me{display:none;flex:0 0 58px;color:#13294B}" +
		// review M2: on a phone Frappe's own tab bar (Search, Notifications, Profile) sits at the bottom below 768px while body has .has-mobile-nav;
		// the dock goes just above it for every person whose desk keeps those tabs (a simple screen's are off or swept: the dock covers that row)
		"@media (max-width:767.98px){body.has-mobile-nav:not(.paris-simple) #paris-nav.pn-desk .pn-dock{bottom:var(--desk-mobile-nav-height,57px)}}" +
		// re-review N3: that height already holds the iPhone's home-indicator inset (mobile_nav.scss): no second inset under the dock's buttons
		"@media (max-width:767.98px){body.has-mobile-nav:not(.paris-simple) #paris-nav.pn-desk .pn-dock{padding-bottom:0}}" +
		// trial remark (26 Dec, his phone): two bars stacked on the till. Where the PARIS bar shows, Frappe's own phone tab bar goes (one bar)
		"@media (max-width:767.98px){body.pn-bar-on frappe-mobile-nav{display:none !important}body.pn-bar-on #paris-nav .pn-tab.pn-me{display:flex}body.pn-bar-on .main-section{padding-bottom:0 !important}" +
		// same specificity as the M2 and N3 rules above, later: with Frappe's bar gone the dock goes back to the bottom, with the home-indicator inset
		"body.pn-bar-on.has-mobile-nav #paris-nav.pn-desk .pn-dock{bottom:0;padding-bottom:env(safe-area-inset-bottom)}}" +
		"body.pn-www{padding-top:48px !important}" +
		"body.pn-www>header{top:48px !important}" +
		"body.pn-has-dock{padding-bottom:calc(var(--pn-dock,64px) + 4px) !important}" +
		"body.pn-has-dock #pp-root{bottom:var(--pn-dock,64px)}" +
		"body.pn-has-dock .pp-msg{bottom:calc(var(--pn-dock,64px) + 8px)}" +
		// 1 Jan 2027 (owner-lab 53151246760, 53157655689): Frappe's own alerts (.es-toast-container, fixed 12px from the bottom, bottom-left in
		// Arabic) sat over «رجوع»; ERPNext's "item valuation reposting in progress" alert on the stock ledger stays long enough to block it
		"body.pn-has-dock .es-toast-container{bottom:calc(var(--pn-dock,64px) + 8px)}" +
		// the cashier screen: its dialogs (fixed, inside #pp-root, z 1029) cover the bar, never the other way round; re-review N1: the dock is
		// still above Frappe's own phone tab bar (frappe-mobile-nav, z 1010, Frappe 16.60.2 mobile_nav.scss), which hid «رجوع» and «خروج» here
		"body.pn-pos #paris-nav .pn-dock{z-index:1020}" +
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
	// re-review N2: the desk decides by its entries' stamps (deskBackTarget), never by Frappe's count of screens (frappe.route_history),
	// which also counts the screens of a tab that came from another site; deskDepth (review L5) is no longer asked here
	function goBack() {
		var c = { referrer: document.referrer, origin: location.origin, here: here(), home: state.home, deskDepth: 0 };
		var t = DESK
			? deskBackTarget({ state: stamps ? history.state : null, home: c.home })
			: backTarget(c);
		if (t !== "back") {
			location.assign(t);
			return;
		}
		var screen = location.pathname;
		var tries = 0;
		(function step(n) {
			var before = location.href;
			var landed = null;
			var landedState = null;
			var pop = function () {
				landed = location.pathname;
				landedState = history.state;          // the stamp of the entry landed on, before the screen re-routes from it
			};
			window.addEventListener("popstate", pop, { once: true });
			history.go(n);
			setTimeout(function () {
				window.removeEventListener("popstate", pop);
				if (left || document.visibilityState !== "visible") return;          // the page was left (another page is open now)
				if (location.href === before && landed === null) {
					goHome();                                                         // nothing to go back to in this tab
				} else if (DESK && location.pathname === screen) {
					// still this screen: the desk had recorded it twice (one step more), or the screen before it sends the desk back here
					// (it re-routes on opening: step over it and what it pushed, hopSteps); only onto stamped desk entries of this tab (N2),
					// else home; owner-lab 51700813931: once the tries are spent, home too: «رجوع» never ends doing nothing
					var k = stamps && tries < 3 ? hopSteps(history.state, landedState, landed, screen) : 0;
					tries++;
					if (k && canStep(history.state, k)) step(-k);
					else goHome();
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
	// re-review N5: on the cashier screen, the sales still waiting on this device are counted first and the person is asked (never stopped)
	function signOut() {
		var pos = window.parisPOS;
		if (!pos || typeof pos.queueAll !== "function") return signOutNow();
		var asked = false;
		var ask = function (q) {
			if (asked) return;
			asked = true;
			var n = unsentCount(q);
			if (n > 0 && !window.confirm("فيه " + n + " فاتورة على الجهاز ده لسه ما اتبعتتش للسيرفر. الأحسن تستنى لما تتبعت قبل ما تخرج. تخرج برضه؟")) return;
			signOutNow();
		};
		var fallback = function () {
			ask(pos.state && pos.state.queue);
		};
		setTimeout(fallback, 1500);          // the device's queue did not answer: what the screen holds
		Promise.resolve()
			.then(function () {
				return pos.queueAll();
			})
			.then(ask, fallback);
	}
	function signOutNow() {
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
	var stamps = DESK ? installStamps(window.history, firstBack(document.referrer || "", location.origin, here())) : null;
	function stampHere() {
		if (!stamps) return;
		try {
			stamps.stamp();
		} catch (e) {
			/* an entry that cannot be stamped: «رجوع» goes home from it */
		}
	}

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
	// one bar on the phone (Frappe's own tab bar is hidden under ours): its Profile tab, the person's own page and the desk's sign-out, is here
	// owner-lab 52546079142: a simple screen (branch manager, cashier, accountant, salesperson) opens no /desk/profile, so it is never offered
	function simpleScreen() {
		var ws = window.frappe && frappe.boot && frappe.boot.paris_workspace;
		return !!(ws && ws.simple);
	}
	function profileLink(cls) {
		var a = el("a", cls);
		a.setAttribute("data-pn", "me");
		a.href = "/desk/profile";
		a.appendChild(icon("me"));
		a.appendChild(el("span", null, "حسابي"));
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
		if (DESK && !simpleScreen()) dock.appendChild(profileLink("pn-tab pn-me"));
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
		document.body.classList.toggle("pn-bar-on", on && hasBar);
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
		stampHere();
		css();
		build();
		load();
		if (DESK && window.frappe && frappe.router && frappe.router.on)
			frappe.router.on("change", function () {
				stampHere();
				draw();
			});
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
