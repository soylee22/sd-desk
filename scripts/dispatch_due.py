"""Start any SD Desk workflow whose scheduled slot has passed without a run.

GitHub starts scheduled runs hours late. The dispatch-due workflow runs this
script on GitHub's runners each time cron-job.org pokes it (every 10 minutes),
using the built-in GITHUB_TOKEN. A launchd agent on Lee's Mac also runs it. For each workflow it finds the latest cron slot (UTC)
at or before now. If GitHub shows no run of that workflow created at or after
the slot, it calls `gh workflow run`. When the Mac wakes from sleep, the next
pass starts any slot it missed.

Cron lines come from .github/workflows/*.yml, so this script and the site's
Data status panel follow the same schedule. Uses the existing `gh` login.

Usage: python3 scripts/dispatch_due.py [--dry-run] [--start <workflow.yml>]
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "soylee22/sd-desk"
GH = shutil.which("gh") or "/opt/homebrew/bin/gh"
WORKFLOWS = ["site-refresh.yml", "global-radar.yml", "daily-email.yml", "etf-returns.yml"]
MAX_AGE = timedelta(hours=20)  # do not start a slot older than this


def field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        rng, _, step_s = part.partition("/")
        step = int(step_s) if step_s else 1
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = (int(x) for x in rng.split("-"))
        else:
            a = int(rng)
            b = hi if step_s else a
        out.update(0 if (v == 7 and hi == 6) else v for v in range(a, b + 1, step))
    return out


def parse(expr: str):
    f = expr.split()
    return (field(f[0], 0, 59), field(f[1], 0, 23), field(f[2], 1, 31), field(f[3], 1, 12),
            field(f[4], 0, 6), f[2] == "*", f[4] == "*")


def matches(c, d: datetime) -> bool:
    m, h, dom, mon, dow, dom_any, dow_any = c
    if d.minute not in m or d.hour not in h or d.month not in mon:
        return False
    cron_dow = (d.weekday() + 1) % 7  # Python Mon=0, cron Sun=0
    if dom_any and dow_any:
        return True
    if dom_any:
        return cron_dow in dow
    if dow_any:
        return d.day in dom
    return d.day in dom or cron_dow in dow


def last_slot(crons, now: datetime) -> datetime | None:
    d = now.replace(second=0, microsecond=0)
    for _ in range(9 * 1440):
        if any(matches(c, d) for c in crons):
            return d
        d -= timedelta(minutes=1)
    return None


def gh(*args: str) -> str:
    return subprocess.run([GH, *args], capture_output=True, text=True, check=True).stdout


def main() -> int:
    dry = "--dry-run" in sys.argv
    if "--start" in sys.argv:  # manual test: start one workflow now
        wf = sys.argv[sys.argv.index("--start") + 1]
        gh("workflow", "run", wf, "-R", REPO, "--ref", "main")
        print(f"started {wf}")
        return 0
    now = datetime.now(timezone.utc)
    for wf in WORKFLOWS:
        text = (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        crons = [parse(e) for e in re.findall(r"cron:\s*['\"]([^'\"]+)['\"]", text)]
        slot = last_slot(crons, now)
        if slot is None or now - slot > MAX_AGE:
            print(f"{now:%Y-%m-%d %H:%M}Z {wf}: no slot in the last {MAX_AGE}, skip")
            continue
        runs = json.loads(gh("run", "list", "-R", REPO, "--workflow", wf, "--limit", "5", "--json", "createdAt"))
        latest = max((datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")) for r in runs), default=None)
        if latest and latest >= slot:
            print(f"{now:%Y-%m-%d %H:%M}Z {wf}: slot {slot:%a %H:%M}Z covered by run at {latest:%H:%M}Z")
            continue
        print(f"{now:%Y-%m-%d %H:%M}Z {wf}: slot {slot:%a %H:%M}Z has no run, starting it{' (dry run)' if dry else ''}")
        if not dry:
            gh("workflow", "run", wf, "-R", REPO, "--ref", "main")
    return 0


if __name__ == "__main__":
    sys.exit(main())
