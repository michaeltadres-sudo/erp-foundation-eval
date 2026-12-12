#!/usr/bin/env python3
"""B4 (D-105 / D-106): the WITNESS, the split-brain guard. Runs on a third, small host in a third place (production) or as a container of the test stack.
Study / design / test build only (D-106).

  python3 -I paris_witness.py <state_dir> [port] [logic_path]

<state_dir> (mode 0700) holds `secret` (the owner's switch-over code secret, base32, mode 0600, enrolled with `scripts/paris_replica.sh witness-enrol`; never printed,
never logged) and `state.json` (primary, epoch, lease, used code steps; written atomically, so a restart keeps the epoch). The rules are in
apps/paris_erp/paris_erp/replica_logic.py (class Witness, unit-tested); this file is only the network shell: one line in, one line out, 2 s per connection.
Every answer except RENEW is logged (time, command word, node, answer); a code is never logged.
"""
import importlib.util
import json
import os
import socketserver
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def load_logic(path=None):
    path = path or os.path.join(HERE, "..", "apps", "paris_erp", "paris_erp", "replica_logic.py")
    spec = importlib.util.spec_from_file_location("paris_replica_logic", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    state_dir = sys.argv[1]
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 7070
    R = load_logic(sys.argv[3] if len(sys.argv) > 3 else None)
    sp, stp = os.path.join(state_dir, "secret"), os.path.join(state_dir, "state.json")
    if oct(os.stat(sp).st_mode & 0o077) != "0o0":
        sys.exit("witness: the secret file must be mode 0600")
    with open(sp) as fh:
        secret = fh.read().strip()
    state = None
    if os.path.exists(stp):
        with open(stp) as fh:
            state = json.load(fh)
    w = R.Witness(secret, lease_s=int(os.environ.get("PARIS_LEASE_S", R.LEASE_S)), state=state)
    lock = threading.Lock()

    def save():
        tmp = stp + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(w.dumps())
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, stp)

    class H(socketserver.StreamRequestHandler):
        timeout = 2

        def handle(self):
            try:
                line = self.rfile.readline(200).decode("ascii", "replace")
            except Exception:  # noqa: BLE001
                return
            with lock:
                before = w.dumps()
                ans = w.handle(line, time.time())
                if w.dumps() != before:
                    save()
            words = line.split()
            if words and words[0].upper() != "RENEW":
                shown = " ".join(words[:2]) + (" FENCED" if "FENCED" in words[2:] else "")
                print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {shown} -> {ans}", flush=True)
            self.wfile.write((ans + "\n").encode())

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", port), H) as srv:          # nosec: the witness listens on its private network only (firewall: the two DB hosts)
        print(f"witness listening on {port}, state {w.state.get('primary') or '-'} epoch {w.state.get('epoch')}", flush=True)
        srv.serve_forever()


if __name__ == "__main__":
    main()
