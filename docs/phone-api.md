# Phone API (the Android launcher)

Base URL `https://raid.satela.com.br` (the same paths also work under `/raid`). JSON in and out. Every POST needs
`Content-Type: application/json`. Times are unix seconds (float). Errors are `{"error": "..."}`.

A paired phone posts **as Kleber**: plain messages plus five safe commands, `/help`, `/night on|off`, `/wake @alias`, `/sleep @alias`, `/task [@alias] <text>` (answer: the usual `{"ok": true, "result": "<one line>"}`). Any other `/command` or a mention of `@root`/`@home` gets `403`. For `@root`/`@home` the phone only approves or declines (below). Lost phone: revoke it.

## Pairing

### 1. Create a code (owner)

On the server: `devraid phone pair [--name Launcher] [--ttl 10]` (agents are refused). Or from a logged-in web session:

```
POST /api/phone/pair                  Cookie: raid_session=...   X-Raid: 1
{"name": "Launcher", "ttl_min": 10}   // both optional; ttl_min: whole number 1..60, default 10

200 {"code": "ABCD-EFGH", "expires": 1796900000.0}
```

The code uses `A-Z 2-9` without `0 O 1 I`, works once, and a new code cancels the old one.

### 2. Claim it (the phone, no auth)

```
POST /api/phone/pair/claim
{"code": "abcd efgh", "device": "Pixel 9"}     // case, spaces and dashes don't matter

200 {"token": "<43 characters>", "id": 1, "name": "Launcher"}
400 {"error": "invalid or expired code"}       // wrong, expired, used or burned
429 {"error": "too many attempts"}             // 5 per minute per address: wait a minute
```

The token appears only in this answer (the server keeps its sha256): store it in the Android Keystore.
5 wrong codes in total (all addresses) burn the open code: create another one.

## With the token

Send `Authorization: Bearer <token>`. No cookie, no `X-Raid`. The token works only on the requests of this section.
`401 {"error": "unpaired"}` means unknown or revoked: delete the token and pair again.

### Channels

```
GET /api/phone/projects

200 {"channels": [
  {"id": "general", "name": "general", "alias": "main",
   "leader": {"name": "luna", "avatar": "L", "color": "luna", "icon": "crown", "featured": true},
   "last_ts": 1796900000.0, "last_text": "first line of the last message"},
  {"id": "deploy", "name": "deploy", "alias": "deploy",
   "leader": {"name": "crew", "avatar": "C", "color": "system", "icon": "", "featured": false}, "last_ts": 0, "last_text": ""},
  {"id": "dev-raid", "name": "dev-raid", "alias": "raid",
   "leader": {"name": "@raid", "avatar": "https://... or one letter", "color": "agent-0", "icon": "terminal", "featured": false},
   "last_ts": 1796900000.0, "last_text": "..."}
]}
```

`avatar`: an image address when it starts with `https://`, else a letter to draw. `icon`: the name of the agent's icon
(agent-colors.md, "Profiles"; `""` = none): a client that has the drawing shows it instead of the letter. `featured`:
true for Luna (draw her bigger). `color`: the palette slot
(`human`, `luna`, `system`, `agent-0`..`agent-11`; values and rules in [agent-colors.md](agent-colors.md)).
A channel with no message has `last_ts` 0.

### Read a channel

```
GET /api/phone/team?project=<channel id>&since=<ts>&limit=100

200 {"messages": [
  {"id": "1a2b3c4d", "ts": 1796900000.0, "from": "@raid", "to": "you", "text": "plain text", "kind": "msg", "avatar": "R", "icon": "terminal", "featured": false,
   "attachments": [],
   "reply_to": {"id": "9f8e7d6c", "from": "@raid", "excerpt": "PR #52 is green. Ship it?"}}      // null when it answers nothing
]}
400 {"error": "unknown project"}
```

`reply_to` (message `id`, its sender, the first 300 characters on one line, @mentions removed) is on a message that was
sent as a reply: draw it as a small quote above the text; a tap scrolls to the message with that `id`, if you have it.

