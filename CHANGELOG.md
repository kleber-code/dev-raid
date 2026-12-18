# Changelog

## Unreleased

- **You choose the models:** the new Models panel (or `/models` in a channel) puts everybody on Claude, Claude lite, Google, GLM or DeepSeek (or agy leaders with
  Sonnet or Haiku workers) with one tap, or sets one role or one project. New agents start on it at once; a running
  leader moves when it is idle, and keeps its conversation between Claude models. Update the server.
- **The microphone writes only what you say:** noise no longer turns into words ("Luna", "deploy"), and the finished dictation
  is cleaned into one clear message (no "um", no repeats). Update the server.
- **Send waits for the microphone:** Send (or Enter) while you dictate stops the mic, waits for the last words and sends one
  complete message; Esc cancels. Short last words are kept, and changing channel never mixes drafts. Update the server.
- **Pictures in the live view:** when an agent opens an image, the live view shows it (tap for full size) instead of the word
  "[image]". Update the server.
- **Tables in the chat:** tables, titles, bold and code that agents write are drawn as such in the channel and the live view;
  wide tables scroll sideways on a phone. Update the server.
- **The page knows when it is old:** after a deploy an open page shows "New version ready. Tap to update", and one in the
  background with nothing typed reloads by itself. Update the server.
- **Mail search is fast again:** the Google login is kept in memory for 5 minutes (it ran once per mail, ~2 s each), and
  the mails of a search are read 5 at a time. Luna's refresh timed out every 30 minutes because of it. Update the server.
- **More heavy jobs when the server is free:** a third and a fourth job start, one by one, while less than 60% of the CPU
  and of the memory is in use. The panel shows the use and why the next one waits. Update the server and the nodes.
- **Lost answers:** when Kleber asked and the leader also wrote to Luna or another leader, its answer to him was not
  posted. Only what he was told counts now. Update the server.
- **Heavy jobs in the sidebar:** what runs and who waits, in order. The queue is fair now: projects take turns, and inside
  a project the oldest goes first (before, any waiting job could win). Update the server and the nodes.
- **ETA:** each worker shows its time and what finished workers of the project really took, and "late" after that. Leaders
  say first when something will be ready. Update the server.
- **Timezone:** `[general] timezone = "America/Fortaleza"` in config.toml sets the clock of dev raid, its agents and the
  root sessions; the machine itself stays as it is. `[crew] quiet` hours follow it. Update the server and the nodes.
- **Two heavy jobs at a time:** `devraid heavy` runs two builds or test suites together on a machine with 8 cores or more
  (`[crew] heavy_slots` changes it). The second starts only with 8 GB of memory free and CPU to spare. Update the server.
- **One agent per screen:** in the web app a click on the leader or a worker opens only that one, at a size that fits the
  browser, and what you type goes to it. Tabs switch between the agents of the project. On a server every agent now has
  its own tmux window; before, all shared one 80x24 window. Update the server.
- **Answers read from a screen:** nothing is posted while the agent is still thinking, and wrapped tool or tip lines are
  left out ("interrupting Claude" was the end of a tip). Update the server.
- **Secrets and envs in the web app:** a project's Activity (and Ctrl+K) has a panel to add, replace and remove its secrets
  and the env vars of its Satela app, one by one or as pasted `.env` lines. Values are never shown again. Update the server.
- **No AI credits:** every agent is told never to credit an AI or a tool. `devraid credits install` enforces it on a machine:
  git hooks clean commit messages and refuse credit lines in code, a `gh` wrapper cleans pull request texts, and Claude
  Code's own attribution is switched off. Update the server and run it once.
- **Ops:** the Luna and Satela auto-deploys say when they start; Luna's keeps the old container's logs; an @root/@home
  request waits 12 h for approval; `devraid crew watch` removes Claude scratch folders in `/tmp` idle for 24 h and warns
  when `/tmp` is over 80% full. Update the server.
