# The crew: /dev/raid as an IRC of AI agents

Design agreed with Kleber on 2026-12-08, using patterns from Nous Research's Hermes Agent (studied at commit
`8b10ecbd`; file references below are from that repository).

## Who is who

| Role | Lives on | Life | Wakes up when |
|---|---|---|---|
| **Kleber** | anywhere (TUI over SSH, phone) | — | — |
| **Luna** (master) | VPS (Hermes) | always on, the only **heartbeat** | her own heartbeat, or a message to her |
| **Leader** (one per project, nick = the project's short alias: `@scm`, `@shadow`...) | **VPS only** | persistent conversation, **no heartbeat**: sleeps when idle | an `@alias` from Kleber or Luna, or a worker reporting back |
| **Worker** | VPS (normal) or **PC** (privileged) | one task, **dies when it ends** | started by its leader |

- **Aliases**: every project has a short name used as the leader's nick and the channel: `scm` = neodelta-next.
- **Channels**: `#general` (Kleber + Luna) and one per project (`#scm`). A message in a project channel without an
  `@` goes to its leader (Hermes "routing: lead", `hosted_room_lead.py`).
- **Bot loops**: agent-to-agent messages carry a hop count; after N hops without a human, they stop (Hermes
  `bot_loop_guard.py`).

## Persistence (copied from Hermes)

- A leader's state is its **conversation** (the CLI session, resumed with `--continue` / the session id) plus a
  durable **inbox** of what was sent to it. Hermes keeps `session_admissions`: every input with
  `intent` (queue / steer) and `status` (queued → started → done), unique per request, so a restart never loses or
  doubles a message. Ours: `data/crew/<project>/inbox.jsonl` with the same states.
- **Waking**: `@scm do X` → append to the inbox → if the leader is asleep (no pane), start it resuming its session
  and hand it the inbox; if it is awake and idle, type it in; if it is busy, it stays queued and is delivered when
  it goes idle (Hermes heartbeat poller: "fire only if idle and the queue is empty", `gateway/run_goals.py`).
- **Sleeping**: a leader idle for N minutes (default 20) with no running workers is closed. Its session stays and it
  resumes on the next `@`. A leader with work in progress keeps running 24/7.
- **Crash recovery**: at start the supervisor checks each worker's liveness (pid **and** start time, so a reused pid
  is not mistaken for it; Hermes `recover_abandoned_delegations`). Workers whose process died get
  `status: unknown`, the tail of their screen and their git state, and their leader is told once.

## Workers and monitoring (copied from Hermes `delegate_task`)

- A worker gets a **fresh conversation**, a focused prompt, its own git worktree, and **fewer tools than its leader**:
  no spawn_worker (no recursion), no memory writes, no messages to anyone but its leader.
- The leader sees **only the final summary**, never the worker's steps (keeps the leader's context small).
- **One shared watchdog**, not one per worker: every 30 s it compares a progress token (screen hash, idle seconds).
  Frozen 15 cycles while idle (7.5 min) or 40 inside a tool (20 min) → interrupt, wait a 2-minute grace, then
  finish it as `stalled` (Hermes `child_run.py:348-430`, `background.py:1138-1223`).
- **Result shape** (Hermes `child_run.py:705-770`): `status` completed | failed | interrupted | stalled,
  `exit_reason`, `summary`, `duration_s`, `model`, `branch`.
- **Results are written before anyone is told**, and replayed at start if nobody received them
  (Hermes `restore_undelivered_completions`).
- **Steer / stop**: the leader can send a correction to a running worker or stop it (`/stop w-docs`).

## Privileged workers on the PC

- The PC **never hosts leaders**. It runs a **PC node**: it connects **out** to the VPS hub (the VPS cannot reach
  in) and offers workers that can use the PC: Kleber's files in allowed folders, games/mods (Varredura), privileged
  SSH.
- A leader that needs one calls `request_privilege(task, why)`. Kleber sees it in the channel and on the phone and
  answers **`/allow @scm`** (or `/deny @scm`). Only Kleber can allow; Luna and leaders cannot.
