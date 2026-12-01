"""IGWD 60/40 with TSY3 (US Treasury 1-3y) against IBTM (US Treasury 7-10y), both unhedged, 1972 to 2026, GBP.

Proxies (monthly):
  US yields from Yahoo: ^IRX (13-week bill), ^FVX (5y), ^TNX (10y).
  TSY3 proxy: 2-year par bond, yield = IRX + (FVX - IRX) x 1.75 / 4.75. Fee 0.15% a year.
  IBTM proxy: 8.5-year par bond, yield = FVX + (TNX - FVX) x 3.5 / 5. Fee 0.07% a year.
  Both are USD bonds converted to GBP (unhedged).
  IGWD proxy: MSCI World in GBP with its USD part hedged (USD return + UK minus US 3m rate gap),
  minus the fund fee. Fees tested: IGWD 0.55%, XDWG 0.17%, WDGA 0.09%.
  Mirror design: SWDA proxy (unhedged world, 0.20% fee) + GBP-hedged 2-year Treasuries (IBTG-like, 0.10% fee).
Each proxy is checked against the real fund where the fund has data.

Usage: python3 research/igwd_bond_test.py <t212 dir> <data dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty_variants as sv  # noqa: E402
from etf_grid_score import boot_p, run, sharpe  # noqa: E402


def yahoo(data: Path, name: str) -> pd.Series:
    s = pd.read_csv(data / f"yahoo_{name}.csv", index_col=0, parse_dates=True).iloc[:, 0] / 100
    s.index = s.index + pd.offsets.MonthEnd(0)
    return s


def stats(r: pd.Series, cash: pd.Series) -> dict:
    w = (1 + r).cumprod()
    yr = (1 + r).groupby(r.index.year).prod() - 1
    return {"CAGR": (w.iloc[-1] ** (12 / len(r)) - 1) * 100, "vol": r.std() * np.sqrt(12) * 100,
            "maxDD": (w / w.cummax() - 1).min() * 100, "Sharpe": sharpe(r, cash),
            "worst_yr": yr.min() * 100, "worst_yr_at": int(yr.idxmin()),
            "y2022": ((1 + r.loc["2022"]).prod() - 1) * 100}


def main() -> None:
    t212, data = Path(sys.argv[1]), Path(sys.argv[2])
    df, cash = sv.build(data)
    idx = df.index
    fx = sv.sf.fred(data, "DEXUSUK").reindex(idx).ffill()
    us3m = sv.sf.fred(data, "IR3TIB01USM156N").reindex(idx).ffill() / 100
    irx, fvx, tnx = (yahoo(data, n).reindex(idx).ffill() for n in ("IRX", "FVX", "TNX"))
    y2 = irx + (fvx - irx) * 1.75 / 4.75
    y85 = fvx + (tnx - fvx) * 3.5 / 5
    to_gbp = fx.shift(1) / fx
    b2_usd = sv.sf.par_bond_return(y2, 2.0).reindex(idx)
    b85_usd = sv.sf.par_bond_return(y85, 8.5).reindex(idx)
    tsy3 = (1 + b2_usd - 0.0015 / 12) * to_gbp - 1
    ibtm = (1 + b85_usd - 0.0007 / 12) * to_gbp - 1
    ibtg = b2_usd + (cash.shift(1) - us3m.shift(1)) / 12 - 0.0010 / 12
    w_h = ((1 + df["eq"]) * (fx / fx.shift(1)) - 1 + (cash.shift(1) - us3m.shift(1)) / 12)
    w_u = df["eq"]
    X = pd.DataFrame({"tsy3": tsy3, "ibtm": ibtm, "ibtg": ibtg, "world_h": w_h, "world": w_u}).dropna()
    cash = cash.reindex(X.index)
    print(f"{X.index[0]:%Y-%m} to {X.index[-1]:%Y-%m}, {len(X)} months")

    # 1. Proxy checks against real funds
    R = pd.read_csv(t212 / "monthly_gbp.csv", index_col=0, parse_dates=True)
    print("\nProxy check (real fund against proxy, same months):")
    for real, prox, fee in [("TSY3", "tsy3", 0), ("IBTS", "tsy3", 0), ("IBTM", "ibtm", 0), ("IBTG", "ibtg", 0),
                            ("IGWD", "world_h", 0.0055), ("XDWG", "world_h", 0.0017), ("SWDA", "world", 0.0020)]:
        if real not in R:
            continue
        p = X[prox] - fee / 12
        j = pd.concat([R[real], p], axis=1).dropna()
        cr = (1 + j.iloc[:, 0]).prod() ** (12 / len(j)) - 1
        cp = (1 + j.iloc[:, 1]).prod() ** (12 / len(j)) - 1
        te = (j.iloc[:, 0] - j.iloc[:, 1]).std() * np.sqrt(12)
        print(f"  {real:5s} {j.index[0]:%Y-%m} to {j.index[-1]:%Y-%m}: real {cr*100:6.2f}%  proxy {cp*100:6.2f}%  "
              f"gap {(cr-cp)*100:+.2f}pp/yr  corr {j.corr().iloc[0,1]:.3f}  tracking error {te*100:.2f}pp")

    # 2. Portfolios
    m = X.index.month.values
    ports = {}
    for fee_name, fee in [("IGWD 0.55%", 0.0055), ("XDWG 0.17%", 0.0017), ("WDGA 0.09%", 0.0009)]:
        e = (X["world_h"] - fee / 12).values
        for bn in ("tsy3", "ibtm"):
            for rule in ("band 10pp", "annual"):
                ports[f"{fee_name} 60/40 {bn.upper()} {rule}"] = pd.Series(run(e, X[bn].values, m, 0.6, rule), index=X.index)
        ports[f"{fee_name} 100%"] = X["world_h"] - fee / 12
    e = (X["world"] - 0.0020 / 12).values
    for bn in ("ibtg", "tsy3", "ibtm"):
        ports[f"SWDA 0.20% 60/40 {bn.upper()} band 10pp"] = pd.Series(run(e, X[bn].values, m, 0.6, "band 10pp"), index=X.index)
    ports["SWDA 0.20% 100%"] = X["world"] - 0.0020 / 12
    for bn in ("tsy3", "ibtm", "ibtg"):
        ports[f"bond alone {bn.upper()}"] = X[bn]
    t = pd.DataFrame({k: stats(v, cash) for k, v in ports.items()}).T
    pd.set_option("display.width", 250)
    print("\nFull period:")
    print(t.round(2).to_string())

    # 3. Head to head: TSY3 against IBTM inside IGWD 60/40 band 10pp
    a, b = ports["IGWD 0.55% 60/40 TSY3 band 10pp"], ports["IGWD 0.55% 60/40 IBTM band 10pp"]
    dec = pd.DataFrame({"TSY3": (1 + a).groupby((a.index.year // 10) * 10).prod(),
                        "IBTM": (1 + b).groupby((b.index.year // 10) * 10).prod()})
    n = a.groupby((a.index.year // 10) * 10).size()
    dec = (dec.pow(12 / n, axis=0) - 1) * 100
    dec["TSY3 - IBTM"] = dec["TSY3"] - dec["IBTM"]
    print("\nIGWD 60/40, CAGR by decade (%):")
    print(dec.round(2).to_string())
    la, lb = np.log1p(a), np.log1p(b)
    for yrs in (5, 10, 20):
        k = yrs * 12
        d = (np.exp((la.rolling(k).sum() - lb.rolling(k).sum()) / yrs) - 1).dropna() * 100
        print(f"Rolling {yrs}y: TSY3 ahead in {(d > 0).mean()*100:.0f}% of windows, mean gap {d.mean():+.2f}pp/yr, range {d.min():+.1f} to {d.max():+.1f}")
    print(f"Bootstrap p (Sharpe TSY3 > IBTM): {boot_p(a, b, cash):.3f}, p (IBTM > TSY3): {boot_p(b, a, cash):.3f}")
    worst = X["world_h"].nsmallest(10).index
    print("Mean bond return in the 10 worst hedged-world months: "
          f"TSY3 {X.loc[worst, 'tsy3'].mean()*100:+.2f}%, IBTM {X.loc[worst, 'ibtm'].mean()*100:+.2f}%, IBTG {X.loc[worst, 'ibtg'].mean()*100:+.2f}%")


if __name__ == "__main__":
    main()
