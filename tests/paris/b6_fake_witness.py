"""B6 / RB4 F3 runtime test helper (TEST STACK ONLY, started by scripts/paris_replica.sh fake-witness): an on-path attacker posing as the witness. It reads each
request and answers a forged "yes, you keep your lease": for a signed (V1) request the answer has the right format, the request's own nonce and epoch and a made-up
signature; for a plain (old protocol) request the old "OK <epoch> <lease>". A watchdog must ignore all of them. It knows no key. It prints one line per answer."""
import secrets
import socketserver
import sys


class H(socketserver.StreamRequestHandler):
    timeout = 2

    def handle(self):
        w = self.rfile.readline(500).decode("ascii", "replace").split()
        if len(w) >= 7 and w[0] == "V1":
            ep = w[-2] if w[4] == "RENEW" else "1"
            a = f"A1 {w[3]} OK {ep} 30 {secrets.token_hex(32)}"
        else:
            a = f"OK {w[2] if len(w) > 2 else '1'} 30"
        print("forged answer", flush=True)
        self.wfile.write((a + "\n").encode())


socketserver.ThreadingTCPServer.allow_reuse_address = True
with socketserver.ThreadingTCPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 7070), H) as srv:
    srv.serve_forever()
