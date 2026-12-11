# Phone API (the Android launcher)

Base URL `https://raid.satela.com.br` (the same paths also work under `/raid`). JSON in and out. Every POST needs
`Content-Type: application/json`. Times are unix seconds (float). Errors are `{"error": "..."}`.

A paired phone posts **as Kleber**, but only plain messages: text starting with `/` (commands) or mentioning `@root`/`@home` gets `403` (do those in the web app). Lost phone: revoke it.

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

Send `Authorization: Bearer <token>`. No cookie, no `X-Raid`. The token works only on the three requests below.
`401 {"error": "unpaired"}` means unknown or revoked: delete the token and pair again.

### Channels

```
GET /api/phone/projects

200 {"channels": [
  {"id": "general", "name": "general", "alias": "main",
   "leader": {"name": "luna", "avatar": "L", "color": "luna"},
   "last_ts": 1796900000.0, "last_text": "first line of the last message"},
  {"id": "deploy", "name": "deploy", "alias": "deploy",
   "leader": {"name": "crew", "avatar": "C", "color": "system"}, "last_ts": 0, "last_text": ""},
  {"id": "dev-raid", "name": "dev-raid", "alias": "raid",
   "leader": {"name": "@raid", "avatar": "https://... or one emoji/letter", "color": "agent-0"},
   "last_ts": 1796900000.0, "last_text": "..."}
]}
```

`avatar`: an image address when it starts with `https://`, else an emoji or letter to draw. `color`: the palette slot
(`human`, `luna`, `system`, `agent-0`..`agent-11`; values and rules in [agent-colors.md](agent-colors.md)).
A channel with no message has `last_ts` 0.

### Read a channel

```
GET /api/phone/team?project=<channel id>&since=<ts>&limit=100

200 {"messages": [
  {"id": "1a2b3c4d", "ts": 1796900000.0, "from": "@raid", "to": "you", "text": "plain text", "kind": "msg", "avatar": "R"}
]}
400 {"error": "unknown project"}
```

Oldest first: the newest `limit` messages (default 100, 1..500) with `ts` greater than `since` (default 0). To poll, send
the last `ts` you have. Kleber is `"you"`. `kind`: `msg`, `reply`, `progress`, `result`, `task`, `deploy`, `system`,
`privilege`, `think` (treat an unknown one as `msg`). A message can have fewer items than `limit` even when older ones
exist (empty screen leftovers are dropped).

### Post

```
POST /api/phone/team
{"project": "<channel id>", "text": "hello"}     // text is cut at 4000 characters

200 {"ok": true, "result": "to @raid: ..."}      // what the crew did with it, a short text to show
400 {"error": "empty message" | "unknown project" | "unknown command /x (try /help)"}
403 {"error": "..."}                             // not allowed
```

Same behaviour as typing in the web app: in a project it goes to its leader, in `general` to Luna.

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
