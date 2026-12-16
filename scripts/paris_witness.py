#!/usr/bin/env python3
"""B4 (D-105 / D-106) + B6 (RB4 F3): the WITNESS, the split-brain guard. Runs on a third, small host in a third place (production) or as a container of the test stack.
Study / design / test build only (D-106).

  python3 -I paris_witness.py [serve] <state_dir> [port] [logic_path]                the witness
  python3 -I paris_witness.py client <host> <port> <name> <keyfile> [logic_path]     one signed command (read from stdin) -> the VERIFIED answer
  python3 -I paris_witness.py probe <state_dir> <port> <case> [logic_path]           test stack only: attack probes (code on stdin), see paris_replica.sh

<state_dir> (mode 0700) holds `secret` (the owner's switch-over code secret, base32), `nodes/<node>.key` (one key per database host, enrolled with
`scripts/paris_replica.sh witness-key`), `operators/<name>.key` (the switch-over tool's key) - every file mode 0600, never printed, never logged - and `state.json`
(primary, epoch, used code steps, failed tries, lock, recent message ids; written atomically, so a restart keeps the epoch and the lock). The rules are in
apps/paris_erp/paris_erp/replica_logic.py (class Witness, unit-tested); this file is only the network shell: one line in, one line out, 2 s per connection.
Every message must be signed (HMAC-SHA256, replica_logic.client_line) with the key of an ENROLLED sender; every answer is signed for that one message. Nothing
secret travels: no key, no code (only a proof of it bound to the message). The log has every command except RENEW (time, sender, command, node, answer), the
ALERT lines (promotion locked after wrong codes) and a count of refused unauthenticated messages; never a code, a proof or a key.
"""
import importlib.util
import json
import os
import secrets
import socket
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


def read_private(path):
    if oct(os.stat(path).st_mode & 0o077) != "0o0":
        sys.exit(f"witness: {os.path.basename(path)} must be mode 0600")
    with open(path) as fh:
        return fh.read().strip()


def load_keys(d):
    out = {}
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.endswith(".key"):
                out[f[:-4]] = read_private(os.path.join(d, f))
    return out


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def serve(state_dir, port, R):
    secret = read_private(os.path.join(state_dir, "secret"))
    nodes, ops = load_keys(os.path.join(state_dir, "nodes")), load_keys(os.path.join(state_dir, "operators"))
    stp = os.path.join(state_dir, "state.json")
    state = None
    if os.path.exists(stp):
        with open(stp) as fh:
            state = json.load(fh)
    w = R.Witness(secret, nodes=nodes, operators=ops, lease_s=int(os.environ.get("PARIS_LEASE_S", R.LEASE_S)), state=state, now=time.monotonic(),
                  lock_s=int(os.environ.get("PARIS_WITNESS_LOCK_S", R.WITNESS_LOCK_S)))
    lock = threading.Lock()
    refused = {"n": 0, "at": 0.0}

    def save():
        tmp = stp + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(w.dumps())
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, stp)

    class H(socketserver.StreamRequestHandler):
        timeout = 2

        def handle(self):
            try:
                line = self.rfile.readline(500).decode("ascii", "replace")
            except Exception:  # noqa: BLE001
                return
            with lock:
                before = w.dumps()
                ans = w.handle(line, time.monotonic(), time.time())
                if w.dumps() != before:
                    save()
                new_events, w.events = w.events, []
            for e in new_events:
                if e.startswith("ALERT"):
                    print(f"{stamp()} {e}", flush=True)
                else:
                    refused["n"] += 1
            if refused["n"] and time.time() - refused["at"] > 10:
                print(f"{stamp()} refused {refused['n']} unauthenticated message(s) (unknown sender, wrong signature or unsigned)", flush=True)
                refused.update(n=0, at=time.time())
            p = line.split()
            if len(p) >= 6 and p[0] == "V1" and p[4].upper() != "RENEW":
                aw = ans.split()
                shown = " ".join(aw[2:-1]) if aw[:1] == ["A1"] else ans
                node = p[5] if len(p) > 6 and p[4].upper() in ("INIT", "PROMOTE") else ""
                print(f"{stamp()} {p[1]} {p[4].upper()} {node}{' FENCED' if 'FENCED' in p[5:-1] else ''} -> {shown}", flush=True)
            self.wfile.write((ans + "\n").encode())

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", port), H) as srv:          # nosec: the witness listens on its private network only (firewall: the two DB hosts)
        print(f"{stamp()} witness listening on {port}, state {w.state.get('primary') or '-'} epoch {w.state.get('epoch')}, enrolled nodes {sorted(nodes)}, "
              f"operators {sorted(ops)}", flush=True)
        srv.serve_forever()


def send(host, port, line, timeout=5):
    with socket.create_connection((host, int(port)), timeout) as s:
        s.settimeout(timeout)
        s.sendall((line + "\n").encode())
        return s.makefile().readline().strip()


