"""Index `tabPOS Closing Entry`.`pos_opening_entry` (idempotent; also run by after_install).

paris_erp's before_submit runs `SELECT ... WHERE pos_opening_entry=%s ... FOR UPDATE` on this table to serialise
the closings of one POS session. ERPNext does not index the column, so under InnoDB that locking read scans and
locks every closing row of every branch: a closing in one branch would wait for another branch's transaction."""
from paris_erp.install import ensure_indexes


def execute():
    ensure_indexes()
