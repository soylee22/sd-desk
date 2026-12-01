"""Lump sum on SWDA: buy now, or hold short gilts (IGLS) until channel Z <= 0 and buy then.
Runs the rule on the chart line (fitted on all data to today) and on the line as it stood on each date
(expanding fit from 2009, the TradingView 'max bars' line on that day). Writes JSON for the chart.
Usage: python3 research/lump_wait_check.py <data_dir> <out_json>"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en

D = Path(sys.argv[1])
OUT = Path(sys.argv[2])

s = pd.read_csv(D / "SWDA.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna().loc["2009-11-06":]
r = s.pct_change()
s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
ig = pd.read_csv(D / "IGLS.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna()
wk = s.resample("W-FRI").last().dropna()
cash = ig.resample("W-FRI").last().reindex(wk.index, method="ffill").bfill().values
px = wk.values
idx = wk.index
n = len(px)
y = np.log(px)
x = np.arange(n, dtype=float)

b, a = np.polyfit(x, y, 1)
res = y - (a + b * x)
sd_h = res.std(ddof=1)
zh = res / sd_h
line_h = np.exp(a + b * x)
zr = en.causal_z(px, None, 104)


def lump(z):
    """Per start week: ratio of end value (wait rule) to end value (buy now). Equal to units ratio.
    If the wait has not ended by the last week, value the cash against the last price."""
    ratio = np.full(n, np.nan)
    wait = np.full(n, np.nan)
    still = np.zeros(n, dtype=bool)
    for i in range(n):
        if np.isnan(z[i]):
            continue
        if z[i] <= 0:
            ratio[i] = 1.0
            wait[i] = 0
            continue
        j = i + 1
        while j < n and not (z[j] <= 0):
            j += 1
        if j >= n:
            j = n - 1
            still[i] = True
        ratio[i] = (cash[j] / cash[i]) / (px[j] / px[i])
        wait[i] = j - i
    return ratio, wait, still


rh, wh, sh = lump(zh)
rr, wr, sr = lump(zr)

first_rt = int(np.argmax(~np.isnan(zr)))


def stats(ratio, wait, still, z, lo):
    sel = np.arange(lo, n)
    sel = sel[~np.isnan(ratio[sel])]
    waited = sel[z[sel] > 0]
    g = ratio[waited] - 1
    return {
        "starts": int(len(sel)), "waited": int(len(waited)), "pct_waited": round(100 * len(waited) / len(sel), 0),
        "won_pct": round(100 * float((g > 0).mean()), 0), "median_pct": round(100 * float(np.median(g)), 1),
        "mean_pct": round(100 * float(g.mean()), 1), "mean_all_starts_pct": round(100 * float((ratio[sel] - 1).mean()), 2),
        "median_wait_wks": float(np.median(wait[waited])), "still_waiting": int(still[waited].sum()),
        "worst_pct": round(100 * float(g.min()), 1), "best_pct": round(100 * float(g.max()), 1),
    }


summary = {
    "chart_line_from_2009": stats(rh, wh, sh, zh, 0),
    "chart_line_from_2011_11": stats(rh, wh, sh, zh, first_rt),
    "line_at_the_time_from_2011_11": stats(rr, wr, sr, zr, first_rt),
}
for k, v in summary.items():
    print(k, v)

# Line as drawn on past dates: fit from first bar to that date, extended to today.
snap_dates = ["2013-12-27", "2017-12-29", "2021-12-31"]
snaps = {}
for d in snap_dates:
    k = int(idx.searchsorted(pd.Timestamp(d), side="right"))
    bb, aa = np.polyfit(x[:k], y[:k], 1)
    rk = y[:k] - (aa + bb * x[:k])
    snaps[d[:4]] = {"line": np.exp(aa + bb * x).round(1).tolist(), "upto": k - 1,
                    "slope_pct": round(float(np.expm1(bb * 52.18) * 100), 1),
                    "z_today_on_that_line": round(float((y[-1] - (aa + bb * x[-1])) / rk.std(ddof=1)), 2)}
    print(f"line drawn end-{d[:4]}: slope {snaps[d[:4]]['slope_pct']}%/yr; at that date line {np.exp(aa + bb * x[k - 1]):.0f}, "
          f"today's chart line at that date {line_h[k - 1]:.0f}, price {px[k - 1]:.0f}, Z then (real) {zr[k - 1]:+.2f}, Z on today's chart {zh[k - 1]:+.2f}")

# Episodes on the line known at the time: runs of consecutive weeks with Z > 0.
eps = []
i = first_rt
while i < n:
    if zr[i] > 0:
        j = i
        while j + 1 < n and zr[j + 1] > 0:
            j += 1
        g = rr[i:j + 1] - 1
        eps.append({"from": str(idx[i].date()), "to": str(idx[j].date()), "weeks": j - i + 1,
                    "buy_date": str(idx[min(j + 1, n - 1)].date()), "price_start": round(float(px[i])),
                    "price_buy": round(float(px[min(j + 1, n - 1)])), "won_pct": round(100 * float((g > 0).mean())),
                    "median_pct": round(100 * float(np.median(g)), 1)})
        i = j + 1
    else:
        i += 1
print("\nEpisodes above the line known at the time (>= 4 weeks):")
for e in eps:
    if e["weeks"] >= 4:
        print(e)

data = {
    "dates": [str(d.date()) for d in idx], "px": px.round(1).tolist(), "line_today": line_h.round(1).tolist(),
    "zh": np.round(zh, 2).tolist(), "zr": [None if np.isnan(v) else round(float(v), 2) for v in zr],
    "gain_chart": [None if (np.isnan(v) or zh[i] <= 0) else round(100 * (v - 1), 2) for i, v in enumerate(rh)],
    "gain_real": [None if (np.isnan(v) or zr[i] <= 0) else round(100 * (v - 1), 2) for i, v in enumerate(rr)],
    "snaps": snaps, "summary": summary, "episodes": [e for e in eps if e["weeks"] >= 4],
    "today_z_chart": round(float(zh[-1]), 2), "today_z_real": round(float(zr[-1]), 2),
}
OUT.write_text(json.dumps(data))
print("\nwrote", OUT)
