"""Profile icons: one icon per agent and for Kleber, the same in every client (docs/agent-colors.md, "Profiles").

data/crew/profiles.json: {name_key: {icon, image_url, updated}}, name_key = palette.key(name) with the fixed aliases
folded (kleber/you -> human, suna -> luna). icon is a NAME from the curated set (raidpoint/agent_icons.py), never an
emoji; a stored value that is not in the set (the old emojis) is ignored on read. The colour is NOT stored: it is always
palette.slot(name). Without a chosen icon a name shows its default (agent_icons.DEFAULTS) or its first letter. An
image_url is only ever handed to clients: nothing here fetches it."""
import fcntl, json, time
from urllib.parse import urlsplit

from . import core, palette
from .agent_icons import DEFAULTS, ICONS, RESERVED

URL_MAX = 500
FEATURED = "luna"                                  # drawn bigger, ringed, with a star; her icon is fixed


def _file(): return core.DATA / "crew" / "profiles.json"


def key(name):
    k = palette.key(name)
    return palette.FIXED[k] if palette.FIXED.get(k) in ("human", "luna") else k


def _load():
    try: d = json.loads(_file().read_text())
    except Exception: d = {}
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def choices(who):
    """the icon names `who` may pick"""
    k = key(who)
    if k == FEATURED: return [DEFAULTS[k]]
    return [n for n in ICONS if RESERVED.get(n, k) == k]


def check_icon(icon, who):
    s = str(icon or "").strip().lower()
    if not s or s in choices(who): return s
    if key(who) == FEATURED: raise ValueError(f"icon: Luna's is fixed ({DEFAULTS[FEATURED]})")
    if s in RESERVED: raise ValueError(f"icon: {s} is reserved for {'Kleber' if RESERVED[s] == 'human' else 'Luna'}")
    raise ValueError("icon: one of " + ", ".join(choices(who)) + " (names, not emojis or symbols)")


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
    icon, image_url = check_icon(icon, k), check_url(image_url)
    f = _file(); f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_suffix(".lock"), "w") as lock:             # several agents set theirs at once
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = _load()
        if icon or image_url: d[k] = {"icon": icon, "image_url": image_url, "updated": time.time()}
        else: d.pop(k, None)
        core.write_json_atomic(f, d)
    return get(name)


def get(name, _all=None):
    """how to draw `name`: {name, icon, initial, image_url, color, featured, updated}; icon is "" when there is none
    (draw `initial`), and initial is never empty"""
    k = key(name); p = (_load() if _all is None else _all).get(k) or {}
    icon = p.get("icon")
    return {"name": k, "icon": icon if icon in choices(k) else DEFAULTS.get(k, ""),
            "initial": next((c.upper() for c in k if c.isalnum()), "?"), "image_url": p.get("image_url") or "",
            "color": palette.slot(k), "featured": k == FEATURED, "updated": p.get("updated") or 0}


def all_profiles():
    """{name_key: get(name)} of the saved ones, plus Kleber, Luna and the leaders with fixed colours (letters if unset)"""
    d = _load()
    return {k: get(k, d) for k in sorted({"human", "luna", *palette.LEADERS, *d})}


def apply(text, who=core.HUMAN):
    """`/avatar <icon name or https url>` (web, Neovim, `devraid avatar`): sets who's profile -> a short answer"""
    s = str(text or "").strip()
    usage = "/avatar <icon name or https:// image address>  ·  /avatar off\nicons: " + ", ".join(choices(who))
    if not s: raise ValueError(usage)
    if s.lower() == "off": set_profile(who); return "your icon is back to the default"
    if "://" in s:                                  # the chosen icon stays: other clients may not load pictures
        icon = _load().get(key(who), {}).get("icon", "")
        set_profile(who, icon if icon in choices(who) else "", s); return "your picture is set"
    return f"your icon is {set_profile(who, s)['icon']}"
