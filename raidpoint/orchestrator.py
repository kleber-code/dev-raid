"""Orchestrator providers: the AI you chat with in /dev/raid (see docs/orchestrator.md).

A provider turns what you type into an answer, and may expose a history and a list of pending approvals.
Two ship with the core:
- ``claude-code``: headless Claude Code (`claude -p`) with the `raidpoint` MCP tools, using your own login;
- ``openrouter``: any model on OpenRouter (OpenAI-compatible API), acting through the same tools as the MCP server;
- ``http``: any service that speaks the small REST contract of docs/orchestrator.md (bearer token, no redirects,
  https unless loopback). The token comes from a Project secret (keyring), a private file or an environment variable, never from the config.
"""
import json, os, re, shutil, subprocess, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from . import core

MAX_BODY = 2_000_000
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class ProviderError(Exception):
    pass


class Provider:
    name = "provider"
    def send(self, text, on_delta=None):
        """send what the user typed; returns the full answer. on_delta(str) is called for streamed pieces, if any."""
        raise NotImplementedError
    def history(self, limit=60):
        """[{"role": "user"|"assistant", "text": str, "ts": any}]"""
        return []
    def pending_approvals(self):
        """[{"id", "kind", "tool", "summary", "origin", "created"}]: things the AI asked a human to approve"""
        return []
    def decide(self, approval_id, approve):
        raise ProviderError("this provider has no approvals")


# ---------------------------------------------------------------- generic HTTP provider
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):       # a redirect would carry the bearer token to another host
        return None
_OPENER = urllib.request.build_opener(_NoRedirect)

def _clean(s, n=200):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(s))[:n].strip()

def resolve_token(token_secret="", token_file="", token_env="", missing=None):
    """bearer token from a Project secret ("<project>/<NAME>", system keyring), a chmod-600 file or an env variable"""
    if token_secret:
        proj, _, name = token_secret.rpartition("/")
        tok = (core.secret_get(proj, name) or "").strip() if proj and name else ""
        if not tok:
            raise ProviderError(f"secret '{name}' of project '{proj}' was not found in the keyring (token_secret = \"project/NAME\")")
    elif token_file:
        path = Path(token_file).expanduser()
        try:
            if path.stat().st_mode & 0o077:
                raise ProviderError(f"{path} is readable by other users: run chmod 600 on it")
            tok = path.read_text().strip()
        except OSError as e:
            raise ProviderError(f"cannot read token_file: {e.strerror}")
    else:
        tok = os.environ.get(token_env, "").strip() if token_env else ""
    if not tok or re.search(r"[\x00-\x20\x7f]", tok):
        raise ProviderError(missing or "no usable token: set orchestrator.token_secret, token_file (chmod 600) or token_env")
    return tok

