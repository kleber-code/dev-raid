"""Which model everybody uses, chosen by Kleber (web panel "Models", `/models` in a channel, `devraid crew models`).

The choice lives in data/models.json and sits ON TOP of the chains of crew.py / config.toml: the chosen link goes first and
the other providers stay behind it as a fallback, without Opus (who saves on purpose must not land on Opus when agy runs
out). No file = the chains as they were. A project may have its own choice; a ready-made mode is for everybody and clears
those. New agents start on the choice at once; a running leader moves when it is idle (crew.stale_leader). Stdlib only."""
import json, time
from . import core

TIERS = ("leader", "worker", "thinker")
OPTIONS = {                                       # what the panel offers; agy only in its light versions (its quota is small)
    "claude:opus": "Opus", "claude:sonnet": "Sonnet", "claude:haiku": "Haiku",
    "agy:gemini-4-hydrogen-low": "agy light", "agy:gemini-4-hydrogen-medium": "agy medium",
    "opencode:opencode/deepseek-v4.1-flash-free": "DeepSeek flash", "opencode:opencode/glm-5.3-flash-free": "GLM flash",
}
_AGY = "agy:gemini-4-hydrogen-low"
_DS, _GLM = "opencode:opencode/deepseek-v4.1-flash-free", "opencode:opencode/glm-5.3-flash-free"
MODES = {                                         # id: (name, what, (leader, worker, thinker)); the old ids best/sonnet stay
    "best":       ("Claude", "Opus leaders, Sonnet workers", ("claude:opus", "claude:sonnet", "claude:opus")),
    "sonnet":     ("Claude lite", "Sonnet for everybody", ("claude:sonnet",) * 3),
    "google":     ("Google", "Hydrogen for everybody", (_AGY, _AGY, "agy:gemini-4-hydrogen-medium")),
    "glm":        ("GLM", "GLM flash for everybody", (_GLM,) * 3),
    "deepseek":   ("DeepSeek", "DeepSeek flash for everybody", (_DS,) * 3),
    "agy-sonnet": ("agy + Sonnet", "agy leaders, Sonnet workers", (_AGY, "claude:sonnet", "claude:sonnet")),
    "agy-haiku":  ("agy + Haiku", "agy leaders, Haiku workers", (_AGY, "claude:haiku", "claude:sonnet")),
}
SHORT = {"opus": "claude:opus", "sonnet": "claude:sonnet", "haiku": "claude:haiku", "agy": _AGY, "agy-light": _AGY,
         "agy-medium": "agy:gemini-4-hydrogen-medium", "deepseek": "opencode:opencode/deepseek-v4.1-flash-free",
         "glm": "opencode:opencode/glm-5.3-flash-free"}


def _file(): return core.DATA / "models.json"

def load():
    """{"all": {tier: link}, "projects": {project: {tier: link}}, "ts": {scope: when}}"""
    try: d = json.loads(_file().read_text())
    except Exception: d = {}
    d = d if isinstance(d, dict) else {}
    clean = lambda x: {t: l for t, l in x.items() if t in TIERS and isinstance(l, str) and ":" in l} if isinstance(x, dict) else {}
    pr = d.get("projects") if isinstance(d.get("projects"), dict) else {}
    return {"all": clean(d.get("all")), "projects": {p: c for p, v in pr.items() if (c := clean(v))},
            "ts": float(d.get("ts") or 0) if isinstance(d.get("ts"), (int, float)) else 0.0}

def _save(d):
    d["ts"] = time.time(); core.write_json_atomic(_file(), d)
    core.log_event({"event": "ModelChoice", "all": d["all"], "projects": d["projects"]})

def choice(tier, project=None):
    """the chosen link, or '' (nothing chosen: the chain decides)"""
    d = load()
    return (d["projects"].get(project) or {}).get(tier) or d["all"].get(tier) or ""

def apply(tier, base, project=None):
    """the chain with the choice first. Behind it: the other providers, with Opus turned into Sonnet"""
    c = choice(tier, project)
    if not c: return list(base)
    prov, out = c.split(":", 1)[0], [c]
    for l in base:
        if l == "claude:opus": l = "claude:sonnet"
        if l.split(":", 1)[0] == prov and prov in ("claude", "agy"): continue     # same quota: no use as a fallback
        if l not in out: out.append(l)
    return out

