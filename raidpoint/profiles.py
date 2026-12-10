"""Profile icons: one icon per agent and for Kleber, the same in every client (docs/agent-colors.md, "Profiles").

data/crew/profiles.json: {name_key: {icon, image_url, updated}}, name_key = palette.key(name) with the fixed aliases
folded (kleber/you -> human, suna -> luna). The colour is NOT stored: it is always palette.slot(name). A name with no
profile shows its first letter in that colour. An image_url is only ever handed to clients: nothing here fetches it."""
import fcntl, json, time, unicodedata
from urllib.parse import urlsplit

from . import core, palette

ICON_MAX = 8                                       # characters: one emoji (with its joiners) or a short symbol
URL_MAX = 500


def _file(): return core.DATA / "crew" / "profiles.json"


def key(name):
    k = palette.key(name)
    return palette.FIXED[k] if palette.FIXED.get(k) in ("human", "luna") else k


def _load():
    try: d = json.loads(_file().read_text())
    except Exception: d = {}
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def check_icon(icon):
    s = str(icon or "").strip()
    # no spaces, controls or unassigned code points; format characters only as the emoji joiner / tag characters
    bad = any(c.isspace() or unicodedata.category(c) in ("Cc", "Cs", "Cn")
              or (unicodedata.category(c) == "Cf" and not (c == "‍" or "\U000e0020" <= c <= "\U000e007f")) for c in s)
    if len(s) > ICON_MAX or bad: raise ValueError(f"icon: one emoji or symbol (at most {ICON_MAX} characters, no spaces)")
    if s and all(c.isascii() and c.isalnum() for c in s) and len(s) > 2:
        raise ValueError("icon: an emoji or symbol, not a word")
    return s


def check_url(url):
    s = str(url or "").strip()
    if not s: return ""
    try: u = urlsplit(s); u.port
    except ValueError: raise ValueError("image_url: not a valid address")
    if len(s) > URL_MAX or u.scheme != "https" or not u.hostname or u.username or u.password \
       or any(c.isspace() or not c.isprintable() or c in "\"'<>\\" for c in s):
        raise ValueError(f"image_url: an https:// address of at most {URL_MAX} characters")
    return s


def set_profile(name, icon="", image_url=""):
    """replaces the profile of `name`; both empty removes it (back to the letter)"""
    k = key(name)
    if not k: raise ValueError("no name")
    icon, image_url = check_icon(icon), check_url(image_url)
    f = _file(); f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_suffix(".lock"), "w") as lock:             # several agents set theirs at once
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = _load()
        if icon or image_url: d[k] = {"icon": icon, "image_url": image_url, "updated": time.time()}
        else: d.pop(k, None)
        core.write_json_atomic(f, d)
    return get(name)


def get(name, _all=None):
    """how to draw `name`: {name, icon, image_url, color, updated}; icon is never empty"""
    k = key(name); p = (_load() if _all is None else _all).get(k) or {}
    return {"name": k, "icon": p.get("icon") or next((c.upper() for c in k if c.isalnum()), "?"),
            "image_url": p.get("image_url") or "", "color": palette.slot(k), "updated": p.get("updated") or 0}


def all_profiles():
    """{name_key: get(name)} of the saved ones, plus Kleber, Luna and the leaders with fixed colours (letters if unset)"""
    d = _load()
    return {k: get(k, d) for k in sorted({"human", "luna", *palette.LEADERS, *d})}


def apply(text, who=core.HUMAN):
    """`/avatar <emoji or https url>` (web, Neovim, `devraid avatar`): sets who's profile -> a short answer"""
    s = str(text or "").strip()
    if not s: raise ValueError("/avatar <emoji or https:// image address>  ·  /avatar off")
    if s.lower() == "off": set_profile(who); return "your icon is back to your initial"
    if "://" in s:                                  # the emoji stays: Neovim shows it, the web falls back to it
        set_profile(who, _load().get(key(who), {}).get("icon", ""), s); return "your picture is set"
    return f"your icon is {set_profile(who, s)['icon']}"
