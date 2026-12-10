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
