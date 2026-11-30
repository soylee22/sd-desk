# External triggers

GitHub starts scheduled workflow runs late when its queue is busy. In the week to 28 November 2026 the runs started 1 to 10 hours after their slot, and most hourly price slots never ran. Two fixes exist. The `schedule:` lines in each workflow stay as a backup for both.

## Mac agent (installed 30 November 2026)

`scripts/dispatch_due.py` runs every 10 minutes from the launchd agent `~/Library/LaunchAgents/com.soylee22.sd-desk-dispatch.plist`. For each workflow it finds the latest cron slot. If GitHub shows no run since that slot, it starts one with `gh workflow run`. It uses the existing `gh` login, so it needs no extra token. It only works while the Mac is awake. After sleep, the first pass starts any slot missed in the last 20 hours.

- Log: `~/Library/Logs/sd-desk-dispatch.log`
- Check what it would do: `python3 scripts/dispatch_due.py --dry-run`
- Stop it: `launchctl bootout gui/$(id -u)/com.soylee22.sd-desk-dispatch`
- Start it again: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.soylee22.sd-desk-dispatch.plist`

## Watchdog workflow (cloud, added 30 November 2026)

`.github/workflows/dispatch-due.yml` runs `scripts/dispatch_due.py` on GitHub's runners with the built-in `GITHUB_TOKEN`. It starts any workflow whose cron slot passed without a run. GitHub lets `GITHUB_TOKEN` start `workflow_dispatch` runs. Its own schedule (`:07` and `:37`) is only a backup, because GitHub delays it too.

## cron-job.org (one job, calls the watchdog every 10 minutes)

### 1. Create the GitHub token

1. Open https://github.com/settings/personal-access-tokens/new while signed in as `soylee22`.
2. Token name: `sd-desk cron-job.org`.
3. Expiration: the longest option offered. Write down the expiry date.
4. Resource owner: `soylee22`.
5. Repository access: **Only select repositories**, then `soylee22/sd-desk`.
6. Permissions, Repository permissions, **Actions: Read and write**. Metadata read-only is added by GitHub. Change nothing else.
7. Click **Generate token**. Copy the token (it starts `github_pat_`).

### 2. Create the job

1. Sign up at https://console.cron-job.org/signup and confirm the email.
2. Click **Create cronjob**.
3. Title: `SD Desk watchdog`.
4. URL: `https://api.github.com/repos/soylee22/sd-desk/actions/workflows/dispatch-due.yml/dispatches`
5. Execution schedule: **Every 10 minutes**, every day.
6. Advanced tab:
   - Request method: `POST`
   - Headers:
     - `Authorization`: `Bearer <token>`
     - `Accept`: `application/vnd.github+json`
     - `X-GitHub-Api-Version`: `2022-11-28`
     - `Content-Type`: `application/json`
   - Request body: `{"ref":"main"}`
7. Notifications: turn on **failure** emails.
8. Click **Test run**. A good call returns HTTP `204`. `401` means a wrong or expired token. `403` or `404` means the token lacks Actions write on `soylee22/sd-desk`.
9. Save with the job enabled.

### 3. Check it works

Within 10 minutes, `Dispatch due jobs` runs with event `workflow_dispatch`:

```bash
gh run list --workflow dispatch-due.yml --limit 5 --json event,createdAt -q '.[] | [.createdAt,.event] | @tsv'
```

### When the token expires

cron-job.org emails a failure notice (HTTP `401`). GitHub's own late schedule keeps running meanwhile. Create a new token with the same settings and paste it into the job's `Authorization` header.