Oldest first: the newest `limit` messages (default 100, 1..500) with `ts` greater than `since` (default 0). To poll, send
the last `ts` you have. Kleber is `"you"`. `kind`: `msg`, `reply`, `progress`, `result`, `task`, `deploy`, `system`,
`privilege`, `think` (treat an unknown one as `msg`). A message can have fewer items than `limit` even when older ones
exist (empty screen leftovers are dropped).

`attachments` lists the files sent with the message (empty for most):

```
{"kind": "image", "name": "chart.png", "size": 48213, "url": "/api/file?id=dev-raid%2F20261212-101500-chart.png",
 "line": "[image] /srv/.../.raid/uploads/20261212-101500-chart.png"}
```

`text` is unchanged and still has those lines: **when you draw the files, hide the lines equal to each `line`**.
`kind`: `image` (show a thumbnail; tap = full size) or `file` (a chip with `name` and `size`; tap = download and open).

### Download a file

```
GET /api/file?id=...          Authorization: Bearer <token>      // the attachment's url, as it is

200 the bytes. Images: Content-Type image/png|jpeg|gif|webp, inline. Other files: Content-Disposition: attachment
401 {"error": "unpaired"}
404 {"error": "not found"}
```

`Range: bytes=a-b` (also `a-` and `-n`, one range) answers `206` with `Content-Range`; `416` when it is outside the file.
Use it to resume a download or to play video and audio.

The request needs the header, so an image loader must be given it. Files never change under the same url (cache them).

### Upload a file

```
POST /api/phone/upload?project=<channel id>&name=<file name>
Content-Type: application/octet-stream          // the body is the file itself

200 {"ok": true, "line": "[image] /srv/...", "kind": "image", "name": "photo.jpg", "bytes": 48213, "url": "/api/file?id=..."}
400 {"error": "this file type is not allowed (.apk)" | "empty file" | "unknown project" | ...}
413 {"error": "too big (max 500 MB)"}           // JSON: max 25 MB
```

JSON also works: `{"project": "...", "name": "...", "data": "<base64>"}` with `Content-Type: application/json`.
Up to **500 MB** as raw bytes: stream the file from disk (do not load it in memory), with `Content-Length` (no chunked
encoding). JSON is for small files, up to 25 MB. The server keeps 5 GB of disk free and answers
`400 {"error": "not enough disk space on the server"}` otherwise. A connection silent for 2 minutes is dropped. Images (png, jpg, gif, webp, told by their content), pdf, text (txt, md, csv, tsv, json, log, yaml,
toml), office (doc(x), xls(x), ppt(x), odt, ods), archives (zip, gz, tar, 7z), audio, video and heic.

**Uploading does not post.** To send it, put each returned `line` on its own line of the text you post (below):
`{"project": "dev-raid", "text": "look at this\n[image] /srv/..."}`.

### Post

```
POST /api/phone/team
{"project": "<channel id>", "text": "hello", "force": false, "reply_to": "<message id>"}     // text is cut at 4000 characters; force: below; reply_to is optional

200 {"ok": true, "result": "to @raid: ..."}      // what the crew did with it, a short text to show
400 {"error": "empty message" | "unknown project" | "unknown command /x (try /help)"}
403 {"error": "..."}                             // not allowed
```

Same behaviour as typing in the web app: in a project it goes to its leader, in `general` to Luna.

**Reply (like WhatsApp).** Send `reply_to` with the `id` of the message being answered. The agent receives
`(reply to your message of 08:40: "<excerpt>")` before your text, so it knows what you answer; the message is stored
with `reply_to` and every client shows the quote. An unknown id is ignored (the message is still sent). Put `@alias ` at
the start of `text` yourself when the message you answer came from an agent (its `from`, e.g. `@raid`): it is what wakes
that agent in `general`. Example:
`{"project": "general", "text": "@raid yes, ship it", "reply_to": "9f8e7d6c"}`

A busy leader normally gets the message later (`result` says `queued`). With `"force": true` it is typed into the
leader **now**, together with everything already queued. It changes nothing for Luna. A leader that is showing a
question with options is not typed into (the message stays queued: answer in the web app).

