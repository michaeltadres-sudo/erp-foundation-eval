#!/usr/bin/env python3
"""B6 part ALERT (R5-03): the OUTSIDE (dead-man) monitor of PARIS ERP. Standard library only. It runs on the STANDBY or the WITNESS host (not on the primary),
every minute from cron, and e-mails the owner when
  - the primary's site does not answer ping,
  - the primary database cannot be reached, or is READ-ONLY (fenced),
  - the witness does not answer (a plain TCP reachability probe),
  - the application's heartbeat (written every minute while the alert e-mails are on) is older than heartbeat_max_minutes.
One mail when a problem starts, one when it is over (state file, mode 0600). The SMTP settings are in a config file that must be mode 0600; the database login
is in a separate MySQL defaults file (never on a command line) and only needs:  GRANT SELECT ON <db>.`tabPARIS Alert Heartbeat` TO '<login>'@'<host>';

  python3 -I paris_alert_monitor.py /etc/paris/alert_monitor.ini              (cron:  * * * * *  paris  python3 -I ... >> /var/log/paris_alert_monitor.log 2>&1)
  python3 -I paris_alert_monitor.py --test-mail /etc/paris/alert_monitor.ini  (sends one test mail)

The logic is apps/paris_erp/paris_erp/alert_logic.py (unit-tested), loaded by path (like scripts/paris_witness.py); set PARIS_ALERT_LOGIC to its path when the
script is copied alone to the host. Config example: docs/PARIS_DATA_PROTECTION.md, section B6.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_logic(path=None):
    path = path or os.environ.get("PARIS_ALERT_LOGIC") or os.path.join(HERE, "..", "apps", "paris_erp", "paris_erp", "alert_logic.py")
    spec = importlib.util.spec_from_file_location("paris_alert_logic", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    sys.exit(load_logic().main(sys.argv[1:]))
