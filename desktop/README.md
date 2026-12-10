# Desktop integration (PC)

`raid-sync` keeps a Linux desktop in step with dev raid on the VPS: every 20 s one `devraid view desk` over a shared
ssh connection, written to `~/.cache/rice/raid.json`, plus a desktop notification for a new approval or a new message
from Luna. A status bar or panel only reads that cache (Kleber's waybar `custom/raid` widget and Super+S panel do).

    cp desktop/raid-sync ~/.local/bin/ && cp desktop/raid-sync.service ~/.config/systemd/user/
    systemctl --user daemon-reload && systemctl --user enable --now raid-sync.service

`RAID_HUB` picks the ssh alias of the server (default `vps-suna-dev`).

`phone-test <tag>`: device smoke test of a Luna Launcher pre-release on the phone plugged into the PC (adb install,
start, 2 min of monkey, `logcat -b crash`), result posted to `@launcher`; HOME goes back to KISS afterwards so a broken
build never locks the phone. raid-sync runs it when the launcher leader writes `READY TO TEST <tag>` on its channel.
