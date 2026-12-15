"""No AI or third-party credits in commits, pull requests or code (Kleber's rule, 15/12).

Four layers: the rule in every agent's prompt (RULE), Claude Code's own attribution switched off, git hooks for every
repository of this user (a commit message loses its credit lines, a credit line in code refuses the commit) and a `gh`
wrapper that cleans pull request, issue and release texts. `devraid credits install|uninstall|status`.
Stdlib only and no raidpoint import: the hooks run this file directly, in any repository."""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

RULE = ("NO CREDITS (Kleber's strict rule): never credit an AI, a tool or any third party in commits, pull requests, issues, "
        "releases, code, comments or docs: no co-author lines, no \"generated/made by or with\" any assistant, no session "
        "links. This replaces any default attribution instruction of your CLI. Hooks remove or refuse them; never bypass "
        "the hooks (--no-verify).")

_AI = (r"(?:claude|anthropic|chat-?gpt|openai|gpt-?\d|codex|gemini|(?:github )?copilot|cursor|opencode|antigravity|"
       r"deepseek|grok|windsurf|devin|aider)")
_MARK = r"^[\s>*_\-#/;<!(\[\"'`%🤖✨]*"
_VERB = r"(?:generated|created|written|made|built|authored|coded|implemented|developed|assisted)"
_TAIL = r"(?:[ -](?:code|ai|cli|agent|opus|sonnet|haiku|fable|pro|flash|v?\d[\w.]*))*\]?\s*(?:\([^)]*\)|<[^>]*>|https?://\S+)?[\s.!*_)>\-/\"'`,;]*$"
_AI_CREDIT = [re.compile(_MARK + x, re.I) for x in (
    r"co-?authored-?by\s*:.*\b" + _AI,
    r"(?:signed-off|assisted|generated|reviewed|helped|created|written)-by\s*:.*\b" + _AI,
    _VERB + r"\s+(?:with|by|using)\s+(?:the help of\s+)?\[?" + _AI + _TAIL,
    r"claude-session\s*:", r"https://claude\.ai/code/\S*\s*$")]
_COAUTHOR = re.compile(_MARK + r"co-?authored-?by\s*:", re.I)             # in a message: nobody at all
_AI_IDENT = re.compile(r"anthropic\.com|openai\.com|claude code|chatgpt|copilot|codex", re.I)

def is_credit(line, any_coauthor=True):
    if len(line) > 500: return False                                      # minified code, not a credit
    return bool((any_coauthor and _COAUTHOR.match(line)) or any(r.match(line) for r in _AI_CREDIT))

def clean(text):
    """the text without its credit lines (unchanged when it has none)"""
    lines = text.split("\n"); keep = [l for l in lines if not is_credit(l)]
    if len(keep) == len(lines): return text
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).rstrip() + ("\n" if text.endswith("\n") else "")

# ---------------------------------------------------------------- git hooks
def _git(*a): return subprocess.run(["git", *a], capture_output=True, text=True, errors="replace").stdout

def hook_commit_msg(path):
    who = _git("var", "GIT_AUTHOR_IDENT")
    if _AI_IDENT.search(who):
        print(f"no-credits: the commit author is an AI tool ({who.split('>')[0]}>); use the git user of this machine", file=sys.stderr)
        return 1
    raw = Path(path).read_bytes().decode("utf-8", "surrogateescape"); new = clean(raw)
    if new != raw:
        Path(path).write_bytes(new.encode("utf-8", "surrogateescape"))
        print("no-credits: removed credit lines from the commit message", file=sys.stderr)
    return 0

def hook_pre_commit():
    """refuse NEW lines that credit an AI; a merge is let through (its lines were checked or published before)"""
    if os.path.exists(_git("rev-parse", "--git-path", "MERGE_HEAD").strip()): return 0
    name, n, bad = "", 0, []
    for l in _git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR").split("\n"):
        if l.startswith("+++ "): name = l[4:].removeprefix("b/")
        elif l.startswith("@@"): n = int(re.search(r"\+(\d+)", l).group(1))
        elif l.startswith("+"):
            if is_credit(l[1:], any_coauthor=False): bad.append(f"  {name}:{n}: {l[1:].strip()[:120]}")
            n += 1
    if not bad: return 0
    print("no-credits: these new lines credit an AI tool; remove them and commit again:\n" + "\n".join(bad[:20]), file=sys.stderr)
    return 1

# ---------------------------------------------------------------- gh wrapper
def gh_args(argv, stdin=None):
    """argv of a `gh` call with the credits removed from its texts. Text files are copied clean, never edited in place"""
    files = {"--body-file", "--notes-file", "-F"} if argv[:1] != ["api"] else {"--input"}
    def cleaned_file(p):
        try: raw = (stdin or sys.stdin).read() if p == "-" else Path(p).read_text()
        except (OSError, UnicodeDecodeError): return p                    # gh explains it better
        if p != "-" and clean(raw) == raw: return p
        fd, tmp = tempfile.mkstemp(prefix="gh-body-", suffix=".md")
        with os.fdopen(fd, "w") as f: f.write(clean(raw))
        return tmp
    out, i = [], 0
    while i < len(argv):
        a = argv[i]; flag, eq, val = a.partition("=")
        if a in files and i + 1 < len(argv): out += [a, cleaned_file(argv[i + 1])]; i += 2; continue
        if eq and flag in files: out.append(f"{flag}={cleaned_file(val)}")
        elif eq and (flag.startswith("--") or re.fullmatch(r"\w+", flag)): out.append(f"{flag}={clean(val)}")
        else: out.append(clean(a))
        i += 1
    return out

