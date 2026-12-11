frappe.query_reports["PARIS Season Sell-Through"] = {
    filters: [
        {fieldname: "season", label: __("Season"), fieldtype: "Link", options: "PARIS Season"},
        {fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group"},
    ],
};
