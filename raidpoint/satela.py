"""Satela PaaS bridge: the agents see and operate the apps through the PaaS API (/manage/v1), never through root.

The PaaS is the only gate between agents and production: they push code, then read the deploy log, the app logs and the
releases here; a redeploy or a rollback asks the human first. A failed deploy becomes a task on the project's board
(`devraid satela watch`), so an agent can pick it up and fix it while nobody is looking.

Config ([satela] in config.toml): url (default https://api.satela.com.br/manage/v1) and key, a Project secret as
"<project>/<NAME>" (default: the calling project's SATELA_API_KEY, else the 'satela' project's). Stdlib only."""
import json, re, time, urllib.error, urllib.parse, urllib.request
from . import core

DEFAULT_URL = "https://api.satela.com.br/manage/v1"
KEY_NAME = "SATELA_API_KEY"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
LOG_TAIL = 12_000              # characters of a deploy log handed to an agent (the failure reason is at the end)
SEEN = core.DATA / "satela-seen.json"
DEPLOY_CHANNEL = "_deploy"                        # #deploy: every deploy of every app

def core_alias(project):
    return ((core.load_projects().get(project) or {}).get("alias") or project).lower()      # {app: [release ids already looked at]} for the watcher


class SatelaError(Exception):
    pass


def settings():
    s = core.load_config().get("satela") or {}
    return str(s.get("url") or DEFAULT_URL).rstrip("/"), str(s.get("key") or "").strip()


def api_key(project=None):
    _, key = settings()
    cands = []
    if key:
        proj, _, name = key.rpartition("/")
        if not (proj and name): raise SatelaError('[satela] key must be "<project>/<NAME>" (a Project secret)')
        cands.append((proj, name))
    else:
        own = (core.load_projects().get(project or "", {}) or {}).get("satela_key") if project else None
        if own: cands += [(project, own), ("satela", own)]      # a client company's own key (one key per company)
        if project: cands.append((project, KEY_NAME))
        cands.append(("satela", KEY_NAME))
    for proj, name in cands:
        try: v = (core.secret_get(proj, name) or "").strip()
        except Exception: v = ""
        if v: return v
    where = " or ".join(f"'{p}'" for p, _ in cands)
    raise SatelaError(f"no Satela API key: add {cands[-1][1]} to the Project secrets of {where} "
                      "(a PaaS key with the 'Configurar pela API' permission)")


