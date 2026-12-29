/* D-145 item 3: GOODS RECEIVING AT THE BRANCH, QUANTITIES ONLY, desk page /desk/paris-goods-receiving («استلام بضاعة»). Arabic, right to
 * left, made for a phone. Server: paris_erp.goods_receiving.pending (the orders coming to his branch, pieces only) and
 * paris_erp.goods_receiving.count (what he counted: a draft receipt the owner or the accountant submits). No money figure is ever shown. */
frappe.pages["paris-goods-receiving"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const n = (v) => esc(format_number(Number(v || 0), null, 0));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "استلام بضاعة", single_column: true });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	page.add_inner_button("تحديث", () => load());

	async function load() {
		const d = await frappe.xcall("paris_erp.goods_receiving.pending", {}, "GET").catch(() => null);
		if (!d) {
			$body.get(0).innerHTML = `<div class="text-muted" style="padding:20px">${esc("الشاشة دي لأمين مخزن الفرع أو مديره بس.")}</div>`;
			return;
		}
		const orders = d.orders || [];
		$body.get(0).innerHTML = orders.length
			? orders
					.map(
						(o) => `<div class="frappe-card" style="padding:12px;margin:10px 0" data-po="${esc(o.purchase_order)}">
<h4 style="margin:0 0 4px">${esc(o.supplier || "")} <span class="text-muted small">${esc(o.purchase_order)} — ${esc(o.expected)}</span></h4>
${o.waiting_draft ? `<div class="text-muted">${esc("عدّك اتسجل ومستني المالك أو المحاسب يأكده.")}</div>` : ""}
<table class="table table-sm"><tr><th>الصنف</th><th>المطلوب</th><th>اللي وصل قبل كده</th><th>عدّيت كام؟</th></tr>${o.lines
							.map(
								(l) =>
									`<tr><td>${esc(l.item_name || l.item_code)}<div class="text-muted small">${esc(l.item_code)}</div></td><td>${n(l.due)} ${esc(l.uom || "")}</td><td>${n(
										l.received
									)}</td><td><input class="form-control input-sm" inputmode="numeric" data-row="${esc(l.row)}" value="" placeholder="${esc("اكتب العدد")}" ${o.waiting_draft ? "disabled" : ""}></td></tr>`
							)
							.join("")}</table>
<input class="form-control input-sm" placeholder="ملاحظة (اختياري)" data-note="1" ${o.waiting_draft ? "disabled" : ""}>
<div style="margin-top:8px"><button class="btn btn-primary btn-sm" data-count="${esc(o.purchase_order)}" ${o.waiting_draft ? "disabled" : ""}>${esc("سجّل اللي وصل")}</button></div></div>`
					)
					.join("")
			: `<div class="text-muted" style="padding:20px">${esc("مفيش بضاعة جاية لفرعك دلوقتي.")}</div>`;
	}

	function readCount(v) {
		const t = String(v == null ? "" : v)
			.trim()
			.replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
			.replace(/[\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
			.replace(/[\u066b٫,]/g, ".");
		return /^\d+(\.\d+)?$/.test(t) ? Number(t) : null;
	}

	$body.on("click", "button[data-count]", async (e) => {
		const box = e.currentTarget.closest("[data-po]");
		// a blind count: every box empty until he types what he counted; Arabic digits read as numbers; a box left empty or unreadable is refused,
		// never sent as 0 (that would record a false shortage)
		const lines = [];
		for (const i of box.querySelectorAll("input[data-row]")) {
			const q = readCount(i.value);
			if (q === null) {
				frappe.msgprint(esc("اكتب العدد اللي وصل في كل سطر، ولو موصلش حاجة اكتب 0."), "استلام بضاعة");
				i.focus();
				return;
			}
			lines.push({ row: i.dataset.row, qty: q });
		}
		const note = (box.querySelector("input[data-note]") || {}).value || "";
		try {
			const r = await frappe.call({ method: "paris_erp.goods_receiving.count", args: { purchase_order: e.currentTarget.dataset.count, lines: JSON.stringify(lines), note }, freeze: true });
			const diffs = (r.message && r.message.differences) || [];
			frappe.msgprint(
				diffs.length
					? esc("اتسجل. فيه فرق: ") + diffs.map((x) => `${esc(x.item_name || x.item_code)}: ${esc("المطلوب")} ${n(x.due)}، ${esc("وصل")} ${n(x.counted)}`).join("<br>")
					: esc("اتسجل، ووصل زي المطلوب بالظبط."),
				"استلام بضاعة"
			);
		} catch (x) {
			/* the server's own message is shown by frappe.call */
		}
		load();
	});
	load();
};
