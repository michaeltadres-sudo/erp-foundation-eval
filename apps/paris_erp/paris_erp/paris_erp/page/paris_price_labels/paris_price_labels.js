/* D-146: A NEW LABEL WHEN A PRICE CHANGES («ملصقات السعر الجديد», /desk/paris-price-labels). Arabic, right to left, made for a phone.
 * Server: paris_erp.price_labels (F3's gate: who may print, his own branches only; never a buying price). Read only. */
frappe.pages["paris-price-labels"].on_page_load = function (wrapper) {
	"use strict";
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "ملصقات السعر الجديد", single_column: true });
	const branch = page.add_field({ fieldname: "branch", label: "الفرع", fieldtype: "Select", options: [], change: () => load() });
	const since = page.add_field({ fieldname: "since", label: "الأسعار اللي اتغيرت من يوم", fieldtype: "Date",
		default: frappe.datetime.add_days(frappe.datetime.get_today(), -7), change: () => load() });
	const size = page.add_field({ fieldname: "size", label: "مقاس الملصق", fieldtype: "Select", options: ["40x25", "40x30", "38x25", "50x30"], default: "40x30" });
	const $body = $('<div dir="rtl" style="text-align:right;max-width:760px;margin:auto"></div>').appendTo(page.main);
	page.set_primary_action("اطبع الملصقات", () => {
		if (!branch.get_value()) return;
		const q = "branch=" + encodeURIComponent(branch.get_value()) + "&since=" + encodeURIComponent(since.get_value() || "") +
			"&size=" + encodeURIComponent(size.get_value() || "40x30");
		window.open("/api/method/paris_erp.price_labels.print_price_change?" + q, "_blank");
	});

	async function load() {
		if (!branch.get_value()) return;
		$body.html(`<div class="text-muted">${esc("جاري التحميل...")}</div>`);
		const args = { branch: branch.get_value(), since: since.get_value() || "" };
		let r;
		try {
			r = await frappe.xcall("paris_erp.price_labels.price_change_rows", args, "GET");
		} catch (e) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("مش متاح ليك، أو التاريخ مش صح (لحد 90 يوم ومش بعد النهارده).")}</div>`);
			return;
		}
		if (!r.items.length) {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("مفيش صنف سعره اتغير في الأيام دي وموجود في الفرع.")}</div>`);
			return;
		}
		const rows = r.items.map((i) => `<tr><td>${esc(i.item_name)}<div class="text-muted small">${esc([i.color, i.size].filter(Boolean).join(" / "))}</div></td>
<td>${esc(format_number(i.price, null, 2))}</td><td>${esc(i.pieces)}</td></tr>`).join("");
		const miss = r.no_barcode.length ? `<div class="text-muted small">${esc("أصناف من غير باركود مش هتتطبع: " + r.no_barcode.join("، "))}</div>` : "";
		$body.get(0).innerHTML = `<div class="frappe-card" style="padding:10px;margin-bottom:12px">${esc("عدد الملصقات:")} <b>${esc(r.labels)}</b></div>
<table class="table table-condensed"><thead><tr><th>${esc("الصنف")}</th><th>${esc("السعر الجديد")}</th><th>${esc("القطع")}</th></tr></thead><tbody>${rows}</tbody></table>${miss}`;
	}

	frappe.xcall("paris_erp.price_labels.branches", {}, "GET").then((list) => {
		branch.df.options = list || [];
		branch.refresh();
		if (list && list.length) {
			branch.set_value(list[0]);
		} else {
			$body.html(`<div class="text-muted" style="padding:20px">${esc("مفيش فرع متاح ليك.")}</div>`);
		}
	}, () => $body.html(`<div class="text-muted" style="padding:20px">${esc("مش متاح ليك.")}</div>`));
};
