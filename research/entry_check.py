"""Entry quality by channel Z: forward return, forward risk and time underwater for a buy on each week,
plus the cost of waiting for a lower Z before buying.
Usage: python3 research/entry_check.py <data_dir>"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en

D = Path(sys.argv[1])
BINS = [-9, -1, 0, 1, 1.5, 2, 9]
LAB = ["below -1", "-1 to 0", "0 to +1", "+1 to +1.5", "+1.5 to +2", "above +2"]


def hindsight_z(px: np.ndarray) -> np.ndarray:
    y = np.log(px)
    x = np.arange(len(y))
    b, a = np.polyfit(x, y, 1)
    res = y - (a + b * x)
    return res / res.std(ddof=1)


def fixed_fit_z(px: np.ndarray, n_fit: int) -> np.ndarray:
    """Line and SD fitted on the first n_fit weeks only, then extended forward unchanged."""
    y = np.log(px)
    x = np.arange(len(y))
    b, a = np.polyfit(x[:n_fit], y[:n_fit], 1)
    sd = (y[:n_fit] - (a + b * x[:n_fit])).std(ddof=1)
    return (y - (a + b * x)) / sd


def entry_table(px: np.ndarray, z: np.ndarray, idx: pd.DatetimeIndex, lo=None, hi=None) -> pd.DataFrame:
    n = len(px)
    rows = []
    for i in range(n):
        if np.isnan(z[i]) or i + 104 >= n:
            continue
        if lo and idx[i] < pd.Timestamp(lo):
            continue
        if hi and idx[i] >= pd.Timestamp(hi):
            continue
        f52 = px[i + 52] / px[i] - 1
        f104 = px[i + 104] / px[i] - 1
        f156 = px[i + 156] / px[i] - 1 if i + 156 < n else np.nan
        dd52 = px[i:i + 53].min() / px[i] - 1
        under = (px[i + 1:i + 105] < px[i]).mean()
        rows.append((z[i], f52, f104, f156, dd52, under))
    d = pd.DataFrame(rows, columns=["z", "f52", "f104", "f156", "dd52", "under"])
    d["b"] = pd.cut(d.z, BINS, labels=LAB)
    g = d.groupby("b", observed=False)
    return pd.DataFrame({
        "weeks": g.size(),
        "1y med%": (g.f52.median() * 100).round(1),
        "2y med%": (g.f104.median() * 100).round(1),
        "3y med%": (g.f156.median() * 100).round(1),
        "1y ret/sd": (g.f52.mean() / g.f52.std()).round(2),
        "worst fall 1y avg%": (g.dd52.mean() * 100).round(1),
        "2y loss %": (g.f104.apply(lambda v: (v <= 0).mean()) * 100).round(0),
        "time under %": (g.under.mean() * 100).round(0),
    })


def wait_table(px, cash, z, idx, park_at, buy_at, lo=None, hi=None, maxwait=None):
    """For each week with z >= park_at: hold cash until z <= buy_at, then buy.
    Units from waiting / units from buying that week. >1 means waiting won."""
    n = len(px)
    out = []
    for i in range(n):
        if np.isnan(z[i]) or z[i] < park_at:
            continue
        if lo and idx[i] < pd.Timestamp(lo):
            continue
        if hi and idx[i] >= pd.Timestamp(hi):
            continue
        j = i + 1
        while j < n and not (z[j] <= buy_at) and (maxwait is None or j - i < maxwait):
            j += 1
        if j >= n:
            continue
        ratio = (cash[j] / cash[i]) / (px[j] / px[i])
        out.append((idx[i], j - i, ratio))
    return pd.DataFrame(out, columns=["date", "wait_wks", "ratio"])


def summ_wait(w: pd.DataFrame) -> str:
    if w.empty:
        return "no parked weeks"
    yrs = w.date.dt.year
    return (f"{len(w)} parked weeks in {yrs.nunique()} calendar years, median wait {w.wait_wks.median():.0f} wks, "
            f"waiting won {100 * (w.ratio > 1).mean():.0f}%, median gain {100 * (w.ratio.median() - 1):+.1f}%, "
            f"mean gain {100 * (w.ratio.mean() - 1):+.1f}%, worst {100 * (w.ratio.min() - 1):+.1f}%")


# ---------- SWDA weekly, as on the TradingView chart ----------
s = pd.read_csv(D / "SWDA.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna().loc["2009-11-06":]
r = s.pct_change()
s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
wk = s.resample("W-FRI").last().dropna()
wd = pd.read_csv(D / "world_daily.csv", index_col=0, parse_dates=True)
cash_w = wd.park_tr.resample("W-FRI").last().reindex(wk.index, method="ffill").values
px = wk.values
idx = wk.index
zh = hindsight_z(px)
zr = en.causal_z(px, None, 104)
pd.set_option("display.width", 250)
print(f"SWDA weekly {idx[0].date()} to {idx[-1].date()} ({len(px)} bars). Hindsight Z today {zh[-1]:+.2f}.")
print("\nA. SWDA, chart line (fitted on all data to today). Buy one week, measure what came next.")
print(entry_table(px, zh, idx).to_string())
for lo, hi in (("2009-11-01", "2015-01-01"), ("2015-01-01", "2020-01-01"), ("2020-01-01", "2025-01-01")):
    t = entry_table(px, zh, idx, lo, hi)
    print(f"\n   A{lo[:4]}: entries {lo[:4]} to {int(hi[:4]) - 1}")
    print(t[["weeks", "1y med%", "2y med%", "worst fall 1y avg%", "2y loss %"]].to_string())
print("\nB. SWDA, real-time line (only data known on the day, expanding from 2009, 2y warm-up).")
print(entry_table(px, zr, idx).to_string())
print("\nC. SWDA cost of waiting: park cash (IGLS) when Z >= park level, buy when Z <= buy level.")
for zc, nm in ((zh, "chart line"), (zr, "real-time")):
    for pa, ba in ((2.0, 0.0), (1.5, 0.0), (1.0, 0.0), (1.0, -0.5), (0.5, -0.5)):
        print(f"   {nm:10s} park >= {pa:+.1f}, buy <= {ba:+.1f}: {summ_wait(wait_table(px, cash_w, zc, idx, pa, ba))}")

# ---------- World 1972 to 2026, GBP total return ----------
ww = wd.world_gbp_tr.resample("W-FRI").last().dropna()
wc = wd.park_tr.resample("W-FRI").last().reindex(ww.index, method="ffill").values
wpx = ww.values
widx = ww.index
print(f"\n\nWorld GBP TR weekly {widx[0].date()} to {widx[-1].date()} ({len(wpx)} bars).")
wzh = hindsight_z(wpx)
n08 = int(widx.searchsorted(pd.Timestamp("2009-01-01")))
wz08 = fixed_fit_z(wpx, n08)
wzr = en.causal_z(wpx, None, 520)
wz10 = en.causal_z(wpx, 520, 520)
print("\nD. World, chart line fitted 1972 to 2026 (hindsight).")
print(entry_table(wpx, wzh, widx).to_string())
for lo, hi in (("1972-01-01", "1990-01-01"), ("1990-01-01", "2009-01-01"), ("2009-01-01", "2025-01-01")):
    t = entry_table(wpx, wzh, widx, lo, hi)
    print(f"\n   D{lo[:4]}: entries {lo[:4]} to {int(hi[:4]) - 1}")
    print(t[["weeks", "1y med%", "2y med%", "worst fall 1y avg%", "2y loss %"]].to_string())
print("\nE. World, line someone would have drawn at end-2008 (fit 1972 to 2008), used on 2009 to 2026 entries.")
print(entry_table(wpx, wz08, widx, lo="2009-01-01").to_string())
print("\nF. World, real-time expanding line (from 1972, 10y warm-up).")
print(entry_table(wpx, wzr, widx).to_string())
print("\nG. World, real-time rolling 10y line.")
print(entry_table(wpx, wz10, widx).to_string())
print("\nH. World cost of waiting (cash = UK 3m rate, then IGLS).")
for zc, nm in ((wzh, "hindsight"), (wzr, "real exp"), (wz10, "real 10y")):
    for pa, ba in ((2.0, 0.0), (1.5, 0.0), (1.0, 0.0), (1.0, -0.5)):
        print(f"   {nm:9s} park >= {pa:+.1f}, buy <= {ba:+.1f}: {summ_wait(wait_table(wpx, wc, zc, widx, pa, ba))}")
