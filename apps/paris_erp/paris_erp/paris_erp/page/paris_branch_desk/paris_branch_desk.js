/* D-145 item 2: ONE BRANCH-MANAGER SCREEN, desk page /desk/paris-branch-desk («شغل الفرع»). Arabic, right to left, made for a phone.
 * Server: paris_erp.branch_desk.overview (read only, his branches). Every action is the document's own method with its own rules:
 * paris_erp.api.pos.decide_return_approval, paris_erp.api.pos.approve_cash_move, paris_erp.stock_transfer.confirm_receipt, and the
 * stocktake's own page (/stocktake). A refusal is the server's, shown as it comes. */
frappe.pages["paris-branch-desk"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const fmt = (v) => esc(format_number(Number(v || 0), null, 0));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "شغل الفرع", single_column: true });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	page.add_inner_button("تحديث", () => load());

	const card = (title, rows, empty) =>
		`<div class="frappe-card" style="padding:12px;margin:10px 0"><h4 style="margin:0 0 8px">${esc(title)} <span class="text-muted">(${rows.length})</span></h4>${
			rows.length ? rows.join("") : `<div class="text-muted">${esc(empty)}</div>`
		}</div>`;
	const line = (main, sub, buttons) =>
		`<div style="display:flex;gap:8px;align-items:center;justify-content:space-between;border-top:1px solid var(--border-color);padding:8px 0">` +
		`<div><b>${main}</b><div class="text-muted small">${sub}</div></div><div style="display:flex;gap:6px;flex-wrap:wrap">${buttons}</div></div>`;
	const btn = (act, name, label, kind) =>
		`<button class="btn btn-sm ${kind === "primary" ? "btn-primary" : "btn-default"}" data-act="${esc(act)}" data-name="${esc(name)}">${esc(label)}</button>`;

	async function call(method, args) {
		try {
			const r = await frappe.call({ method, args, freeze: true });
			return r.message;
		} catch (e) {
			return null;           // the server's own message is shown by frappe.call
		}
	}

	async function load() {
		const d = await frappe.xcall("paris_erp.branch_desk.overview", {}, "GET").catch(() => null);
		if (!d) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("الشاشة دي لمدير الفرع بس.")}</div>`);
			return;
		}
		const ret = (d.returns || []).map((r) =>
			line(`مرتجع ${fmt(r.qty)} قطعة بـ ${fmt(r.amount)} من فاتورة ${esc(r.original_invoice || "")}`,
				`${esc(r.receiving_branch)} — ${esc(r.reason || "")} — طلبه ${esc(r.requested_by)}${r.cross_branch ? " — فاتورة من فرع تاني" : ""}`,
				btn("ret-ok", r.name, "موافقة", "primary") + btn("ret-no", r.name, "رفض")));
		const mov = (d.cash_moves || []).map((m) =>
			line(`${m.direction === "Out" ? "صرف" : "إيداع"} ${fmt(m.amount)} من الدرج`,
				`${esc(m.branch)} — ${esc(m.reason || "")} ${esc(m.note || "")} — ${esc(m.user)}${m.mine ? " — ده طلبك، مدير تاني يوافق عليه" : ""}`,
				m.mine ? "" : btn("mov-ok", m.name, "موافقة", "primary") + btn("mov-no", m.name, "رفض")));
		const stk = (d.stocktakes || []).map((s) =>
			line(`جرد ${esc(s.branch)} — ${esc(s.status_ar || s.status)}`, `${esc(s.posting_date)} — فتحه ${esc(s.opened_by || "")}`,
				`<a class="btn btn-sm btn-default" href="/stocktake">${esc("افتح الجرد")}</a>`));
		const trf = (d.transfers || []).map((t) =>
			line(`تحويل ${fmt(t.qty)} قطعة من ${esc(t.from_branch)}`, `${esc(t.to_branch)} — ${esc(t.posting_date)} — ${fmt(t.lines)} صنف`,
				btn("trf-ok", t.name, "وصل كامل", "primary") + `<a class="btn btn-sm btn-default" href="/desk/stock-entry/${encodeURIComponent(t.name)}">${esc("فيه فرق؟ افتحه")}</a>`));
		const html =
			card("مرتجعات مستنية موافقتك", ret, "مفيش مرتجعات مستنية") +
			card("صرف وإيداع من الدرج مستني موافقتك", mov, "مفيش طلبات صرف") +
			card("الجرد المفتوح", stk, "مفيش جرد مفتوح") +
			card("تحويلات وصلت فرعك ومستنية تأكيد الاستلام", trf, "مفيش تحويلات مستنية");
		$body.get(0).innerHTML = html;
	}

	$body.on("click", "button[data-act]", async (e) => {
		const act = e.currentTarget.dataset.act,
			name = e.currentTarget.dataset.name;
		let r = null;
		if (act === "ret-ok") r = await call("paris_erp.api.pos.decide_return_approval", { approval: name, approve: 1 });
		else if (act === "ret-no") {
			const note = await new Promise((res) => frappe.prompt({ fieldname: "note", fieldtype: "Small Text", label: "سبب الرفض", reqd: 1 }, (v) => res(v.note), "رفض المرتجع"));
			r = await call("paris_erp.api.pos.decide_return_approval", { approval: name, approve: 0, note });
		} else if (act === "mov-ok") r = await call("paris_erp.api.pos.approve_cash_move", { cash_move: name, approve: 1 });
		else if (act === "mov-no") r = await call("paris_erp.api.pos.approve_cash_move", { cash_move: name, approve: 0 });
		else if (act === "trf-ok") r = await call("paris_erp.stock_transfer.confirm_receipt", { stock_entry: name, note: "وصل كامل (شاشة مدير الفرع)" });
		if (r) frappe.show_alert({ message: "تم", indicator: "green" });
		load();
	});
	load();
};
