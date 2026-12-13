# Luna auto-deploy (root node)

Code: `raidpoint/luna_deploy.py`. Tests: `tests/test_luna_deploy.py` (all fake). **Off by default. Never run for real.**

## Before turning it on
1. **suna-v2 has no GitHub checks** (0 check runs on main on 2026-12-10, no `.github/workflows`). With no checks it does
   not deploy. suna-v2 needs a workflow that runs the tests on push to main.
2. The suna-v2 Dockerfile deletes `hermes_core/tests` and the image has no pytest. So the tests are mounted read-only into
   a throwaway container of the new image, and `pytest pytest-asyncio` are installed there (needs network, unpinned).
   Not tried with real docker. If it fails, nothing is swapped. Change it with `[luna_deploy] test_cmd`.

## Turn on (on the VPS, as root, after the PR is merged)
The root node installs the new code by itself (~30 min; or `devraid update`). The hub (user dev) updates too.

    devraid update
    devraid luna-deploy enable --repo /home/dev/.raid_point/workspaces/suna-v2 --user dev
    devraid luna-deploy now        # first check by hand
    devraid luna-deploy status
    systemctl restart devraid-root-node

Off again: `devraid luna-deploy disable`. After a failed deploy it waits for a new commit; to try the same one again:
`devraid luna-deploy now --retry`.

## How it behaves
- It says `Luna deploying <sha12> (<subject>)` when it starts (Satela's auto-deploy does the same). No phone event.
- Before the swap the old container's logs (last 20000 lines, secrets masked, mode 600) go to
  `~/.raid_point/data/crew/suna-v2/container-logs/<name>-<sha12>-<time>.log` in the home of the clone's owner; the newest
  10 are kept. After a failed swap the new version's logs are saved too. A failure to save never stops the deploy.
- `now` also works while auto-deploy is off (it is a manual order), with all the checks.
- The old container is renamed `suna-hermes-previous` (restart off) during the swap and removed only when the new one is
  healthy. Rollback = start that same container again. A swap cut in half is repaired at the next check.
- Settings come from `docker inspect`. Env values are the ones of the running container: **if you edit hermes.env or
  hermes-raid.env, deploy once by hand**. Privileged, devices, custom entrypoint and similar: it refuses and says so.
- Trust: git and gh run as `dev`, who owns the clone. Whoever controls `dev` can influence what root builds.

## Seen, not fixed
`core.save_config` writes lists as strings, which would break `[node] targets`. This feature does not use it.
