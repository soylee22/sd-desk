"""Collect results into one JSON blob for the results page. Usage: python3 research/export_page_data.py <data_dir> <out_dir>"""
import json, pickle, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
DATA, OUT = Path(sys.argv[1]), Path(sys.argv[2])
W, U = pickle.load(open(OUT / "markets.pkl", "rb"))
r = lambda x, k=2: None if (x is None or (isinstance(x, float) and np.isnan(x))) else round(float(x), k)

# 1. Z history: world expanding (1972 fit), world rolling 10y, and an ETF-inception fit (2009+, like the dashboard)
daily = pd.read_csv(DATA / "world_daily.csv", index_col=0, parse_dates=True)
eq = daily["world_gbp_tr"].loc["2009-11-06":]
wk = eq.resample("W-FRI").last().dropna()
zi = pd.Series(en.causal_z(wk.values, None, 104), index=wk.index)
first = W.dates
idx = np.searchsorted(wk.index.values, first.values, side="left") - 1
z_incep = np.where(idx >= 0, zi.values[np.clip(idx, 0, None)], np.nan)
zhist = {"t": [d.strftime("%Y-%m") for d in W.dates], "exp": [r(v) for v in W.z["exp"]], "r10": [r(v) for v in W.z["r10"]],
         "incep": [r(v) for v in z_incep]}
us_z = U.z["exp"]
stats = {}
for name, z in (("world_exp", W.z["exp"]), ("world_r10", W.z["r10"]), ("world_incep", z_incep), ("us_exp", U.z["exp"]), ("us_r10", U.z["r10"])):
    z = z[~np.isnan(z)]
    stats[name] = {"n": int(len(z)), "below0": r((z < 0).mean() * 100, 0), "above15": r((z >= 1.5).mean() * 100, 0), "median": r(np.median(z))}

# 2. forward returns by bucket
fb = pd.read_csv(OUT / "forward_by_bucket.csv")
fwd = []
for (mkt, sig) in (("World GBP", "exp"), ("World GBP", "r10"), ("US 1871", "exp"), ("US 1871", "r10")):
    for h in (12, 60, 120):
        d = fb[(fb.market == mkt) & (fb.signal == sig) & (fb.h == h)]
        fwd.append({"market": mkt, "signal": sig, "h": h, "rows": [
            {"bucket": b.bucket, "n": int(b.n), "cagr": r(b.eq_cagr * 100, 1), "p": r(b.p_eq_beats_gilt * 100, 0), "dd": r(b.median_maxdd * 100, 0)}
            for b in d.itertuples() if b.n > 0]})

# 3. DCA scatter world (both signals) + static
pts = []
for sig in ("exp", "r10"):
    fp = pd.read_csv(OUT / f"dca_full_world_{sig}.csv")
    for x in fp.itertuples():
        fam = {"gate": "cash", "ramp": "cash", "formula": "cash", "switch": "whole", "sd_trend": "whole", "trend": "trend", "baseline": "dca"}[x.family]
        if fam in ("trend", "dca") and sig == "r10":
            continue
        pts.append({"rule": x.rule, "sig": sig, "fam": fam, "irr": r(x.irr * 100), "mdd": r(x.mdd * 100, 1), "sharpe": r(x.sharpe, 3), "gilt": r(x.gilt_share * 100, 1)})
st = pd.read_csv(OUT / "static_world_dca.csv")
static = [{"rule": x.rule, "irr": x.irr, "mdd": x.mdd, "sharpe": x.sharpe} for x in st.itertuples() if x.rule.startswith(("Static", "DCA"))]

# 4. DCA key table
keys = ["DCA every month", "Gate +1.5 / sweep +0.0", "Gate +2.0 / sweep +0.0", "Gate +1.5 / sweep never", "Ramp +1.0..+2.5 / sweep +0.0",
        "Formula exp(-0.50(z-0.0)) cap 3x", "Formula exp(-1.00(z-0.5)) cap 3x", "Switch out +2.0 / in +0.0 / hold 0%",
        "Trend 10m SMA, whole portfolio", "Trend 10m SMA, new cash only"]
