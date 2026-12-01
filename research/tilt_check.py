"""Z-tilt of the whole portfolio vs a fixed mix with the SAME average equity weight.
Tilt A: w = 0.85 - 0.15z in [55%, 100%]. Tilt B: w = 1 - 0.2z in [70%, 130%], borrowing at park rate + 1%.
Usage: python3 research/tilt_check.py <data_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
D = Path(sys.argv[1])
rd = lambda f: pd.to_numeric(pd.read_csv(D / f, index_col=0, parse_dates=True).iloc[:, 0], errors="coerce").dropna()

def cash_index(days):
    rate = rd("fred_IR3TIB01GBM156N.csv") / 100.0
    rt = rate.reindex(days.union(rate.index)).ffill().reindex(days).bfill().values
    dt = np.concatenate([[0.0], np.diff(days.values).astype("timedelta64[D]").astype(float) / 365.25])
    return pd.Series(np.exp(np.cumsum(np.log1p(rt * dt))), index=days)

s = rd("SWDA.L.csv").loc["2009-11-06":]; r = s.pct_change(); s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
sw = pd.DataFrame({"eq": s}); sw["cash"] = cash_index(sw.index)
wd = pd.read_csv(D / "world_daily.csv", index_col=0, parse_dates=True).rename(columns={"world_gbp_tr": "eq"})
wd["cash"] = cash_index(wd.index)
us = pd.read_csv(D / "us_monthly.csv", index_col=0, parse_dates=True)
MK = {"SWDA": en.market_from_daily(sw, "eq", "cash", {"exp": (None, 104), "r5": (260, 260)}, "SWDA"),
      "World": en.market_from_daily(wd, "eq", "cash", {"exp": (None, 520), "r5": (260, 260), "r10": (520, 520), "r20": (1040, 1040)}, "World"),
      "US": en.market_from_monthly(us, {"exp": (None, 120), "r5": (60, 60), "r10": (120, 120), "r20": (240, 240)}, "US")}

def period_idx(mk, sig, lo, hi):
    z = mk.z[sig]; ok = ~np.isnan(z) & ~np.isnan(mk.trend) & ~np.isnan(mk.mom)
    first = int(np.argmax(ok)); last = int(np.where(~np.isnan(mk.re))[0].max())
    if lo: first = max(first, int(np.searchsorted(mk.dates.values, np.datetime64(pd.Timestamp(lo)))))
    if hi: last = min(last, int(np.searchsorted(mk.dates.values, np.datetime64(pd.Timestamp(hi)))) - 1)
    return first, last

def one(rule, mk, first, last):
    H = last - first + 1
    m = en.run(rule, mk, np.array([first]), H, "dca")
    lump = en.run(rule, mk, np.array([first]), H, "lump")
    return {"irr": en.irr_dca(m["V"], H)[0], "V": m["V"][0], "eqv": m["eq_value"][0], "eqt": m["eq_time"][0],
            "sharpe": lump["sharpe"][0], "cagr": lump["twr_cagr"][0], "mdd": lump["mdd"][0]}

rows = []
cases = [("SWDA", "exp", None, None), ("SWDA", "r5", None, None),
         ("World", "r10", "2006-01-01", None),
         ("World", "exp", "1982-02-01", None), ("World", "r5", "1982-02-01", None), ("World", "r10", "1982-02-01", None),
         ("World", "r10", "1982-02-01", "2004-01-01"), ("World", "r10", "2004-01-01", None),
         ("World", "r20", "1992-02-01", None),
         ("US", "exp", "1891-03-01", None), ("US", "r5", "1891-03-01", None), ("US", "r10", "1891-03-01", None), ("US", "r20", "1891-03-01", None),
         ("US", "r10", "1891-03-01", "1952-01-01"), ("US", "r10", "1952-01-01", None)]
for name, sig, lo, hi in cases:
    mk = MK[name]; mk.z.setdefault("exp", mk.z[sig])
    first, last = period_idx(mk, sig, lo, hi)
    base = one(en.rule_dca(), mk, first, last)
    A = one(en.rule_tilt(0.85, 0.15, 0.55, 1.0, sig), mk, first, last)
    B = one(en.rule_tilt(1.0, 0.20, 0.70, 1.30, sig), mk, first, last)
    SA = one(en.rule_static(A["eqv"]), mk, first, last)
    SAt = one(en.rule_static(A["eqt"]), mk, first, last)
    SB = one(en.rule_static(B["eqv"]), mk, first, last)
    rows.append({"data": name, "Z line": sig, "period": f"{mk.dates[first]:%Y}-{mk.dates[last]:%Y}",
                 "A avg eq": round(A["eqv"] * 100, 1),
                 "A vs matched mix pp/yr": round((A["irr"] - SA["irr"]) * 100, 2),
                 "A vs mix (time-matched)": round((A["irr"] - SAt["irr"]) * 100, 2),
                 "A Sharpe": round(A["sharpe"], 2), "mix Sharpe": round(SA["sharpe"], 2),
                 "B avg eq": round(B["eqv"] * 100, 1),
                 "B vs 100% pp/yr": round((B["irr"] - base["irr"]) * 100, 2),
                 "B vs matched mix": round((B["irr"] - SB["irr"]) * 100, 2),
                 "B maxDD": round(B["mdd"] * 100, 0), "100% maxDD": round(base["mdd"] * 100, 0),
                 "B Sharpe": round(B["sharpe"], 2), "100% Sharpe": round(base["sharpe"], 2)})
df = pd.DataFrame(rows)
df.to_csv(D / "tilt_check.csv", index=False)
pd.set_option("display.width", 260)
print(df.to_string(index=False))
