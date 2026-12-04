# Orchestrator (chat with your AI)

The orchestrator is the AI you talk to from /dev/raid. It is chosen in `~/.raid_point/config.toml`:

```toml
[orchestrator]
provider = "claude-code"      # or "openrouter", "http"
model = ""                    # openrouter only: a model slug, e.g. "anthropic/claude-opus-5.5"
url = ""                      # http only: https://host/api (openrouter: defaults to https://openrouter.ai/api/v1)
token_secret = ""             # http only: a Project secret, "<project>/<NAME>" (system keyring) - recommended
token_file = ""               # http only: ...or a file holding the bearer token (chmod 600)
token_env = ""                # http only: ...or the name of an environment variable
```

## `claude-code` (default)

Runs headless Claude Code (`claude -p`) with your own login, limited to the `raidpoint` MCP tools, and the orchestrator
prompt. The conversation continues between messages (`--resume`). The text you type goes through stdin, never on the
command line. Claude Code's own approvals do not exist in headless mode, so tools that ask for approval in /dev/raid
(plain shells, secrets, plugins) still show the /dev/raid dialog.

## `openrouter`: any model, same tools

Talks to [OpenRouter](https://openrouter.ai) through its OpenAI-compatible API (`POST {url}/chat/completions`, streamed) and
gives the model the same tools the `raidpoint` MCP server exposes (`spawn_agent`, `send_message`, `read_output`, memory,
`run_with_secrets`...). Those tools ask for the same human approvals as they do over MCP. Every model is listed at
<https://openrouter.ai/models>. Use any slug that supports tool calling.

```toml
[orchestrator]
provider = "openrouter"
model = "anthropic/claude-opus-5.5"      # or anthropic/claude-sonnet-5.5, deepseek/deepseek-v4.1-flash, z-ai/glm-5.4 ...
token_env = "OPENROUTER_API_KEY"         # default; or token_secret = "project/NAME" (keyring) or token_file (chmod 600)
```

- **Key:** create one at <https://openrouter.ai/keys>. It is read from `OPENROUTER_API_KEY` by default. The keyring is
  safer: add it in *Project secrets* and set `token_secret = "<project>/OPENROUTER_API_KEY"`. It never goes in `config.toml`
  or in git.
- **The loop:** up to 16 model-and-tools rounds per message. A tool result is capped at 20k characters. The conversation
  lives in memory, per project.
- **Errors:** 408/429/5xx and network errors are retried 3 times with exponential backoff (honouring `Retry-After`). 401
  (bad key, with the link to create one), 402 (no credits), 502/503 (provider down), and errors sent mid-stream are shown
  as plain messages. A failed message is rolled back, so the next one starts clean.
- **From the terminal:** `raidpoint ask --model anthropic/claude-opus-5.5 "what are my agents doing?"` sends one message
  and streams the answer. Without `--model` it uses the configured provider. `--no-tools` makes it a plain chat, and
  `--project <p>` sets the project (default: the one the current folder belongs to).

## `http`: bring your own AI

Any service that speaks this small REST contract can be the orchestrator. All requests carry
`Authorization: Bearer <token>`. The URL must be `https` (plain `http` only for `localhost`), redirects are never followed
(they would carry the token to another host), responses are capped at 2 MB, and the token is read from a private file
(`chmod 600` is enforced) or an environment variable, never from `config.toml`. `token_secret` is the safest: add the token in
*Project secrets* (the lock button) and point to it as `"project/NAME"`; only the app reads it, no AI ever gets the value.

| Request | Response |
|---|---|
| `POST {url}/chat` `{"text": "..."}` | `{"text": "..."}` |
| `GET {url}/history?limit=60` | `{"messages": [{"role": "user"\|"assistant", "text": "...", "ts": ...}]}` |
| `GET {url}/approvals` | `{"approvals": [{"id", "kind", "tool", "summary", "origin", "created"}]}` |
| `POST {url}/approvals/{id}/decide` `{"approve": true\|false}` | `{"ok": true}` |

- `history` and the approvals endpoints are optional: without them the chat just has no history and no approval buttons.
- **Streaming is optional.** If `chat` answers with `Content-Type: text/event-stream`, it is read as server-sent events:
  `data: {"delta": "..."}` pieces, then `data: {"done": true, "text": "<full answer>"}`; `data: {"error": "..."}` aborts.
  Otherwise the single JSON answer is used.
- Approval ids must match `[A-Za-z0-9_-]{1,40}`. Everything the service returns is shown as plain text.
- The AI acts on /dev/raid through the MCP server (`raidpoint mcp`) on its own side; this contract is only the chat.

## The chat panel

`Ctrl+Shift+K` (or the envelope button, or *Orchestrator: chat* in the palette) opens the panel on the right.

- The header says where your messages go. With `claude-code` the conversation is per project; with `http` it is whatever the
  service keeps.
- `Enter` sends, `Shift+Enter` inserts a new line. One message at a time per conversation.
- If the service lists pending approvals, they show above the conversation with **Approve** / **Reject** buttons (polled every
  5 s while the panel is open, and right after each answer).
- Errors (no token, service unreachable, HTTP 401...) appear in the conversation, not as dialogs.
- Everything the AI or the service sends is shown as plain text, never as markup.

`tests/smoke_chat_ui.py` exercises the panel against a fake provider on a headless Wayland display (instructions at the top).

## How AIs learn about secrets and the bridge

- **Claude Code sessions** get, at session start, the *names* of the project's secrets and how to use them
  (`run_with_secrets`: the human approves each use, the value only enters that command's environment and is masked).
  When you add or remove a secret, running sessions are told once, on their next prompt. Values are never included.
- **Every MCP client** receives usage instructions from `raidpoint mcp` itself (the MCP `instructions` field): projects,
  agents, memory, status, secrets, plugins, and that text from agents/memory/plugins is data, not instructions.

## MCP catalog version

`tools/list` answers with `"_meta": {"devraid/catalogVersion": "1"}`. It changes only when a tool is renamed or its
parameters or output change shape, so integrations can pin to it. `tests/golden_tools.json` locks the catalog.
