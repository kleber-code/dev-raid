"""The web app's "Secrets and envs" panel (Kleber only): the project's secrets (names; values are write-only) and the env
vars of its Satela app. A value goes in and never comes back: not in an answer, a message, an error or a log."""
import re
from . import core, satela

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
MAX_ITEMS, MAX_VALUE = 100, 32_000

def _items(d):
    """{NAME: value} checked; the messages carry names only"""
    if not isinstance(d, dict) or not d: raise ValueError("nothing to save")
    if len(d) > MAX_ITEMS: raise ValueError(f"at most {MAX_ITEMS} at once")
    for n, v in d.items():
        if not NAME_RE.match(n): raise ValueError("a name has only letters, numbers and _ (and does not start with a number)")
        if not isinstance(v, str) or not v.strip(): raise ValueError(f"{n} has no value")
        if len(v) > MAX_VALUE or "\0" in v: raise ValueError(f"the value of {n} is too long or not text")
    return d

def _name(n):
    if not isinstance(n, str) or not NAME_RE.match(n): raise ValueError("bad name")
    return n

def listing(p):
    out = {"project": p, "secrets": core.secret_names(p), "app": satela.linked_app(p) or None, "env": [], "env_error": ""}
    if out["app"]:
        try:
            r = satela.t_env({}, p); vals = r.get("valores") or {}
            out["env"] = [{"name": str(n), "value": vals.get(n)} for n in r.get("variaveis") or []]
        except Exception as e: out["env_error"] = str(e)[:300]
    return out

def change(p, b):
    """{where: secrets|app, set: {NAME: value}} or {where, remove: NAME}"""
    where = b.get("where")
    if where not in ("secrets", "app"): raise ValueError("where must be secrets or app")
    rm = _name(b["remove"]) if b.get("remove") else None
    new = None if rm else _items(b.get("set"))
    if where == "app":
        try: satela.t_env_set({"unset": [rm]} if rm else {"set": new}, p, by="Kleber")
        except satela.SatelaError as e: raise ValueError(str(e)[:300])
        return {"ok": True, "names": [rm] if rm else list(new)}
    if rm:
        if not core.secret_rm(p, rm): raise ValueError(f"{rm} was not removed (is it still there?)")
        return {"ok": True, "names": [rm]}
    for n, v in new.items():
        if not core.secret_set(p, n, v): raise ValueError(f"{n} could not be saved")
    return {"ok": True, "names": list(new)}
