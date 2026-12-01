"""Run the 3-sleeve vs 4-sleeve SD rotation experiments. Usage: python3 research/rotation_experiments.py <data_dir>"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from rotation_check import load, run  # noqa: E402

BASE = ["US", "UK", "JP"]
CANDS = ["DEV_SV", "EXUS_SV", "US_SV", "EM", "EM_BV", "EM_SV", "CA", "DE", "CH", "FR", "NL", "AU"]
T = pd.Timestamp


def row(label, res, base=None):
    d = {"sleeves": label, "irr%": round(res["irr"] * 100, 2), "maxDD%": round(res["maxdd"] * 100, 1),
         "vol%": round(res["vol"] * 100, 1)}
    if base is not None:
        d["vs3pp"] = round((res["irr"] - base["irr"]) * 100, 2)
    return d


def block(ret, cash, fit, start, end, window=None, lump=0.0, haircut=None, title=""):
    print(f"\n=== {title} fit {fit.date()} decide {start.date()} to {end.date()} window={window} lump={lump} haircut={haircut}")
    b = run(ret, cash, BASE, fit, start, end, window=window, lump=lump)
    be = run(ret, cash, BASE, fit, start, end, rule="equal", lump=lump)
    w = run(ret, cash, ["DEV"], fit, start, end, rule="equal", lump=lump) if fit >= T("1990-07-31") else None
    rows = [row("3 rotation", b), row("3 equal split", be, b)]
    if w:
        rows.append(row("world DCA (DEV)", w, b))
    print(f"  3-sleeve picks {b['picks']}  final mix {b['final_mix']}")
    for c in CANDS:
        if ret[c].loc[fit:end].isna().any():
            continue
        r4 = run(ret, cash, BASE + [c], fit, start, end, window=window, lump=lump, haircut=haircut)
        e4 = run(ret, cash, BASE + [c], fit, start, end, rule="equal", lump=lump, haircut=haircut)
        d = row(f"+{c} rotation", r4, b)
        d["edge_vs_equal4"] = round((r4["irr"] - e4["irr"]) * 100, 2)
        d[f"share_{c}"] = r4["final_mix"][c]
        rows.append(d)
    print(pd.DataFrame(rows).to_string(index=False))


def rolling_windows(ret, cash, fit, years=10, step=6, last_end=T("2025-12-31"), window=None):
    print(f"\n=== rolling {years}y DCA windows, fit {fit.date()}, window={window}: 4-sleeve minus 3-sleeve IRR (pp)")
    starts = pd.date_range(fit + pd.DateOffset(years=5), last_end - pd.DateOffset(years=years), freq=f"{step}ME")
    out = {}
    for c in ["DEV_SV", "EXUS_SV", "EM", "EM_BV", "CA", "CH", "DE"]:
        diffs = []
        for s in starts:
            s = ret.index[ret.index.get_indexer([s], method="nearest")[0]]
            e = s + pd.DateOffset(years=years)
            e = ret.index[ret.index.get_indexer([e], method="nearest")[0]]
            b = run(ret, cash, BASE, fit, s, e, window=window)
            r4 = run(ret, cash, BASE + [c], fit, s, e, window=window)
            diffs.append((r4["irr"] - b["irr"]) * 100)
        d = np.array(diffs)
        out[c] = {"n": len(d), "mean": round(d.mean(), 2), "median": round(np.median(d), 2),
                  "won%": round((d > 0).mean() * 100), "worst": round(d.min(), 2), "best": round(d.max(), 2)}
    print(pd.DataFrame(out).T.to_string())


def main():
    data = Path(sys.argv[1])
    ret, cash = load(data)
    span = ret.loc["1990-07":"2025-12"]
    cagr = ((1 + span).prod() ** (12 / len(span)) - 1) * 100
    print("GBP CAGR 1990-07 to 2025-12 after OCF (%):")
    print(cagr.round(2).to_string())
    print("\nMonthly GBP correlation 1990-07 to 2025-12:")
    cols = ["US", "UK", "JP", "DEV_SV", "EXUS_SV", "EM", "EM_BV", "CA", "DE", "CH"]
    print(span[cols].corr().round(2).to_string())

    end = T("2025-12-31")
    fit90 = T("1990-07-31")
    block(ret, cash, fit90, T("1995-07-31"), end, title="FULL")
    block(ret, cash, fit90, T("1995-07-31"), end, lump=60.0, title="FULL with site lump (60 months of pay) at start")
    block(ret, cash, fit90, T("1995-07-31"), T("2010-12-31"), title="FIRST HALF")
    block(ret, cash, fit90, T("2011-01-31"), end, title="SECOND HALF")
    block(ret, cash, fit90, T("1995-07-31"), end, window=120, title="ROLLING 10y CHANNEL")
    block(ret, cash, fit90, T("1995-07-31"), end, haircut={"DEV_SV": 0.01, "EXUS_SV": 0.01, "US_SV": 0.01, "EM_BV": 0.01, "EM_SV": 0.01},
          title="FULL, 1pp/yr haircut on research-portfolio proxies")
    # Base strategy on longest data
    fit75 = T("1977-01-31")
    block(ret, cash, fit75, T("1982-01-31"), end, title="LONG (no EM/SCV data, country sleeves only)")
    rolling_windows(ret, cash, fit90)


if __name__ == "__main__":
    main()
