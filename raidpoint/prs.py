"""The PR inbox: the open pull requests of every crew project in one list, with a risk level, and the three actions on
them (approve | fix | reject). Used by the MCP tools (pr_inbox, pr_action), the web app, `devraid rpc` and the CLI.
Stdlib + the gh CLI.

Who may act: only Kleber (core.HUMAN) and Luna. Luna's approval policy: she may merge only a PR that is low risk, with
CI passed, not a draft, and whose merge does not deploy. Her approval NEVER deploys.

Deploys: nothing here runs a deploy command. After Kleber approves, the project's leader is woken and told to follow the
project's deploy rule (merge or tag); after Luna approves, it is told not to deploy.
Per project (projects.json): "deploy_on_merge": true|false says if a merge publishes to production. Without it, a
project linked to a Satela app, the Satela PaaS itself and /dev/raid (its main reinstalls itself on the servers, see
crew.sync_workspaces) count as true: the safe side."""
import json, os, re, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor

from . import core, crew, review

LUNA = crew.MASTER
ACTIONS = ("approve", "fix", "reject")
CACHE_S = 60
FIELDS = ("number,title,url,headRefName,headRefOid,baseRefName,author,updatedAt,isDraft,body,statusCheckRollup,"
          "reviewDecision,additions,deletions,changedFiles,files,isCrossRepository")
PUBLIC_KEYS = ("project", "alias", "number", "title", "url", "diff_url", "branch", "author", "updated", "draft",
               "summary", "ci", "review", "risk", "risk_why", "deploys", "luna_can_approve")
HIGH_LINES, LOW_LINES, ISOLATED_LINES = 800, 300, 20
_cache = {"ts": 0.0, "data": None}
_lock = threading.Lock()


class GhError(Exception):
    pass