- **Security:** the hub drops silent connections and refuses a bad request length. Update the server.
- **Uploads up to 500 MB:** files are written to disk as they arrive (web and phone; base64 in JSON stays at 25 MB), the
  server keeps 5 GB of disk free, agents attach up to 500 MB, video and audio play in the chat and `/api/file` answers
  `Range`. Update the server.
- **Files and images in chat:** send any common file (up to 25 MB) in every channel; images show in the chat (tap for
  full size) and other files download. Agents send files back (`team_post(files=[...])`). `/image <description>` and the
  `image_generate` tool make pictures (OpenRouter; `[web] image_model` in config.toml). Phone upload and attachments in
  docs/phone-api.md. Update the server.
- **Agent icons:** a set of line icons replaces emoji and symbols. Leaders and Luna pick a name with `set_profile`,
  Kleber with `/avatar <name>`; old emojis are ignored. Luna is bigger, with an orange ring, a star and her own crown.
  The icons also show in the sidebar and Activity. Update the server (docs/agent-colors.md).
- @root/@home: Kleber only approves or declines (web app, phone launcher, Luna). Leaders and Luna send work at any time;
  with a session running it is a follow-up, typed in only after approval. Old requests expire; agents can no longer type
  into a running super session on their own.
- **@root / @home:** their channels look like a leader's (agent cards, compact tool rows, status chip with time left,
  the current task). A session whose login expired or quota ran out is marked blocked, Kleber is told once (message and
  urgent event) and a retry of the task waits for Approve. Update the server and restart the nodes.
- **Phone API:** the Android launcher reads and posts to the channels with its own paired token (`/api/phone/*`,
  docs/phone-api.md). `devraid phone pair|list|revoke`. The web app has a "Connect a phone" panel (sidebar and Ctrl+K)
  that makes the code and lists or revokes phones. Update the server.
- **#kanban:** a board of the agents' tasks in the web app (not Luna's personal Kanban): To do, Doing, Blocked and Done
  (last 7 days) from every crew project, with project colour, owner, age and PR/site links; filter by project, "moved
  today" strip, card details with the result, workers and channel lines. Only Kleber moves a card (drag it or use its
  status menu). Also `/api/kanban`, `/api/kanban/task`, `/api/kanban/move` and `devraid view kanban`. Update the server.
- **Profile icons:** every chat shows an icon beside the agent colour in the web app. Leaders and Luna set their own
  with `set_profile`; Kleber with `/avatar` or `devraid avatar`. `get_profiles` and `/api/profiles` for other clients
  (docs/agent-colors.md).
- **Root deploy runner (off by default):** `devraid root-deploy status|now|enable|disable <name>` on the root node, first
  job `satela`. A new `main` commit with green GitHub checks runs the app's own deploy script; a commit that adds a
  database migration waits for Kleber. Kleber and the project's leader get the result. Update the server and the node.
- **PR inbox:** `devraid prs` lists the open pull requests of every crew project with risk, CI and review; `devraid pr
  <project> <number> approve|fix|reject` decides. Also `/api/prs`, `/api/pr-action`, `/raid/prs`, `/raid/pr-action` and
  the tools `pr_inbox` / `pr_action`. Luna may approve only low-risk PRs, and her approval never deploys. A project says
  if a merge deploys with `"deploy_on_merge"` in projects.json (Satela-linked projects and dev raid itself count as yes without it).
- **Luna auto-deploy (off by default):** `devraid luna-deploy status|now|enable|disable` on the root node. It deploys a new
  `suna-v2` main commit only with green GitHub checks, runs the tests in the new image, keeps the container's settings,
  and goes back to the old container by itself when the new one is not healthy.
- **Live progress for @root / @home:** while a super session runs, its node sends what is new about every 30 s (from the
  Claude transcript, or the screen for other models) to `#_root` / `#_home`: what it says and the tools it runs, never
  tool output, secrets masked, shown dimmed. After 5 quiet minutes it says it is still working. Update the server and
  the node for this to work.
- **Web app new look:** the same design tokens as Luna (`webapp/src/design/tokens.css`, a copy from `suna-v2`), Geist
  bundled, 16px text, AA contrast in light and dark, 44px buttons. Approve, Allow, Sleep, Interrupt and "mark done" ask
  for a second tap. The name on screen is now "dev raid".
