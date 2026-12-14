"""O /dev/raid visto pelo app do celular por SSH: `devraid rpc` recebe um pedido em JSON no stdin e responde JSON no stdout.
Projetos, agentes (painéis do tmux), a tela de um agente, envio de texto, teclas e abrir agente. Só digita em painel de agente."""
import json, os, shlex, shutil, sys, time
from urllib.parse import parse_qsl, urlsplit

from raidpoint import core

SHELLS = {"sh", "bash", "zsh", "fish", "dash", "nu", "ksh", "tmux", "login"}
MAX_SEND = 2000
# Teclas que o celular pode apertar num agente (nome no app -> tecla do tmux; None = o próprio caractere).
KEYS = {"enter": "Enter", "esc": "Escape", "cima": "Up", "baixo": "Down", "esquerda": "Left", "direita": "Right", "tab": "Tab",
        "shift-tab": "BTab", "ctrl-c": "C-c", "apagar": "BSpace", "espaco": "Space", "pgcima": "PPage", "pgbaixo": "NPage",
        "y": None, "n": None, **{str(i): None for i in range(1, 10)}}


class RaidError(Exception):
    pass


class Raid:
    def __init__(self, core):
        self.core = core
        self._secrets = {}                                # projeto -> (quando, valores) para mascarar a tela do agente

    def agent_presets(self):
        """Agentes configurados no /dev/raid (agents.json) que têm comando: nome -> programa."""
        out = {}
        for a in self.core.agents_cfg():
            try:
                out[a["name"]] = os.path.basename(shlex.split(a.get("cmd") or "")[0])
            except (IndexError, ValueError, KeyError):
                pass                                      # sem comando = painel de shell
        return out

    def panes(self, project):
        presets = self.agent_presets()
        bins, names = set(presets.values()), {n.lower() for n in presets}
        out = []
        for p in self.core.list_panes(project):
            # É agente quando o programa em primeiro plano é um agente (ou o painel foi aberto como agente e não está
            # num shell): o texto enviado vai para a IA, nunca vira comando de terminal.
            agent = p["cmd"] not in SHELLS and (p["cmd"] in bins or p["title"].lower() in names)
            nome = p["title"] if p["title"].lower() in names else (p["cmd"].capitalize() if agent else p["title"])
            out.append({"id": p["id"], "nome": nome, "cmd": p["cmd"], "agente": agent, "parado_s": p["idle_s"],
                        "pasta": os.path.basename(p.get("path") or "")})
        return out

    def projects(self, detail=None):
        """Projetos do /dev/raid com os painéis dos que estão abertos. Remoto (ssh) só é consultado se for o `detail`."""
        core = self.core
        alive = core.alive()
        waiting, prompts, now = set(), {}, time.time()
        for s in core.sessions().values():
            if s.get("status") == "waiting" and now - s.get("last", 0) < 3600:
                waiting.add(s.get("project"))
            if s.get("prompt") and s.get("status") != "ended":
                prompts[s.get("project")] = s["prompt"]
        out = []
        for name, p in core.load_projects().items():
            remote = bool(p.get("host"))
            opened = (name == detail) if remote else core.sess(name) in alive
            panes = self.panes(name) if opened else []
            agents = [x for x in panes if x["agente"]]
            state = "fechado"
            if panes:
                state = ("esperando" if name in waiting and agents else
                         "trabalhando" if any(x["parado_s"] < 6 for x in agents) else "ocioso")
            out.append({"nome": name, "pasta": p.get("host") or os.path.basename((p.get("dir") or "").rstrip("/")),
                        "remoto": remote, "aberto": bool(panes), "estado": state, "paineis": panes,
                        "pedido": prompts.get(name, "") if panes else ""})
        out.sort(key=lambda x: not x["aberto"])           # abertos primeiro, o resto na ordem do /dev/raid
        usable = [n for n, b in self.agent_presets().items() if shutil.which(b)]
        return {"ok": True, "projetos": out, "agentes": usable}

    def _pane(self, project, pane):
        if project not in self.core.load_projects():
            raise RaidError("projeto desconhecido")
        p = next((x for x in self.panes(project) if x["id"] == pane), None)
        if not p:
            raise RaidError("esse agente não está mais aberto")
        return p

    def _secret_values(self, project):
        hit = self._secrets.get(project)
        if not hit or time.time() - hit[0] > 120:
            vals = [self.core.secret_get(project, n) or "" for n in self.core.secret_names(project)]
            hit = self._secrets[project] = (time.time(), vals)
        return hit[1]

    def output(self, project, pane, lines=60):
        """Últimas linhas da tela de um painel, com os segredos do projeto mascarados."""
        self._pane(project, pane)
        n = max(10, min(int(lines), 300))
        r = self.core.run_tmux(project, "capture-pane", "-p", "-e", "-J", "-t", pane, "-S", "-%d" % n)   # -e: com as cores
        text = self.core.redact(r.stdout or "", self._secret_values(project))
        rows = [ln.rstrip() for ln in text.splitlines()]
        while rows and not rows[-1]:
            rows.pop()
        return "\n".join(rows[-n:])

    def send(self, project, pane, text):
        """Digita o texto no agente e aperta Enter. Só em painel de agente: num shell o texto viraria comando."""
        text = " ".join((text or "").split())[:MAX_SEND]
        if not text:
            raise RaidError("texto vazio")
        p = self._pane(project, pane)
        if not p["agente"]:
            raise RaidError("esse painel é um terminal, não um agente: o texto viraria comando")
        r = self.core.run_tmux(project, "send-keys", "-t", pane, "-l", "--", text)
        if r.returncode != 0:
            raise RaidError("o tmux recusou o envio: " + (r.stderr or "").strip()[-120:])
        time.sleep(0.25)                                  # o agente trata texto colado + Enter imediato como nova linha
        self.core.run_tmux(project, "send-keys", "-t", pane, "Enter")
        return p

    def key(self, project, pane, key):
        """Aperta uma tecla da lista KEYS no agente (setas, Enter, Esc, 1-9…): para responder às perguntas dele."""
        if key not in KEYS:
            raise RaidError("tecla desconhecida")
        p = self._pane(project, pane)
        if not p["agente"]:
            raise RaidError("esse painel é um terminal, não um agente")
        args = ("-l", "--", key) if KEYS[key] is None else (KEYS[key],)
        r = self.core.run_tmux(project, "send-keys", "-t", pane, *args)
        if r.returncode != 0:
            raise RaidError("o tmux recusou a tecla: " + (r.stderr or "").strip()[-120:])
        return p

    def spawn(self, project, agent="", prompt=""):
        """Abre um agente novo no projeto (que precisa estar aberto no /dev/raid). Se já há um agente trabalhando na
        mesma pasta, o novo vai para um worktree isolado, como o /dev/raid faz com agentes em paralelo."""
        core = self.core
        p = core.load_projects().get(project)
        if p is None:
            raise RaidError("projeto desconhecido")
        if not p.get("host") and core.sess(project) not in core.alive():
            # projeto fechado: abre a sessão dele (sem janela), como `devraid up <projeto>`
            st = dict(core.up([project])).get(project, "")
            if core.sess(project) not in core.alive():
                raise RaidError("não deu para abrir o projeto %s: %s" % (project, st or "falhou"))
        presets = {a["name"].lower(): a for a in core.agents_cfg() if a.get("cmd")}
        usable = [n for n, b in self.agent_presets().items() if shutil.which(b)]
        ag = presets.get((agent or (usable[0] if usable else "")).lower())
        if not ag:
            raise RaidError("agente desconhecido" if agent else "nenhum agente instalado")
        prompt = " ".join((prompt or "").split())[:MAX_SEND]
        isolate = not p.get("host") and any(x["agente"] for x in self.panes(project))
        cmd, keys = core.agent_launch_cmd(ag, prompt)
        pid, d, err = core.spawn_pane(project, ag["name"], cmd, isolate)
        if not pid:
            raise RaidError(err or "não deu para abrir o agente")
        if keys:
            time.sleep(4)
            core.run_tmux(project, "send-keys", "-t", pid, "-l", "--", prompt)
            core.run_tmux(project, "send-keys", "-t", pid, "Enter")
        return {"id": pid, "nome": ag["name"], "pasta": d or "", "isolado": isolate}


