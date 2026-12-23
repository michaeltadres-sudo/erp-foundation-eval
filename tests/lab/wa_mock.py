"""A local stand-in for Meta's WhatsApp Cloud API, for the lab only. Records every request to /data/requests.jsonl; sends nothing anywhere."""
import itertools
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

N = itertools.count(1)


class H(BaseHTTPRequestHandler):
    def _rec(self, body):
        with open("/data/requests.jsonl", "a") as f:
            f.write(json.dumps({"method": self.command, "path": self.path, "authorization": self.headers.get("Authorization", ""),
                                "body": body}) + "\n")

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
        self._rec(raw)
        if self.path.endswith("/messages"):
            out = {"messaging_product": "whatsapp", "contacts": [{"wa_id": "x"}], "messages": [{"id": f"wamid.TEST.{next(N)}"}]}
        else:
            out = {"id": f"TEST.{next(N)}", "success": True}
        b = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path in ("/_log", "/_reset"):
            if self.path == "/_reset":
                open("/data/requests.jsonl", "w").close()
            b = open("/data/requests.jsonl", "rb").read()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        self._rec("")
        b = json.dumps({"data": []}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("0.0.0.0", 8099), H).serve_forever()
