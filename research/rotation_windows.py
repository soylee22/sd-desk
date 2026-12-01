"""Live-like rolling windows: each window fits its channels from 5 years before its first buy.

Usage: python3 research/rotation_windows.py <data_dir> [years]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from rotation_check import load, run  # noqa: E402

BASE = ["US", "UK", "JP"]
CANDS = ["DEV_SV", "EXUS_SV", "EM", "EM_BV", "CA", "CH", "DE"]
HAIRCUT = {"DEV_SV": 0.01, "EXUS_SV": 0.01, "EM_BV": 0.0}  # from real-fund gap check


def nearest(idx, d):
    return idx[idx.get_indexer([d], method="nearest")[0]]


def main():
    data = Path(sys.argv[1])
    years = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    lump = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
    ret, cash = load(data)
    end_all = pd.Timestamp("2025-12-31")
    starts = pd.date_range("1995-07-31", end_all - pd.DateOffset(years=years), freq="6ME")
    recs = []
    for s in starts:
        s = nearest(ret.index, s)
        e = nearest(ret.index, s + pd.DateOffset(years=years))
        fit = nearest(ret.index, s - pd.DateOffset(years=5))
        b = run(ret, cash, BASE, fit, s, e, lump=lump)
        be = run(ret, cash, BASE, fit, s, e, rule="equal", lump=lump)
        w = run(ret, cash, ["DEV"], fit, s, e, rule="equal", lump=lump)
        rec = {"start": s.date(), "rot3": b["irr"], "eq3": be["irr"], "world": w["irr"],
               "dd_rot3": b["maxdd"], "dd_world": w["maxdd"]}
        for c in CANDS:
            r4 = run(ret, cash, BASE + [c], fit, s, e, haircut=HAIRCUT, lump=lump)
            e4 = run(ret, cash, BASE + [c], fit, s, e, rule="equal", haircut=HAIRCUT, lump=lump)
            rec[f"rot4_{c}"] = r4["irr"]
            rec[f"eq4_{c}"] = e4["irr"]
            rec[f"dd_{c}"] = r4["maxdd"]
            rec[f"sh_{c}"] = r4["final_mix"][c]
        recs.append(rec)
    df = pd.DataFrame(recs).set_index("start")

    def summ(d):
        d = np.asarray(d) * 100
        return {"mean": round(d.mean(), 2), "median": round(np.median(d), 2), "won%": round((d > 0).mean() * 100),
                "worst": round(d.min(), 2), "best": round(d.max(), 2)}

    print(f"{len(df)} windows of {years}y, starts {df.index[0]} to {df.index[-1]}, lump={lump}, haircut={HAIRCUT}")
    print("\nBase rule, IRR difference (pp/yr):")
    print(pd.DataFrame({"rot3 - equal3": summ(df.rot3 - df.eq3), "rot3 - world": summ(df.rot3 - df.world)}).T.to_string())
    print(f"mean IRR rot3 {df.rot3.mean()*100:.2f}  eq3 {df.eq3.mean()*100:.2f}  world {df.world.mean()*100:.2f}")
    out = {}
    for c in CANDS:
        out[c] = {
            "rot4-rot3 mean": summ(df[f"rot4_{c}"] - df.rot3)["mean"],
            "rot4-rot3 won%": summ(df[f"rot4_{c}"] - df.rot3)["won%"],
            "rot4-rot3 worst": summ(df[f"rot4_{c}"] - df.rot3)["worst"],
            "rot4-world mean": summ(df[f"rot4_{c}"] - df.world)["mean"],
            "rot4-world won%": summ(df[f"rot4_{c}"] - df.world)["won%"],
            "rot4-eq4 mean": summ(df[f"rot4_{c}"] - df[f"eq4_{c}"])["mean"],
            "rot4-eq4 won%": summ(df[f"rot4_{c}"] - df[f"eq4_{c}"])["won%"],
            "maxDD rot4": round(df[f"dd_{c}"].mean() * 100, 1),
            "end share": round(df[f"sh_{c}"].mean() * 100),
        }
    print("\nAdding a 4th sleeve (pp/yr unless stated):")
    print(pd.DataFrame(out).T.to_string())
    print(f"mean maxDD rot3 {df.dd_rot3.mean()*100:.1f}  world {df.dd_world.mean()*100:.1f}")
    # by start decade
    df["dec"] = [f"{d.year//5*5}s" for d in df.index]
    g = df.groupby("dec")
    tab = pd.DataFrame({"rot3-world": (g.rot3.mean() - g.world.mean()) * 100,
                        "rot3-eq3": (g.rot3.mean() - g.eq3.mean()) * 100})
    for c in ["DEV_SV", "EM", "EM_BV", "CH"]:
        tab[f"+{c} - rot3"] = (g[f"rot4_{c}"].mean() - g.rot3.mean()) * 100
        tab[f"+{c} - world"] = (g[f"rot4_{c}"].mean() - g.world.mean()) * 100
    print("\nBy start period (mean pp/yr):")
    print(tab.round(2).to_string())
    df.to_csv(data / f"windows_{years}y_lump{int(lump)}.csv")


if __name__ == "__main__":
    main()