def handle(raid, req):
    """{"path": "/raid/...?query", "body": {...}} -> (código, resposta)."""
    url = urlsplit(str(req.get("path", "")))
    q, b = dict(parse_qsl(url.query)), req.get("body") or {}
    try:
        if url.path == "/status":
            return 200, {"ok": True, "pc": {"nome": os.uname().nodename}, "papeis": ["raid"]}
        if url.path == "/raid/projects":
            return 200, raid.projects(q.get("detalhe"))
        if url.path == "/raid/output":
            return 200, {"ok": True, "texto": raid.output(q.get("projeto", ""), q.get("painel", ""), q.get("linhas", 60))}
        if url.path == "/raid/send":
            p = raid.send(str(b.get("projeto", "")), str(b.get("painel", "")), str(b.get("text", "")))
            return 200, {"ok": True, "painel": p}
        if url.path == "/raid/key":
            raid.key(str(b.get("projeto", "")), str(b.get("painel", "")), str(b.get("tecla", "")))
            return 200, {"ok": True}
        if url.path == "/raid/spawn":
            return 200, {"ok": True, "painel": raid.spawn(str(b.get("projeto", "")), str(b.get("agente", "")), str(b.get("text", "")))}
        if url.path == "/raid/team":                     # canal do time: GET lê, com body.text posta como o humano
            proj = str(b.get("projeto") or q.get("projeto", ""))
            if proj not in raid.core.load_projects():
                raise RaidError("projeto desconhecido")
            if b.get("text"):
                raid.core.team_post(proj, raid.core.HUMAN, str(b.get("para") or "all"), str(b["text"]))
            return 200, {"ok": True, "mensagens": raid.core.team_read(proj, float(q.get("desde") or 0), 50)}
        if url.path == "/raid/inbox":                    # o que precisa de você desde `desde` (notificações do celular)
            desde = float(q.get("desde") or b.get("desde") or 0)
            msgs = []
            for proj in raid.core.load_projects():
                if proj.startswith("_"): continue
                for m in raid.core.team_read(proj, since=desde, limit=50):
                    if m.get("from") != raid.core.HUMAN and m.get("to") in (raid.core.HUMAN, "all"):
                        msgs.append({**m, "projeto": proj})
            msgs.sort(key=lambda m: m["ts"])
            return 200, {"ok": True, "agora": time.time(), "pedidos": raid.core.pending_requests(), "mensagens": msgs[-30:]}
        if url.path == "/raid/approve":                  # responde um pedido de aprovação (da notificação)
            r = raid.core.answer_request(str(b.get("id", "")), bool(b.get("ok")))
            if not r: raise RaidError("esse pedido já foi respondido ou expirou")
            return 200, {"ok": True}
        if url.path == "/raid/crew/claim":               # o nó do PC pega um pedido privilegiado já liberado (/allow)
            from raidpoint import crew
            tg = b.get("targets") or ["pc"]
            return 200, {"ok": True, "pedido": crew.claim_privilege(str(b.get("node", "")), tuple(str(x) for x in tg))}
        if url.path == "/raid/crew/messages":            # mensagens para uma sessão de super agente em andamento
            from raidpoint import crew
            return 200, {"ok": True, "mensagens": crew.super_messages(str(b.get("id", "")))}
        if url.path == "/raid/crew/post":                # uma sessão de super agente escreve no canal do projeto que pediu
            from raidpoint import crew
            return 200, crew.super_post(str(b.get("id", "")), str(b.get("text", "")), str(b.get("project") or ""))
        if url.path == "/raid/crew/progress":            # linhas ao vivo de uma sessão de super agente
            from raidpoint import crew
            return 200, crew.super_progress(str(b.get("id", "")), str(b.get("node", "")), b.get("lines"))
        if url.path == "/raid/crew/report":              # o nó do PC devolve o fim do worker privilegiado
            from raidpoint import crew
            return 200, crew.report_privilege(str(b.get("id", "")), str(b.get("text", "")), str(b.get("status") or "completed"),
                                              str(b.get("node", "")))
        if url.path == "/raid/prs":                      # caixa de PRs de todos os projetos
            from raidpoint import prs
            return 200, {"ok": True, **prs.fetch()}
        if url.path == "/raid/pr-action":                # só a pessoa decide: um agente num painel é recusado
            from raidpoint import crew, prs
            if not crew.is_human():
                return 403, {"ok": False, "message": "Only Kleber can do this here.", "erro": "só o Kleber decide sobre PRs"}
            return 200, prs.act(str(b.get("project", "")), b.get("number"), b.get("action"), core.HUMAN, b.get("comment", ""))
        if url.path == "/raid/node/post":                # o nó root avisa o canal do projeto e o Kleber (deploy da Luna)
            from raidpoint import luna_deploy
            luna_deploy.announce(raid.core, str(b.get("projeto", "")), str(b.get("text", ""))[:1000])
            return 200, {"ok": True}
        if url.path == "/raid/node/deploy-report":       # deploys genéricos do nó root: canal, Kleber e o líder
            from raidpoint import root_deploy
            root_deploy.announce(raid.core, str(b.get("projeto", "")), str(b.get("text", ""))[:1000], b.get("wake") is True)
            return 200, {"ok": True}
        if url.path == "/raid/tasks":                    # quadro de tarefas: GET lista, com body.text enfileira uma
            proj = str(b.get("projeto") or q.get("projeto", ""))
            if proj not in raid.core.load_projects():
                raise RaidError("projeto desconhecido")
            if b.get("text"):
                raid.core.task_add(proj, str(b["text"]), raid.core.HUMAN)
            return 200, {"ok": True, "tarefas": raid.core.task_list(proj)}
        return 404, {"ok": False, "erro": "o servidor não faz isso por SSH (voz e orquestrador só no PC)"}
    except (RaidError, ValueError) as e:
        return 400, {"ok": False, "erro": str(e)}


def main(stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        req = json.loads(stdin.read(65536) or "{}")
        if not isinstance(req, dict):
            raise ValueError("pedido inválido")
        code, res = handle(Raid(core), req)
    except ValueError:
        code, res = 400, {"ok": False, "erro": "pedido inválido"}
    except Exception as e:  # noqa: BLE001 - o app precisa de uma resposta, não de um traceback
        code, res = 500, {"ok": False, "erro": f"erro no servidor: {type(e).__name__}: {e}"[:200]}
    stdout.write(json.dumps({"code": code, "json": res}, ensure_ascii=False) + "\n")
