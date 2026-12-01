"""Long-history check (1972 to 2026, GBP) of the grid questions that the ETF era cannot answer.

Bond options, all synthetic from FRED yields and 3m rates:
  cash      UK 3m rate (shortest duration)
  gilt10    UK 10y par bond
  global10h global 10y govt basket, GBP hedged (as sixty_forty.py)
  us10h     US 10y, GBP hedged
  us10u     US 10y, unhedged (USD return converted to GBP)
  half      50% cash + 50% global10h (about 4y duration)
Rules: never, monthly, quarterly, annual, band 5pp, band 10pp. Weights 40 to 80% stocks.

Usage: python3 research/sixty_forty_variants.py <data_dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty as sf  # noqa: E402

RULES = ["never", "monthly", "quarterly", "annual", "band 5pp", "band 10pp"]


def run(rs: pd.Series, rb: pd.Series, w: float, rule: str, cost: float = 0.0005) -> pd.Series:
    vs, vb, out = w, 1.0 - w, []
    for d, a, b in zip(rs.index, rs.values, rb.values):
        t0 = vs + vb
        vs, vb = vs * (1 + a), vb * (1 + b)
        tot = vs + vb
        do = (rule == "monthly" or (rule == "quarterly" and d.month in (3, 6, 9, 12)) or (rule == "annual" and d.month == 12)
              or (rule.startswith("band") and abs(vs / tot - w) > float(rule.split()[1][:-2]) / 100))
        if do:
            tot -= cost * 2 * abs(vs - w * tot)
            vs, vb = w * tot, (1 - w) * tot
        out.append(tot / t0 - 1)
    return pd.Series(out, index=rs.index)


def build(data: Path) -> tuple[pd.DataFrame, pd.Series]:
    """Monthly GBP returns: stocks ('eq') and the six bond options. Also the UK 3m rate."""
    daily = pd.read_csv(data / "world_daily.csv", index_col=0, parse_dates=True)
    rs = daily["world_gbp_tr"].resample("ME").last().pct_change().dropna().loc["1972-02":"2026-10"]
    idx = rs.index
    uk_s = sf.fred(data, "IR3TIB01GBM156N").reindex(idx).ffill() / 100
    us_s = sf.fred(data, "IR3TIB01USM156N").reindex(idx).ffill() / 100
    fx = sf.fred(data, "DEXUSUK").reindex(idx).ffill()  # USD per GBP, month-end
    us10 = sf.par_bond_return(sf.fred(data, "IRLTLT01USM156N") / 100).reindex(idx)
    gb10 = sf.par_bond_return(sf.fred(data, "IRLTLT01GBM156N") / 100).reindex(idx)
    bonds = pd.DataFrame({
        "cash": uk_s.shift(1) / 12,
        "gilt10": gb10 - 0.0007 / 12,
        "global10h": sf.bond_leg(data, idx),
        "us10h": us10 + (uk_s.shift(1) - us_s.shift(1)) / 12 - 0.0007 / 12,
        "us10u": (1 + us10) * (fx.shift(1) / fx) - 1 - 0.0007 / 12,
    })
    bonds["half"] = 0.5 * bonds["cash"] + 0.5 * bonds["global10h"]
    df = pd.concat([rs.rename("eq"), bonds], axis=1).dropna()
    return df, uk_s.reindex(df.index)


def main() -> None:
    data = Path(sys.argv[1])
    df, cash = build(data)
    bonds = df.drop(columns="eq")
    print(f"{df.index[0]:%Y-%m} to {df.index[-1]:%Y-%m}, {len(df)} months")

    alone = {c: sf.stats(df[c], cash, None) for c in df.columns}
    t = pd.DataFrame(alone).T[["CAGR", "vol", "maxDD", "worst_yr", "worst_yr_at"]]
    t["corr_eq"] = [df[c].corr(df["eq"]) for c in df.columns]
    t["corr_eq_down"] = [df[c][df["eq"] < -0.05].mean() * 100 for c in df.columns]
    print("\nEach sleeve alone (corr_eq_down = mean monthly return in months when stocks fell more than 5%)")
    print(t.round(2).to_string())

    print("\n60/40 by bond choice, annual rebalance")
    rows = {}
    for c in bonds.columns:
        p = run(df["eq"], df[c], 0.6, "annual")
        s = sf.stats(p, cash, None)
        h = len(p) // 2
        s["CAGR_72_99"] = ((1 + p.loc[:"1999"]).prod() ** (12 / len(p.loc[:"1999"])) - 1) * 100
        s["CAGR_00_26"] = ((1 + p.loc["2000":]).prod() ** (12 / len(p.loc["2000":])) - 1) * 100
        rows[c] = s
    print(pd.DataFrame(rows).T[["CAGR", "vol", "Sharpe", "maxDD", "DD_peak", "worst_yr", "CAGR_72_99", "CAGR_00_26"]].round(2).to_string())

    print("\nRebalance rule, global10h, by stock weight: CAGR / maxDD / Sharpe, and average realised stock share")
    rows = []
    for w in (0.4, 0.6, 0.8):
        for rule in RULES:
            p = run(df["eq"], df.global10h, w, rule)
            s = sf.stats(p, cash, None)
            rows.append({"w": w, "rule": rule, "CAGR": s["CAGR"], "maxDD": s["maxDD"], "Sharpe": s["Sharpe"]})
    t = pd.DataFrame(rows).pivot(index="rule", columns="w")
    print(t.round(2).to_string())

    # Drift check: never-rebalanced vs annual at the same average stock share
    p_never = run(df["eq"], df.global10h, 0.6, "never")
    ws, wb = (1 + df["eq"]).cumprod() * 0.6, (1 + df["global10h"]).cumprod() * 0.4
    avg_share = (ws / (ws + wb)).mean()
    s_match = sf.stats(run(df["eq"], df.global10h, round(avg_share, 2), "annual"), cash, None)
    s_never = sf.stats(p_never, cash, None)
    print(f"\nNever rebalanced from 60/40: average stock share {avg_share*100:.0f}%, CAGR {s_never['CAGR']:.2f}, maxDD {s_never['maxDD']:.1f}, Sharpe {s_never['Sharpe']:.2f}")
    print(f"Annual at that fixed share:  CAGR {s_match['CAGR']:.2f}, maxDD {s_match['maxDD']:.1f}, Sharpe {s_match['Sharpe']:.2f}")

    print("\nRolling 10y: 60/40 CAGR difference vs global10h bond, annual rebalance")
    base = run(df["eq"], df.global10h, 0.6, "annual")
    for c in ["cash", "half", "gilt10", "us10h", "us10u"]:
        p = run(df["eq"], df[c], 0.6, "annual")
        lr = np.log1p(pd.concat([p, base], axis=1))
        roll = np.exp(lr.rolling(120).sum() * 12 / 120) - 1
        dlt = (roll.iloc[:, 0] - roll.iloc[:, 1]).dropna() * 100
        dd = sf.stats(p, cash, None)["maxDD"]
        print(f"  {c:7s} mean {dlt.mean():+.2f}pp  won {(dlt > 0).mean()*100:.0f}% of 10y windows  range {dlt.min():+.1f} to {dlt.max():+.1f}  full maxDD {dd:.1f}")


if __name__ == "__main__":
    main()
