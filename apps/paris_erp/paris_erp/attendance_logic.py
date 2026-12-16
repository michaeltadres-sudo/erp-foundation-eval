"""F32 (D-086) staff attendance from the phone: the pure rules (no Frappe; tests/paris/test_attendance_logic.py). The Frappe side is attendance.py.

- Branch check (the owner's choice per branch): "IP Range" (the branch's Wi-Fi / fixed internet address), "GPS Radius" (one phone reading within
  a radius of the branch) or both. One reading at the moment of check-in / out; nothing is tracked in between. verify() returns only pass / fail,
  the method and the distance in whole metres: never the coordinates or the address (location is personal data).
- The client address is the LAST X-Forwarded-For hop (the one our own proxy adds); the first one is whatever the phone sends.
- Shift per branch (start, end, grace minutes, weekly days off; a shift may end after midnight). A day's late / early leave / overtime / worked
  minutes; the month's scheduled days; the monthly sheet row; the attendance rate F33 ranks branches by."""
import ipaddress
import math
from datetime import date, datetime, time, timedelta

METHODS = ("IP Range", "GPS Radius", "IP Range and GPS")
RADIUS_MIN, RADIUS_MAX = 20, 1000           # metres
ACC_DEFAULT, ACC_MIN, ACC_MAX = 100, 10, 500
GRACE_DEFAULT, GRACE_MAX = 10, 120
MAX_RANGES = 10
MIN_PREFIX = {4: 16, 6: 48}                 # no range wider than a /16 (IPv4) or a /48 (IPv6)
OPEN_HOURS = 20                             # a check-out closes a check-in of the last 20 hours (a shift over midnight)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
EARTH_M = 6371008.8


class Refused(ValueError):
    def __init__(self, code, msg=""):
        super().__init__(f"[{code}] {msg}".strip())
        self.code = code
        self.msg = msg


# ---------------------------------------------------------------- IP / Wi-Fi
def parse_ranges(text):
    parts = [p.strip() for p in str(text or "").replace("\n", ",").replace(";", ",").replace(" ", ",").split(",") if p.strip()]
    if not parts:
        raise Refused("BAD_PAYLOAD", "give the branch's internet address or range")
    if len(parts) > MAX_RANGES:
        raise Refused("BAD_PAYLOAD", f"at most {MAX_RANGES} address ranges")
    out = []
    for p in parts:
        try:
            net = ipaddress.ip_network(p, strict=False)
        except ValueError:
            raise Refused("BAD_PAYLOAD", f"not an internet address or range: {p[:40]}") from None
        if net.prefixlen < MIN_PREFIX[net.version]:
            raise Refused("BAD_PAYLOAD", f"the range {p[:40]} is too wide (it would cover other places)")
        out.append(str(net))
    return out


def _ip(value):
    try:
        return ipaddress.ip_address(str(value).strip())
    except ValueError:
        return None


def ip_in(ip, ranges):
    a = _ip(ip) if ip else None
    if a is None:
        return False
    for r in ranges or ():
        try:
            if a in ipaddress.ip_network(r, strict=False):
                return True
        except (ValueError, TypeError):
            continue
    return False


def client_ip(xff, remote_addr):
    """The address of the phone as our own proxy saw it: the LAST X-Forwarded-For hop (a proxy appends the real peer; the first hops are
    whatever the client sent), else the direct peer."""
    hops = [h.strip() for h in str(xff or "").split(",") if h.strip()]
    if hops and _ip(hops[-1]) is not None:
        return str(_ip(hops[-1]))
    return str(_ip(remote_addr)) if remote_addr and _ip(remote_addr) is not None else None


# ---------------------------------------------------------------- GPS
def _num(v):
    if v is None or isinstance(v, bool) or isinstance(v, (list, tuple, dict)):
        raise TypeError
    f = float(v)
    if math.isnan(f) or math.isinf(f):
        raise ValueError
    return f


def coords(lat, lon, acc, max_accuracy=ACC_DEFAULT):
    if lat in (None, "") or lon in (None, ""):
        raise Refused("NO_LOCATION", "the phone sent no location (allow location for this page and try again)")
    try:
        la, lo = _num(lat), _num(lon)
    except (TypeError, ValueError):
        raise Refused("BAD_LOCATION", "the location is not valid") from None
    if not (-90 <= la <= 90 and -180 <= lo <= 180) or (la == 0 and lo == 0):
        raise Refused("BAD_LOCATION", "the location is not valid")
    try:
        ac = _num(acc)
    except (TypeError, ValueError):
        raise Refused("LOW_ACCURACY", "the phone did not say how accurate the location is") from None
    if not (0 < ac <= max_accuracy):
        raise Refused("LOW_ACCURACY", f"the location is not accurate enough (within {int(max_accuracy)} m needed); go near a window and try again")
    return la, lo, ac


