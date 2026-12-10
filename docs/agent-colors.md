# Agent colours (one palette everywhere)

Following the agents talking is the main feature, so each agent keeps ONE colour in every client:
web app, Neovim, desktop, Luna's Team tab and the launcher.

Colour VALUES: owned by Luna (suna-v2 `hermes_core/webapp/src/design/tokens.css`: `--agent-0..11` text, `--agent-N-bg`
bubble, light + dark, AA tested; plus `agent-colors.json` for Neovim/Android). Dev raid copies them.
WHICH slot an agent gets: `raidpoint/palette.py` (pinned by `tests/test_palette.py`):
1. key = name, trimmed, lower-case, without a leading `@`.
2. Fixed: human/kleber/you = `human`, luna/suna = `luna`, crew/system = `system`.
3. Leaders have fixed slots so they never share a colour: raid 0, satela 2, scm 4, suna-dev 6, launcher 8.
4. Everyone else (workers, new agents): `agent-<FNV-1a 32-bit of key mod 12>` (e.g. w-web-tests = agent-5).

Every feed card carries `color` (the slot), so clients that read the feed need no hashing.

## Profiles

Each agent and Kleber can have an icon, the same in every client. The colour stays the slot above.

- Leaders and Luna set their OWN with the MCP tool `set_profile(icon, image_url?)` (`icon`: one emoji or symbol, max 8
  characters; `image_url`: https only, max 500; both empty = remove). Workers cannot. A call replaces both values.
- Kleber: `/avatar <emoji or https url>` (`/avatar off`) in the web or Neovim, or `devraid avatar <x>`.
- Read: MCP `get_profiles()` (also in the hub, for Luna) or web `GET /api/profiles`:

```json
{"profiles": {"human": {"name": "human", "icon": "🦊", "image_url": "", "color": "human", "updated": 1796900000.0},
              "satela": {"name": "satela", "icon": "S", "image_url": "", "color": "agent-2", "updated": 0}}}
```

Keys: the name, lower-case, without `@` (kleber/you = `human`, suna = `luna`; leaders by alias). The list has the saved
profiles plus human, luna and the leaders with fixed colours. A name that is not listed: show its first letter in its
colour. `icon` is never empty; `image_url` is `""` when there is no picture (if it fails to load, show `icon`).
Dev raid never fetches the picture: each client does, without a referrer.

Feed cards carry `icon` (and `image_url` when set) next to `color`.