dca_tab = []
for tag, lab in (("world_exp", "World, full-history Z"), ("world_r10", "World, 10y Z"), ("us_exp", "US 1881-2023, full-history Z")):
    fp = pd.read_csv(OUT / f"dca_full_{tag}.csv").set_index("rule")
    r10 = pd.read_csv(OUT / f"dca_roll10_{tag}.csv").set_index("rule")
    h1 = pd.read_csv(OUT / f"dca_half1_{tag}.csv").set_index("rule")
    h2 = pd.read_csv(OUT / f"dca_half2_{tag}.csv").set_index("rule")
    rows = []
    for k in keys:
        if k not in fp.index:
            continue
        rows.append({"rule": k, "irr": r(fp.loc[k, "irr"] * 100), "d": r(fp.loc[k, "irr_vs_base"] * 100), "h1": r(h1.loc[k, "irr_vs_base"] * 100),
                     "h2": r(h2.loc[k, "irr_vs_base"] * 100), "sharpe": r(fp.loc[k, "sharpe"], 2), "mdd": r(fp.loc[k, "mdd"] * 100, 0),
                     "gilt": r(fp.loc[k, "gilt_share"] * 100, 0), "win10": r(r10.loc[k, "win_rate"] * 100, 0)})
    dca_tab.append({"label": lab, "from": fp["from"].iloc[0][:4], "to": fp["to"].iloc[0][:4], "rows": rows})

# 5. lump table
lkeys = ["Lump now", "Stagger 3m", "Stagger 6m", "Stagger 12m", "Gate +1.5 / sweep +0.0", "Gate +2.0 / sweep +0.0",
         "Gate +1.5 / sweep +0.0, max wait 12m", "Stagger 12m x exp(-1.00(z-0.0)) cap 3x", "Trend 10m SMA, whole portfolio"]
lump = []
for tag, lab in (("world_exp", "World, full-history Z"), ("world_r10", "World, 10y Z"), ("us_exp", "US, full-history Z")):
    for H in (12, 36, 60, 120):
        f = OUT / f"lump_h{H}_{tag}.csv"
        if not f.exists():
            continue
        d = pd.read_csv(f).set_index("rule")
        lump.append({"label": lab, "h": H // 12, "n": int(d["n_starts"].iloc[0]), "rows": [
            {"rule": k, "cagr": r(d.loc[k, "median_cagr"] * 100, 1), "mean": r(d.loc[k, "mean_ratio"] * 100, 1),
             "win": r(d.loc[k, "win_rate"] * 100, 0), "tie": r(d.loc[k, "tie_rate"] * 100, 0), "worst": r(d.loc[k, "worst_mdd"] * 100, 0),
             "p05": r(d.loc[k, "p05_cagr"] * 100, 1)} for k in lkeys if k in d.index]})

sdt = pd.read_csv(OUT / "sd_trend_check.csv")
sdt = sdt[sdt.rule.str.startswith("SD+trend") & sdt.rule.str.contains(r"\+0\.5 and below SMA / in -1\.0")]
sdt_rows = [{"market": x.market, "signal": x.signal, "period": x.period, "d": x.irr_vs_dca, "h1": x.h1, "h2": x.h2,
             "sharpe": x.sharpe, "dsharpe": x.dca_sharpe} for x in sdt.itertuples()]
lb = pd.read_csv(OUT / "lookbacks.csv")
blob = {"zhist": zhist, "zstats": stats, "fwd": fwd, "pts": pts, "static": static, "dca": dca_tab, "lump": lump, "sdt": sdt_rows,
        "lookbacks": lb.to_dict(orient="records")}
(OUT / "page_data.json").write_text(json.dumps(blob, separators=(",", ":")))
print("bytes", len(json.dumps(blob, separators=(",", ":"))), "stats", json.dumps(stats))