def distance_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * EARTH_M * math.asin(min(1.0, math.sqrt(h)))))


# ---------------------------------------------------------------- the owner's rule for a branch
def _int(v, lo, hi, what, default=None):
    if v in (None, ""):
        if default is None:
            raise Refused("BAD_PAYLOAD", f"{what} is required")
        return default
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        raise Refused("BAD_PAYLOAD", f"{what} must be a number") from None
    if not lo <= n <= hi:
        raise Refused("BAD_PAYLOAD", f"{what} must be between {lo} and {hi}")
    return n


def check_rule(rule):
    rule = dict(rule or {})
    method = rule.get("method")
    if method not in METHODS:
        raise Refused("BAD_PAYLOAD", "choose the check: IP Range, GPS Radius or IP Range and GPS")
    out = {"method": method, "ip_ranges": [], "latitude": None, "longitude": None, "radius_m": None, "max_accuracy_m": None}
    if "IP" in method:
        out["ip_ranges"] = parse_ranges(rule.get("ip_ranges"))
    if "GPS" in method:
        try:
            la, lo = _num(rule.get("latitude")), _num(rule.get("longitude"))
        except (TypeError, ValueError):
            raise Refused("BAD_PAYLOAD", "the branch location is missing or not valid") from None
        if not (-90 <= la <= 90 and -180 <= lo <= 180) or (la == 0 and lo == 0):
            raise Refused("BAD_PAYLOAD", "the branch location is not valid")
        out.update(latitude=la, longitude=lo, radius_m=_int(rule.get("radius_m"), RADIUS_MIN, RADIUS_MAX, "the radius (metres)"),
                   max_accuracy_m=_int(rule.get("max_accuracy_m"), ACC_MIN, ACC_MAX, "the needed accuracy (metres)", ACC_DEFAULT))
    return out


def verify(rule, ip, lat, lon, acc):
    """One check at check-in / out: {"ok", "method", "distance_m", "code"} and nothing else (no coordinates, no address)."""
    method = (rule or {}).get("method")
    if method not in METHODS:
        return {"ok": False, "method": None, "distance_m": None, "code": "NOT_SET_UP"}
    res = {"ok": False, "method": method, "distance_m": None, "code": None}
    if "IP" in method:
        ranges = rule.get("ip_ranges") or []
        if isinstance(ranges, str):
            try:
                ranges = parse_ranges(ranges)
            except Refused:
                ranges = []
        if not ip_in(ip, ranges):
            res["code"] = "OUTSIDE_NETWORK"
            return res
    if "GPS" in method:
        try:
            la, lo, _ac = coords(lat, lon, acc, rule.get("max_accuracy_m") or ACC_DEFAULT)
        except Refused as e:
            res["code"] = e.code
            return res
        try:
            d = distance_m(la, lo, float(rule["latitude"]), float(rule["longitude"]))
        except (TypeError, ValueError, KeyError):
            return {"ok": False, "method": None, "distance_m": None, "code": "NOT_SET_UP"}
        res["distance_m"] = d
        if d > int(rule.get("radius_m") or 0):
            res["code"] = "OUTSIDE"
            return res
    res["ok"] = True
    return res


# ---------------------------------------------------------------- shifts
def parse_time(v):
    if isinstance(v, time):
        return v.replace(microsecond=0)
    if isinstance(v, timedelta):          # MariaDB TIME comes back as a timedelta
        s = int(v.total_seconds()) % 86400
        return time(s // 3600, (s % 3600) // 60, s % 60)
    t = str(v or "").strip()
    parts = t.split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        raise Refused("BAD_PAYLOAD", "a time must be written HH:MM")
    h, m, s = int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) == 3 else 0
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= s <= 59):
        raise Refused("BAD_PAYLOAD", "a time must be written HH:MM")
    return time(h, m, s)


def parse_days(text):
    out = []
    for p in str(text or "").replace(";", ",").split(","):
        p = p.strip()
        if not p:
            continue
        hit = [d for d in DAYS if d.lower() == p.lower() or d[:3].lower() == p.lower()]
        if not hit:
            raise Refused("BAD_PAYLOAD", f"unknown day: {p[:20]}")
        if hit[0] not in out:
            out.append(hit[0])
    return out


def check_shift(start, end, grace, weekly_off):
    a, b = parse_time(start), parse_time(end)
    if a == b:
        raise Refused("BAD_PAYLOAD", "the shift start and end must differ")
    off = parse_days(weekly_off)
    if len(off) >= 7:
        raise Refused("BAD_PAYLOAD", "a branch needs at least one working day")
    return {"shift_start": a.strftime("%H:%M:%S"), "shift_end": b.strftime("%H:%M:%S"),
            "grace_minutes": _int(grace, 0, GRACE_MAX, "the grace minutes", GRACE_DEFAULT), "weekly_off": ", ".join(off)}


