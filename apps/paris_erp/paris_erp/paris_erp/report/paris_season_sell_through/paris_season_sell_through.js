// HELP-1: the shared (؟) helper (public/js/paris_help.js) is put on the line below by the server's include, so it travels with this script
// {% include "paris_erp/public/js/paris_help.js" %}
frappe.query_reports["PARIS Season Sell-Through"] = {
    filters: [
        {fieldname: "season", label: __("Season"), fieldtype: "Link", options: "PARIS Season"},
        {fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group"},
    ],
    // HELP-1 (D-133 (2)): the (؟) of this report; its text is help/paris_season_sell_through.json, put into this script by the server's include
    onload(report) {
        if (window.paris_help) window.paris_help.report(report, JSON.parse(`{% include "paris_erp/help/paris_season_sell_through.json" %}`));
    },
};
