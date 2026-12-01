"""SWDA own-history check: forward returns by Z at purchase, hindsight line vs real-time line.
Usage: python3 research/swda_check.py <data_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
D = Path(sys.argv[1])
s = pd.read_csv(D / "SWDA.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna()
s = s.loc["2009-11-06":]
r = s.pct_change()
s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
ig = pd.read_csv(D / "IGLS.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna()
wk = s.resample("W-FRI").last().dropna()
y = np.log(wk.values); n = len(y); x = np.arange(n)
b, a = np.polyfit(x, y, 1); res = y - (a + b * x); sd = res.std(ddof=1)
z_hind = res / sd                                  # what the TradingView channel shows today
z_real = en.causal_z(wk.values, None, 104)         # line as it stood on each date (2y warm-up)
print(f"SWDA weekly {wk.index[0].date()} to {wk.index[-1].date()}: line {np.expm1(b*52.1775)*100:.1f}%/yr, residual SD {sd*100:.1f}% (log), today hindsight Z {z_hind[-1]:+.2f}, real-time Z {z_real[-1]:+.2f}")
zw = pd.DataFrame({"px": wk.values, "zh": z_hind, "zr": z_real}, index=wk.index)
# monthly purchase dates: first weekly close of each month
m = zw.groupby([zw.index.year, zw.index.month]).head(1)
px = m.px.values
rows = []
for h in (12, 24, 36, 60):
    fwd = np.full(len(m), np.nan)
    fwd[:-h] = px[h:] / px[:-h] - 1
    m[f"f{h}"] = fwd
bins = [-9, -1, 0, 1, 1.5, 2, 9]; lab = ["below -1", "-1 to 0", "0 to +1", "+1 to +1.5", "+1.5 to +2", "above +2"]
for zc, name in (("zh", "HINDSIGHT line (TradingView today)"), ("zr", "REAL-TIME line (known on the day)")):
    d = m.dropna(subset=[zc]).copy()
    d["b"] = pd.cut(d[zc], bins, labels=lab)
    g = d.groupby("b", observed=False)
    out = pd.DataFrame({"months": g.size(),
                        "1y": (g.f12.median() * 100).round(1), "2y": (g.f24.median() * 100).round(1),
                        "3y": (g.f36.median() * 100).round(1), "5y_ann": ((g.f60.median() + 1) ** 0.2 * 100 - 100).round(1),
                        "P(2y<=0)": (g.f24.apply(lambda v: (v.dropna() <= 0).mean()) * 100).round(0)})
    print(f"\n{name}: median forward total return of a purchase, by Z on the purchase date ({d.index[0].date()} on)")
    print(out.to_string())
m.to_csv(D / "swda_monthly_z.csv")
# where were the +2 points in real time?
print("\nReal-time vs hindsight Z at the 2021 top and 2022 low:")
for dt in ["2021-09-01", "2021-12-01", "2022-06-01", "2022-10-01", "2023-10-01", "2024-12-01", "2026-06-01", "2026-11-01"]:
    i = zw.index.searchsorted(pd.Timestamp(dt))
    print(f"  {zw.index[i].date()}  px {zw.px.iloc[i]:7.0f}  hindsight {zw.zh.iloc[i]:+.2f}  real-time {zw.zr.iloc[i]:+.2f}")
