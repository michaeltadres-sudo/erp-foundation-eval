// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
/* F36 (D-089) SIMPLE SCREEN PER ROLE: desk page /desk/paris-home (docs/features/F36.md). Arabic, right to left, made for a 360px phone.
 * Server: paris_erp.role_screens.my_workspace. This page only shows what it is given; every button's target checks its own rules, and
 * whatever is not shown here is refused by the server too (paris_erp.role_screens: hidden is not a permission). */
frappe.pages["paris-home"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "شاشتي", single_column: true });
	// HELP-1 (D-133 (2)): the (؟) of this page; its text is help/paris_home.json, put into this script by the server's include
	if (window.paris_help) window.paris_help.page(page, JSON.parse(`{% include "paris_erp/help/paris_home.json" %}`));
	const $body = $('<div dir="rtl" class="paris-home" style="text-align:right;max-width:520px;margin:auto;padding:4px"></div>').appendTo(page.main);
	$("<style>").text(
		".paris-home .ph-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}" +
		".paris-home .ph-btn{min-height:84px;border-radius:14px;border:1px solid #d0d7de;background:#fff;padding:10px;text-align:right;font-size:18px;font-weight:600;width:100%}" +
		".paris-home .ph-btn small{display:block;font-size:12px;font-weight:400;color:#57606a;margin-top:4px}" +
		".paris-home .ph-chip{display:inline-block;border-radius:12px;background:#eef2ff;padding:4px 10px;margin:2px;font-size:14px}" +
		".paris-home .ph-out{border:1px solid #ddd;border-radius:10px;padding:8px;margin-top:10px;font-size:14px;overflow-x:auto}" +
		"@media (max-width:380px){.paris-home .ph-btn{font-size:16px;min-height:76px}}"
	).appendTo($body);

	function show_result(label, r) {
		const $o = $('<div class="ph-out"></div>');
		$o.append($("<b></b>").text(label));
		const rows = [];
		const walk = (obj, prefix) => {
			Object.keys(obj || {}).forEach((k) => {
				const v = obj[k];
				if (v !== null && typeof v === "object" && !Array.isArray(v)) walk(v, prefix + k + " ");
				else if (!Array.isArray(v)) rows.push("<tr><td>" + esc(prefix + k) + "</td><td><b>" + esc(v) + "</b></td></tr>");
			});
		};
		walk(r, "");
		$o.append(rows.length ? '<table class="table table-sm">' + rows.join("") + "</table>" : '<div class="text-muted">لا توجد أرقام</div>');
		$body.find(".ph-out").remove();
		$body.find(".ph-grid").after($o);
	}

	function open(b, branch) {
		if (b.kind === "method") {
			frappe.call({ method: b.method, args: {}, callback: (r) => show_result(b.label, r.message) });
			return;
		}
		if (branch) frappe.route_options = { branch: branch };
		frappe.set_route(b.route);
	}

	function render(d) {
		$body.find(".ph-c").remove();
		const $c = $('<div class="ph-c"></div>').appendTo($body);
		$c.append($('<h3 style="margin:6px 0"></h3>').text("أهلاً " + (d.user_name || "")));
		if (d.title) $c.append($('<div class="text-muted" style="margin-bottom:6px"></div>').text("شاشة " + d.title));
		if (d.full_desk) {
			$c.append('<div class="ph-out">شاشتك هي الديسك الكامل. <a href="/desk">افتح الديسك</a></div>');
			return;
		}
		if ((d.branches || []).length) {
			const $b = $('<div style="margin:6px 0">الفرع: </div>').appendTo($c);
			d.branches.forEach((x) => $b.append($('<span class="ph-chip"></span>').text(x)));
		}
		const $g = $('<div class="ph-grid"></div>').appendTo($c);
		(d.buttons || []).forEach((b) => {
			const $btn = $('<button class="ph-btn"></button>').text(b.label).append($("<small></small>").text(b.hint || ""));
			$btn.on("click", () => open(b, d.branch));
			$g.append($btn);
		});
		if (!(d.buttons || []).length) $c.append('<div class="ph-out">مفيش مهام متاحة لك دلوقتي. كلّم مدير الفرع.</div>');
		if ((d.guide || []).length) {
			const $d = $('<details style="margin-top:14px"><summary style="font-size:16px">أول يوم ليك</summary></details>').appendTo($c);
			const $ol = $("<ol></ol>").appendTo($d);
			d.guide.forEach((g) => $ol.append($("<li style='margin:4px 0'></li>").text(g)));
		}
	}

	function load() {
		frappe.call({ method: "paris_erp.role_screens.my_workspace", callback: (r) => render(r.message || {}) });
	}
	page.set_primary_action("تحديث", load);
	load();
};
