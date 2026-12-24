/* F36 (D-089) SIMPLE SCREEN PER ROLE: desk page /desk/paris-home (docs/features/F36.md). Arabic, right to left, made for a 360px phone.
 * Server: paris_erp.role_screens.my_workspace. This page only shows what it is given; every button's target checks its own rules, and
 * whatever is not shown here is refused by the server too (paris_erp.role_screens: hidden is not a permission). */
frappe.pages["paris-home"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "شاشتي", single_column: true });
	const $body = $('<div dir="rtl" class="paris-home" style="text-align:right;max-width:520px;margin:auto;padding:4px"></div>').appendTo(page.main);
	// MENU (Michael 24 Dec): the design's navy and orange (paris-erp/menu-design.md); the fixed bar and «رجوع» come from paris_nav.js
	$("<style>").text(
		".paris-home{color:#1A1A1A}.paris-home h3{color:#13294B}" +
		".paris-home .ph-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}" +
		".paris-home .ph-btn{min-height:84px;border-radius:14px;border:1px solid #E4DED3;background:#fff;color:#13294B;padding:10px;text-align:right;font-size:18px;font-weight:700;width:100%}" +
		".paris-home .ph-btn:first-child{background:#13294B;color:#fff;border-color:#13294B}.paris-home .ph-btn:first-child small{color:#C9D3E3}" +
		".paris-home .ph-btn small{display:block;font-size:12px;font-weight:400;color:#5F5A52;margin-top:4px}" +
		".paris-home .ph-chip{display:inline-block;border-radius:12px;background:#F6F4EF;color:#13294B;padding:4px 10px;margin:2px;font-size:14px}" +
		".paris-home .ph-out{border:1px solid #E4DED3;border-radius:12px;padding:8px;margin-top:10px;font-size:14px;overflow-x:auto;background:#fff}" +
		".paris-home .ph-out th{color:#5F5A52;font-weight:600;white-space:nowrap}.paris-home .ph-out td{white-space:nowrap}" +
		"@media (max-width:380px){.paris-home .ph-btn{font-size:16px;min-height:76px}}"
	).appendTo(page.main);

	// design defect 2 (MENU, 24 Dec): «فريق البيع» and «مبيعاتي» answer their figures in rows; they are shown as a table with the names, and
	// with Arabic headers only (no raw English key on the screen). Keys the screen does not know are not shown.
	const LABELS = {
		name: "الاسم", branch: "الفرع", pieces_sold: "قطع اتباعت", pieces_returned: "قطع مرتجعة", net_pieces: "صافي القطع",
		target_pieces: "التارجت (قطع)", pieces_pct: "من التارجت %", net_value: "صافي المبيعات", target_value: "التارجت (فلوس)",
		value_pct: "من تارجت الفلوس %", commission_due: "العمولة",
	};
	const ORDER = Object.keys(LABELS);
	function cell(v) {
		if (v === null || v === undefined || v === "") return "-";
		if (typeof v === "number") return v.toLocaleString("en-US", { maximumFractionDigits: 2 });
		return v;
	}
	function show_result(label, r) {
		const $o = $('<div class="ph-out"></div>');
		$o.append($("<b></b>").text(label + (r && r.month ? " — " + r.month : "")));
		const rows = r && Array.isArray(r.rows) ? r.rows : [];
		const cols = ORDER.filter((k) => k !== "branch" || rows.some((x) => x.branch)).filter((k) => rows.some((x) => x[k] !== undefined && x[k] !== null));
		if (rows.length && cols.length) {
			const $t = $('<table class="table table-sm"></table>');
			const $h = $("<tr></tr>").appendTo($("<thead></thead>").appendTo($t));
			cols.forEach((k) => $h.append($("<th></th>").text(LABELS[k])));
			const $b = $("<tbody></tbody>").appendTo($t);
			rows.forEach((x) => {
				const $r = $("<tr></tr>").appendTo($b);
				cols.forEach((k) => $r.append($("<td></td>").text(cell(k === "name" ? x.name || x.sales_person : x[k]))));
			});
			const tot = (r && r.totals) || {};
			const tcols = cols.filter((k) => tot[k] !== undefined);
			if (tcols.length) {
				const $f = $("<tr></tr>").appendTo($b);
				cols.forEach((k, i) => $f.append($("<th></th>").text(i === 0 ? "الإجمالي" : tot[k] !== undefined ? cell(tot[k]) : "")));
			}
			$o.append($t);
		} else {
			$o.append('<div class="text-muted">مفيش أرقام للشهر ده لسه</div>');
		}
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

	// STAFF SCREENS (24 Dec): a person with no PARIS screen role (the lab's stock keeper holds ERPNext's Stock User only) is not asked for a
	// screen the server would refuse him (403): a clear line instead. Which role he gets is the owner's decision.
	const NO_SCREEN = "حسابك لسه مالوش شاشة في البرنامج. كلّم المالك يحدد دورك: كاشير، مدير فرع، أمين مخزن، محاسب أو بائع.";
	function render_no_screen() {
		$body.find(".ph-c").remove();
		const $c = $('<div class="ph-c"></div>').appendTo($body);
		const info = (frappe.user_info && frappe.user_info(frappe.session.user)) || {};
		$c.append($('<h3 style="margin:6px 0"></h3>').text("أهلاً " + (info.fullname || "")));
		$c.append($('<div class="ph-out"></div>').text(NO_SCREEN));
	}

	function load() {
		const ws = (frappe.boot && frappe.boot.paris_workspace) || {};
		if (ws.has_screen === false) {
			render_no_screen();
			return;
		}
		frappe.call({ method: "paris_erp.role_screens.my_workspace", callback: (r) => render(r.message || {}) });
	}
	page.set_primary_action("تحديث", load);
	load();
};