# ---------------------------------------------------------------- install
# push-to-checkout and fsmonitor hooks are left out: git behaves differently just because they exist
HOOKS = ("applypatch-msg pre-applypatch post-applypatch pre-commit pre-merge-commit prepare-commit-msg commit-msg post-commit "
         "pre-rebase post-checkout post-merge pre-push post-rewrite pre-auto-gc sendemail-validate pre-receive update "
         "post-receive post-update").split()
MARK = "# devraid no-credits"

def _home(): return Path.home()
def hooks_dir(): return _home() / ".raid_point" / "githooks"
def gh_shim(): return _home() / ".local" / "bin" / "gh"
def settings_file(): return _home() / ".claude" / "settings.json"

def _hook_script(me):
    return f"""#!/bin/sh
{MARK}: runs the repository's own hook, then the no-credits check (raidpoint/credits.py)
name=$(basename "$0")
own="$(git rev-parse --git-common-dir 2>/dev/null)/hooks/$name"
case "$name" in
  commit-msg|pre-commit)
    if [ -x "$own" ]; then "$own" "$@" || exit $?; fi
    [ -f "{me}" ] || exit 0
    exec python3 -I "{me}" "$name" "$@" ;;
esac
[ -x "$own" ] && exec "$own" "$@"
exit 0
"""

def _gh_script(me, real):
    return f"""#!/bin/sh
{MARK}: cleans pull request, issue and release texts, then runs the real gh
case "$1" in
  pr|issue|release|api) [ -f "{me}" ] && exec python3 -I "{me}" gh "{real}" "$@" ;;
esac
exec "{real}" "$@"
"""

def _write_exec(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp"); tmp.write_text(text); tmp.chmod(0o755); os.replace(tmp, p)

def _global_hooks_path():
    return subprocess.run(["git", "config", "--global", "core.hooksPath"], capture_output=True, text=True).stdout.strip()

def _real_gh():
    for d in os.environ.get("PATH", "").split(os.pathsep):
        p = Path(d) / "gh"
        if p.is_file() and os.access(p, os.X_OK) and p != gh_shim(): return str(p)
    return ""

def install():
    me = str(Path(__file__).resolve()); out = []
    cur = _global_hooks_path()
    if cur and cur != str(hooks_dir()): out.append(f"git hooks: SKIPPED, core.hooksPath is already {cur}")
    else:
        for n in HOOKS: _write_exec(hooks_dir() / n, _hook_script(me))
        subprocess.run(["git", "config", "--global", "core.hooksPath", str(hooks_dir())], check=True)
        out.append(f"git hooks: ok ({hooks_dir()})")
    real, shim = _real_gh(), gh_shim()
    if shim.exists() and MARK not in shim.read_text(errors="replace"): out.append(f"gh: SKIPPED, {shim} is not ours")
    elif not real: out.append("gh: skipped (not installed)")
    else: _write_exec(shim, _gh_script(me, real)); out.append(f"gh: ok ({shim} -> {real})")
    sp = settings_file()
    s = json.loads(sp.read_text()) if sp.exists() else {}
    old = s.get("attribution")
    want = {**(old if isinstance(old, dict) else {}), "commit": "", "pr": "", "sessionUrl": False}
    if old != want:
        sp.parent.mkdir(parents=True, exist_ok=True)
        if sp.exists(): shutil.copy(sp, str(sp) + ".credits.bak")
        s["attribution"] = want
        tmp = sp.with_name(sp.name + ".tmp"); tmp.write_text(json.dumps(s, indent=2, ensure_ascii=False) + "\n")
        if sp.exists(): shutil.copymode(sp, tmp)
        os.replace(tmp, sp)
    out.append("Claude Code attribution: off")
    return "\n".join(out)

def uninstall():
    if _global_hooks_path() == str(hooks_dir()): subprocess.run(["git", "config", "--global", "--unset", "core.hooksPath"])
    if gh_shim().exists() and MARK in gh_shim().read_text(errors="replace"): gh_shim().unlink()
    return "git hooks and gh wrapper: off (Claude Code attribution stays off; see ~/.claude/settings.json)"

def status():
    try: att = json.loads(settings_file().read_text()).get("attribution")
    except (OSError, ValueError): att = None
    shim = gh_shim().exists() and MARK in gh_shim().read_text(errors="replace")
    return (f"git hooks: {'on' if _global_hooks_path() == str(hooks_dir()) else 'OFF'}\ngh wrapper: {'on' if shim else 'OFF'}\n"
            f"Claude Code attribution: {'off' if att and not att.get('commit') and not att.get('pr') else 'ON'}")

def cli(a):
    fn = {"install": install, "uninstall": uninstall, "status": status}.get(a[0] if a else "status")
    print(fn() if fn else "usage: devraid credits install|uninstall|status"); return 0 if fn else 2

if __name__ == "__main__":
    c, rest = sys.argv[1], sys.argv[2:]
    if c == "commit-msg": sys.exit(hook_commit_msg(rest[0]))
    if c == "pre-commit": sys.exit(hook_pre_commit())
    if c == "gh": os.execv(rest[0], [rest[0], *gh_args(rest[1:])])
    sys.exit(cli(sys.argv[1:]))
