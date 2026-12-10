"""Connectors (n8n-style integrations, CLI first): Google, GitHub, Proton Mail, Proton Pass, WhatsApp Hub.

Each one answers status() -> {ok, detail, account} (fast, read-only, never prompts, no secret in the answer) and
login_steps() -> the exact shell commands the human runs ONCE; /dev/raid never runs an interactive login itself.
token() hands the credential to Python code (part 2); it is never printed by `devraid connect`.

Config (config.toml, all optional): [connectors.google] client_id_file, quota_project; [connectors.proton-mail] host,
imap_port, smtp_port, password_secret, account; [connectors.whatsapp] url, channel, token_secret.
A *_secret is "NAME" or "<project>/<NAME>"; a plain NAME is looked up in the machine-wide "_global" secrets, then in
the 'dev-raid' project. Stdlib only."""
import hashlib, hmac, json, os, shlex, shutil, socket, subprocess, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from . import core

TIMEOUT = 5
GLOBAL = "_global"                 # same machine-wide secret namespace as llm.GLOBAL
SCOPES = ("openid",
          "https://www.googleapis.com/auth/userinfo.email",
          "https://www.googleapis.com/auth/cloud-platform",
          "https://www.googleapis.com/auth/gmail.modify",
          "https://www.googleapis.com/auth/calendar")
WHATSAPP_URL = "http://127.0.0.1:3333"
SIGNATURE_WINDOW = 300             # seconds


class ConnectorError(Exception):
    pass


def config(name):
    c = (core.load_config().get("connectors") or {})
    s = c.get(name) if isinstance(c, dict) else None
    return s if isinstance(s, dict) else {}


def run(argv, timeout=TIMEOUT):
    """read-only CLI call that can never prompt -> (exit code, stdout, stderr); code None = missing or timed out"""
    env = {**os.environ, "CLOUDSDK_CORE_DISABLE_PROMPTS": "1", "GH_PROMPT_DISABLED": "1"}
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {timeout}s"
    except OSError as e:
        return None, "", e.strerror or "cannot run"
    return p.returncode, p.stdout, p.stderr


def find_secret(ref):
    """'NAME' or 'project/NAME' -> (value, 'project/NAME') or (None, where it should go)"""
    proj, _, name = ref.rpartition("/")
    for p in ([proj] if proj else [GLOBAL, "dev-raid"]):
        try: v = (core.secret_get(p, name) or "").strip()
        except Exception: v = ""
        if v: return v, f"{p}/{name}"
    return None, f"{proj or GLOBAL}/{name}"


def _secret_set_cmd(ref):
    proj, _, name = ref.rpartition("/")
    return f"devraid secret set {shlex.quote(proj or GLOBAL)} {shlex.quote(name)}"


def _result(ok, detail, account=None):
    return {"ok": bool(ok), "detail": detail, "account": account}


class Connector:
    name = description = cli = install_hint = ""

    def installed(self):
        return shutil.which(self.cli) is not None if self.cli else True

    def status(self):
        if not self.installed():
            return _result(False, f"{self.cli} is not installed: {self.install_hint}")
        try:
            return self._status()
        except Exception as e:                       # one broken connector never breaks the whole list
            return _result(False, f"status failed: {type(e).__name__}")

    def _status(self):
        raise NotImplementedError

    def login_steps(self):
        raise NotImplementedError

    def token(self):
        raise ConnectorError(f"{self.name} has no token: use the {self.cli} CLI")

    def _cli_token(self, argv):
        code, out, _ = run(argv)
        if code != 0 or not out.strip():
            raise ConnectorError(f"{self.name} is not logged in: devraid connect login {self.name}")
        return out.strip()


