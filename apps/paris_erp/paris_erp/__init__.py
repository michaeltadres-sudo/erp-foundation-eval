"""PARIS ERP: custom Frappe app for the PARIS clothing stores (TEST data only in this repository)."""

__version__ = "0.1.0"


try:  # D-051 RA-5: the enqueue wrapper that leaves the owner's step-up proof for his own jobs (fail-safe: a fault here never stops the app from loading)
    from paris_erp import jobproof as _jobproof

    _jobproof.install()
except Exception:  # noqa: BLE001
    pass
