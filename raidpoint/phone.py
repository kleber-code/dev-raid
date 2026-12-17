"""Paired phones (the Android launcher): pairing codes, device tokens and what a phone sees of the channels.
The HTTP routes are in web.py; the requests and answers are in docs/phone-api.md.

DATA/phone.json (0600) holds the open code and the devices, with only the sha256 of every secret. The CLI and the web
server are different processes, so each change is a locked read-modify-write.

A paired phone posts as the human (crew.chat) but only plain messages: no /commands, no @root/@home. Only a person pairs or revokes one."""
import contextlib, fcntl, hashlib, hmac, json, math, os, secrets, threading, time

from . import core

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # no 0 O 1 I
CODE_LEN = 8
TTL_MIN, TTL_MAX = 10, 60                          # minutes: default, longest
MAX_WRONG = 5                                      # wrong claims that burn the open code
CLAIMS_PER_MIN = 5                                 # per address
TOUCH_S = 60                                       # last_used is written at most this often
NAME_MAX = 60

_HITS = {}                                         # address -> times of its claims in the last minute
_HITS_LOCK = threading.Lock()


def _file(): return core.DATA / "phone.json"

def _hash(s): return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()


def _load():
    """a file that exists but can't be read raises: writing over it would silently drop every paired phone"""
    try: d = json.loads(_file().read_text())
    except FileNotFoundError: d = {}
    return {"seq": int(d.get("seq") or 0), "code": d.get("code"), "devices": list(d.get("devices") or [])}


@contextlib.contextmanager
def _state():
    """the stored state, locked; written back (0600) when it changed"""
    f = _file(); f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = _load(); before = json.dumps(d)
        yield d
        if json.dumps(d) == before: return
        tmp = str(f) + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh: json.dump(d, fh, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600); os.replace(tmp, f)


def _name(value, default):
    s = " ".join("".join(c for c in str(value or "") if c.isprintable()).split())[:NAME_MAX]
    return s or default


# ---------------------------------------------------------------- pairing
def create_code(name="", ttl_min=TTL_MIN):
    """a new one-time code (the previous one stops working) -> {"code": "ABCD-EFGH", "expires": unix seconds}"""
    if isinstance(ttl_min, bool) or not isinstance(ttl_min, int) or not 1 <= ttl_min <= TTL_MAX:
        raise ValueError(f"ttl_min: a whole number from 1 to {TTL_MAX}")
    code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
    expires = time.time() + ttl_min * 60
    with _state() as d:
        d["code"] = {"hash": _hash(code), "name": _name(name, "Phone"), "expires": expires, "wrong": 0}
    return {"code": f"{code[:4]}-{code[4:]}", "expires": expires}


def allow_claim(address):
    now = time.time()
    with _HITS_LOCK:
        for k in [k for k, v in _HITS.items() if now - v[-1] >= 60]: del _HITS[k]
        hits = [t for t in _HITS.get(address, []) if now - t < 60]
        if len(hits) >= CLAIMS_PER_MIN: return False
        _HITS[address] = hits + [now]
        return True


def claim(code, device=""):
    """the code -> {"token", "id", "name"} (the only time the token exists in clear), or None"""
    typed = "".join(c for c in str(code or "") if c != "-" and not c.isspace()).upper()
    with _state() as d:
        open_code = d["code"]
        if not open_code or open_code["expires"] <= time.time():
            d["code"] = None
            return None
        if not hmac.compare_digest(_hash(typed), open_code["hash"]):
            open_code["wrong"] += 1
            if open_code["wrong"] >= MAX_WRONG: d["code"] = None
            return None
        token = secrets.token_urlsafe(32)
        d["seq"] += 1
        d["devices"].append({"id": d["seq"], "name": open_code["name"], "device": _name(device, "unknown"),
                             "hash": _hash(token), "created": time.time(), "last_used": 0})
        d["code"] = None
        return {"token": token, "id": d["seq"], "name": open_code["name"]}


