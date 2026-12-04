"""FTSE 250 sleeve test, Dec 2026. Usage: python3 research/f250_win250.py <data_dir> [args]. Pull data with f250_pull.py."""
import sys
import sys, numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, "/Users/leeslater/projects/sd-desk/research")
from rotation_check import load, run
S=Path(sys.argv.pop(1))  # data dir with daily.parquet and kf/
ret, cash = load(S/"kf")
f = pd.read_csv(S/"ftse250_tr_monthly.csv", index_col=0, parse_dates=True)["ftse250_tr"]
ret["F250"] = f.pct_change().reindex(ret.index)
ret = ret.loc[:"2025-12-31"]
HC = {"DEV_SV": 0.01}
years = int(sys.argv[1]) if len(sys.argv) > 1 else 10
lump = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
sets = {
  "3: US UK JP": ["US","UK","JP"],
  "4 now: +SCV": ["US","UK","JP","DEV_SV"],
  "5: +SCV +F250": ["US","UK","JP","DEV_SV","F250"],
  "4 swap: F250 for UK": ["US","F250","JP","DEV_SV"],
  "4: +F250 (no SCV)": ["US","UK","JP","F250"],
}
def near(i, d): return i[i.get_indexer([d], method="nearest")[0]]
starts = pd.date_range("1995-07-31", pd.Timestamp("2025-12-31") - pd.DateOffset(years=years), freq="6ME")
recs = []
for s in starts:
    s = near(ret.index, s); e = near(ret.index, s + pd.DateOffset(years=years)); fit = near(ret.index, s - pd.DateOffset(years=5))
    rec = {"start": s.date()}
    w = run(ret, cash, ["DEV"], fit, s, e, rule="equal", lump=lump)
    rec["world"] = w["irr"]; rec["dd_world"] = w["maxdd"]
    for k, sl in sets.items():
        r = run(ret, cash, sl, fit, s, e, haircut=HC, lump=lump)
        q = run(ret, cash, sl, fit, s, e, rule="equal", haircut=HC, lump=lump)
        rec[f"rot|{k}"] = r["irr"]; rec[f"eq|{k}"] = q["irr"]; rec[f"dd|{k}"] = r["maxdd"]
        if "F250" in sl: rec[f"sh|{k}"] = r["final_mix"]["F250"]; rec[f"pk|{k}"] = r["picks"].get("F250", 0)
    recs.append(rec)
df = pd.DataFrame(recs).set_index("start")
base = df["rot|4 now: +SCV"]
rows = []
for k in sets:
    r = df[f"rot|{k}"]
    rows.append({"sleeves": k, "IRR%": round(r.mean()*100,2),
                 "vs 4now pp": round((r-base).mean()*100,2), "won vs 4now %": round(((r-base)>0).mean()*100) if k!="4 now: +SCV" else None,
                 "vs world pp": round((r-df.world).mean()*100,2), "won vs world %": round(((r-df.world)>0).mean()*100),
                 "vs own equal pp": round((r-df[f"eq|{k}"]).mean()*100,2),
                 "maxDD%": round(df[f"dd|{k}"].mean()*100,1),
                 "F250 picks %": round(df[f"pk|{k}"].mean()*100) if f"pk|{k}" in df else None,
                 "F250 end share %": round(df[f"sh|{k}"].mean()*100) if f"sh|{k}" in df else None})
rows.append({"sleeves": "world DCA", "IRR%": round(df.world.mean()*100,2), "maxDD%": round(df.dd_world.mean()*100,1)})
print(f"{len(df)} windows of {years}y, starts {df.index[0]}..{df.index[-1]}, lump={lump}")
print(pd.DataFrame(rows).set_index("sleeves").to_string())
# by start era: 5-sleeve minus 4 now
k5 = df["rot|5: +SCV +F250"] - base
ks = df["rot|4 swap: F250 for UK"] - base
era = pd.Series(pd.to_datetime(df.index).year // 5 * 5, index=df.index)
print("\nBy start era, pp/yr vs 4 now:")
print(pd.DataFrame({"5 sleeve": k5.groupby(era.values).mean()*100, "swap": ks.groupby(era.values).mean()*100}).round(2).to_string())
df.to_csv(S/f"win250_{years}y_lump{int(lump)}.csv")