def call(method, path, body=None, project=None, timeout=30):
    """one /manage/v1 request -> (http status, json). PaaS errors come back as SatelaError with its hint."""
    url, _ = settings()
    key = api_key(project)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data, method=method, headers={
        "Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "devraid-satela",
        **({"Content-Type": "application/json"} if data is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, code = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    except (urllib.error.URLError, OSError) as e:
        raise SatelaError(f"cannot reach the Satela API ({url}): {getattr(e, 'reason', e)}")
    try: j = json.loads(raw or b"{}")
    except ValueError: raise SatelaError(f"HTTP {code}: the Satela API did not answer JSON")
    if code >= 400:
        err = (j.get("error") if isinstance(j, dict) else None) or {}
        msg = err.get("message") or f"HTTP {code}"
        raise SatelaError(f"{msg} [{err.get('code', code)}]" + (f" — {err['hint']}" if err.get("hint") else ""))
    return code, j


# ---------------------------------------------------------------- app <-> project
def linked_app(project):
    return (core.load_projects().get(project or "", {}) or {}).get("satela_app") if project else None

def link(project, app, key=None):
    """link a /dev/raid project to a Satela app; key = the secret NAME holding that company's API key (default SATELA_API_KEY)"""
    if project not in core.load_projects(): raise SatelaError("unknown /dev/raid project")
    if app and not SLUG_RE.match(app): raise SatelaError("invalid app slug")
    if key and not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", key): raise SatelaError("invalid secret name")
    def f(db):
        if app: db[project]["satela_app"] = app
        else: db[project].pop("satela_app", None); db[project].pop("satela_key", None)
        if key: db[project]["satela_key"] = key
    core.update_projects(f)

def _slug(a, project):
    s = (a.get("app") or linked_app(project) or "").strip()
    if not s: raise SatelaError("which app? pass app=<slug> (see satela_apps) or link the project: devraid satela link <project> <app>")
    if not SLUG_RE.match(s): raise SatelaError("invalid app slug")
    return s

def _q(s): return urllib.parse.quote(s, safe="")


# ---------------------------------------------------------------- operations
def deploy_log(slug, release, project=None, tail=LOG_TAIL, max_chunks=20):
    """the whole deploy log of a release (it comes in chunks), cut to its last `tail` characters"""
    out, frm, rel = [], 0, None
    for _ in range(max_chunks):
        _, rel = call("GET", f"/apps/{_q(slug)}/releases/{_q(release)}?from={frm}", project=project)
        log = rel.get("log") or {}
        out.append(str(log.get("texto") or log.get("text") or log.get("conteudo") or ""))
        if log.get("terminou", True) or log.get("proximo") in (None, frm): break
        frm = log["proximo"]
    text = "".join(out)
    info = {k: v for k, v in (rel or {}).items() if k != "log"}
    return info, (("…(start cut)…\n" + text[-tail:]) if len(text) > tail else text)

def releases(slug, project=None):
    return call("GET", f"/apps/{_q(slug)}/releases", project=project)[1].get("versoes", [])


# ---------------------------------------------------------------- MCP tools
def _proj(a):
    from . import tools
    try: return tools._proj(a)
    except ValueError: return None           # the Satela tools also work outside a /dev/raid project

def _mask(project, obj):
    if not project: return obj
    vals = [core.secret_get(project, s) or "" for s in core.secret_names(project)]
    return json.loads(core.redact(json.dumps(obj, ensure_ascii=False), vals))

def _tool(fn):
    def run(a):
        p = _proj(a)
        try: return _mask(p, fn(a, p))
        except SatelaError as e: return {"error": str(e)}
    return run

def t_apps(a, p):
    apps = call("GET", "/apps", project=p)[1].get("apps", [])
    linked = {v.get("satela_app"): n for n, v in core.load_projects().items() if isinstance(v, dict) and v.get("satela_app")}
    return [{**x, "devraid_project": linked.get(x.get("slug"))} if isinstance(x, dict) else x for x in apps]

def t_status(a, p):
    return call("GET", f"/apps/{_q(_slug(a, p))}/status", project=p)[1]

def t_releases(a, p):
    return releases(_slug(a, p), p)

def t_deploy_log(a, p):
    slug = _slug(a, p); rid = (a.get("release") or "").strip()
    if not rid:
        rs = releases(slug, p)
        if not rs: return {"error": "this app has no releases yet"}
        rid = rs[0]["id"]
    if not ID_RE.match(rid): raise SatelaError("invalid release id")
    info, text = deploy_log(slug, rid, p, tail=max(1000, min(int(a.get("tail", LOG_TAIL)), 60_000)))
    return {"release": rid, **info, "log": text}

def t_logs(a, p):
    q = {"limit": max(1, min(int(a.get("limit", 200)), 400))}
    if a.get("after"): q["after"] = int(a["after"])
    return call("GET", f"/apps/{_q(_slug(a, p))}/logs?{urllib.parse.urlencode(q)}", project=p)[1]

def t_redeploy(a, p):
    slug = _slug(a, p)
    if not core.ask_approval("satela", p or "", f"Redeploy the Satela app '{slug}' (builds the current version again)"):
        return {"error": "denied by the user"}
    return call("POST", f"/apps/{_q(slug)}/redeploy", {}, project=p)[1]

def t_rollback(a, p):
    slug = _slug(a, p); rid = (a.get("release") or "").strip()
    if not ID_RE.match(rid): raise SatelaError("release= is required (an id from satela_releases with pode_voltar_para_ela)")
    if not core.ask_approval("satela", p or "", f"ROLLBACK the Satela app '{slug}' to release {rid} (production)"):
        return {"error": "denied by the user"}
    return call("POST", f"/apps/{_q(slug)}/rollback", {"release": rid}, project=p)[1]

ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")

# Kleber's rule: config values may be seen, secrets never. A name that looks like a secret is always hidden, and a URL
# with credentials shows without its password. The PaaS applies the same rule; this is the second lock.
SECRET_NAME_RE = re.compile(r"(KEY|SECRET|TOKEN|PASS|PWD|PRIVATE|CREDENTIAL|AUTH|SALT|SIGNING|CERT|COOKIE|SESSION|DSN|WEBHOOK)", re.I)
URL_CRED_RE = re.compile(r"(?P<pre>[a-z][a-z0-9+.-]*://[^:/@\s]+:)[^@\s]+@", re.I)

def safe_env_value(name, value):
    if SECRET_NAME_RE.search(name or ""): return "•••• (secret: hidden)"
    return URL_CRED_RE.sub(r"\g<pre>••••@", str(value))

def t_env(a, p):
    """the app's env vars: every name, and the value of the ones that are not secrets (when the PaaS sends values)"""
    r = call("GET", f"/apps/{_q(_slug(a, p))}/env?values=1", project=p)[1]
    vals = r.get("valores") if isinstance(r, dict) else None
    if isinstance(vals, dict):
        r = {**r, "valores": {k: safe_env_value(k, v) for k, v in vals.items()}}
    return r

def t_env_set(a, p, by="an agent"):
    """overwrite/remove env vars of the app (write-only): values come from the agent (set=) or straight from a Project
    secret (from_secret=, the agent never sees it). The PaaS builds a new version with them; names are announced."""
    slug = _slug(a, p)
    st, uns, fs = a.get("set") or {}, a.get("unset") or [], a.get("from_secret") or {}
    if not isinstance(st, dict) or not isinstance(uns, list) or not isinstance(fs, dict):
        raise SatelaError("set and from_secret are {NAME: value}, unset is [NAME]")
    body = {str(k): str(v) for k, v in st.items()}
    for var, sec in fs.items():
        if not p: raise SatelaError("from_secret needs a /dev/raid project (its Project secrets)")
        v = core.secret_get(p, str(sec)) or ""
        if not v: raise SatelaError(f"Project secret {sec!r} is empty or missing (secret_names)")
        body[str(var)] = v
    names = [*body, *map(str, uns)]
    if not names: raise SatelaError("nothing to change: pass set, from_secret or unset")
    bad = [n for n in names if not ENV_NAME_RE.match(n)]
    if bad: raise SatelaError(f"invalid variable names: {bad}")
    if any("\n" in v or "\r" in v for v in body.values()): raise SatelaError("a value cannot have line breaks")
    r = call("POST", f"/apps/{_q(slug)}/env", {**({"set": body} if body else {}), **({"unset": [str(x) for x in uns]} if uns else {})},
             project=p)[1]
    msg = (f"env of {slug} changed by {by}: " + (f"set {', '.join(body)}" if body else "")
           + ("; " if body and uns else "") + (f"removed {', '.join(map(str, uns))}" if uns else "") + " — a new version is building")
    try:
        core.team_post(DEPLOY_CHANNEL, slug, "all", msg, kind="deploy")
        if p: core.team_post(p, "satela", "all", msg, kind="satela")
    except Exception: pass
    return {"ok": True, "variaveis": r.get("variaveis"), "note": "values are never shown; the app redeploys with them"}

_A = {"app": {"type": "string", "description": "Satela app slug (optional when the project is linked to one)"}}
def _s(props, req=()):
    from . import tools
    return tools._s({**_A, **props}, req)

def catalog():
    return {
        "satela_apps": ("Satela PaaS: your apps (state, addresses, branch, live version) and which /dev/raid project each is linked to", _s({}), _tool(t_apps)),
        "satela_status": ("Satela PaaS: full state of an app (live/building version, container, pending requests, limits, CPU/memory)", _s({}), _tool(t_status)),
        "satela_releases": ("Satela PaaS: the last 10 releases of an app (id, version, state: construindo/ativa/substituida/falhou)", _s({}), _tool(t_releases)),
        "satela_deploy_log": ("Satela PaaS: the deploy (build) log of a release, its END (where a failure is explained); default: the latest release",
                              _s({"release": {"type": "string"}, "tail": {"type": "integer"}}), _tool(t_deploy_log)),
        "satela_logs": ("Satela PaaS: runtime logs of the app (up to 400 lines; after=<ultimo_id> for newer ones)",
                        _s({"after": {"type": "integer"}, "limit": {"type": "integer"}}), _tool(t_logs)),
        "satela_env": ("Satela PaaS: the app's environment variables: all names, values only of config vars (keys/secrets/tokens/passwords always hidden)", _s({}), _tool(t_env)),
        "satela_env_set": ("Satela PaaS: overwrite or remove the app's environment variables (write-only; the app builds a new "
                           "version). set={NAME: value}; from_secret={NAME: PROJECT_SECRET} copies a Project secret without you "
                           "seeing it; unset=[NAME]. SATELA_* vars are protected. Announced in #deploy.",
                           _s({"set": {"type": "object"}, "from_secret": {"type": "object"}, "unset": {"type": "array", "items": {"type": "string"}}}),
                           _tool(t_env_set)),
        "satela_redeploy": ("Satela PaaS: build and publish the current version again (asks the human)", _s({}), _tool(t_redeploy)),
        "satela_rollback": ("Satela PaaS: go back to a stored release without rebuilding (asks the human)",
                            _s({"release": {"type": "string"}}, ["release"]), _tool(t_rollback)),
    }


# ---------------------------------------------------------------- watcher: failed deploys become tasks
def _seen():
    try: d = json.loads(SEEN.read_text())
    except Exception: d = {}
    return d if isinstance(d, dict) else {}

def watch_tick():
    """look at the releases of every linked app once; a NEW failed release becomes a task on its project and a message to
    the human. The first look at an app only records what is there (no task storm for old failures). Returns what it did."""
    did, seen = [], _seen()
    for proj, p in core.load_projects().items():
        slug = isinstance(p, dict) and p.get("satela_app")
        if not slug: continue
        err_key = f"_err:{slug}"
        last_err = seen.get(err_key) or {}
        if last_err.get("until", 0) > time.time(): continue                     # a broken link is retried every 6 h, not every minute
        try: rs = releases(slug, proj)
        except SatelaError as e:
            msg = str(e)
            if "not_found" in msg or "não encontrado" in msg.lower() or "API key" in msg:
                if last_err.get("msg") != msg:                                   # tell the people once
                    core.team_post(proj, "satela", core.HUMAN, f"The Satela app '{slug}' is not reachable with this "
                                   f"project's key ({msg[:160]}). Add the company's key (satela_key) or relink with "
                                   "`devraid satela link`. Checking again every 6 h.", kind="satela")
                seen[err_key] = {"msg": msg, "until": time.time() + 6 * 3600}
            did.append(f"{slug}: {msg}"); continue
        seen.pop(err_key, None)
        known = seen.get(slug)
        if isinstance(known, list): known = {i: None for i in known}            # old format: ids only
        states = {r["id"]: r.get("estado") for r in rs if r.get("id")}
        if known is not None:
            for r in reversed(rs):                                              # oldest first
                rid, st = r.get("id"), r.get("estado")
                if not rid or (rid in known and known[rid] in (st, None)):   # seen in this state (None: old format)
                    continue
                ver, msg = r.get("versao", "")[:7], (r.get("mensagem") or "").split("\n")[0][:120]
                icon = {"ativa": "✓ live", "falhou": "✗ FAILED", "construindo": "… building", "substituida": "replaced"}.get(st, st)
                core.team_post(DEPLOY_CHANNEL, slug, "all", f"{icon}  {slug} {ver}  {msg}  (#{core_alias(proj)})", kind="deploy")
                core.team_post(proj, slug, "all", f"{icon}  {ver}  {msg}", kind="deploy")      # inline in the project conversation
                if st != "falhou": continue
                try: _, log = deploy_log(slug, rid, proj, tail=3000)
                except SatelaError as e: log = f"(could not read the log: {e})"
                t = core.task_add(proj, f"Fix the failed Satela deploy of {slug} ({ver}: {msg or 'no message'})",
                                  "satela", f"Release {rid} of the Satela app '{slug}' failed. End of its deploy log:\n\n{log}\n\n"
                                  "Find the cause, fix it in the code, commit and push (the PaaS deploys the branch again). Use "
                                  "satela_deploy_log / satela_releases to follow the new deploy.")
                core.team_post(proj, "satela", core.HUMAN, f"Deploy of {slug} failed (release {rid}); queued task {t['id']} to fix it.", kind="satela")
                did.append(f"{slug}: release {rid} failed -> task {t['id']} on {proj}")
        seen[slug] = dict(list({**(known or {}), **states}.items())[-60:])
    core.write_json_atomic(SEEN, seen)
    return did
