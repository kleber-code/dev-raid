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
  answers **`/allow @scm`** (or `/deny @scm`), or taps Approve. Only Kleber decides; Luna only passes on his explicit answer, leaders cannot.
- The grant is keyed to **that one worker** and is revoked when the worker dies (Hermes keys grants by session and
  clears them in the child's cleanup: `approval/gate.py _session_grant_key`, `clear_session`).
- The PC node never accepts shell commands from the VPS, only "start a privileged worker for this allowed task";
  secrets and SSH keys never leave the PC. While the PC is off, the request waits ("waiting for PC").

## @root and @home: Kleber only approves or declines

- PC worker requests (`request_privilege`) are on the same list (kind `pc`): one tap in the web app, the phone or
  through Luna, or a plain `allow @x` / `approve @x` / `ok @x` / `deny @x` in any channel (never starts a task).
- **Trust ladder** (PC workers only; `@root` and `@home` always need a tap): each allow trusts that project for 1, 2, 4,
  then 8 h, and its requests in that window start by themselves (a line on its channel and `#main`). A deny, `untrust @x`
  (or **End trust** in the web app) or 24 h without an allow starts over. A request let through by a window runs only
  inside it.
- A leader or Luna calls `request_super(target, task, why, minutes)` at any time. With no session it is a request to
  start one; with a session on it is a **follow-up**, typed into that session only after Kleber approves (a new
  follow-up of the same asker replaces the waiting one).
- Kleber taps **Approve** or **Decline** in the web app or the phone launcher ([phone-api.md](phone-api.md)), or tells
  Luna, who answers with `approval_decide`. Nothing to type. A decline wakes the asker.
- A request waits 12 h for Kleber's tap (`[crew] super_request_ttl_min = 720`, at most 24 h; a follow-up and the retry
  of a blocked session wait 24 h, a follow-up only while its session is on). Once approved it has its session length (at
  most 24 h) to be picked up, so an old task never starts late.

## Scratch cleanup (built)

Once an hour `devraid crew watch` removes `/tmp/claude-<uid>/s/<id>` folders where nothing changed for 24 h and no
process has anything open (`raidpoint/scratch.py`), logs them (`ScratchClean` event) and warns on #general when `/tmp`
is over 80% full.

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
list, /commands); privileged PC workers (`devraid node`, needs `[node] folders` on the PC); Luna as master of
#general (orchestrator provider `http` -> her `/api/chat`, her `@alias` lines wake leaders).

## Build order

1. Aliases + inbox + wake by `@` + sleeping leaders (on top of the crew engine already built).
2. Worker monitoring: shared watchdog, typed results, written-then-delivered, replay at start.
3. The IRC-style TUI: channels, nick list (leaders asleep/awake, workers), the commands above.
4. `request_privilege` + `/allow` + the PC node (outbound connection, privileged workers, grant dies with the worker).
5. Luna as master: her heartbeat and `@` wake, using these tools.

## Team and review (`raidpoint/review.py`)

- **Typed reports**: a worker ends with `task_report(status=done|partial|failed|blocked, result, evidence=[...],
  verdict?, changes?, next?)`. The old `team_post(to='Lead', text='DONE: ...' / 'FAILED: ...')` still works. Every
  result also gets the **diffstat of the worker branch** (`git diff --stat <base>...<branch>`, base = the project
  checkout's branch). A worker that exits without reporting gets a report made from its state.
- **Checks with retry**: `checks` (a list of shell commands) in a project's entry of `projects.json`, or `[crew] checks`
  as the default. When a worker reports `done` they run in its worktree (`[crew] check_timeout_s`, default 300 per
  command). A failure is typed back into the worker's terminal (trimmed output) and it goes on, up to
  `max_check_retries` (default 2); then the result is recorded with the check outcomes (`partial` if still failing).
- **Review workers**: `spawn_worker(task, review_of=<branch>)` starts a worker that reviews that branch and answers
  `verdict=approve | changes_requested` + `changes=["file:line — what", ...]`. `[crew] review_mode = "worker"` makes a
  task marked done get a review worker on the branch named in its result (instead of going to Luna).
- **Variants**: `spawn_worker(task, variants=2|3)` (or `crew.spawn_variants`) starts that many workers on the same task
  with different hints (A as asked, B minimal change, C thorough/structural), grouped by a group id.
  `worker_control(action='compare', group=...)` shows branch, files, +/- lines, summary and status per variant;
  `action='pick'` keeps the winner and stops the others and removes their worktrees (branches are never deleted).
- **Web app**: worker result cards have **Diff** (`GET /api/diff?project=&branch=`, capped at 400 KB) and **Compare
  variants** buttons. Click a diff line to comment: `POST /api/diff-comment` types `file:line — comment` into that
  worker (or wakes the leader when the worker is gone).
- **Notifications with Approve / Deny**: `GET /api/notifications` lists pending approval requests and privilege
  requests (with actions) and recent notices; `POST /api/notify-answer` answers one. The bell in the app turns them on:
  while the page is hidden it shows system notifications with Approve / Deny buttons that answer from the service
  worker. **Web Push** is wired with VAPID signed in pure stdlib (ECDSA P-256 written out in `raidpoint/webpush.py`,
  checked against the RFC 6979 test vector): `GET /api/push-key`, `POST /api/push-subscribe`, and the web server pushes
  when something new waits. What is missing: **payload encryption** (RFC 8291 needs AES-GCM, not in the stdlib), so
  pushes are empty and the service worker fetches `/api/notifications` with the session cookie; if that cookie has
  expired the notification says only "Something waits for you". Push needs https and a browser with a push service; it
  was tested with a fake push endpoint, not yet against a real browser push service.
- **GitHub triggers** (from `crew watch`, at most every 5 min, needs `gh`): in each crew project, an open issue labelled
  `raid` becomes a task on the board (once), and a failed CI run on `main` (`[crew] github_ci_branch`) of the last 24 h
  becomes a task and wakes the leader (dedupe by run id). `[crew] github_triggers = false` or a project's
  `"github": false` turns it off.

Credit: the ideas of variants ("run a task ×2 or ×3 and keep the best diff"), review workers and GitHub triggers come
from [open-mercato/cezar](https://github.com/open-mercato/cezar) (MIT); no code was copied. The Approve / Deny push
idea comes from Codeman.

## Auto-update on push

Push to GitHub and the VPS follows by itself:

- Every ~2 minutes `crew watch` fetches each project checkout and fast-forwards it (`devraid crew sync` does it now).
  A checkout with local changes or local commits is never touched; its channel is told once.
- A pull of /dev/raid itself reinstalls it, keeps the last 5 installs in `~/.local/lib/devraid.versions/`, checks that
  the new copy starts and rolls back by itself if it does not, then restarts crew, hub and web.
  `devraid crew rollback` goes back one version by hand.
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
