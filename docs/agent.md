# The /dev/raid agent (`raidpoint agent`)

A coding agent that runs in your terminal or in a /dev/raid pane, like Claude Code or agy, but with **any model on
[OpenRouter](https://openrouter.ai)**. The default is DeepSeek (`deepseek/deepseek-v4.1-flash`): cheap, fast, and good with
tools. Claude Code is still there as the `Claude` preset. Both are first-class.

## Set up (once)

1. Create a key at <https://openrouter.ai/keys>.
2. `raidpoint openrouter key` (it asks for the key; `raidpoint openrouter key <file>` reads it from a file). The key goes to
   the system keyring, never to `config.toml` or git. Exporting `OPENROUTER_API_KEY` also works and takes precedence.
3. `raidpoint openrouter status` checks the key and shows your credit usage. `raidpoint doctor` checks it too.

## Use

```sh
raidpoint agent                         # interactive, in the current folder
raidpoint agent "fix the failing test"  # interactive, starting with a task
raidpoint agent -p "explain src/x.py"   # one task, prints the answer (scripts, CI); stdin works too
raidpoint agent -c                      # continue the last session in this folder
raidpoint agent --resume <id>           # a specific session (/sessions lists them)
raidpoint agent --model qwen/qwen3.7-plus --mode auto
```

In the app, open the agent from the **Raid** presets (new pane), or let the orchestrator spawn one with `spawn_agent`:

| Preset | Model | Price per M tokens (in/out) |
|---|---|---|
| Raid | `deepseek/deepseek-v4.1-flash` (the `[agent] model` default) | ~$0.05 / $0.48 |
| Raid DeepSeek Pro | `deepseek/deepseek-v4-pro` | ~$0.73 / $1.52 |
| Raid Qwen | `qwen/qwen3.7-plus` | ~$0.32 / $1.28 |
| Raid Kimi | `moonshotai/kimi-k3.1-pro` | ~$0.25 / $8.80 |
| Raid GLM | `z-ai/glm-5.3` | ~$0.07 / $1.40 |
| Raid MiniMax | `minimax/minimax-m3` | ~$0.30 / $1.20 |

Prices change; `raidpoint openrouter models [filter]` (or `/models` inside the agent) lists every model with tool support
and its current price. Any slug works with `--model` or `/model`.

## What it can do

- **Files:** `read_file` (numbered lines), `edit_file` (exact, unique replacement, with a colored diff), `write_file`,
  `list_dir`, `glob`, `grep` (ripgrep when installed). An existing file must be read before it is changed, and it is read
  again if it changed on disk since.
- **Shell:** `bash` in the working folder (timeout 120 s, max 600 s; the process group is killed on timeout or Ctrl+C).
  `OPENROUTER_API_KEY` is removed from its environment, and project secret values are masked in every tool result.
- **Web:** `web_fetch` (HTML turned into text).
- **Planning:** `todo_write` keeps a visible task list.
- **/dev/raid:** every tool of the `raidpoint` MCP server: spawn and talk to other agents, read their panes, project memory,
  `run_with_secrets`, CI status. A Raid agent can orchestrate other agents (Claude included).
- **Context:** the system prompt carries the folder, git branch/status/recent commits, the /dev/raid project briefing
  (git protocol, memory, secret names), and instructions from `~/.raid_point/AGENTS.md`, `~/.claude/CLAUDE.md`, and
  every `AGENTS.md` / `CLAUDE.md` / `.devraid/agent.md` from the repository root down to the folder.
- **Long sessions:** when the context passes 80% of the model's window, the conversation is summarized automatically
  (`/compact` does it by hand). Sessions are saved after every message in `~/.raid_point/data/agent-sessions/` (chmod 600).
- **Cost:** tokens and spend (as reported by OpenRouter) after each answer and in `/cost`. Anthropic models get prompt-cache
  breakpoints; the other providers cache automatically.
- **The sidebar:** sessions show up in /dev/raid like Claude's (working / waiting for approval / idle).

## Permissions

| Mode | File edits | Commands | Web |
|---|---|---|---|
| `ask` (default) | asks | read-only commands (ls, cat, grep, git status/log/diff...) run, the rest ask | asks |
| `auto` | inside the working folder: free; outside: asks | asks | asks |
| `yolo` | free | free | free |

At a prompt: `y` allows once, `a` allows that kind for the rest of the session, `n` denies, and `n <reason>` tells the model
why. With `-p` (no human), anything that would ask is denied: use `--mode auto` or `--mode yolo` there. Set the default in
`config.toml`:

```toml
[agent]
model = "deepseek/deepseek-v4.1-flash"
mode = "ask"            # ask | auto | yolo
# token_secret / token_file / token_env: override where the key comes from (same as [orchestrator])
```

## Commands inside the agent

`/model [slug]` · `/models [filter]` · `/mode [ask|auto|yolo]` · `/todos` · `/cost` · `/compact` · `/clear` ·
`/sessions` · `/resume <id>` · `/diff` · `/help` · `/exit`. End a line with `\` to continue it; pasted multi-line text
arrives as one message. Ctrl+C interrupts the agent (the conversation stays valid), Ctrl+D quits.
