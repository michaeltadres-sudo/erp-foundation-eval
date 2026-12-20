// HELP-1 (D-133 (2)): the (؟) button and the right-to-left help panel of every PARIS desk screen (docs/features/HELP1.md).
// The text comes from the screen's own help file (apps/paris_erp/paris_erp/help/<key>.json), put into the screen's script on the server
// (Frappe's include) and handed to these functions as an object: this file never asks the server for anything and writes text only.
// It is put at the top of every PARIS page, form and report script by Frappe's server-side include (the line
// "// {%" include "paris_erp/public/js/paris_help.js" "%}": the include replaces the directive with this file, the leading // comments this
// file's FIRST line only, so every line of it must stay a comment until the code). No /assets file is needed, and the cashier screen has it in
// its own page script, offline. Several scripts on one desk define it once (the first one wins).
// Never put the include directive text itself in this file (render_include would loop).
// paris_help.panel(help)          open the panel (one at a time; closes with ×, a tap outside it or Escape)
// paris_help.button(help)         a small (؟) button that opens it
// paris_help.page(page, help)     a (؟) next to the title of a desk page (a frappe.ui.Page)
// paris_help.form(frm, help)      the same on a form, plus each field hint as the field's description when it has none
// paris_help.report(report, help) the same on a query report
(function () {
	"use strict";
	if (window.paris_help) return;

	const CSS =
		".paris-help-btn{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:50%;border:0;" +
		"background:#0b3d91;color:#fff;font-size:18px;font-weight:700;margin:0 8px;cursor:pointer;vertical-align:middle;line-height:1;padding:0}" +
		".paris-help-overlay{position:fixed;inset:0;z-index:3000;background:rgba(17,24,39,.45);display:flex;align-items:center;justify-content:center;padding:10px}" +
		".paris-help-box{background:#fff;color:#111;border-radius:14px;max-width:520px;width:100%;max-height:85vh;overflow:auto;padding:14px 16px;" +
		"box-shadow:0 4px 18px rgba(0,0,0,.25);text-align:right;font-size:16px;line-height:1.7}" +
		".paris-help-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px}" +
		".paris-help-head b{font-size:18px}" +
		".paris-help-x{border:0;background:#eef2ff;border-radius:8px;font-size:20px;width:36px;height:36px;cursor:pointer}" +
		".paris-help-box ul{margin:6px 0;padding:0 20px 0 0}" +
		".paris-help-warn{background:#fff4e0;border-radius:8px;padding:8px;margin:8px 0;color:#7a4b00}" +
		".paris-help-box dt{font-weight:700;margin-top:6px}.paris-help-box dd{margin:0 0 4px 0;color:#444}";

	function css() {
		if (document.getElementById("paris-help-css")) return;
		const s = document.createElement("style");
		s.id = "paris-help-css";
		s.textContent = CSS;
		(document.head || document.documentElement).appendChild(s);
	}

	function el(tag, cls, text) {
		const n = document.createElement(tag);
		if (cls) n.className = cls;
		if (text != null) n.textContent = String(text);
		return n;
	}

	function valid(h) {
		return !!(h && typeof h.title === "string" && Array.isArray(h.lines));
	}

	function onKey(e) {
		if (e.key === "Escape") close();
	}

	function close() {
		const o = document.getElementById("paris-help-panel");
		if (o) o.remove();
		document.removeEventListener("keydown", onKey, true);
	}

	function panel(h) {
		if (!valid(h)) return null;
		css();
		close();
		const o = el("div", "paris-help-overlay");
		o.id = "paris-help-panel";
		o.setAttribute("dir", "rtl");
		o.setAttribute("lang", "ar");
		o.setAttribute("role", "dialog");
		o.setAttribute("aria-modal", "true");
		const box = el("div", "paris-help-box");
		const head = el("div", "paris-help-head");
		head.appendChild(el("b", "", h.title));
		const x = el("button", "paris-help-x", "×");
		x.type = "button";
		x.title = "قفل";
		x.addEventListener("click", close);
		head.appendChild(x);
		box.appendChild(head);
		const ul = el("ul");
		h.lines.forEach((line) => ul.appendChild(el("li", "", line)));
		box.appendChild(ul);
		if (h.warning) box.appendChild(el("p", "paris-help-warn", "تنبيه: " + h.warning));
		const fields = Array.isArray(h.fields) ? h.fields : [];
		if (fields.length) {
			const dl = el("dl");
			fields.forEach((f) => {
				dl.appendChild(el("dt", "", f.label));
				dl.appendChild(el("dd", "", f.hint));
			});
			box.appendChild(dl);
		}
		o.appendChild(box);
		o.addEventListener("click", (e) => {
			if (e.target === o) close();
		});
		document.body.appendChild(o);
		document.addEventListener("keydown", onKey, true);
		x.focus();
		return o;
	}

	function button(h) {
		css();
		const b = el("button", "paris-help-btn", "؟");
		b.type = "button";
		b.title = "شرح الشاشة";
		b.setAttribute("aria-label", "شرح الشاشة");
		b.addEventListener("click", (e) => {
			e.preventDefault();
			e.stopPropagation();
			panel(h);
		});
		return b;
	}

	function page(pg, h) {
		if (!pg || !valid(h)) return null;
		const wrap = pg.wrapper && pg.wrapper.jquery ? pg.wrapper[0] : pg.wrapper;
		let area = pg.$title_area && pg.$title_area[0];
		if (!area && wrap && wrap.querySelector) area = wrap.querySelector(".title-area");
		if (!area) return null;
		const old = area.querySelector(".paris-help-btn");
		if (old) old.remove();
		const b = button(h);
		area.appendChild(b);
		return b;
	}

	function form(frm, h) {
		if (!frm || !valid(h)) return null;
		const b = page(frm.page, h);
		(Array.isArray(h.fields) ? h.fields : []).forEach((f) => {
			const c = f && f.fieldname && frm.fields_dict && frm.fields_dict[f.fieldname];
			if (!c || !c.df || c.df.description) return;
			const text = window.frappe && frappe.utils && frappe.utils.escape_html ? frappe.utils.escape_html(f.hint) : "";
			if (text) frm.set_df_property(f.fieldname, "description", text);
		});
		return b;
	}

	function report(rep, h) {
		if (!rep || !valid(h)) return null;
		return page(rep.page, h);
	}

	window.paris_help = { panel, button, page, form, report, close };
})();