- **Fast web terminal:** the live terminal is now a byte stream instead of a screen copy. The server attaches a real
  tmux client on a pty (a private grouped session per tab with `ignore-size`, so the PC's view and the agent's size never
  change; remote projects go over `ssh -t`) and sends its raw output batched every 8 ms (at once from 16 KB), wrapped in
  DEC 2026 synchronized output. Keys go straight into the pty (no `tmux send-keys` process per key), each with a seq
  that the server ACKs; unACKed keys are re-sent after a reconnect and never typed twice. The page writes output once
  per animation frame, paints typed characters at once (`xterm-zerolag-input`, MIT), pings every 30 s and reconnects
  after 4 s of silence. Secrets are still masked (same length, so the layout stays right). The phone key bar has Esc,
  Tab, one-shot Ctrl (also Ctrl+arrows), arrows that repeat when held, ^C and Enter, and never steals the keyboard.
- **Web app for the crew:** `devraid web` now serves a Svelte app (source in `webapp/`, built into `raidpoint/webui`,
  so the server still needs no Node). It has the project list, the channel's conversation as cards, the activity
  (leader, workers, terminals, tasks) and a message box that goes through the same `crew.chat` as the TUI. Leaders,
  workers and terminals open as live terminals (xterm.js over a WebSocket that mirrors the tmux pane, full keyboard,
  Esc Esc closes). You can dictate (Web Speech, pt-BR/en), attach or paste images (`POST /api/upload` saves them under
  `<project>/.raid/uploads`, and the leader gets the path), answer approvals and `/allow` requests from a banner, use
  Ctrl+K and Alt+↑/↓, and switch between dark and light. On a phone it goes projects → chat → activity.
  Rebuild: `cd webapp && npm ci && npm run build`.
- **The /dev/raid agent:** `devraid agent` is a coding agent for the terminal and panes, on any OpenRouter model
  (DeepSeek by default). It has file, edit, search, shell, web and task-list tools, plus every raidpoint MCP tool. It comes
  with ask/auto/yolo permissions, saved and resumable sessions, automatic compaction, cost tracking, project briefing and
  AGENTS.md/CLAUDE.md instructions, and a status in the sidebar. New *Raid* presets: DeepSeek, DeepSeek Pro, Qwen, Kimi,
  GLM, MiniMax. `devraid openrouter key|status|models` manages the key (system keyring) and lists models. See `docs/agent.md`.
- **OpenRouter orchestrator:** `[orchestrator] provider = "openrouter"` with a model slug (`anthropic/claude-opus-5.5`, ...)
  runs any OpenRouter model as the orchestrator, streamed, with the devraid tools and their approvals, retries on 429/5xx
  and clear 401/402 errors. The key comes from `OPENROUTER_API_KEY` or a Project secret. `devraid ask` sends one message
  from the terminal. See `docs/orchestrator.md`.
- **Shift+drag copies from one pane only:** holding Shift to select (needed over Claude Code and other TUIs that grab
  the mouse) used the terminal's own selection, which ran across every pane side by side. The app now hands Shift+drag to tmux,
  which selects inside the pane under the pointer and copies on release (clamped to that pane).
- **Runs on a server, without the app:** `install.sh --headless` installs only the CLI, hooks and MCP (python3, tmux and git; no GTK).
  `devraid startup <project> <agent|command>…` says what should run in a project, `devraid up` starts those sessions detached,
  and `devraid service install` brings them back after a reboot (systemd user unit + linger). Requests from agents are answered
  in the terminal (`devraid approvals [--watch]`, `approve|deny <id>`), secrets can live in owner-only files where there is no
  keyring (`[secrets] backend = "file"`), and `devraid config` edits settings. `doctor` and `update` know a server install.
  See `docs/server.md`.
- **Agents commit and push:** every briefing (and the AGENTS.md block) now carries a git protocol: small commits, nothing left
  uncommitted or unpushed, never force-push. `[agents] git = "push" | "commit" | "off"`, plus `[agents] rules` for your own
  house rules, told to every agent.