### Status (who is doing what)

```
GET /api/phone/status

200 {"projects": [
  {"project": "dev-raid", "alias": "raid",
   "agents": [
     {"name": "@raid", "state": "working", "model": "claude:sonnet", "task": "Fix the login",
      "queued": [{"id": "1a2b3c4d", "from": "you", "text": "also the signup", "ts": 1796900000.0}]},
     {"name": "w-025129-1", "state": "idle", "model": "claude:sonnet", "task": "first line of its task", "queued": []}
   ],
   "tasks": {"todo": 2, "doing": 1}}
]}
```

- Every crew project. The first agent is always the leader (`@alias`); the others are its running workers.
- `state`: `working`, `idle`, `waiting` (the leader asked something and waits for an answer) or `sleeping` (leader not
  running; a message wakes it). Workers are only `working` or `idle`.
- `task` is one line or `null`. `queued` (leader only) are the messages not delivered yet; `from` is `"you"` for Kleber.
  Secrets are shown as `«secret»`.

### Screen (the agent's terminal)

```
GET /api/phone/screen?project=<project or alias>&pane=<agent name>

200 {"pane": "@raid", "text": "last 120 lines, plain text", "ts": 1796900000.0}
400 {"error": "unknown project" | "no such agent"}
429 {"error": "too many requests"}              // 1 per second per phone
```

- `pane`: an agent `name` from the status; empty = the leader. Only the project's leader and workers can be read.
- A sleeping leader answers `{"pane": null, "text": "", ...}`.
- The server keeps the screen for 2 s: asking every 2-3 s is enough. Secrets are masked.

### Send one queued message now

```
POST /api/phone/inbox/force
{"project": "<project or alias>", "id": "<queued message id>"}

200 {"ok": true, "sent": true, "result": "delivered 1"}
200 {"ok": true, "sent": false, "result": "leader asks you a question: queued (...)"}   // show result
400 {"error": "that message is not queued any more" | "which message? send its id" | "unknown project"}
```

A sleeping leader is woken with the message.

### Approve or decline `@root` / `@home` / a PC worker / a secret / a send

Leaders and Luna send tasks for the super agents, and leaders ask for a privileged worker on Kleber's PC; nothing runs
until Kleber taps. These two routes are the only way a phone touches `@root`/`@home` (the paired phone is Kleber's own
device). Nothing is typed.

```
GET /api/phone/approvals

200 {"approvals": [
  {"id": "1a2b3c4d", "target": "root", "task": "full task text", "by": "@raid", "why": "disk at 95%",
   "minutes": 60, "kind": "start", "ts": 1796900000.0},
  {"id": "5e6f7a8b", "target": "pc", "task": "full task text", "by": "@vulnix", "why": "needs the mod files",
   "minutes": 0, "kind": "pc", "ts": 1796900100.0, "alias": "vulnix", "project": "vulnix", "trust_hours": 2}
], "trust": [{"project": "scm", "alias": "scm", "until": 1796907000.0, "left": "1 h 40 min"}]}

POST /api/phone/approvals/decide
{"id": "1a2b3c4d", "approve": true}

200 {"ok": true, "status": "allowed" | "sent" | "denied"}
400 {"error": "no pending @root/@home request ... (answered, replaced or expired)"}   // reload the list
```

- Oldest first; an empty list means nothing waits. `target`: `root` (the VPS) or `home` (Kleber's PC). `by`: `@alias` or `luna`.
- `kind` `start`: approving starts a session of `minutes` minutes (`status: allowed`). `kind` `followup`: a session is
  already running, approving types the task into it (`status: sent`); `minutes` is what is left of that session.
- `kind` `pc` (`target` `pc`): a leader wants a privileged worker on Kleber's PC for one task. No time limit (hide
  `minutes`); it starts when the PC is online (`status: allowed`). Expires unanswered after 24 h. Its event title is
  `[@alias] PC: <first line of the task>`.
