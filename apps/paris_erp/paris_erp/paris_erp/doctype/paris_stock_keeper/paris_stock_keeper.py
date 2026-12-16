"""PARIS Stock Keeper (D-075): one user, one branch warehouse. The user holds the PARIS Stock Keeper role and nothing else (paris_erp.roles)."""
import frappe
from frappe import _
from frappe.model.document import Document

from paris_erp.stock_keeper_logic import KEEPER_ROLE, keeper_forbidden_roles


class PARISStockKeeper(Document):
    def validate(self):
        roles = set(frappe.get_roles(self.user))
        if KEEPER_ROLE not in roles:
            frappe.throw(_("[BAD_PAYLOAD] {0} does not hold the {1} role.").format(self.user, KEEPER_ROLE))
        if keeper_forbidden_roles(roles):
            frappe.throw(_("[ROLE_COMBINATION] {0} holds other roles; a stock keeper holds none.").format(self.user), frappe.ValidationError)
        if frappe.db.get_value("Warehouse", self.warehouse, "is_group"):
            frappe.throw(_("[BAD_PAYLOAD] A stock keeper is linked to one branch warehouse, not a group."))
        from paris_erp import branch

        branch.clear_cache()