def mode():
    """the ready-made mode in use, 'custom', or '' (nothing chosen)"""
    d = load()
    if not d["all"] and not d["projects"]: return ""
    if d["projects"]: return "custom"
    return next((m for m, (_, _, links) in MODES.items() if d["all"] == dict(zip(TIERS, links))), "custom")

def link_of(name, tier=None):
    """'sonnet' or a full link -> a link this machine knows (ValueError otherwise)"""
    from . import crew
    n = str(name or "").strip()
    l = SHORT.get(n.lower(), n)
    if l in OPTIONS or l in crew.base_chain(tier or "leader"): return l
    raise ValueError(f"unknown model {n!r}: use " + ", ".join(k for k in SHORT if k != "agy-light"))

def set_mode(name):
    """everybody on a ready-made mode (clears the projects' own choices); 'auto' forgets every choice"""
    n = str(name or "").strip().lower()
    if n == "auto": _save({"all": {}, "projects": {}}); return
    if n not in MODES: raise ValueError(f"unknown mode {name!r}: use {', '.join(MODES)} or auto")
    _save({"all": dict(zip(TIERS, MODES[n][2])), "projects": {}})

def set_tier(tier, name, project=None):
    """one tier, for everybody or for one project; an empty name (or 'auto') goes back to what applies above it"""
    if tier not in TIERS: raise ValueError(f"unknown role {tier!r}: use {', '.join(TIERS)}")
    if project and tier == "thinker": raise ValueError("the thinker is the same for every project")
    if project and project not in core.load_projects(): raise ValueError(f"unknown project {project!r}")
    link = "" if str(name or "").strip().lower() in ("", "auto") else link_of(name, tier)
    d = load()
    where = d["projects"].setdefault(project, {}) if project else d["all"]
    if link: where[tier] = link
    else: where.pop(tier, None)
    if project and not where: d["projects"].pop(project)
    _save(d)

def label(link): return OPTIONS.get(link, link)

def view():
    """what the panel shows"""
    from . import crew
    rost, rows = crew.roster(), []
    for p in core.ordered_projects():
        if p.startswith("_") or not crew.enabled(p): continue
        info = rost.get(p, {}).get(crew.LEADER) or {}
        awake = crew._leader_pane(p) is not None
        rows.append({"project": p, "alias": crew.alias_of(p), "own": load()["projects"].get(p, {}),
                     "next": crew.pick("leader", p), "now": info.get("link") if awake else None,
                     "moving": awake and crew.stale_leader(p)})
    links = list(OPTIONS)
    for t in TIERS: links += [l for l in crew.base_chain(t) if l not in links]
    av = {l: crew.available(l) for l in links}
    return {"mode": mode(), "all": load()["all"], "using": {t: crew.pick(t) for t in TIERS},
            "modes": [{"id": m, "name": n, "what": w} for m, (n, w, _) in MODES.items()],
            "options": [{"link": l, "name": label(l), "ok": av[l][0], "why": av[l][1]} for l in links], "projects": rows}

def command(text):
    """`/models` -> what is used now · `/models <mode>` · `/models leader|worker|thinker <model>` · `/models @x leader <model>`"""
    from . import crew
    a = str(text or "").split()
    if a:
        proj = None
        if a[0].startswith("@"):
            proj = crew.project_of(a.pop(0))
            if not proj: raise ValueError("unknown project")
        tier = a[0].lower().rstrip("s") if a else ""
        if len(a) == 2 and tier in TIERS: set_tier(tier, a[1], proj)
        elif len(a) == 1 and not proj: set_mode(a[0])
        else: raise ValueError("use /models <" + "|".join(MODES) + "|auto>, /models leader <model> or /models @x leader <model>")
    v = view(); m = MODES.get(v["mode"])
    out = [f"models: {m[0] if m else v['mode'] or 'auto'}", *(f"  {t}: {label(v['using'][t] or 'none available')}" for t in TIERS)]
    out += [f"  @{r['alias']}: " + ", ".join(f"{t} {label(l)}" for t, l in r["own"].items()) for r in v["projects"] if r["own"]]
    mv = [f"@{r['alias']}" for r in v["projects"] if r["moving"]]
    if mv: out.append(f"still on the old model until idle: {', '.join(mv)}")
    return "\n".join(out)
