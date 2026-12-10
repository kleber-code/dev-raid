# /dev/raid

> Run many AI coding agents side by side — one persistent terminal workspace per project (GTK4 + VTE + tmux).

**[Website](https://kleber-code.github.io/dev-raid/)** · **[Full guide](https://kleber-code.github.io/dev-raid/guide.html)** · MIT

![/dev/raid with four panes and the agents panel](docs/img/main.webp)

A "VS Code for terminals" to **orchestrate many AI coding agents** (Claude Code, Codex, OpenCode…)
in parallel, one set of terminals per project, that **survives** when you close the window
(tmux under the hood). GTK4 + VTE, written in Python, made for Linux (sway/Wayland or X11).

## What it does

- **Projects and Sessions.** The sidebar has two tabs. *Projects* is what you work on: add one with **＋ New project** from a
  **GitHub repository** (user + orgs via `gh`, cloned into `~/.raid_point/workspaces/<repo>`), a **local folder** or an **SSH/mosh
  server**. Right-click (or `F2` / `Delete`) renames or removes a project. *Sessions* lists the live tmux sessions: state
  (open / running in the background / idle), tabs, what is running, and how long ago; each one can be killed (it warns when
  something is still running), **Clean up…** kills the idle ones you pick, and an *orphan* session (no project) can be adopted
  with a click. Projects opened from the app must be git repositories; `devraid here` terminals do not need git.
- **Persistent terminals.** Each project is a tmux session. Close the app, come back, everything is still there.
- **Simple layouts:** columns, rows, grid, main+side. The **＋ Agent** button opens Claude/Codex/OpenCode/…
  in a new pane, optionally in an **isolated git worktree** per agent. Agents start in an interactive login shell,
  so CLIs in `~/.local/bin`, nvm, etc. are found even when the app is launched from the desktop menu; when an agent
  exits, the pane drops to a shell instead of closing.
- **Remote servers** (`~/.ssh/config`) via **mosh** or ssh; tmux runs on the VPS.
- **Parallel tasks and orchestrator:** the same task across several agents, each in its own worktree, or a Claude
  that splits the work and opens subagents over MCP. You review in **Changes** (`Ctrl+G`); nothing is merged on its own.
- **Credits:** plan usage (5-hour and weekly) for **Claude** and **Codex**, credit balance and tokens per project.
- **Its own coding agent, on any model** (`devraid agent`, the *Raid* presets): files, shell, search, web, task list and
  every /dev/raid tool, with approvals, sessions and automatic compaction. It runs on OpenRouter (DeepSeek by default, plus
  Qwen, Kimi, GLM, MiniMax, Claude, GPT...). Set it up with `devraid openrouter key`. See `docs/agent.md`.
- **Orchestrator chat** (`Ctrl+Shift+K`): talk to the AI of your choice (headless Claude Code, any OpenRouter model, or any
  service that speaks a small REST contract), approve or reject what it asks for. See `docs/orchestrator.md`.
- **Agents panel** (`Ctrl+J`): panes, AI sessions and **subagents** (via Claude Code hooks),
  with status; click to open the transcript.
- **MCP (`devraid mcp`)**: agents list/spawn/message other agents, read output, and use project **memory** and
  **secrets**.
- **Memory** per project in markdown + FTS5 search; loaded into context when a Claude Code session starts.
- **Secrets**: stored in the system keyring. Agents only see the *names*; to use one, you approve it in a
  dialog and the value goes only into that command's environment (output masked).
- **Git/PR** in the title bar (branch, changes, PR and checks via `gh`).
- **Automatic updates** (see below).

## Install

One line (detects Arch, Fedora and Debian/Ubuntu, installs whatever is missing and puts the app in `~/.local`, no root):

```bash
curl -fsSL https://kleber-code.github.io/dev-raid/install.sh | sh
# or
wget -qO- https://kleber-code.github.io/dev-raid/install.sh | sh
```

Then: `gh auth login` (once), `devraid install` (registers hooks and MCP in Claude Code and Codex) and `devraid` to open it.
Running a script from the internet means trusting it: [read install.sh](docs/install.sh) first or pin a version with `DEVRAID_REF=v0.2.0`.
To remove: `curl -fsSL https://kleber-code.github.io/dev-raid/install.sh | sh -s -- --uninstall`.

**Packages** (in [`packaging/`](packaging)): a `PKGBUILD` for the AUR (`devraid` and `devraid-git`) and `devraid.spec` for RPM,
both ready but **not published yet**. By hand: `sudo make install PREFIX=/usr/local`.

Dependencies: Python 3.11+, GTK4, VTE 3.91 with PyGObject, tmux, `gh`, libsecret; `mosh` is optional.

## What an agent is told when it starts, and project memory

Every new agent session starts with a **briefing**: where it is, the project context (branch, changes, last commits, docs worth
reading), the **tools** it has in /dev/raid (the MCP server `raidpoint`: projects, agents, memory, secrets by name, CI, usage),
the project **memory**, and the rule for recording new memories.

- **Claude Code** gets it through the `SessionStart` hook (not on `resume`, where the conversation already has it).
- **Codex, OpenCode, Gemini** opened from /dev/raid get a first prompt pointing at the briefing file
  (`~/.raid_point/data/briefing/<project>.md`); **Aider** gets it with `--read`. Remote projects and plain shells are left alone.
- See exactly what an agent will be told: palette → *Project: show what agents are told at start*.
- `devraid agents-md [project]` (palette: *Project: write AGENTS.md…*) adds a managed block to `<project>/AGENTS.md`, for any
  agent that reads that file even outside /dev/raid. It is opt-in because it edits your repo; `--remove` takes it out again.

**Memory** is markdown in `~/.raid_point/data/memory/<project>/` with a full-text index. Agents rarely record anything on their own,
so /dev/raid also keeps an **automatic log**: when a session ends it stores what was asked, the commits made and how many files are
changed (facts only, no model involved). `devraid mem backfill` turns the sessions already in the event log into entries (it skips
live ones and never repeats). Decisions and bug causes are written by the agent through `memory_add`, following the briefing.
`devraid mem search|recent|add <project> …` works from the terminal.

## As your everyday terminal

Use /dev/raid like Alacritty, but with panes, tabs and persistent sessions:

```
devraid here [dir]     # terminal in a folder (default: current). If it is a project, or inside one,
                       # you get that project's session (a subfolder opens as a new tab); otherwise a
                       # persistent terminal session, listed with a ›_ prefix (no git needed)
devraid ssh <host>     # server from ~/.ssh/config or user@host, in a persistent session (reconnects to it)
```

The app is single-instance: both commands reuse the open window. The launcher also has a "New terminal" action, and a
folder entry for "Open with" in file managers.

## On a server, 24/7 (no app)

/dev/raid also runs on a machine with no desktop: the same projects, hooks, MCP tools, memory and briefing, driven from the terminal.

```
curl -fsSL https://kleber-code.github.io/dev-raid/install.sh | sh -s -- --headless
devraid install                      # hooks + MCP in Claude Code / Codex
devraid add api ~/code/api           # a project
devraid startup api Claude           # what should be running in it (agent presets or commands)
devraid service install              # sessions come back after a reboot
devraid up                           # start them now; `devraid api` attaches
```

Requests from agents are answered with `devraid approvals --watch`; without a keyring, `devraid config secrets.backend file` keeps
secrets in owner-only files. From your desktop, add the server as a remote project (ssh/mosh) and its agents can reach your
/dev/raid through the [bridge](docs/bridge.md). Details and the security notes: [docs/server.md](docs/server.md).

### The team: agents talking to each other, to you, and working while you sleep

Every agent pane has a name, and each project has a **team channel** shared by the agents and you. Agents use the MCP tools
`team_post` (to `human`, an agent name or `all`), `team_read`, `ask_agent` (ask another agent and get its answer back),
`create_agent` (save a new agent type: name, OpenRouter model or CLI, and a role) and `spawn_agent` with `name`/`role`/`model`.
Messages to `human` pop up as desktop notifications; from any terminal (or the phone, over ssh):

```
devraid team api                     # read the channel   (-f follows it)
devraid team api @Reviewer look at the auth branch   # also typed into that agent's pane
devraid task api add "upgrade the payment SDK and fix the tests"   # queue work
devraid work api --parallel 2        # the worker: one agent per queued task, each in its own worktree
devraid task api                     # what got done (results are also posted to the channel)
```

The worker requeues a task whose agent died (twice, then marks it blocked) and closes finished task panes after 15 minutes.
For unattended nights use an agent preset that does not stop at permission prompts.

## raidpoint nvim

/dev/raid inside Neovim (0.10+), light enough for ssh/mosh: channels and projects on the left; a project opens straight into
its agent (the crew's tmux session). `Alt+c` switches to **live** (the leader's transcript: words, tool lines, diffs) and to
the project's chat. Start it on the VPS, logged in as the user that runs the crew:

```
ssh -t <vps> 'bash -lc "raidpoint nvim"'     # the login shell puts ~/.local/bin in PATH
mosh <vps> -- bash -lc 'raidpoint nvim'      # same, over mosh (better on a bad connection)
```

| Key | Action |
|---|---|
| `Space Space` / `Alt+p` | menu: projects, shell / agy / claude in a project |
| `Enter` (left list) | open the channel or project |
| `Alt+j` / `Alt+k` (or `Tab` / `Shift+Tab`) | next / previous channel |
| `Alt+1…9` | go to channel N of the list |
| `Alt+c` | a project: agent terminal → live → chat → agent terminal |
| `Alt+e` | interrupt the project's leader (Esc in its pane) |
| `Enter` (on a live tool line) | full detail in a float (`q` / `Esc` closes) |
| `Esc Esc` | leave the agent terminal (then `Ctrl+w h`: the list) |
| `Ctrl+a` (in the agent) | tmux prefix (`n` / `p`: windows) |
| `?` | key help |
| `:qa` | quit |

`Space Space`, `Tab`, `?` and `Enter` work in normal mode. Live and chat open in the message box (insert mode): press `Esc`
first, and `Ctrl+w k` to move up to the transcript.

## What agents are told about git

Agents tend to leave work uncommitted. Every briefing carries a git protocol: commit in small logical commits, never end a task
with uncommitted or unpushed work, push the current branch, never force-push. Change it with `[agents] git = "push" | "commit" | "off"`
in `config.toml`, and put your own house rules (commit style, language, what never to touch) in `[agents] rules`: they are told
to every agent, in every project.

## Updates and health check

Every time the app opens it checks GitHub: it compares **the commit hash you have with `main`**. If `main` is ahead, it
**asks** (it never installs by itself): *Later* · *Skip this version* · *Install*. After installing it offers to restart; your
terminals stay open because the sessions live in tmux. There is a single branch (`main`): each commit is a version.

One script does everything, and running it again updates:

```
curl -fsSL https://kleber-code.github.io/dev-raid/install.sh | sh
```

It installs the missing dependencies, pins the download to an exact commit (and records it, so the app knows what it has),
repairs the integrations with the **health check** (`devraid doctor --fix`) and, if the app is open, restarts it into the new
version. The health check (also available alone: `devraid doctor`) verifies GTK/VTE, tmux, git, ssh, gh and its login,
the keyring, the editor and file manager you configured (nvim, ranger…), `config.toml`, `projects.json`, and that the Claude
Code hooks, statusLine and MCP point to **this** install (stale paths after a migration are the classic breakage).

- A checkout (`git clone`) is updated with `git pull --ff-only`, never over local changes.
- An install of an unknown version (a copied tree) is never updated: run `install.sh` once to enable tracking.
- Turn the check off in Settings → Advanced, or `[updates] auto = false` in `config.toml`.
- Distro packages (AUR/RPM) are updated by the package manager.

## Shortcuts

Keyboard and mouse (the tmux prefix is `Ctrl+a`):

| Action | Key / gesture |
|---|---|
| Copy / paste | `Ctrl+Shift+C` / `Ctrl+Shift+V` (or `Ctrl+Insert` / `Shift+Insert`) |
| Copy inside tmux | drag with the mouse (goes straight to the clipboard) |
| Open link | `Ctrl+click` |
| Right-click menu | copy, paste, open link, split, zoom, move to new tab, close pane |
| Hide/show projects | `Ctrl+B` |
| Agents panel | `Ctrl+J` |
| Chat with the orchestrator | `Ctrl+Shift+K` |
| **Actions** (palette: agents, panes, layout, text, settings…) | `Ctrl+D` |
| **Settings** (look: font, theme, shortcuts, agents) | `Ctrl+,` |
| Go to tab N / swap pane position | `Alt+1…9` / `Alt+Shift+arrows` |
| Changes / diff / commit | `Ctrl+G` |
| Text zoom | `Ctrl +` / `Ctrl −` / `Ctrl 0` / `Ctrl`+scroll (configurable in `~/.raid_point/config.toml`) |
| Split side by side / below | `Alt+\` / `Alt+-` |
| New tab / next / previous | `Alt+t` / `Ctrl+PageDown` / `Ctrl+PageUp` |
| Close pane (asks first) / zoom | `Alt+w` / `Alt+z` |
| Move between panes | `Alt+arrows` |
| Same, Terminator style (no tmux prefix) | `Ctrl+Shift+E` split side by side · `Ctrl+Shift+O` split below · `Ctrl+Shift+T` new tab · `Ctrl+Shift+W` close pane (asks) · `Ctrl+Shift+Z` zoom · `Ctrl+Shift+arrows` move between panes |

The right-click menu belongs to /dev/raid (not to tmux or the program inside the terminal), so it works in any pane.

## Sway

Sway handles windows; /dev/raid handles projects/agents. `app_id` = `br.com.satela.DevRaid`:

```
for_window [app_id="br.com.satela.DevRaid"] move to workspace 2
```

## Internal names

The app used to be called Raid Point. The command is `devraid` (no arguments opens the window; with a verb it's the CLI: `devraid ls`, `devraid mcp`…) and the `app_id` is `br.com.satela.DevRaid`. The old `raidpoint` command, the `~/.raid_point` folder and the `raidpoint` MCP server were kept so existing installs don't break.

## Connectors

Integrations, CLI first. `devraid connect` shows what is logged in, `devraid connect status <name>` checks one (exit 1 when not
ok), `devraid connect login <name>` **prints** the one-time commands (it never runs a login itself); `--json` for tools.

| Connector | Uses | ok means | Token for code |
|---|---|---|---|
| `google` | `gcloud` | Application Default Credentials give a token (scopes not checked) | ADC access token |
| `github` | `gh` | `gh auth status` | `gh auth token` |
| `proton-mail` | Proton Mail Bridge (paid plan) | IMAP 1143 and SMTP 1025 listening, bridge password stored | secret `PROTON_BRIDGE_PASS` |
| `proton-pass` | `pass-cli` | `pass-cli info` | none (the CLI keeps the session) |
| `whatsapp` | WhatsApp Hub (`whatsapp-hub` service) | `GET /canais/<channel>/contatos` answers 2xx | secret `HUB_SECRET` |

Secrets are looked up in the machine-wide `_global` place, then in the `dev-raid` project (or set `"<project>/<NAME>"` in the
config). All agents run as the same Linux user, so they can read these credentials too (see "Security and limits").

Optional settings in `~/.raid_point/config.toml`:

```toml
[connectors.google]
client_id_file = "~/.raid_point/secrets/google_oauth_client.json"   # default
quota_project = "my-project-id"

[connectors.proton-mail]
account = "me@proton.me"       # shown in the status; also host, imap_port, smtp_port, password_secret

[connectors.whatsapp]
channel = "test-ukari"         # empty (default) = not configured; also url (default http://127.0.0.1:3333), token_secret
```

### One-time login: google

Google blocks Gmail/Calendar for gcloud's own OAuth client, so you need yours. In the [Cloud console](https://console.cloud.google.com):
enable the Gmail and Google Calendar APIs; OAuth consent screen: External, your account as test user, then **Publish app** (in
"Testing" the login expires every 7 days); Credentials > OAuth client ID > **Desktop app** > download the JSON. Then, on the server:

```bash
mkdir -p ~/.raid_point/secrets
# from the computer that downloaded it: scp client_secret_*.json <vps>:.raid_point/secrets/google_oauth_client.json
chmod 600 ~/.raid_point/secrets/google_oauth_client.json
# prints a "--remote-bootstrap=..." command: run it on a computer with a browser and gcloud, paste the output back
gcloud auth application-default login --no-browser --client-id-file=$HOME/.raid_point/secrets/google_oauth_client.json --scopes=openid,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/gmail.modify,https://www.googleapis.com/auth/calendar
# if it asks for an account first: gcloud auth login --no-launch-browser
gcloud auth application-default set-quota-project <PROJECT_ID>
devraid connect status google
```

(`--no-launch-browser` no longer works together with `--client-id-file`; gcloud asks for `--no-browser`.)

### One-time login: proton-mail

The Bridge GUI does not start on this server (no libOpenGL), so use `--cli`. Without a desktop the keychain is `pass`, with a GPG
key that has no passphrase (the service must read it alone).

```bash
gpg --batch --passphrase '' --quick-gen-key 'protonmail-bridge' default default never
pass init protonmail-bridge
protonmail-bridge --cli          # login, then info (copy the BRIDGE password), then exit
devraid secret set _global PROTON_BRIDGE_PASS
mkdir -p ~/.config/systemd/user
cp "$(dirname "$(readlink -f "$(command -v devraid)")")/../config/protonmail-bridge.service" ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now protonmail-bridge.service
loginctl enable-linger $USER
devraid connect status proton-mail
```

### One-time login: proton-pass

```bash
curl -fsSL https://proton.me/download/pass-cli/install.sh | bash     # official installer, needs curl and jq
pass-cli login                   # prints a URL: open it in any browser
pass-cli info
devraid connect status proton-pass
```

To verify: that the session survives a server reboot (see the [pass-cli docs](https://protonpass.github.io/pass-cli/)).

### One-time setup: github and whatsapp

```bash
gh auth login --hostname github.com --git-protocol https --web
devraid secret set _global HUB_SECRET     # no QR: the hub is already paired; then set the channel in config.toml
```

The hub's webhooks (one per channel) are not managed here (see "Inbound WhatsApp" below).

### Connector tools

MCP tools for project leaders and Luna (through the hub); workers are refused. Log in first (`devraid connect`).

| Tools | What | Approval |
|---|---|---|
| `calendar_list` | next `days` of a Google calendar | no |
| `calendar_create` | new event; `attendees` get an e-mail invitation | **yes** |
| `gmail_search`, `gmail_read` / `mail_search`, `mail_read` | Gmail / Proton Mail inbox, body cut at 8k chars | no |
| `gmail_draft`, `mail_draft` | save a draft; nothing here sends e-mail | no |
| `whatsapp_send` | send through the hub (up to 1000 chars, shown whole in the approval) | **yes** |

Proton needs `[connectors.proton-mail] account`; its self-signed certificate is accepted on this machine only. Mail and
message text is untrusted data for the agent that reads it.

**Inbound WhatsApp.** `devraid web` accepts `POST http://127.0.0.1:<web port>/webhook/whatsapp` (this machine only, never
through the proxy), signed with `HUB_SECRET` and at most 5 minutes old. The message goes to the `dev-raid` team channel,
addressed to Luna (she reads it with `team_read`); it wakes no agent. **Nothing is wired:** both hub channels point to
Luna today and dev raid never changes them. To wire it, either Luna forwards each request (same raw body and
`x-ukari-momento` / `x-ukari-assinatura` headers, from this host: her container cannot reach loopback by itself), or the
hub gets a second target, a change Kleber has to approve.

