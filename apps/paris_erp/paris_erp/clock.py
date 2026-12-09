"""The clock of every PARIS deadline (review E RE-1, D-072).

frappe.utils.now_datetime() / nowdate() follow System Settings.time_zone: a change of that setting moves "now" by hours, so a deadline kept in the site's time
would stretch or shrink with it (an approved four-hour lowering lasting seventeen, a 48 h recovery delay lasting 36). The PARIS deadlines are therefore:

  - real time: epoch seconds (time.time(), UTC) stored next to the shown value (PARIS Emergency Request active_until_ts / expires_at_ts, PARIS Owner Recovery
    not_before_ts) and compared with time.time();
  - dates (a grant or an authority valid until a day, the setup load mode end): the date of the PARIS time zone computed from UTC - Africa/Cairo, or the bench-only
    site config key paris_time_zone - never the System Settings value.

System Settings.time_zone itself is an owner-only setting in enforce (AC-SYSTEM-SETTINGS, access_control.enforced).
"""
import time
from datetime import datetime, timezone

import frappe

DEFAULT_ZONE = "Africa/Cairo"


def zone_name():
    try:
        z = (frappe.conf or {}).get("paris_time_zone")
    except Exception:  # noqa: BLE001
        z = None
    return z or DEFAULT_ZONE


def _zone():
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(zone_name())
    except Exception:  # noqa: BLE001
        return ZoneInfo(DEFAULT_ZONE)


def ts():
    """Now, in epoch seconds (UTC)."""
    return time.time()


def from_ts(t):
    """Epoch seconds -> a naive datetime in the PARIS time zone (the value shown next to a deadline)."""
    return datetime.fromtimestamp(float(t), timezone.utc).astimezone(_zone()).replace(tzinfo=None, microsecond=0)


def to_ts(value):
    """A naive datetime read as PARIS time -> epoch seconds (rows written before RE-1; the migration fills the *_ts fields from it)."""
    from frappe.utils import get_datetime

    d = get_datetime(value)
    if d is None:
        return None
    return d.replace(tzinfo=_zone()).timestamp()


def now():
    """Now, as a naive datetime in the PARIS time zone, from UTC (not from System Settings)."""
    return from_ts(time.time())


def today():
    """Today's date in the PARIS time zone, from UTC (not from System Settings)."""
    return now().date()


def row_ts(row, field):
    """The epoch value of a deadline of a row: its *_ts field, or (a row from before RE-1) the shown value read as PARIS time."""
    v = row.get(f"{field}_ts") if hasattr(row, "get") else None
    if v not in (None, "", 0, 0.0):
        return float(v)
    shown = row.get(field) if hasattr(row, "get") else None
    return to_ts(shown) if shown else None
