# Desktop integration (PC)

`raid-sync` keeps a Linux desktop in step with dev raid on the VPS: every 20 s one `devraid view desk` over a shared
ssh connection, written to `~/.cache/rice/raid.json`, plus a desktop notification for a new approval or a new message
from Luna. A status bar or panel only reads that cache (Kleber's waybar `custom/raid` widget and Super+S panel do).

    cp desktop/raid-sync ~/.local/bin/ && cp desktop/raid-sync.service ~/.config/systemd/user/
    systemctl --user daemon-reload && systemctl --user enable --now raid-sync.service

`RAID_HUB` picks the ssh alias of the server (default `vps-suna-dev`).

## Pull requests

The cache also has `prs` (the list), `prs_count`, `prs_need_you`, `prs_failed` and `prs_error`. A new pull request that
needs you (Luna may not approve it) gives a notification. A bar or panel can use:

    raid-sync bar                      # waybar JSON: "PR 3", class "attention" when one needs you
    raid-sync panel                    # a terminal list with Approve / Fix / Reject
    raid-sync prs --json
    raid-sync approve <project> <number>
    raid-sync fix <project> <number> "what to change"
    raid-sync reject <project> <number>

`approve`, `fix` and `reject` act at once: a panel button that calls them asks first (twice when the PR has `deploys`).

Waybar example:

    "custom/raid-prs": { "exec": "~/.local/bin/raid-sync bar", "return-type": "json", "interval": 20,
                         "on-click": "alacritty -e ~/.local/bin/raid-sync panel" }

`phone-test <tag>`: device smoke test of a Luna Launcher pre-release on the phone plugged into the PC (adb install,
start, 2 min of monkey, `logcat -b crash`), result posted to `@launcher`; HOME goes back to KISS afterwards so a broken
build never locks the phone. raid-sync runs it when the launcher leader writes `READY TO TEST <tag>` on its channel.
