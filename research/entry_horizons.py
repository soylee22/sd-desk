"""Return per GBP 1 invested over the next 1, 3, 5 and 10 years, by channel Z on the purchase date.
Compares buying at or below the line (Z <= 0) with buying above it (Z > 0).
Usage: python3 research/entry_horizons.py <data_dir>"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en

D = Path(sys.argv[1])
BINS = [-9, -1, 0, 1, 2, 9]
LAB = ["below -1", "-1 to 0", "0 to +1", "+1 to +2", "above +2"]


def hindsight_z(px):
    y = np.log(px)
    x = np.arange(len(y))
    b, a = np.polyfit(x, y, 1)
    res = y - (a + b * x)
    return res / res.std(ddof=1)


def table(px, z, idx, per_year, title):
    """Annualised forward return per entry, by Z bucket and by side of the line."""
    n = len(px)
    out = {}
    for yrs in (1, 3, 5, 10):
        h = int(round(yrs * per_year))
        ok = np.arange(n - h)
        ok = ok[~np.isnan(z[ok])]
        if len(ok) == 0:
            continue
        ann = (px[ok + h] / px[ok]) ** (1.0 / yrs) - 1
        zz = z[ok]
        side = np.where(zz <= 0, "at/below line", "above line")
        d = pd.DataFrame({"ann": ann, "side": side, "b": pd.cut(zz, BINS, labels=LAB), "yr": idx[ok].year})
        for key, grp in list(d.groupby("side")) + list(d.groupby("b", observed=False)):
            if len(grp) == 0:
                continue
            out.setdefault(key, {})[f"{yrs}y"] = f"{grp.ann.mean() * 100:5.1f}% ({len(grp)}, {grp.yr.nunique()}y)"
        below = d[d.side == "at/below line"].ann.mean()
        above = d[d.side == "above line"].ann.mean()
        out.setdefault("GAP below minus above", {})[f"{yrs}y"] = f"{(below - above) * 100:+5.1f}pp"
    order = ["at/below line", "above line", "GAP below minus above"] + LAB
    t = pd.DataFrame(out).T.reindex([k for k in order if k in out])
    print(f"\n{title}\nMean return a year per GBP 1. In brackets: number of entry dates, number of distinct calendar years they start in.")
    print(t.fillna("").to_string())


pd.set_option("display.width", 250)

# SWDA weekly, as on the chart
s = pd.read_csv(D / "SWDA.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna().loc["2009-11-06":]
r = s.pct_change()
s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
wk = s.resample("W-FRI").last().dropna()
px, idx = wk.values, wk.index
table(px, hindsight_z(px), idx, 52.18, f"A. SWDA {idx[0].date()} to {idx[-1].date()}, chart line (fitted on all data to today)")
table(px, en.causal_z(px, None, 104), idx, 52.18, "B. SWDA, real-time line (data known on the day only)")

# World GBP total return, weekly from 1972
wd = pd.read_csv(D / "world_daily.csv", index_col=0, parse_dates=True)
ww = wd.world_gbp_tr.resample("W-FRI").last().dropna()
wpx, widx = ww.values, ww.index
table(wpx, hindsight_z(wpx), widx, 52.18, f"C. World GBP TR {widx[0].date()} to {widx[-1].date()}, chart line fitted 1972 to 2026")
table(wpx, en.causal_z(wpx, 520, 520), widx, 52.18, "D. World, real-time rolling 10y line")
table(wpx, en.causal_z(wpx, None, 520), widx, 52.18, "E. World, real-time expanding line from 1972")

# US total return, monthly from 1871 (Shiller)
us = pd.read_csv(D / "us_monthly.csv", index_col=0, parse_dates=True)
upx, uidx = us.eq_idx.values, us.index
table(upx, hindsight_z(upx), uidx, 12, f"F. US TR {uidx[0].date()} to {uidx[-1].date()}, chart line fitted on all 150 years")
table(upx, en.causal_z(upx, 120, 120), uidx, 12, "G. US, real-time rolling 10y line")
table(upx, en.causal_z(upx, 240, 240), uidx, 12, "H. US, real-time rolling 20y line")