# ---------------------------------------------------------------- devices
def check_token(token):
    """the device of this token, or None. Compares hashes, never the token itself."""
    if not token: return None
    h = _hash(token); found = None
    for dev in _load()["devices"]:
        if hmac.compare_digest(h, dev["hash"]): found = dev
    if found and time.time() - found["last_used"] > TOUCH_S:
        with _state() as d:
            for dev in d["devices"]:
                if dev["id"] == found["id"]: dev["last_used"] = time.time()
    return found


def devices():
    return [{**{k: dev[k] for k in ("id", "name", "device", "created", "last_used")}, "via_luna": bool(dev.get("luna_device_id"))}
            for dev in _load()["devices"]]


def revoke(device_id):
    """True when that device was paired; its token stops working at once"""
    with _state() as d:
        keep = [x for x in d["devices"] if x["id"] != device_id]
        found = len(keep) < len(d["devices"])
        d["devices"] = keep
    return found


# ---------------------------------------------------------------- one pairing: Luna mints for her own paired phones
BASE = "https://raid.satela.com.br"
LUNA_ID_MAX = 80

def _luna_id(value):
    s = str(value if value is not None else "").strip()
    if not s or len(s) > LUNA_ID_MAX or not s.isprintable(): raise ValueError("luna_device_id is required (max 80 characters)")
    return s


def mint(luna_device_id, device="", name=""):
    """a device token for the phone Luna paired (no second code). One token per Luna device: minting again replaces it.
    -> {"token", "id", "name", "base"} (the only time the token exists in clear)"""
    lid = _luna_id(luna_device_id)
    token = secrets.token_urlsafe(32)
    with _state() as d:
        d["devices"] = [x for x in d["devices"] if x.get("luna_device_id") != lid]
        d["seq"] += 1
        nm = _name(name, "Launcher (via Luna)")
        d["devices"].append({"id": d["seq"], "name": nm, "device": _name(device, "unknown"), "hash": _hash(token),
                             "created": time.time(), "last_used": 0, "luna_device_id": lid})
        return {"token": token, "id": d["seq"], "name": nm, "base": BASE}


def revoke_luna(luna_device_id):
    """Luna disconnected that phone: its dev raid token stops working at once. -> how many tokens were revoked"""
    lid = _luna_id(luna_device_id)
    with _state() as d:
        keep = [x for x in d["devices"] if x.get("luna_device_id") != lid]
        n = len(d["devices"]) - len(keep); d["devices"] = keep
    return n


def _luna_only():
    if core.whoami(None) != "luna": raise ValueError("phone_mint and phone_revoke are for Luna only (through the hub)")


def t_phone_mint(a):
    _luna_only()
    return mint(a.get("luna_device_id"), a.get("device", ""), a.get("name", ""))


def t_phone_revoke(a):
    _luna_only()
    n = revoke_luna(a.get("luna_device_id"))
    return {"ok": n > 0, "revoked": n}


def catalog():
    from .tools import _s
    return {
        "phone_mint": ("Luna only: a dev raid phone token for a phone already paired with Luna (one pairing, no second code). "
                       "luna_device_id = Luna's own device id; minting again for the same id replaces the old token. Returns "
                       "{token, id, name, base}: give token+base to that phone only, never log it (docs/phone-api.md)",
                       _s({"luna_device_id": {"type": ["string", "integer"]}, "device": {"type": "string"}, "name": {"type": "string"}},
                          ["luna_device_id"]), t_phone_mint),
        "phone_revoke": ("Luna only: Luna disconnected this device, so revoke its dev raid phone token at once. Returns {ok, revoked}",
                         _s({"luna_device_id": {"type": ["string", "integer"]}}, ["luna_device_id"]), t_phone_revoke),
    }


# ---------------------------------------------------------------- what the phone reads
def channel(name, check_project):
    """"general" | "deploy" | <project> -> the crew's channel; check_project raises for an unknown project"""
    from . import crew
    return {"general": crew.GENERAL, "deploy": crew.DEPLOY}.get(name) or check_project(name)