def shift_window(day, start, end):
    a, b = parse_time(start), parse_time(end)
    s = datetime.combine(day, a)
    e = datetime.combine(day, b)
    if e <= s:
        e += timedelta(days=1)
    return s, e


def _minutes(delta):
    return max(0, int(delta.total_seconds() // 60))


def day_figures(day, shift, check_in, check_out):
    out = {"late_minutes": 0, "early_leave_minutes": 0, "overtime_minutes": 0, "worked_minutes": 0, "complete": 1 if check_out else 0}
    if check_in and check_out:
        out["worked_minutes"] = _minutes(check_out - check_in)
    if not shift or not shift.get("shift_start") or not shift.get("shift_end") or not check_in:
        return out
    s, e = shift_window(day, shift["shift_start"], shift["shift_end"])
    late = _minutes(check_in - s)
    out["late_minutes"] = late if late > int(shift.get("grace_minutes") or 0) else 0
    if check_out:
        out["early_leave_minutes"] = _minutes(e - check_out)
        out["overtime_minutes"] = _minutes(check_out - e)
    return out


# ---------------------------------------------------------------- the month
def month_range(month):
    m = str(month or "").strip()
    parts = m.split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise Refused("BAD_PAYLOAD", "the month is written YYYY-MM")
    y, mo = int(parts[0]), int(parts[1])
    if not (2000 <= y <= 2100 and 1 <= mo <= 12):
        raise Refused("BAD_PAYLOAD", "the month is written YYYY-MM")
    first = date(y, mo, 1)
    nxt = date(y + 1, 1, 1) if mo == 12 else date(y, mo + 1, 1)
    return first, nxt - timedelta(days=1)


def scheduled_days(first, last, weekly_off, holidays=(), joined=None, relieved=None, until=None):
    off = set(parse_days(weekly_off)) if isinstance(weekly_off, str) or weekly_off is None else set(weekly_off)
    hol = set(holidays or ())
    a = max(first, joined) if joined else first
    b = last
    for lim in (relieved, until):
        if lim:
            b = min(b, lim)
    out, d = [], a
    while d <= b:
        if DAYS[d.weekday()] not in off and d not in hol:
            out.append(d)
        d += timedelta(days=1)
    return out


def rate(present, scheduled):
    if not scheduled:
        return None
    return round(min(100.0, 100.0 * present / scheduled), 1)


def branch_rate(pairs):
    p = sum(a for a, _b in pairs)
    s = sum(b for _a, b in pairs)
    return rate(p, s)


def sheet_row(scheduled, records, today):
    """scheduled: the employee's scheduled days up to today; records: his days (att_date, minutes, complete, corrected). Today counts as
    scheduled only once he has a record for it (a day still in progress is not an absence)."""
    days = {r["att_date"]: r for r in records}
    sched = [d for d in scheduled if d < today or d in days]
    ss = set(sched)
    absent = [d for d in sched if d not in days]
    present_sched = [d for d in sched if d in days]
    rs = list(days.values())
    return {"scheduled_days": len(sched), "present_days": len(days), "present_scheduled_days": len(present_sched),
            "absent_days": len(absent), "absent_dates": [str(d) for d in absent],
            "late_days": sum(1 for r in rs if int(r.get("late_minutes") or 0) > 0),
            "late_minutes": sum(int(r.get("late_minutes") or 0) for r in rs),
            "early_leave_minutes": sum(int(r.get("early_leave_minutes") or 0) for r in rs),
            "overtime_minutes": sum(int(r.get("overtime_minutes") or 0) for r in rs),
            "worked_minutes": sum(int(r.get("worked_minutes") or 0) for r in rs),
            "off_day_worked": sum(1 for d in days if d not in ss),
            "open_days": sum(1 for d, r in days.items() if not int(r.get("complete") or 0) and d < today),
            "corrected_days": sum(1 for r in rs if int(r.get("corrected") or 0)),
            "rate": rate(len(present_sched), len(sched))}


# ---------------------------------------------------------------- corrections
def correction_window(day, check_in, check_out, now):
    if not check_in:
        raise Refused("BAD_PAYLOAD", "give the check-in time")
    if day > now.date():
        raise Refused("BAD_PAYLOAD", "a future day cannot be corrected")
    if check_in.date() != day:
        raise Refused("BAD_PAYLOAD", "the check-in must be on the corrected day")
    if check_in > now or (check_out and check_out > now):
        raise Refused("BAD_PAYLOAD", "a time in the future cannot be entered")
    if check_out:
        if check_out <= check_in:
            raise Refused("BAD_PAYLOAD", "the check-out must be after the check-in")
        if check_out - check_in >= timedelta(hours=OPEN_HOURS):
            raise Refused("BAD_PAYLOAD", f"a day is at most {OPEN_HOURS} hours")