class Google(Connector):
    name, cli = "google", "gcloud"
    description = "Gmail, Calendar and Cloud APIs through gcloud Application Default Credentials"
    install_hint = "https://cloud.google.com/sdk/docs/install"

    def client_id_file(self):
        return os.path.expanduser(str(config(self.name).get("client_id_file") or core.HOME / "secrets" / "google_oauth_client.json"))

    def has_adc(self):
        gdir = os.environ.get("CLOUDSDK_CONFIG") or str(Path.home() / ".config" / "gcloud")
        return bool(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")) or \
            os.path.isfile(os.path.join(gdir, "application_default_credentials.json"))

    def _status(self):
        code, out, _ = run(["gcloud", "auth", "list", "--format=json"])
        account = None
        if code == 0:
            try: account = next((a.get("account") for a in json.loads(out or "[]") if a.get("status") == "ACTIVE"), None)
            except (ValueError, AttributeError): pass
        # without any credentials file gcloud probes the GCE metadata server for ~12s, so don't even ask
        code, out, err = run(["gcloud", "auth", "application-default", "print-access-token"]) if self.has_adc() else (1, "", "")
        if code == 0 and out.strip():
            return _result(True, "Application Default Credentials work (scopes not checked)", account)
        if code is None:
            return _result(False, f"gcloud {err}", account)
        extra = "" if os.path.isfile(self.client_id_file()) else f"; OAuth client file missing: {self.client_id_file()}"
        return _result(False, "not logged in (no Application Default Credentials)" + extra, account)

    def login_steps(self):
        f = shlex.quote(self.client_id_file())
        project = str(config(self.name).get("quota_project") or "<PROJECT_ID>")
        return [
            "# 1. Once, in https://console.cloud.google.com (pick or create a project, note its PROJECT_ID):",
            "#    APIs & Services > Library: enable 'Gmail API' and 'Google Calendar API'",
            "#    OAuth consent screen: External, add your Google account as a test user",
            "#    then 'Publish app' (In production): in Testing mode this login expires every 7 days",
            "#    Credentials > Create credentials > OAuth client ID > 'Desktop app' > Download JSON",
            "# 2. Copy that JSON to this machine (run the scp on the computer that downloaded it):",
            f"mkdir -p {shlex.quote(os.path.dirname(self.client_id_file()))}",
            f"#    scp client_secret_*.json <vps>:{f}",
            f"chmod 600 {f}",
            "# 3. Log in. gcloud prints a 'gcloud auth application-default login --remote-bootstrap=...' command:",
            "#    run it on a computer with a browser and gcloud, then paste its output back here.",
            "#    (--no-launch-browser does not work with your own OAuth client)",
            f"gcloud auth application-default login --no-browser --client-id-file={f} --scopes={','.join(SCOPES)}",
            "# 4. Bill API quota to that project (if gcloud asks for an account first: gcloud auth login --no-launch-browser)",
            f"gcloud auth application-default set-quota-project {project}",
            "devraid connect status google",
        ]

    def token(self):
        return self._cli_token(["gcloud", "auth", "application-default", "print-access-token"])


class GitHub(Connector):
    name, cli = "github", "gh"
    description = "Repositories, pull requests and Actions through the gh CLI"
    install_hint = "https://github.com/cli/cli#installation"

    def _status(self):
        code, out, err = run(["gh", "auth", "status", "--hostname", "github.com"])
        if code is None: return _result(False, f"gh {err}")
        if code != 0: return _result(False, "not logged in")
        m = __import__("re").search(r"Logged in to \S+ (?:account|as) (\S+)", out + err)
        return _result(True, "logged in", m.group(1) if m else None)

    def login_steps(self):
        return ["gh auth login --hostname github.com --git-protocol https --web", "devraid connect status github"]

    def token(self):
        return self._cli_token(["gh", "auth", "token", "--hostname", "github.com"])


def listening(host, port, timeout=2):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


class ProtonMail(Connector):
    name, cli = "proton-mail", "protonmail-bridge"
    description = "Proton Mail over IMAP/SMTP through Proton Mail Bridge (paid Proton plan)"
    install_hint = "https://proton.me/mail/bridge (the .deb package)"

    def settings(self):
        c = config(self.name)
        return {"host": str(c.get("host") or "127.0.0.1"), "imap_port": c.get("imap_port") or 1143,
                "smtp_port": c.get("smtp_port") or 1025, "account": str(c.get("account") or "") or None,
                "password_secret": str(c.get("password_secret") or "PROTON_BRIDGE_PASS")}

    def _status(self):
        s = self.settings()
        down = [f"{label} {s['host']}:{s[k]}" for label, k in (("IMAP", "imap_port"), ("SMTP", "smtp_port"))
                if not listening(s["host"], s[k])]
        value, where = find_secret(s["password_secret"])
        problems = ([f"bridge not listening on {', '.join(down)}"] if down else []) + \
                   ([] if value else [f"bridge password not stored (secret {where})"])
        return _result(not problems, "; ".join(problems) or f"bridge listening, password in secret {where}", s["account"])

    def login_steps(self):
        s = self.settings()
        unit = shlex.quote(str(core.APP_ROOT / "config" / "protonmail-bridge.service"))
        return [
            "# 1. Keychain for a server without a desktop: pass + a GPG key. The key has NO passphrase, so the service",
            "#    can read it alone (anyone who can act as this Linux user can read it too).",
            "gpg --batch --passphrase '' --quick-gen-key 'protonmail-bridge' default default never",
            "pass init protonmail-bridge",
            "# 2. Log in (only one Bridge can run: stop the service first if it exists)",
            "protonmail-bridge --cli",
            "#    inside it type:  login   (e-mail, password, 2FA)   then  info   (copy the bridge password)   then  exit",
            "# 3. Store the BRIDGE password (not your Proton password); you are asked for it, it is not echoed",
            _secret_set_cmd(s["password_secret"]),
            "# 4. Run the bridge as a user service",
            "mkdir -p ~/.config/systemd/user",
            f"cp {unit} ~/.config/systemd/user/",
            "systemctl --user daemon-reload",
            "systemctl --user enable --now protonmail-bridge.service",
            "loginctl enable-linger $USER",
            "devraid connect status proton-mail",
        ]

    def token(self):
        value, where = find_secret(self.settings()["password_secret"])
        if not value: raise ConnectorError(f"no bridge password: add the secret {where}")
        return value


class ProtonPass(Connector):
    name, cli = "proton-pass", "pass-cli"
    description = "Proton Pass vaults through the official pass-cli"
    install_hint = "curl -fsSL https://proton.me/download/pass-cli/install.sh | bash (needs curl and jq)"

    def _status(self):
        code, out, err = run(["pass-cli", "info"])
        if code is None: return _result(False, f"pass-cli {err}")
        if code != 0: return _result(False, "not logged in")
        m = __import__("re").search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", out)
        return _result(True, "logged in", m.group(0) if m else None)

    def login_steps(self):
        return [
            "# 1. Official install (needs curl and jq)",
            "curl -fsSL https://proton.me/download/pass-cli/install.sh | bash",
            "# 2. Log in: it prints a URL, open it in any browser",
            "pass-cli login",
            "pass-cli info",
            "# to verify: that the session survives a reboot on this server (see the pass-cli docs, key storage)",
            "devraid connect status proton-pass",
        ]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                                  # a redirect would carry the Authorization header elsewhere


def verify_signature(momento, body, signature, secret=None, now=None, window=SIGNATURE_WINDOW):
    """is this a WhatsApp Hub webhook? headers x-ukari-momento (unix seconds or milliseconds) and x-ukari-assinatura
    ("sha256=" + HMAC-SHA256(HUB_SECRET, momento + "." + raw body)), at most `window` seconds old or ahead"""
    secret = secret or WhatsApp().token()
    if not (momento and signature): return False
    try: ts = float(momento)
    except (TypeError, ValueError): return False
    if ts > 1e11: ts /= 1000
    if not abs((time.time() if now is None else now) - ts) <= window: return False      # `not <=` also rejects nan
    raw = body.encode() if isinstance(body, str) else body
    want = "sha256=" + hmac.new(secret.encode(), f"{momento}.".encode() + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), str(signature).encode())