def _last(ch):
    from . import crew
    cards = crew.feed(ch, limit=5)                 # a few: feed drops screen leftovers
    if not cards: return 0, ""
    d = cards[-1]["display"]
    text = cards[-1]["text"]
    if d.get("attachments"): text = d["text"] or "📎 " + ", ".join(a["name"] for a in d["attachments"])
    return cards[-1]["ts"], crew._preview(text)


def channels():
    from . import crew, profiles
    saved = profiles._load()
    def row(cid, ch, name, alias, who):
        p = profiles.get(who, saved); ts, text = _last(ch)
        return {"id": cid, "name": name, "alias": alias,
                "leader": {"name": who, "avatar": p["image_url"] or p["initial"], "color": p["color"],
                           "icon": p["icon"], "featured": p["featured"]},
                "last_ts": ts, "last_text": text}
    out = [row("general", crew.GENERAL, "general", "main", crew.MASTER), row("deploy", crew.DEPLOY, "deploy", "deploy", "crew")]
    return out + [row(r["project"], r["project"], r["project"], r["alias"], "@" + r["alias"]) for r in crew.overview()]


def messages(ch, since=0.0, limit=100):
    """the channel's cards as flat items, oldest first: the newest `limit` ones after `since`"""
    from . import crew
    since = float(since or 0)
    if not math.isfinite(since): raise ValueError("bad since")
    limit = max(1, min(int(limit), 500))
    return [{"id": c["id"], "ts": c["ts"], "from": c["from"], "to": c["to"], "text": c["text"], "kind": c["type"],
             "avatar": c.get("image_url") or c["initial"], "icon": c["icon"], "featured": c.get("featured", False),
             "attachments": c["display"].get("attachments", []), "reply_to": c.get("reply_to")}
            for c in crew.feed(ch, since, limit)]


# the few /commands a paired phone may send (Kleber 13/12): nothing that deploys, starts a worker or a super agent
PHONE_COMMANDS = ("help", "night", "wake", "sleep", "task")

def plain_message(text):
    """a phone talks, plus the safe /commands above (/allow, /super, /redeploy, /worker... stay web-only), and never
    names @root/@home (that starts a super agent)"""
    import re
    from . import crew
    t = text.strip()
    if re.search(r"(?<![\w@])@(" + "|".join(crew.SUPER) + r")\b", t, re.I): return False
    if not t.startswith("/"): return True
    cmd = t[1:].split(None, 1)[0].lower() if len(t) > 1 else ""
    return cmd in PHONE_COMMANDS


# ---------------------------------------------------------------- CLI
USAGE = "usage: devraid phone pair [--name NAME] [--ttl MINUTES] | list | revoke <id>"

def main(argv):
    """`devraid phone ...` -> exit code"""
    from . import crew
    cmd, rest = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "list" and not rest:
        when = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "never"
        for d in devices():
            print(f"{d['id']:>3}  {d['name']}  ({d['device']})  paired {when(d['created'])}, last used {when(d['last_used'])}")
        if not devices(): print("no paired phone")
        return 0
    opts = dict(zip(rest[::2], rest[1::2]))
    pair = cmd == "pair" and len(rest) % 2 == 0 and set(opts) <= {"--name", "--ttl"}
    if not pair and not (cmd == "revoke" and len(rest) == 1 and rest[0].isdigit()):
        print(USAGE); return 2
    if not crew.is_human():
        print("only Kleber can pair or revoke a phone (agents cannot)"); return 1
    if pair:
        try: r = create_code(opts.get("--name", ""), int(opts.get("--ttl", TTL_MIN)))
        except ValueError as e: print(e); return 2
        print(f"code: {r['code']}  (one use, until {time.strftime('%H:%M', time.localtime(r['expires']))})")
        return 0
    if not revoke(int(rest[0])):
        print(f"no paired phone with id {rest[0]}"); return 1
    print(f"phone {rest[0]} revoked")
    return 0
