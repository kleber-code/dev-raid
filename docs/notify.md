# Notifications: events, webhook, callbacks

## Events

dev raid records the things that need Kleber. Luna reads them with the hub tool `notify_events` and confirms each one
with `notify_ack`.

| kind | priority | when |
|---|---|---|
| `deployed`, `done`, `ready_to_test` | normal | a message to `human` starts with `[alias] DEPLOYED:`, `DONE:` or `READY TO TEST:` |
| `blocked`, `decision`, `incident` | urgent | same, with `BLOCKED:`, `NEED-DECISION:` or `FAILED:` (also overload, failed root deploy) |
| `approval`, `pr` | | an approval request; a PR that waits for Kleber |
| `task_done` | normal | a task **created by the human or Luna** was finished as done |
| `task_blocked` | urgent | same, finished as blocked |

Task events come from `task_finish` (tool, CLI, task worker) when the status changes. Moving a card on the Kanban makes
no event. `title` is `[alias] <task title>`, `body` the result, `link` the first https URL in the result (or `""`).

## Webhook (optional)

In `~/.raid_point/config.toml`:

```toml
[notify]
webhook_url = "https://example.com/devraid-events"
```

Empty (the default) sends nothing; Luna can keep polling. Only `http`/`https` URLs. Every new event is POSTed once in the
background: 5 s timeout, 2 retries, redirects are not followed. Nothing is queued: after a failure, `notify_events` still
has the event. Without a hub token nothing is sent.

Body (UTF-8 JSON, the same object `notify_events` returns):

```json
{"id": 41, "ts": 1796900000.0, "priority": "normal", "kind": "task_done", "project": "dev-raid",
 "title": "[raid] add the phone panel", "body": "Merged: https://github.com/o/r/pull/9",
 "link": "https://github.com/o/r/pull/9", "acked": false}
```

Header: `X-Devraid-Signature: sha256=<hex HMAC-SHA256 of the raw body, key = the hub token>` (the secret
`suna-v2/DEVRAID_HUB_TOKEN`, see `devraid hub token`). Check it on the raw bytes, before parsing:

```python
want = "sha256=" + hmac.new(token.encode(), raw_body, hashlib.sha256).hexdigest()
ok = hmac.compare_digest(want, headers.get("X-Devraid-Signature", ""))
```

Use `id` to ignore a repeat (a retry after a slow answer).

## Callbacks on tasks and workers

* `task_add(title=..., on_done="@scm, luna")`: who is told when the task is done or blocked.
* `task_watch(id=..., notify="human")`: add targets to an existing task (leaders and Luna).
* `spawn_worker(task=..., notify_to="@scm")`: who else is told when that worker ends (not with `variants`).

Targets: `@alias` (wakes that project's leader), `luna`, `human`, or an agent name of the same project. No repeats, at most
5. Workers cannot set them. Each target gets one message, whoever created the task:

```
Task <id> <done|blocked> in #<project>: <title>
<result>
```

(a worker: `Worker report (<status>) in #<project>: <task>` and its result), plus the link when the text does not end
with it. A leader is not woken by its own project's task or worker when it caused the message itself. With `human` in
`on_done`, the usual "Task ... done" message is replaced by this one. A task already done or blocked sends nothing until
its status changes again.