def gh(d, *args, timeout=30):
    """run gh in the project folder -> stdout; every failure is a GhError with one plain line"""
    try: r = subprocess.run(["gh", *args], cwd=d, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError: raise GhError("gh is not installed (or the project folder is gone)")
    except subprocess.TimeoutExpired: raise GhError(f"GitHub did not answer in {timeout} s")
    except OSError as e: raise GhError(str(e)[:200])
    if r.returncode: raise GhError(((r.stderr or r.stdout or "").strip().splitlines() or ["gh failed"])[-1][:300])
    return r.stdout or ""


# ---------------------------------------------------------------- one PR
def ci_state(checks):
    """passed | failed | running | none. "passed" needs at least one real success (all skipped = nothing was tested)"""
    st = [str(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() for c in checks or []]
    if not st: return "none"
    if any(x in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE") for x in st):
        return "failed"
    if any(x not in ("SUCCESS", "NEUTRAL", "SKIPPED") for x in st): return "running"
    return "passed" if "SUCCESS" in st else "none"


def summary(body, title):
    """1-3 plain lines: the first real paragraph of the PR body, else the title"""
    text = re.sub(r"<!--.*?-->", "", body or "", flags=re.S)
    text = re.sub(r"```.*?(```|$)", "", text, flags=re.S)
    para = []
    for line in text.splitlines():
        s = line.strip()
        skip = (not s or s.startswith(("#", "|", "🤖", "<", "---", "===")) or re.match(r"([-*+]\s*)?\[[ xX]\]", s)
                or re.match(r"(co-authored-by|generated with)\b", s, re.I))
        if skip:
            if para: break
            continue
        s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
        s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"^([-*+>]|\d+\.)\s+", "", s)
        s = re.sub(r"\*\*|__|`", "", s).strip()
        if s: para.append(s)
        if len(para) == 3: break
    out = "\n".join(para) or (title or "")
    return out if len(out) <= 280 else out[:277].rstrip() + "…"


def deploys_on_merge(project, cfg=None):
    """does merging publish to production? Projects say it with "deploy_on_merge"; Satela ones and /dev/raid itself
    count as yes without it"""
    cfg = cfg if cfg is not None else (core.load_projects().get(project) or {})
    if "deploy_on_merge" in cfg: return cfg["deploy_on_merge"] is not False
    if cfg.get("satela_app") or cfg.get("satela_key") or project == "satela": return True
    d = cfg.get("dir")                                              # /dev/raid itself: merged = installed on the servers
    return bool(d) and core.REPO in crew._g(os.path.expanduser(d), "remote", "get-url", "origin").stdout


# ---------------------------------------------------------------- risk
SENSITIVE_WORDS = {
    "deploy": "deploy", "deploys": "deploy", "deployment": "deploy", "release": "deploy", "satela": "deploy",
    "infra": "infra", "terraform": "infra", "nginx": "infra", "caddy": "infra", "caddyfile": "infra", "systemd": "infra",
    "dockerfile": "Docker", "docker": "Docker", "compose": "Docker", "procfile": "deploy",
    "secret": "secrets", "secrets": "secrets", "env": "secrets", "credential": "secrets", "credentials": "secrets",
    "token": "secrets", "tokens": "secrets", "password": "secrets", "crypto": "secrets",
    "auth": "auth", "oauth": "auth", "login": "auth", "session": "auth", "sessions": "auth",
    "permission": "permissions", "permissions": "permissions", "acl": "permissions", "rbac": "permissions",
    "policy": "permissions", "approval": "permissions", "approvals": "permissions",
    "migration": "database migration", "migrations": "database migration", "alembic": "database migration",
    "sql": "database", "schema": "database",
    "payment": "money", "payments": "money", "billing": "money", "invoice": "money", "pagamento": "money",
    "pagamentos": "money", "fatura": "money", "faturas": "money",
}
SENSITIVE_PATHS = (
    (re.compile(r"(^|/)\.github/"), "CI workflows"),
    (re.compile(r"(^|/)\.claude/|(^|/)(CLAUDE|AGENTS)\.md$"), "agent instructions and permissions"),
    (re.compile(r"\.(service|timer|socket)$"), "systemd"),
    (re.compile(r"(^|/)(install\.sh|Makefile)$"), "install scripts"),
    (re.compile(r"(^|/)raidpoint/(prs|hub|tools|web|mobile|crew)\.py$"), "the approval policy"),
)

def _sensitive(path):
    for rx, why in SENSITIVE_PATHS:
        if rx.search(path): return why
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", path).lower()
    return next((SENSITIVE_WORDS[w] for w in re.split(r"[^a-z0-9]+", words) if w in SENSITIVE_WORDS), None)

def _safe_kind(path):
    """'docs' | 'tests' | 'UI text/styles' | None"""
    p = path.lower(); name = p.rsplit("/", 1)[-1]
    if name.startswith("requirements") or name == "cmakelists.txt": return None
    if re.search(r"(^|/)(tests?|__tests__)/", p) or re.match(r"test_.*\.py$|.*(_test\.(py|go)|\.(test|spec)\.[jt]sx?)$", name):
        return "tests"
    if re.search(r"\.(md|rst|txt)$", name) or name == "license": return "docs"
    if re.search(r"\.(css|scss|sass|less|po)$", name) or re.search(r"(^|/)(locales?|i18n|lang)/[^/]+\.(json|ya?ml)$", p):
        return "UI text/styles"
    return None


def risk(pr, files, project):
    """(low|normal|high, why). pr: {ci, additions, deletions, deploys, changed_files?, review?, fork?};
    files: [{path, additions, deletions}]; project: its name. Pure: no gh, no disk."""
    paths = [str(f.get("path") or "") for f in files or []]
    lines = int(pr.get("additions") or 0) + int(pr.get("deletions") or 0)
    if pr.get("deploys"): return "high", "merging deploys to production"
    for p in paths:
        why = _sensitive(p)
        if why: return "high", f"touches {why} ({p})"
    if lines > HIGH_LINES: return "high", f"big change ({lines} lines)"
    if pr.get("ci") != "passed":
        return "high", {"failed": "CI failed", "running": "CI is still running"}.get(pr.get("ci"), "no CI result")
    if not paths or int(pr.get("changed_files") or len(paths)) > len(paths):
        return "high", "cannot see all the changed files"
    if (pr.get("review") or {}).get("verdict") == "changes_requested": return "normal", "the review asks for changes"
    if pr.get("fork"): return "normal", "comes from a fork"
    if lines > LOW_LINES: return "normal", f"medium size change ({lines} lines)"
    kinds = [_safe_kind(p) for p in paths]
    if all(kinds): return "low", f"only {', '.join(sorted(set(kinds)))}, {lines} lines, CI passed"
    if len(paths) == 1 and lines <= ISOLATED_LINES: return "low", f"one small isolated file, {lines} lines, CI passed"
    return "normal", f"changes code ({len(paths)} files, {lines} lines)"


def review_of(project, branch, decision=""):
    """the crew's review verdict for that branch (the newest review worker), else GitHub's reviewDecision"""
    for r in reversed(crew.results(project)):
        rp = r.get("report") or {}
        if r.get("kind") == "review" and r.get("review_of") == branch and rp.get("verdict") in review.VERDICTS:
            return {"verdict": rp["verdict"], "by": r.get("worker") or "crew",
                    "text": str(rp.get("result") or r.get("summary") or "")[:400]}
    v = {"APPROVED": "approve", "CHANGES_REQUESTED": "changes_requested"}.get(str(decision or "").upper())
    return {"verdict": v or "none", "by": "GitHub" if v else "", "text": ""}


def item(project, raw):
    """gh's JSON of one PR -> (the inbox item, the extras act() needs)"""
    branch = str(raw.get("headRefName") or "")
    ci = ci_state(raw.get("statusCheckRollup"))
    fork = bool(raw.get("isCrossRepository"))
    rv = review_of(project, "" if fork else branch, raw.get("reviewDecision"))    # a fork's branch name proves nothing
    deploys = deploys_on_merge(project)
    level, why = risk({"ci": ci, "additions": raw.get("additions"), "deletions": raw.get("deletions"), "deploys": deploys,
                       "changed_files": raw.get("changedFiles"), "review": rv, "fork": fork}, raw.get("files"), project)
    url, draft = str(raw.get("url") or ""), bool(raw.get("isDraft"))
    it = {"project": project, "alias": crew.alias_of(project), "number": int(raw["number"]), "title": raw.get("title") or "",
          "url": url, "diff_url": url + "/files", "branch": branch, "author": (raw.get("author") or {}).get("login") or "",
          "updated": raw.get("updatedAt") or "", "draft": draft, "summary": summary(raw.get("body"), raw.get("title")),
          "ci": ci, "review": rv, "risk": level, "risk_why": why, "deploys": deploys,
          "luna_can_approve": level == "low" and not deploys and ci == "passed" and not draft}
    return it, {"head": raw.get("headRefOid") or "", "base": raw.get("baseRefName") or "",
                "state": str(raw.get("state") or "OPEN").upper(), "mergeable": str(raw.get("mergeable") or "").upper()}


# ---------------------------------------------------------------- the inbox
def projects():
    """the local crew projects: {name: folder}"""
    live = crew.roster()
    out = {}
    for name, p in core.load_projects().items():
        if p.get("host") or name.startswith("_") or p.get("github") is False or not (p.get("crew") or live.get(name)): continue
        d = core.pdir(name)
        if d and core.git_root(d): out[name] = d
    return out

def _list(entry):
    name, d = entry
    try:
        rows = json.loads(gh(d, "pr", "list", "--state", "open", "--limit", "50", "--json", FIELDS) or "[]")
        return [item(name, r)[0] for r in rows], None
    except GhError as e: return [], {"project": name, "message": str(e)}
    except Exception as e: return [], {"project": name, "message": f"could not read the PRs ({type(e).__name__})"}

def fetch(force=False):
    """{"prs": [items], "errors": [{project, message}]} of all crew projects, asked in parallel, cached ~60 s"""
    with _lock:
        if not force and _cache["data"] is not None and time.time() - _cache["ts"] < CACHE_S: return _cache["data"]
        todo = list(projects().items())
        with ThreadPoolExecutor(max_workers=8) as ex: got = list(ex.map(_list, todo))
        seen, items = set(), []
        for rows, _ in got:                                       # two projects on one repository: listed once
            for it in rows:
                if it["url"] in seen: continue
                seen.add(it["url"]); items.append(it)
        items.sort(key=lambda x: x["updated"], reverse=True)
        data = {"prs": items, "errors": [e for _, e in got if e]}
        _cache.update(ts=time.time(), data=data)
        return data

def inbox(project=None, force=False):
    p = (crew.project_of(project) or project) if project else None
    return [x for x in fetch(force)["prs"] if not p or x["project"] == p]

def clear_cache():
    _cache.update(ts=0.0, data=None)


# ---------------------------------------------------------------- actions
def _no(msg): return {"ok": False, "message": msg}

def _tell(project, who, text, wake=True):
    """post on the project channel and (wake) hand it to the leader; -> "" or a warning: the GitHub action is done"""
    try:
        if wake: crew.wake(project, who, text)
        else: core.team_post(project, who, "all", text, kind="crew")
        return ""
    except Exception as e: return f" Warning: I could not tell the team ({str(e)[:120]})."

def act(project, number, action, who, comment=""):
    """approve | fix | reject one PR, by Kleber (core.HUMAN) or Luna -> {"ok", "message"}; never raises"""
    try: return _act(project, number, action, who, comment)
    except GhError as e: return _no(f"GitHub said no: {e}")
    except Exception as e: return _no(f"It did not work: {type(e).__name__}: {str(e)[:200]}")
    finally: clear_cache()

def _act(project, number, action, who, comment):
    action, comment = str(action or "").strip().lower(), str(comment or "").strip()[:4000]
    if who not in (core.HUMAN, LUNA): return _no("Only Kleber and Luna can act on pull requests.")
    if action not in ACTIONS: return _no("The action must be approve, fix or reject.")
    name = str(project or "").strip()
    name = name if name in core.load_projects() else crew.project_of(name)
    d = projects().get(name or "")
    if not d: return _no("I do not know this crew project.")
    num = str(number).strip().lstrip("#")
    if not num.isdigit() or not int(num): return _no("The PR number is not valid.")
    if action == "fix" and not comment: return _no("Write a comment: what must change?")

    raw = json.loads(gh(d, "pr", "view", num, "--json", FIELDS + ",state,mergeable") or "{}")   # fresh, never cached
    pr, x = item(name, raw)
    if x["state"] != "OPEN": return _no(f"PR #{num} is not open ({x['state'].lower()}).")
    boss = "Kleber" if who == core.HUMAN else "Luna"

    if action == "fix":
        gh(d, "pr", "comment", num, "--body", f"{boss} asks for changes:\n\n{comment}")
        warn = _tell(name, who, f"{boss} asks for changes on PR #{num}: {comment}\nSend a worker to fix the same branch "
                                f"({pr['branch']}), push to it, do not open a new PR. {pr['url']}")
        return {"ok": True, "message": f"Comment sent on PR #{num}. The leader of {pr['alias']} was told to fix it." + warn}

    if action == "reject":
        gh(d, "pr", "close", num, *(["--comment", comment] if comment else []))
        warn = _tell(name, who, f"{boss} rejected PR #{num} ({pr['title']}) and closed it."
                                + (f" Reason: {comment}" if comment else "") + f" {pr['url']}")
        return {"ok": True, "message": f"PR #{num} is closed." + warn}

    if pr["draft"]: return _no(f"PR #{num} is still a draft.")
    if who == LUNA and not pr["luna_can_approve"]:
        return _no(f"Luna cannot approve PR #{num}: {pr['risk_why']} (risk {pr['risk']}). Kleber must decide.")
    if pr["ci"] == "failed": return _no(f"PR #{num} was not merged: CI failed.")
    if x["mergeable"] == "CONFLICTING": return _no(f"PR #{num} has merge conflicts. Use 'fix' to ask for a new version.")
    # never squash, never delete the branch; the head must still be the one we judged
    gh(d, "pr", "merge", num, "--merge", *(["--match-head-commit", x["head"]] if x["head"] else []), timeout=90)

    if who == LUNA:
        warn = _tell(name, who, f"Luna approved PR #{num} (low risk: {pr['risk_why']})", wake=False)
        warn = _tell(name, who, f"PR #{num} ({pr['title']}) was approved by Luna and merged into {x['base']}. Pull and "
                                f"continue. Do NOT deploy or tag a release for it. {pr['url']}") or warn
        return {"ok": True, "message": f"PR #{num} is merged. Nothing was deployed." + warn}
    warn = _tell(name, who, f"Kleber approved PR #{num} ({pr['title']}); it is merged into {x['base']}. Pull and continue. "
                            "If this project has a deploy rule (merge or tag), follow it now: Kleber's approval covers "
                            f"this change; check that the deploy works. {pr['url']}")
    more = " The merge starts a production deploy." if pr["deploys"] else " The leader will follow the deploy rule, if any."
    return {"ok": True, "message": f"PR #{num} is merged.{more}" + warn}


# ---------------------------------------------------------------- CLI
def table(data):
    rows = data["prs"]
    out = [f"{'PROJECT':<12} {'PR':>5}  {'RISK':<6} {'CI':<7} {'REVIEW':<8} {'LUNA':<4}  TITLE"]
    for x in rows:
        rv = {"approve": "ok", "changes_requested": "changes"}.get(x["review"]["verdict"], "-")
        out.append(f"{x['alias']:<12.12} {'#' + str(x['number']):>5}  {x['risk']:<6} {x['ci']:<7} {rv:<8} "
                   f"{'yes' if x['luna_can_approve'] else 'no':<4}  {x['title'][:60]}{' (draft)' if x['draft'] else ''}")
    if not rows: out = ["No open pull requests."]
    out += [f"! {e['project']}: {e['message']}" for e in data["errors"]]
    return "\n".join(out)
