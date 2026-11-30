# External triggers

GitHub starts scheduled workflow runs late when its queue is busy. In the week to 28 November 2026 the runs started 1 to 10 hours after their slot, and most hourly price slots never ran. Two fixes exist. The `schedule:` lines in each workflow stay as a backup for both.

## Mac agent (installed 30 November 2026)

`scripts/dispatch_due.py` runs every 10 minutes from the launchd agent `~/Library/LaunchAgents/com.soylee22.sd-desk-dispatch.plist`. For each workflow it finds the latest cron slot. If GitHub shows no run since that slot, it starts one with `gh workflow run`. It uses the existing `gh` login, so it needs no extra token. It only works while the Mac is awake. After sleep, the first pass starts any slot missed in the last 20 hours.

- Log: `~/Library/Logs/sd-desk-dispatch.log`
- Check what it would do: `python3 scripts/dispatch_due.py --dry-run`
- Stop it: `launchctl bootout gui/$(id -u)/com.soylee22.sd-desk-dispatch`
- Start it again: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.soylee22.sd-desk-dispatch.plist`

## cron-job.org (optional, runs while the Mac is off)

cron-job.org calls GitHub's `workflow_dispatch` API at the exact times. It needs a GitHub token that you create and paste in yourself.

Duplicate runs are safe. Price and radar runs only rebuild data. The email sends once per UK day unless a manual run ticks `force`.

## 1. Create the GitHub token

1. Open https://github.com/settings/personal-access-tokens/new
2. Token name: `sd-desk cron-job.org`.
3. Expiration: pick the longest option offered. Write down the expiry date.
4. Repository access: **Only select repositories**, then pick `soylee22/sd-desk`.
5. Permissions, Repository permissions, **Actions: Read and write**. Leave everything else unchanged.
6. Click **Generate token** and copy it.

## 2. Create the three cron jobs

Sign up at https://console.cron-job.org/signup (free). For each row below, click **Create cronjob**.

| Title | URL | Schedule (time zone UTC) |
|---|---|---|
| SD Desk prices | `https://api.github.com/repos/soylee22/sd-desk/actions/workflows/site-refresh.yml/dispatches` | Mon to Fri, every hour from 07:23 to 21:23 |
| SD Desk radar | `https://api.github.com/repos/soylee22/sd-desk/actions/workflows/global-radar.yml/dispatches` | Mon to Fri, 22:15 |
| SD Desk email | `https://api.github.com/repos/soylee22/sd-desk/actions/workflows/daily-email.yml/dispatches` | Mon to Fri, 07:17 |

The schedule times are UTC so they match the workflow files. The site's Data status panel reads those files.

On the **Advanced** tab of each job, set:

- Request method: `POST`
- Headers:
  - `Authorization`: `Bearer <your token>`
  - `Accept`: `application/vnd.github+json`
  - `X-GitHub-Api-Version`: `2022-11-28`
  - `Content-Type`: `application/json`
- Request body: `{"ref":"main"}`
- Time zone: `UTC`

Click **Test run** before saving. A good call returns HTTP `204`. A `401` means the token is wrong or expired. A `403` or `404` means the token lacks Actions write access to `soylee22/sd-desk`.

## 3. Check it works

The next slot should show a run with event `workflow_dispatch` within a minute:

```bash
gh run list --limit 10 --json workflowName,event,createdAt -q '.[] | [.createdAt,.workflowName,.event] | @tsv'
```

## When the token expires

The jobs start failing with `401`, and cron-job.org emails a failure notice. GitHub's own schedule keeps running late in the meantime. Create a new token with the same settings and paste it into the `Authorization` header of all three jobs.