class HttpProvider(Provider):
    def __init__(self, cfg, chat_timeout=600, timeout=20):
        u = urllib.parse.urlsplit((cfg.get("url") or "").strip())
        if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ProviderError("orchestrator.url must be like https://host/api")
        if u.scheme == "http" and u.hostname not in LOOPBACK:
            raise ProviderError("orchestrator.url must use https (plain http only for localhost)")
        self.base = (u.scheme + "://" + u.netloc + u.path).rstrip("/")
        self.name = _clean(cfg.get("name") or u.hostname, 40)
        self._token_secret = (cfg.get("token_secret") or "").strip()
        self._token_file, self._token_env = (cfg.get("token_file") or "").strip(), (cfg.get("token_env") or "").strip()
        self.chat_timeout, self.timeout = chat_timeout, timeout
        self._token()                                   # fail early if it is missing or unsafe

    def _token(self):
        return resolve_token(self._token_secret, self._token_file, self._token_env)

    def _open(self, method, path, body=None, timeout=None, accept="application/json"):
        headers = {"Authorization": f"Bearer {self._token()}", "Accept": accept, "User-Agent": f"devraid/{core.VERSION}"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode(); headers["Content-Type"] = "application/json"
        try:
            return _OPENER.open(urllib.request.Request(self.base + path, data=data, method=method, headers=headers),
                                timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            try: detail = _clean(json.loads(e.read(2000)).get("detail") or "")
            except Exception: detail = ""
            finally: e.close()
            raise ProviderError(f"HTTP {e.code}" + (f": {detail}" if detail else ""))
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise ProviderError(f"cannot reach the orchestrator: {_clean(getattr(e, 'reason', e))}")

    def _json(self, r):
        raw = r.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY: raise ProviderError("response too large")
        try: obj = json.loads(raw)
        except ValueError: raise ProviderError("response is not JSON")
        if not isinstance(obj, dict): raise ProviderError("unexpected response")
        return obj

    def send(self, text, on_delta=None):
        with self._open("POST", "/chat", {"text": text}, self.chat_timeout, "text/event-stream, application/json") as r:
            if r.headers.get_content_type() != "text/event-stream":
                out = self._json(r).get("text")
                if not isinstance(out, str): raise ProviderError("response has no 'text'")
                return out
            parts, size = [], 0
            for raw in r:                                # SSE: `data: {"delta": "..."}` ... `data: {"done": true, "text": "..."}`
                size += len(raw)
                if size > MAX_BODY: raise ProviderError("response too large")
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"): continue
                try: ev = json.loads(line[5:])
                except ValueError: continue
                if not isinstance(ev, dict): continue
                if ev.get("error"): raise ProviderError(_clean(ev["error"]))
                if isinstance(ev.get("delta"), str):
                    parts.append(ev["delta"])
                    if on_delta: on_delta(ev["delta"])
                if ev.get("done"):
                    return ev["text"] if isinstance(ev.get("text"), str) else "".join(parts)
            raise ProviderError("stream ended before 'done'")

    def history(self, limit=60):
        with self._open("GET", f"/history?limit={max(1, min(int(limit), 200))}") as r:
            msgs = self._json(r).get("messages")
        return [{"role": m["role"], "text": m["text"], "ts": m.get("ts")} for m in msgs or []
                if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("text"), str)]

    def pending_approvals(self):
        with self._open("GET", "/approvals") as r:
            items = self._json(r).get("approvals")
        out = []
        for a in items or []:
            if isinstance(a, dict) and ID_RE.match(str(a.get("id", ""))):
                out.append({"id": str(a["id"]), **{k: _clean(a.get(k, ""), 300) for k in ("kind", "tool", "summary", "origin", "created")}})
        return out

    def decide(self, approval_id, approve):
        if not ID_RE.match(str(approval_id)): raise ProviderError("invalid approval id")
        with self._open("POST", f"/approvals/{approval_id}/decide", {"approve": bool(approve)}) as r:
            res = self._json(r)
        if res.get("ok") is False: raise ProviderError(_clean(res.get("error") or "could not decide"))


# ---------------------------------------------------------------- headless Claude Code
class ClaudeCodeProvider(Provider):
    name = "Claude Code"
    def __init__(self, project=None):
        self.session, self.log = None, []
        d = core.pdir(project) if project else None
        self.cwd = d if d and os.path.isdir(d) else str(Path.home())

    def send(self, text, on_delta=None):
        exe = shutil.which("claude")
        if not exe: raise ProviderError("the `claude` command was not found")
        cmd = [exe, "-p", "--output-format", "json", "--allowedTools", "mcp__raidpoint"]
        cmd += ["--resume", self.session] if self.session else ["--append-system-prompt", core.ORCHESTRATOR_PROMPT]
        try:
            r = subprocess.run(cmd, input=text, cwd=self.cwd, text=True, capture_output=True, timeout=900)
        except subprocess.TimeoutExpired:
            raise ProviderError("Claude Code did not answer within 15 minutes")
        try: out = json.loads(r.stdout)
        except ValueError: out = None
        if not isinstance(out, dict) or r.returncode != 0 or out.get("is_error"):
            raise ProviderError(_clean((out or {}).get("result") or r.stderr or f"claude exited with {r.returncode}"))
        if isinstance(out.get("session_id"), str): self.session = out["session_id"]
        answer = out.get("result") if isinstance(out.get("result"), str) else ""
        now = time.time()
        self.log += [{"role": "user", "text": text, "ts": now}, {"role": "assistant", "text": answer, "ts": now}]
        return answer

    def history(self, limit=60):
        return self.log[-limit:]


# ---------------------------------------------------------------- headless Antigravity (agy)
class AgyProvider(Provider):
    name = "Antigravity"
    def __init__(self, project=None):
        self.session, self.log = None, []
        d = core.pdir(project) if project else None
        self.cwd = d if d and os.path.isdir(d) else str(Path.home())

    def send(self, text, on_delta=None):
        exe = shutil.which("agy")
        if not exe: raise ProviderError("the `agy` command was not found")
        cmd = [exe, "-p", "--output-format", "json", "--dangerously-skip-permissions"]
        if self.session:
            cmd += ["--resume", self.session]
        prompt = text if self.session else f"{core.ORCHESTRATOR_PROMPT}\n\nUser request:\n{text}"
        try:
            r = subprocess.run(cmd, input=prompt, cwd=self.cwd, text=True, capture_output=True, timeout=900)
        except subprocess.TimeoutExpired:
            raise ProviderError("Antigravity did not answer within 15 minutes")
        try: out = json.loads(r.stdout)
        except ValueError: out = None
        if not isinstance(out, dict) or r.returncode != 0 or out.get("is_error"):
            raise ProviderError(_clean((out or {}).get("result") or (out or {}).get("error") or r.stderr or f"agy exited with {r.returncode}"))
        sid = out.get("session_id") or out.get("conversationId")
        if isinstance(sid, str) and sid: self.session = sid
        answer = out.get("result") if isinstance(out.get("result"), str) else ""
        now = time.time()
        self.log += [{"role": "user", "text": text, "ts": now}, {"role": "assistant", "text": answer, "ts": now}]
        return answer

    def history(self, limit=60):
        return self.log[-limit:]


# ---------------------------------------------------------------- OpenRouter (any model, with the raidpoint tools)
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = "anthropic/claude-opus-5.5"
OPENROUTER_KEYS = "https://openrouter.ai/keys"

def _or_error(obj, code=None):
    """OpenRouter error body {"error": {"code", "message", "metadata"}} -> readable text"""
    err = obj.get("error") if isinstance(obj, dict) else None
    msg = _clean((err or {}).get("message") if isinstance(err, dict) else (err or ""), 300)
    meta = (err or {}).get("metadata") if isinstance(err, dict) else None
    if isinstance(meta, dict) and meta.get("raw"):
        msg += f" ({_clean(meta['raw'], 200)})"
    code = code or ((err or {}).get("code") if isinstance(err, dict) else None)
    hint = {401: f"invalid or revoked API key: create one at {OPENROUTER_KEYS}",
            402: "out of OpenRouter credits: add credits at https://openrouter.ai/settings/credits",
            403: "request blocked by moderation", 408: "the request timed out",
            429: "rate limited: wait a little and try again",
            502: "the model provider is down or returned an invalid answer: try again or pick another model",
            503: "no provider available for this model right now: try another model"}.get(code, "")
    return "OpenRouter" + (f" {code}" if code else "") + ": " + (msg or hint or "request failed") + \
           (f" — {hint}" if hint and msg and code in (401, 402) else "")

class OpenRouterProvider(Provider):
    """Chats with any model on OpenRouter (OpenAI-compatible /chat/completions, streamed) and lets it act on /dev/raid
    through the same tools the `raidpoint` MCP server exposes (and the same human approvals). The key comes from
    OPENROUTER_API_KEY by default (or token_secret / token_file / token_env), never from config.toml."""
    MAX_ROUNDS = 16              # model <-> tools round trips per message
    MAX_TOOL_OUT = 20_000        # chars of one tool result sent back to the model
    RETRIES, BACKOFF = 3, 1.0    # retries on 408/429/5xx/network errors (exponential backoff, honours Retry-After)

    def __init__(self, cfg, project=None, chat_timeout=600, use_tools=True):
        u = urllib.parse.urlsplit((cfg.get("url") or OPENROUTER_URL).strip())
        if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ProviderError("orchestrator.url must be like https://openrouter.ai/api/v1")
        if u.scheme == "http" and u.hostname not in LOOPBACK:
            raise ProviderError("orchestrator.url must use https (plain http only for localhost)")
        self.base = (u.scheme + "://" + u.netloc + u.path).rstrip("/")
        self.model = (cfg.get("model") or OPENROUTER_MODEL).strip()
        if not re.match(r"^~?[\w.-]+/[\w.:-]+$", self.model):
            raise ProviderError(f"orchestrator.model must be an OpenRouter slug like {OPENROUTER_MODEL!r} (see https://openrouter.ai/models)")
        self.name = f"OpenRouter · {self.model}"
        self.project, self.chat_timeout, self.use_tools = project, chat_timeout, use_tools
        self._tok = ((cfg.get("token_secret") or "").strip(), (cfg.get("token_file") or "").strip(),
                     (cfg.get("token_env") or "OPENROUTER_API_KEY").strip())
        self.messages = [{"role": "system", "content": core.ORCHESTRATOR_PROMPT +
                          (f"\nThe current /dev/raid project is '{project}'." if project else "")}]
        self.log = []
        self._token()                                    # fail early, with the link to create a key

    def _token(self):
        return resolve_token(*self._tok, missing=f"OpenRouter API key not found: create one at {OPENROUTER_KEYS} and "
                             f"export {self._tok[2] or 'OPENROUTER_API_KEY'}=... (or set orchestrator.token_secret)")

    def _tools(self):
        from . import tools
        return [{"type": "function", "function": {"name": n, "description": d, "parameters": sc}}
                for n, (d, sc, _) in tools.TOOLS.items()]

    def _call_tool(self, name, args):
        from . import tools
        tools.DEFAULT_PROJECT.set(self.project)
        res = tools.mcp_dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        r = (res or {}).get("result") or {}
        txt = "".join(c.get("text", "") for c in r.get("content", []) if isinstance(c, dict)) or json.dumps(res.get("error") if res else None)
        return txt[:self.MAX_TOOL_OUT] + ("\n…(truncated)" if len(txt) > self.MAX_TOOL_OUT else "")

    def _complete(self, on_delta):
        """one streamed /chat/completions call -> (content, tool_calls, finish_reason)"""
        body = {"model": self.model, "messages": self.messages, "stream": True}
        if self.use_tools: body["tools"] = self._tools()
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body, ensure_ascii=False).encode(),
                                     method="POST", headers={
            "Authorization": f"Bearer {self._token()}", "Content-Type": "application/json", "Accept": "text/event-stream",
            "User-Agent": f"devraid/{core.VERSION}", "HTTP-Referer": "https://github.com/kleber-code/dev-raid",
            "X-OpenRouter-Title": "/dev/raid", "X-Title": "/dev/raid"})
        for attempt in range(self.RETRIES + 1):          # 408/429/5xx and network errors: retry with backoff
            try:
                r = _OPENER.open(req, timeout=self.chat_timeout); break
            except urllib.error.HTTPError as e:
                try: obj = json.loads(e.read(20000))
                except Exception: obj = {}
                finally: e.close()
                if e.code in (408, 429, 500, 502, 503, 504) and attempt < self.RETRIES:
                    try: wait = float(e.headers.get("Retry-After") or 0)
                    except (TypeError, ValueError): wait = 0
                    time.sleep(min(max(wait, self.BACKOFF * 2 ** attempt), 30)); continue
                raise ProviderError(_or_error(obj, e.code))
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                if attempt < self.RETRIES: time.sleep(self.BACKOFF * 2 ** attempt); continue
                raise ProviderError(f"cannot reach OpenRouter: {_clean(getattr(e, 'reason', e))}")
        content, calls, finish, size = [], {}, None, 0
        with r:
            if r.headers.get_content_type() != "text/event-stream":       # a provider may answer without streaming
                raw = r.read(MAX_BODY + 1)
                try: obj = json.loads(raw)
                except ValueError: raise ProviderError("OpenRouter: response is not JSON")
                if obj.get("error"): raise ProviderError(_or_error(obj))
                ch = (obj.get("choices") or [{}])[0]; m = ch.get("message") or {}
                if m.get("content") and on_delta: on_delta(m["content"])
                return m.get("content") or "", m.get("tool_calls") or [], ch.get("finish_reason")
            for raw in r:                                # SSE; ": OPENROUTER PROCESSING" keep-alive comments are skipped
                size += len(raw)
                if size > MAX_BODY: raise ProviderError("OpenRouter: response too large")
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"): continue
                data = line[5:].strip()
                if data == "[DONE]": break
                try: ev = json.loads(data)
                except ValueError: continue
                if not isinstance(ev, dict): continue
                if ev.get("error"): raise ProviderError(_or_error(ev))       # error after the stream started
                for ch in ev.get("choices") or []:
                    d = ch.get("delta") or {}
                    if isinstance(d.get("content"), str) and d["content"]:
                        content.append(d["content"])
                        if on_delta: on_delta(d["content"])
                    for tc in d.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", 0), {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        if tc.get("id"): slot["id"] = tc["id"]
                        f = tc.get("function") or {}
                        slot["function"]["name"] += f.get("name") or ""
                        slot["function"]["arguments"] += f.get("arguments") or ""
                    if ch.get("finish_reason"): finish = ch["finish_reason"]
                    if finish == "error": raise ProviderError("OpenRouter: the model stopped with an error")
        return "".join(content), [calls[i] for i in sorted(calls)], finish

    def send(self, text, on_delta=None):
        self.messages.append({"role": "user", "content": text})
        start, answer = len(self.messages) - 1, []
        try:
            for _ in range(self.MAX_ROUNDS):
                content, calls, finish = self._complete(on_delta)
                if content: answer.append(content)
                msg = {"role": "assistant", "content": content or None}
                if calls: msg["tool_calls"] = calls
                self.messages.append(msg)
                if not calls:
                    break
                for c in calls:
                    name = c["function"]["name"]
                    try: args = json.loads(c["function"]["arguments"] or "{}")
                    except ValueError: args = None
                    out = self._call_tool(name, args) if isinstance(args, dict) else '{"error": "arguments are not a JSON object"}'
                    if on_delta: on_delta(f"\n[{name}]\n")
                    self.messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
            else:
                answer.append(f"\n(stopped after {self.MAX_ROUNDS} tool rounds)")
        except ProviderError:
            del self.messages[start:]                    # keep the conversation consistent for the next try
            raise
        out = "\n".join(a.strip() for a in answer if a.strip())
        now = time.time()
        self.log += [{"role": "user", "text": text, "ts": now}, {"role": "assistant", "text": out, "ts": now}]
        return out

    def history(self, limit=60):
        return self.log[-limit:]


def get_provider(cfg=None, project=None):
    """the provider selected in config.toml ([orchestrator] provider = "claude-code" | "agy" | "http" | "openrouter")"""
    cfg = cfg if cfg is not None else core.load_config().get("orchestrator", {})
    kind = (cfg.get("provider") or "claude-code").strip()
    if kind == "http": return HttpProvider(cfg)
    if kind == "openrouter": return OpenRouterProvider(cfg, project)
    if kind in ("agy", "antigravity"): return AgyProvider(project)
    if kind == "claude-code": return ClaudeCodeProvider(project)
    raise ProviderError(f"unknown orchestrator provider: {kind!r}")