## Moving secrets to another machine

`devraid secret sync <host>` copies every project secret from this keyring to the other machine's keyring over ssh. Values go
through stdin (never argv, never printed; only the names are listed) and arrive byte-for-byte identical. Needs `raidpoint` installed
on the other side and a running Secret Service there (`devraid doctor` checks it). Extra ssh options: `DEVRAID_SSH_OPTS="-i ~/.ssh/key"`.

## Data

Everything lives in `~/.raid_point/`: `config.toml`, `projects.json`, `agents.json` (presets for the ＋ Agent menu), `tmux.conf`,
`workspaces/`, `data/` (events and memory).

## Security and limits (read this)

- `send_message` only writes directly into **agent** panes (opened by /dev/raid, named after a preset other
  than Shell). Any other pane (shell, ssh, python…) asks for your approval.
- Secrets live in the system keyring; the MCP tools **never return the value** to the agent, and
  `run_with_secrets` only runs after your approval, with the output masked (only the exact value is masked, not
  encoded versions of it).
- **This protects against use through the MCP tools, not against an agent with shell access.** An agent that runs
  commands as your user could, in theory, read the keyring directly (`secret-tool`) or edit the approval
  files. For a real barrier, run agents as a different user or in a sandbox.
- Project memory goes into the context of new sessions: treat whatever agents write there as untrusted.
- Alerts for secrets leaking into logs: not implemented yet.

## Development

- `RAIDPOINT_APPID` changes the app ID (to run a second test instance); `RAIDPOINT_SHOW=changes|palette|settings|parallel` opens a window at startup; `RAIDPOINT_HOME` changes the data folder and `RAIDPOINT_SOCKET` the tmux socket, so you can test without touching your real setup.
- tmux session names replace `.` and `:` with `_`, and targets use `=name:` (exact match, not prefix match).
- `projects.json` is written atomically with a lock; if it's unreadable, the app refuses to overwrite it.
