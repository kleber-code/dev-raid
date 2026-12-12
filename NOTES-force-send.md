# Force send + phone status (task 60518b)

- Shapes: docs/phone-api.md (status, screen, inbox/force, team force). `status` also returns `project` (the id) next
  to `alias`; screen and inbox/force accept either.
- A leader showing a question with options is never typed into (the text would pick an option): it stays queued, or
  "Stop and send" presses Esc first.
- Risk: with `[crew] yolo = false`, a permission prompt counts as "working", so Send now could answer that prompt.
- Screenshots were taken with playwright on a throwaway home (desktop and phone width, dark theme only; "Send now" clicked on the phone width).
- Not deployed.