- The grant is keyed to **that one worker** and is revoked when the worker dies (Hermes keys grants by session and
  clears them in the child's cleanup: `approval/gate.py _session_grant_key`, `clear_session`).
- The PC node never accepts shell commands from the VPS, only "start a privileged worker for this allowed task";
  secrets and SSH keys never leave the PC. While the PC is off, the request waits ("waiting for PC").

## Models: the rail of locks (built)

Per-tier chains, a provider out of quota is locked until it resets (`raidpoint/crew.py`):

- leader: Claude Opus → agy Argon → agy Hydrogen → OpenRouter DeepSeek
- worker: Claude Sonnet → agy Argon → agy Hydrogen → OpenRouter GLM
- thinker (`think`, for Luna and leaders): Claude Opus → agy Opus → OpenRouter DeepSeek

## Commands (TUI and phone)

`@scm <text>` wake/talk to a leader · `/allow @scm` · `/deny @scm` · `/task <text>` · `/workers` · `/stop <worker>` ·
`/think <question>` · `/night on|off` · `/alias scm neodelta-next`

## Status (2026-12-09)

All five steps are built and running on the VPS: aliases, durable inbox, @ wake and sleeping leaders
(`devraid-crew.service`); the worker watchdog and typed results; the IRC chat in the TUI (#general, channels, nick
list, /commands); privileged PC workers (`raidpoint node`, needs `[node] folders` on the PC); Luna as master of
#general (orchestrator provider `http` -> her `/api/chat`, her `@alias` lines wake leaders).

## Build order

1. Aliases + inbox + wake by `@` + sleeping leaders (on top of the crew engine already built).
2. Worker monitoring: shared watchdog, typed results, written-then-delivered, replay at start.
3. The IRC-style TUI: channels, nick list (leaders asleep/awake, workers), the commands above.
4. `request_privilege` + `/allow` + the PC node (outbound connection, privileged workers, grant dies with the worker).
5. Luna as master: her heartbeat and `@` wake, using these tools.

## Auto-update on push

Push to GitHub and the VPS follows by itself:

- Every ~2 minutes `crew watch` fetches each project checkout and fast-forwards it (`raidpoint crew sync` does it now).
  A checkout with local changes or local commits is never touched; its channel is told once.
- A pull of /dev/raid itself reinstalls it, keeps the last 5 installs in `~/.local/lib/devraid.versions/`, checks that
  the new copy starts and rolls back by itself if it does not, then restarts crew, hub and web.
  `raidpoint crew rollback` goes back one version by hand.
- The nodes (root on the VPS, the PC) install GitHub `main` themselves every ~30 minutes and restart on the new code
  (`[crew] node_auto_update = false` turns it off).

## The web terminal (DevRaid next, phase 1: speed)

`/api/term` streams the bytes of a real tmux client instead of polling `capture-pane`: one private grouped session
per browser tab (`rpweb-*`, hidden from the Sessions tab, destroyed with its client), attached with `ignore-size` on a
pty whose size follows the agent's window. Output is batched (8 ms, 16 KB) inside DEC 2026 markers; input is written to
the pty with a seq and ACKed, re-sent after a reconnect, applied once. Code: `raidpoint/web.py` (`TermStream`),
`webapp/src/term.js`, `webapp/src/lib/termio.js`.

Credits: the batching, synchronized output and seq/ACK input design follow
[Codeman](https://github.com/Ark0N/Codeman) by Ark0N (MIT); the local echo overlay is its npm package
[`xterm-zerolag-input`](https://www.npmjs.com/package/xterm-zerolag-input) (MIT).

## Autonomy that saves the plan usage (phase 3, `raidpoint/autonomy.py`)

Kleber codes on the same Claude plan, so the crew spends model calls only when they are worth it:

- **Check before wake**: before Luna's heartbeat round a deterministic check looks for open tasks, queued inbox,
  undelivered worker results, queued reviews, an idle leader whose HANDOVER has a "Next", a failed CI or deploy, or no
  round for `patrol_idle_hours`. Nothing -> no model call, the skip is recorded in `data/crew/autonomy.json` and it
  checks again in `patrol_recheck_min`. `[crew] patrol_check = "script"` runs per project (argv[1] = project, cwd = its
  folder) and prints `{"wake": false}` to veto or `{"wake": true, "reason": "..."}` to add a reason.
- **Finish check**: a worker's DONE (or a leader's `RESULT done`) is compared by a cheap one-shot model (`[crew] cheap`
  chain, default the worker chain) with the task text and the git diffstat; `{"done": false, "missing": ...}` puts
  "finish check: missing ..." in the leader's inbox, at most `finish_check_bounces` (1) times per task.
- **Memory review**: every `memory_review_turns` (10) leader turns and when a leader is put to sleep, a cheap pass over
  the tail of its Claude transcript adds up to `memory_review_max` (3) deduped memories and refreshes a stale HANDOVER.md.
- **Auto-resume**: a limit banner with a reset time ("resets 8pm (America/Sao_Paulo)", "resets at 15:00", "resets in
  2h") locks the provider until reset + `resume_grace_s` (120 s) and then sends Escape + `continue` to the agent that was
  cut off if it still runs that model, every `resume_retry_min` (5) up to `resume_max_tries` (12). Survives restarts.
- **Quiet runs**: `HEARTBEAT_OK` / `ACK` / "nothing to do" are logged, not posted to #main (`quiet_runs = false` turns it off).

Switches (all on by default): `patrol_precheck`, `finish_check`, `memory_review`, `auto_resume`, `quiet_runs`.
Heavy work runs in `autonomy.tick()` from `crew watch`, never inside an agent's tool call.
