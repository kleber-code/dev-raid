"""Web Push for the web app (PWA), stdlib only.

The standard way needs VAPID: the server signs a short JWT with ECDSA P-256 (ES256) for every push. Python's stdlib has
no ECDSA, so the curve math is done here with plain integers (FIPS 186-4 / SEC 2 P-256; signing only, the nonce comes
from `secrets`). What is NOT done: payload encryption (RFC 8291 needs AES-128-GCM, which the stdlib lacks either), so
every push is EMPTY: the service worker wakes up, fetches /api/notifications itself (with the session cookie) and shows
what waits, with Approve / Deny buttons.

Keys live in data/webpush.json (owner-only); subscriptions in data/push_subs.json."""
import base64, hashlib, json, os, secrets, time, urllib.error, urllib.request
from urllib.parse import urlsplit

from . import core

# ---------------------------------------------------------------- P-256
P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
A = P - 3
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
     0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)

def _add(p1, p2):
    if p1 is None: return p2
    if p2 is None: return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2 and (y1 + y2) % P == 0: return None
    if p1 == p2: lam = (3 * x1 * x1 + A) * pow(2 * y1, -1, P) % P
    else: lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return x3, (lam * (x1 - x3) - y1) % P

def mul(k, pt=G):
    out = None
    while k:
        if k & 1: out = _add(out, pt)
        pt = _add(pt, pt); k >>= 1
    return out

def on_curve(pt):
    x, y = pt
    return (y * y - (x * x * x + A * x + B)) % P == 0

def sign(d, msg):
    """ES256 signature of msg: r || s, 32 bytes each"""
    e = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    while True:
        k = secrets.randbelow(N - 1) + 1
        r = mul(k)[0] % N
        if not r: continue
        s = pow(k, -1, N) * (e + r * d) % N
        if s: return r.to_bytes(32, "big") + s.to_bytes(32, "big")

def verify(pub, msg, sig):
    r, s = int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")
    if not (0 < r < N and 0 < s < N): return False
    e = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    w = pow(s, -1, N)
    pt = _add(mul(e * w % N), mul(r * w % N, pub))
    return pt is not None and pt[0] % N == r

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def raw_public(pub):
    """the uncompressed point (65 bytes): what the browser's applicationServerKey wants"""
    return b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")


# ---------------------------------------------------------------- keys and subscriptions
def _keyfile(): return core.DATA / "webpush.json"
def _subsfile(): return core.DATA / "push_subs.json"

def keys():
    """(private int, public point), created once"""
    f = _keyfile()
    try: d = int(json.loads(f.read_text())["d"], 16)
    except Exception:
        d = secrets.randbelow(N - 1) + 1
        f.parent.mkdir(parents=True, exist_ok=True)
        core.write_json_atomic(f, {"d": format(d, "x"), "created": time.time()})
        try: os.chmod(f, 0o600)
        except OSError: pass
    return d, mul(d)

def public_key(): return b64u(raw_public(keys()[1]))

def subscriptions():
    try: s = json.loads(_subsfile().read_text())
    except Exception: s = []
    return s if isinstance(s, list) else []

def subscribe(sub):
    """store a browser's PushSubscription ({endpoint, keys}); only https endpoints"""
    ep = str((sub or {}).get("endpoint") or "")
    if not ep.startswith("https://") or len(ep) > 1000 or not urlsplit(ep).netloc: raise ValueError("bad push subscription")
    subs = [s for s in subscriptions() if s.get("endpoint") != ep]
    subs.append({"endpoint": ep, "ts": time.time()})
    core.write_json_atomic(_subsfile(), subs[-20:])
    return {"ok": True, "subscriptions": len(subs[-20:])}

def vapid_header(endpoint, sub="mailto:devraid@localhost", ttl=12 * 3600):
    d, pub = keys()
    u = urlsplit(endpoint)
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + ttl, "sub": sub},
                           separators=(",", ":")).encode())
    signing = f"{head}.{body}".encode()
    return f"vapid t={head}.{body}.{b64u(sign(d, signing))}, k={b64u(raw_public(pub))}"

def send_all(opener=urllib.request.urlopen):
    """an empty push to every subscription (the page fetches what is new); gone subscriptions (404/410) are dropped"""
    subs, keep, sent = subscriptions(), [], 0
    for s in subs:
        ep = s["endpoint"]
        req = urllib.request.Request(ep, data=b"", method="POST", headers={
            "Authorization": vapid_header(ep), "TTL": "300", "Urgency": "high", "Content-Length": "0"})
        try:
            with opener(req, timeout=10): pass
            sent += 1; keep.append(s)
        except urllib.error.HTTPError as e:
            if e.code not in (404, 410): keep.append(s)
        except Exception:
            keep.append(s)
    if len(keep) != len(subs): core.write_json_atomic(_subsfile(), keep)
    return sent
