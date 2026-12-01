"""Evidence tables for the theory behind the MCDA results.

1. GBP against USD in equity crashes, 1972 to 2026 (free float only. Before 1971 GBP was pegged).
2. Stock/bond correlation by decade, with UK inflation for each decade.
3. Credit and duration in the ETF era: bond classes in the 10 worst SWDA months and in 2022.
4. GBP-hedged against unhedged world equity (IGWD against SWDA).

Usage: python3 research/mcda_theory.py <t212 dir> <data dir> <out dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty_variants as sv  # noqa: E402

EPISODES = {
    "1973-74 oil shock": ("1972-12", "1974-09"),
    "1987 crash": ("1987-08", "1987-11"),
    "1990 Gulf war": ("1989-12", "1990-09"),
    "2000-02 dot-com": ("2000-03", "2002-09"),
    "2008 GFC": ("2007-10", "2009-02"),
    "2011 euro crisis": ("2011-04", "2011-09"),
    "2020 Covid": ("2020-01", "2020-03"),
    "2022 rates shock": ("2021-12", "2022-09"),
}


def main() -> None:
    t212, data, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    res = {}
    df, cash = sv.build(data)
    fx = sv.sf.fred(data, "DEXUSUK").reindex(df.index).ffill()  # USD per GBP
    gbp = fx / fx.shift(1) - 1  # + = GBP rose against USD
    w_usd = (1 + df["eq"]) * (fx / fx.shift(1)) - 1

    # 1. GBP in crashes
    x = pd.concat([w_usd.rename("world_usd"), gbp.rename("gbp"), df["eq"].rename("world_gbp")], axis=1).dropna()
    worst = x.nsmallest(int(len(x) * 0.05), "world_usd")
    dec = x.groupby((x.index.year // 10) * 10).apply(lambda g: g["gbp"].corr(g["world_usd"]))
    ep = []
    for name, (a, b) in EPISODES.items():
        s = x.loc[a:b]
        ep.append({"episode": name, "from": a, "to": b,
                   "world_usd_pct": ((1 + s.world_usd).prod() - 1) * 100,
                   "gbp_vs_usd_pct": ((1 + s.gbp).prod() - 1) * 100,
                   "world_gbp_pct": ((1 + s.world_gbp).prod() - 1) * 100})
    res["fx"] = {
        "corr_full": x["gbp"].corr(x["world_usd"]),
        "corr_by_decade": dec.round(2).to_dict(),
        "worst5pct_n": len(worst),
        "worst5pct_world_usd_mean": worst.world_usd.mean() * 100,
        "worst5pct_gbp_mean": worst.gbp.mean() * 100,
        "worst5pct_gbp_down_share": (worst.gbp < 0).mean() * 100,
        "worst5pct_world_gbp_mean": worst.world_gbp.mean() * 100,
        "episodes": ep,
    }

    # 2. Stock/bond correlation by decade, and UK inflation
    cpi = sv.sf.uk_cpi(data)
    infl = (cpi.pct_change(12) * 100).reindex(df.index)
    rows = []
    for d0, g in df.groupby((df.index.year // 10) * 10):
        r = {"decade": f"{d0}s", "uk_cpi_yoy_mean": infl.loc[g.index].mean()}
        for b in ("cash", "gilt10", "global10h", "us10h", "us10u"):
            r[f"corr_{b}"] = g[b].corr(g["eq"])
        r["global10h_in_eq_down_months"] = g.loc[g["eq"] < -0.04, "global10h"].mean() * 100
        r["n_eq_down_months"] = int((g["eq"] < -0.04).sum())
        rows.append(r)
    res["stock_bond"] = rows
    hi = infl > 5
    res["regime"] = {f"corr_global10h_infl_gt5": df.loc[hi, "global10h"].corr(df.loc[hi, "eq"]),
                     f"corr_global10h_infl_le5": df.loc[~hi, "global10h"].corr(df.loc[~hi, "eq"]),
                     "months_gt5": int(hi.sum()), "months_le5": int((~hi & infl.notna()).sum())}

    # 3. Credit and duration, ETF era
    R = pd.read_csv(t212 / "monthly_gbp.csv", index_col=0, parse_dates=True).loc["2010-01":"2026-10"]
    meta = pd.read_csv(t212 / "classes.csv").set_index("code")
    meta = meta[meta.ok]
    eq = R["SWDA"]
    worst10 = eq.nsmallest(10).index
    groups = {
        "UK gilts 0-5y": "UK gilts 0-5y", "UK gilts all": "UK gilts all", "UK gilts 15y+": "UK gilts 15y+",
        "UK linkers": "UK linkers", "GBP corp 0-5y": "GBP corp 0-5y", "GBP corp all": "GBP corp all",
        "US treasury 1-3y [unhedged]": ("US treasury 1-3y", False), "US treasury 7-10y [unhedged]": ("US treasury 7-10y", False),
        "US corp all [unhedged]": ("US corp all", False), "USD/global corp short [unhedged]": ("USD/global corp short", False),
        "Global govt [unhedged]": ("Global govt", False), "EUR govt all [unhedged]": ("EUR govt all", False),
        "cash-like [unhedged]": ("cash-like", False),
    }
    rows = []
    for lab, g in groups.items():
        if isinstance(g, tuple):
            codes = meta[(meta.cls == g[0]) & (meta.hedged == g[1])].index
        else:
            codes = meta[(meta.cls == g) & meta.hedged].index
        codes = [c for c in codes if c in R]
        s = R[codes].mean(axis=1)
        s[R[codes].notna().sum(axis=1) == 0] = np.nan
        s = s.dropna()
        rows.append({"class": lab, "funds": ", ".join(codes), "from": f"{s.index[0]:%Y-%m}",
                     "worst10_mean_pct": s.reindex(worst10).mean() * 100,
                     "worst10_n": int(s.reindex(worst10).notna().sum()),
                     "corr_eq": s.corr(eq.reindex(s.index)),
                     "y2022_pct": ((1 + s.loc["2022"]).prod() - 1) * 100})
    res["credit_duration"] = rows
    res["swda_worst10"] = [f"{d:%Y-%m}" for d in worst10]

    # 4. Hedged vs unhedged equity
    h = pd.concat([R["SWDA"], R["IGWD"]], axis=1).dropna()
    def dd(r):
        w = (1 + r).cumprod()
        return (w / w.cummax() - 1).min() * 100
    res["hedge_eq"] = {"from": f"{h.index[0]:%Y-%m}",
                       "SWDA_maxDD": dd(h.SWDA), "IGWD_maxDD": dd(h.IGWD),
                       "SWDA_vol": h.SWDA.std() * np.sqrt(12) * 100, "IGWD_vol": h.IGWD.std() * np.sqrt(12) * 100,
                       "SWDA_worst10": h.SWDA.reindex(worst10).mean() * 100, "IGWD_worst10": h.IGWD.reindex(worst10).mean() * 100,
                       "long_world_maxDD": dd(df["eq"]),
                       "long_world_hedged_maxDD": dd(((1 + df["eq"]) * (fx / fx.shift(1)) - 1).fillna(0))}
    (out / "theory.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=lambda v: round(float(v), 3)))


if __name__ == "__main__":
    main()