- **Bridge:** agents running on an ssh/mosh host can use /dev/raid on your machine (talk to other agents, read their output,
  project memory) through a reverse tunnel with a restricted tool list. `devraid bridge install|up|status`; the app opens the
  tunnel when you open a remote project. See `docs/bridge.md`.
- **Fix stray floating shells:** tmux 3.8 binds Ctrl+drag (and `prefix *`, `prefix Tab`, the empty-area right-click menu) to floating panes,
  which fired by accident on Ctrl+click/drag. The default `tmux.conf` now unbinds them. Existing installs keep their own
  `~/.raid_point/tmux.conf`: append the `unbind` block from `config/tmux.conf`.
- **Orchestrator:** choose the AI you chat with (`[orchestrator]` in config.toml): headless Claude Code, or any service that speaks
  the small REST contract in `docs/orchestrator.md` (bearer token from a private file, https only, no redirects, optional SSE).
- **Orchestrator chat panel** (`Ctrl+Shift+K`) with the approvals the AI is waiting for (approve / reject).
- **AIs know about secrets:** Claude Code sessions are told the secret *names* of the project at start and what was added or removed
  on the next prompt (never values); `devraid mcp` now ships usage instructions to every MCP client. The orchestrator token can come
  from a Project secret (`token_secret = "project/NAME"`).
- **MCP catalog:** tools moved to `raidpoint/tools.py` (no change to names, parameters or output); `tools/list` now carries
  `_meta.devraid/catalogVersion`, and `tests/golden_tools.json` locks the catalog.
- **Plugins:** out-of-process MCP plugins in `~/.raid_point/plugins/<name>/plugin.toml`, merged into `devraid mcp` as
  `<plugin>__<tool>`. Off until enabled (`devraid plugin enable`), tied to the manifest hash, minimal environment, approval for
  every non-read-only call, untrusted-output fencing. See `docs/plugins.md` and `examples/plugins/hello`.
- **English everywhere:** interface, CLI, installer, website and docs are now in English. The guide moved to
  `guide.html` (the old `guia.html` redirects).
- **Automatic updates:** `devraid update` (or `devraid update`; `--check` only checks). The app checks every few hours:
  git checkouts are fast-forwarded (never over local changes), `curl | sh` installs get the latest GitHub release
  reinstalled in the same prefix, and distro packages (AUR/RPM) are left to the package manager. Toggle in
  Settings → Advanced → Automatic updates, or `[updates] auto = false` in `~/.raid_point/config.toml`.
  New palette commands: *Check for updates* and *Restart /dev/raid* (terminals survive the restart).
- **Fix:** agent presets (Claude, Codex, Aider, Ollama…) now start in an interactive login shell, so CLIs in
  `~/.local/bin`, nvm, etc. are found even when the app is launched from the desktop menu. When the agent exits,
  the pane drops to a shell instead of closing.

## 0.2.0 — 2026-11-13
- **/dev/raid** branding, logo and icon; single `devraid` command; `app_id` `br.com.satela.DevRaid`.
- One-line installer (`curl | sh` / `wget | sh`), `make install`, PKGBUILD (AUR), RPM spec, AppStream metainfo.
- **Orchestration:** parallel tasks (several copies/agents in worktrees) and an orchestrator agent; the MCP `spawn_agent`
  hands over the task as an argument (no `sleep`).
- **Credits:** plan limit and credits for **Codex** (read from its logs) next to Claude; `claude_plan` and `codex_plan` in MCP.
- **Appearance:** themes (Catppuccin, Tokyo Night, Gruvbox, Nord) applied to the interface and to tmux, accent color, cursor, sidebar width.
- Custom font picker (monospace only, with search): GTK's was slow and unstable without a desktop portal.
- Actions (`Ctrl+D`), visual Settings (`Ctrl+,`), Changes/diff/commit (`Ctrl+G`), text zoom.
- `projects.json` tolerates trailing commas and, if it's unreadable, the app warns instead of showing an empty list.

## 0.1.0
- First public release (as Raid Point).