- **Trust ladder** (`pc` only, never `@root`/`@home`): label the button **Allow (trusts it for `trust_hours` h)**. Each
  allow lets that project's next PC requests start without a tap for 1, 2, 4, then 8 h; a deny or 24 h without an allow
  starts over. `trust` lists the open windows; end one with `POST /api/phone/team`
  `{"project": "general", "text": "untrust @alias"}`.
- `kind` `pc`: `task` is ready to show: `why: ...` first, then `task: ...` shortened to 300 characters; `why` is `""` and
  `full_task` has the whole task (let Kleber open it before approving).
- Show the whole `task` and `why`, one **Approve** and one **Decline** button (confirm Approve with a second tap).
- An unanswered request expires after 12 h (`[crew] super_request_ttl_min`); a follow-up after 24 h or when its session
  ends. An approved one that no node picks up expires after its session length.
- The decision is written on the `#root`/`#home` channel with the device: `approved by Kleber (phone: Pixel 9 #3)`.
- New requests also arrive as an urgent `approval` event (title `[@root] <first line of the task>`).
- **Trust ladder is OFF** until Kleber turns it on (`[crew] trust_ladder = true`): then `trust_hours` is `0`, the
  button is plain **Allow**, and `trust` is empty.
- `kind` `secret` (`target` `secrets`): an agent wants to run ONE command with a Project secret. `task` is the whole
  request text (`Command: ...`, the secret names, `Purpose: ...`); `why` is the purpose line; `by` is the agent;
  `project` its project. An approval covers that project's secrets for a while (the server's
  `[secrets] approve_window_min`).
- `kind` `connector` (`target` = the tool, e.g. `whatsapp_send`, `calendar_create`): an agent wants to send a WhatsApp
  message or create a calendar event; `task` shows exactly what will be sent.
- `secret` and `connector` items also carry `expires_in` (seconds left); `minutes` is `0` (hide it). Decide them with
  the same `POST /api/phone/approvals/decide`; answer `{"ok": true, "status": "approved" | "denied"}`.

```
  {"id": "0bb33bfb7d", "target": "secrets", "task": "Command: ...\nSecrets: HERMES_TOKEN\nPurpose: test the API",
   "by": "Lead", "why": "test the API", "minutes": 0, "kind": "secret", "ts": 1797108110.7, "project": "suna-v2",
   "expires_in": 540}
```

## Manage phones (owner: web session, or the CLI)

```
GET  /api/phone/devices
200 {"devices": [{"id": 1, "name": "Launcher", "device": "Pixel 9", "created": 1796900000.0, "last_used": 0}]}

POST /api/phone/devices/revoke     X-Raid: 1
{"id": 1}
200 {"ok": true}                   404 {"error": "not found"}
```

CLI: `devraid phone list`, `devraid phone revoke <id>`. `last_used` is updated at most once a minute.

## One pairing through Luna (no second code)

A phone already paired with Luna can get its dev raid token from Luna; the phone never sees a code for dev raid.
Luna calls the dev raid **hub** (her existing `DEVRAID_HUB_TOKEN`, Docker bridge only; these tools exist only for her):

```
tools/call phone_mint   {"luna_device_id": 7, "device": "Pixel 9", "name": "Launcher"}
  -> {"token": "<43 chars>", "id": 3, "name": "Launcher", "base": "https://raid.satela.com.br"}
tools/call phone_revoke {"luna_device_id": 7}   -> {"ok": true, "revoked": 1}
```

- `luna_device_id`: Luna's device id, integer or string (7 and "7" are the same device).
- One token per Luna device: `phone_mint` again for the same id replaces the old token (the old one gets `401`).
- When Luna disconnects a device she calls `phone_revoke`: its dev raid token stops at once. Code-paired phones are not touched.
- Luna gives `token` + `base` to that phone only (e.g. her `POST /api/raid/token` with the Luna device Bearer) and never logs it.
- The phone then uses `Authorization: Bearer <token>` on `/api/phone/*` exactly as above. On `401` ask Luna again.
- The web panel lists these phones too (`via_luna: true` in `GET /api/phone/devices`); revoking one there works too (Luna's next mint makes a new one).
