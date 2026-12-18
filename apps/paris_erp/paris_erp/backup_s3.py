"""D-103 (B2): a small S3-compatible client with the Python standard library only (no new package, no Frappe import: tests/paris/test_b2_second_target.py runs it against a local fake).
Works with Backblaze B2 (free tier, no card) and Cloudflare R2 through the same code: path-style URLs, AWS Signature V4, one PUT per object (a PARIS backup of a small shop is far
below the 5 GB single-PUT limit; a bigger one is refused with a clear error instead of being half uploaded).
Credentials are given by the caller and never put in an error text: errors carry the HTTP status and the S3 error code only."""
import datetime
import hashlib
import hmac
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

MAX_SINGLE_PUT = 4_500_000_000
UNSIGNED = "UNSIGNED"


class S3Error(Exception):
    """A failed S3 call. The text never holds a key, a secret, a signature or the full URL."""


def _q(s, safe="-_.~"):
    return urllib.parse.quote(str(s), safe=safe)


def sign_v4(method, path, query, headers, payload_hash, access, secret, region, amzdate, service="s3"):
    """AWS Signature V4. `headers`: every header to sign (lower-case names; must include host, x-amz-date, x-amz-content-sha256). Returns the headers to send (the given ones + Authorization)."""
    h = {k.lower(): " ".join(str(v).split()) for k, v in headers.items()}
    names = sorted(h)
    canon_q = "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted((str(k), str(v)) for k, v in (query or {}).items()))
    canon = "\n".join([method, _q(path, safe="/-_.~"), canon_q, "".join(f"{n}:{h[n]}\n" for n in names), ";".join(names), payload_hash])
    day = amzdate[:8]
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amzdate, scope, hashlib.sha256(canon.encode()).hexdigest()])
    k = ("AWS4" + secret).encode()
    for part in (day, region, service, "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    out = dict(headers)
    out["Authorization"] = f"AWS4-HMAC-SHA256 Credential={access}/{scope}, SignedHeaders={';'.join(names)}, Signature={sig}"
    return out


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class S3Client:
    kind = "S3"

    def __init__(self, endpoint, bucket, region, access, secret, prefix="", timeout=120):
        u = urllib.parse.urlsplit(endpoint)
        if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and u.hostname not in ("127.0.0.1", "localhost", "::1")):
            raise ValueError("the S3 endpoint must be an https:// address")
        if not re.fullmatch(r"[A-Za-z0-9.-]{3,63}", bucket or ""):
            raise ValueError("bad bucket name")
        self.endpoint, self.bucket, self.region = endpoint.rstrip("/"), bucket, region or "auto"
        self.host = u.netloc
        self.base = f"{u.scheme}://{u.netloc}"
        self._access, self._secret = access, secret
        self.prefix = (prefix or "").strip("/")
        self.prefix = self.prefix + "/" if self.prefix else ""
        self.timeout = timeout

    # -- internals
    def _key(self, name):
        if not name or "/" in name or name.startswith(".") or name != name.strip():
            raise ValueError("bad object name")
        return self.prefix + name

    def _call(self, method, key="", query=None, body_path=None, dest=None):
        path = "/" + self.bucket + ("/" + key if key else "")
        payload = _sha256_file(body_path) if body_path else hashlib.sha256(b"").hexdigest()
        amzdate = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        hdrs = {"host": self.host, "x-amz-content-sha256": payload, "x-amz-date": amzdate}
        size = None
        if body_path:
            import os
            size = os.path.getsize(body_path)
            if size > MAX_SINGLE_PUT:
                raise S3Error("the backup is larger than one S3 upload can take (multipart is not built)")
        signed = sign_v4(method, path, query or {}, hdrs, payload, self._access, self._secret, self.region, amzdate)
        send = {("Host" if k == "host" else k): v for k, v in signed.items()}
        url = self.base + _q(path, safe="/-_.~") + ("?" + urllib.parse.urlencode(sorted((query or {}).items()), quote_via=urllib.parse.quote) if query else "")
        fh = open(body_path, "rb") if body_path else None
        try:
            if fh:
                send["Content-Length"] = str(size)
            req = urllib.request.Request(url, data=fh, method=method, headers=send)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:  # nosemgrep: the endpoint is the owner's own bucket, https enforced
                    if dest:
                        with open(dest, "wb") as out:
                            for b in iter(lambda: r.read(1 << 20), b""):
                                out.write(b)
                        return r.status, dict(r.headers), b""
                    return r.status, dict(r.headers), r.read()
            except urllib.error.HTTPError as e:
                code = ""
                try:
                    m = re.search(rb"<Code>([A-Za-z0-9_.-]{1,60})</Code>", e.read(4096))
                    code = m.group(1).decode() if m else ""
                except Exception:  # noqa: BLE001
                    pass
                if e.code == 404 and method in ("GET", "HEAD", "DELETE"):
                    return 404, {}, b""
                raise S3Error(f"S3 {method} failed: HTTP {e.code} {code}".strip()) from None
            except urllib.error.URLError as e:
                raise S3Error(f"S3 {method} failed: connection error ({type(e.reason).__name__})") from None
            except TimeoutError:
                raise S3Error(f"S3 {method} failed: timeout") from None
        finally:
            if fh:
                fh.close()

    # -- the adapter every target has (put / get / delete / names / size, plus sizes and fingerprint)
    def put(self, src, name):
        self._call("PUT", self._key(name), body_path=src)
        return name

    def get(self, name, dest):
        st, _h, _b = self._call("GET", self._key(name), dest=dest)
        if st == 404:
            raise FileNotFoundError("not in the bucket")

    def delete(self, name):
        self._call("DELETE", self._key(name))

    def sizes(self):
        out, token = {}, None
        while True:
            q = {"list-type": "2", "prefix": self.prefix}
            if token:
                q["continuation-token"] = token
            _st, _h, body = self._call("GET", "", query=q)
            root = ET.fromstring(body)
            ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
            for c in root.findall(f"{ns}Contents"):
                k = c.findtext(f"{ns}Key") or ""
                if k.startswith(self.prefix) and "/" not in k[len(self.prefix):] and k[len(self.prefix):]:
                    out[k[len(self.prefix):]] = int(c.findtext(f"{ns}Size") or 0)
            if (root.findtext(f"{ns}IsTruncated") or "").lower() == "true" and root.findtext(f"{ns}NextContinuationToken"):
                token = root.findtext(f"{ns}NextContinuationToken")
            else:
                return out

    def names(self):
        return sorted(self.sizes())

    def _head(self, name):
        st, h, _b = self._call("HEAD", self._key(name))
        return None if st == 404 else {k.lower(): v for k, v in h.items()}

    def size(self, name):
        h = self._head(name)
        return int(h.get("content-length", 0)) if h else 0

    def fingerprint(self, name):
        """MD5 of the stored object when the service reports it (a plain PUT: the ETag), else None."""
        h = self._head(name)
        e = (h or {}).get("etag", "").strip('"')
        return e if re.fullmatch(r"[0-9a-f]{32}", e) else None