class WhatsApp(Connector):
    """the WhatsApp Hub (a separate Baileys service, systemd `whatsapp-hub`, already paired). Its webhooks (one per
    channel) belong to Luna: never register or change one here."""
    name, cli = "whatsapp", ""
    description = "WhatsApp through Kleber's WhatsApp Hub"

    def settings(self):
        c = config(self.name)
        return {"url": str(c.get("url", WHATSAPP_URL)).rstrip("/"), "channel": str(c.get("channel") or ""),
                "token_secret": str(c.get("token_secret") or "HUB_SECRET")}

    def token(self):
        value, where = find_secret(self.settings()["token_secret"])
        if not value: raise ConnectorError(f"no hub token: add the secret {where}")
        return value

    def request(self, path, body=None, timeout=TIMEOUT, channel=None):
        """one call on a channel (default: the configured one) -> (http status, raw bytes)"""
        s = self.settings()
        s["channel"] = channel or s["channel"]
        if not (s["url"] and s["channel"]): raise ConnectorError("not configured: set [connectors.whatsapp] channel")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{s['url']}/canais/{urllib.parse.quote(s['channel'], safe='')}{path}", data=data,
                                     headers={"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""
        except (urllib.error.URLError, OSError) as e:
            raise ConnectorError(f"cannot reach the hub at {s['url']}: {getattr(e, 'reason', e)}")

    def send(self, para, texto, channel=None):
        """send a text to a jid (part 2) -> the message id"""
        code, raw = self.request("/enviar", {"para": para, "texto": texto}, timeout=30, channel=channel)
        if code >= 400: raise ConnectorError(f"the hub answered HTTP {code}")
        try:
            j = json.loads(raw or b"{}")
            return j.get("id") or j.get("messageId")
        except (ValueError, AttributeError):
            raise ConnectorError("the hub did not answer JSON")

    def _status(self):
        s = self.settings()
        if not (s["url"] and s["channel"]):
            return _result(False, "not configured: set [connectors.whatsapp] channel")
        try: code, _ = self.request("/contatos")
        except ConnectorError as e: return _result(False, str(e))
        if code >= 300:
            return _result(False, f"the hub answered HTTP {code}" + (" (wrong HUB_SECRET?)" if code in (401, 403) else ""), s["channel"])
        return _result(True, f"hub answers at {s['url']}", s["channel"])

    def login_steps(self):
        s = self.settings()
        return [
            "# No QR code: the hub is already paired. Add its token (HUB_SECRET of the whatsapp-hub service):",
            _secret_set_cmd(s["token_secret"]),
            "# and pick the channel in ~/.raid_point/config.toml:",
            "#   [connectors.whatsapp]",
            '#   channel = "<channel>"',
            "devraid connect status whatsapp",
        ]


REGISTRY = {c.name: c for c in (Google(), GitHub(), ProtonMail(), ProtonPass(), WhatsApp())}


def get(name):
    if name not in REGISTRY: raise ConnectorError(f"unknown connector '{name}' (one of: {', '.join(REGISTRY)})")
    return REGISTRY[name]


def info(c, status):
    return {"name": c.name, "description": c.description, "cli": c.cli or None, **status}


def overview():
    """every connector with its status, checked in parallel"""
    with ThreadPoolExecutor(len(REGISTRY)) as ex:
        return [info(c, s) for c, s in zip(REGISTRY.values(), ex.map(lambda c: c.status(), REGISTRY.values()))]


def main(argv):
    """devraid connect [status [name] | login <name>] [--json] -> exit code (status <name>: 1 when not ok)"""
    as_json = "--json" in argv
    a = [x for x in argv if x != "--json"]
    sub = a[0] if a else "list"
    try:
        if sub in ("list", "status") and len(a) <= 1:
            rows = overview()
            if as_json: print(json.dumps(rows, ensure_ascii=False)); return 0
            print(f"{'CONNECTOR':<13} {'OK':<4} {'ACCOUNT':<28} DETAIL")
            for r in rows:
                print(f"{r['name']:<13} {'yes' if r['ok'] else 'no':<4} {r['account'] or '-':<28} {r['detail']}")
            print("\nlog in: devraid connect login <name>")
            return 0
        if sub == "status" and len(a) == 2:
            c = get(a[1]); r = info(c, c.status())
            print(json.dumps(r, ensure_ascii=False) if as_json else
                  f"{c.name}: {'ok' if r['ok'] else 'NOT ok'} — {r['detail']}" + (f" ({r['account']})" if r["account"] else ""))
            return 0 if r["ok"] else 1
        if sub == "login" and len(a) == 2:
            steps = get(a[1]).login_steps()
            print(json.dumps({"name": a[1], "steps": steps}, ensure_ascii=False) if as_json else "\n".join(steps))
            return 0
    except ConnectorError as e:
        print(f"connect: {e}", file=__import__("sys").stderr); return 1
    print("devraid connect [list] | status <name> | login <name>   [--json]")
    return 2