def signed(R, host, port, name, key, words, code=None):
    """-> (verified answer or None, raw answer)."""
    nonce = secrets.token_hex(16)
    raw = send(host, port, R.client_line(name, key, time.time(), nonce, words, code=code))
    return R.check_answer(key, nonce, raw), raw


def client(host, port, name, keyfile, R):
    words = sys.stdin.readline().split()
    code = None
    if words and words[0].upper() == "PROMOTE" and len(words) >= 3:
        code, words = words[2], words[:2] + words[3:]
    ans, raw = signed(R, host, port, name, read_private(keyfile), words, code=code)
    print(ans if ans is not None else ("ERR the witness's answer is not signed for this request" if raw else "ERR no answer"))


def probe(state_dir, port, case, R):
    """TEST STACK ONLY (the runtime test asks the CI agent): attack messages against the running witness; prints one 'PROBE <case> <answer>' line each."""
    code = sys.stdin.readline().strip()
    nodes, ops = load_keys(os.path.join(state_dir, "nodes")), load_keys(os.path.join(state_dir, "operators"))
    op, opk = sorted(ops.items())[0]
    st = (signed(R, "127.0.0.1", port, op, opk, ["STATUS"])[0] or "").split()
    prim, ep = (st[1], st[2]) if len(st) >= 3 else ("-", "0")
    other = next((n for n in sorted(nodes) if n != prim), "-")
    fake = secrets.token_hex(32)

    def show(c, res):
        ans, raw = res if isinstance(res, tuple) else (None, res)
        print(f"PROBE {c} {ans if ans is not None else (raw if raw.startswith(('ERR', 'DENY', 'OK')) else 'UNVERIFIED')}", flush=True)

    if case == "attacks":
        show("plain-renew", send("127.0.0.1", port, f"RENEW {prim} {ep}"))
        show("plain-promote", send("127.0.0.1", port, f"PROMOTE {other} {code} FENCED"))
        show("forged-renew", signed(R, "127.0.0.1", port, prim, fake, ["RENEW", prim, ep]))
        show("forged-promote", signed(R, "127.0.0.1", port, op, fake, ["PROMOTE", other, "FENCED"], code=code))
        nonce = secrets.token_hex(16)
        w = R.client_line(op, opk, time.time(), nonce, ["PROMOTE", other], code=code).split()
        show("tampered-promote", send("127.0.0.1", port, " ".join(w[:-1] + ["FENCED", w[-1]])))
        show("unknown-sender", signed(R, "127.0.0.1", port, "db9", fake, ["RENEW", "db9", "1"]))
        nonce = secrets.token_hex(16)
        line = R.client_line(op, opk, time.time(), nonce, ["STATUS"])
        send("127.0.0.1", port, line)
        raw = send("127.0.0.1", port, line)
        show("replay", (R.check_answer(opk, nonce, raw), raw))
        show("cross-renew", signed(R, "127.0.0.1", port, other, nodes.get(other, fake), ["RENEW", prim, ep]))
        show("node-promote", signed(R, "127.0.0.1", port, other, nodes.get(other, fake), ["PROMOTE", other, "FENCED"], code=code))
        show("unknown-node", signed(R, "127.0.0.1", port, op, opk, ["PROMOTE", "db9", "FENCED"], code=code))
        show("signed-renew", signed(R, "127.0.0.1", port, prim, nodes.get(prim, fake), ["RENEW", prim, ep]))
    elif case == "lock":
        secret = read_private(os.path.join(state_dir, "secret"))
        good = {R.totp(secret, time.time() + k * 30) for k in (-1, 0, 1)}
        wrong, i = [], 1
        while len(wrong) < 5:
            c = "%06d" % ((int(code) + i * 7919) % 1000000)
            i += 1
            if c not in good:
                wrong.append(c)
        for c in wrong:          # promotion to the standby WITHOUT FENCED: even a right code would only be refused for the running lease
            show("wrong-code", signed(R, "127.0.0.1", port, op, opk, ["PROMOTE", other], code=c))
        show("right-code", signed(R, "127.0.0.1", port, op, opk, ["PROMOTE", other], code=code))
    elif case == "unlocked":
        show("right-code", signed(R, "127.0.0.1", port, op, opk, ["PROMOTE", prim], code=code))          # the current primary: judged, then "already the primary"
    else:
        sys.exit("unknown probe")


def main():
    a = sys.argv[1:]
    mode = a.pop(0) if a and a[0] in ("serve", "client", "probe") else "serve"
    if mode == "serve":
        serve(a[0], int(a[1]) if len(a) > 1 else 7070, load_logic(a[2] if len(a) > 2 else None))
    elif mode == "client":
        client(a[0], int(a[1]), a[2], a[3], load_logic(a[4] if len(a) > 4 else None))
    else:
        probe(a[0], int(a[1]), a[2], load_logic(a[3] if len(a) > 3 else None))


if __name__ == "__main__":
    main()
