"""Build the long monthly series that the world ETF backtest reads.

World leg: MSCI World price index (USD, daily from 1972, Yahoo ^990100-USD-STRD),
plus an estimated net dividend stream, converted to GBP with FRED DEXUSUK,
less a 0.20% TER. The script checks the result against SWDA.L.

Park leg: UK 3m interbank rate (FRED) as cash before April 2009, then IGLS.L
(iShares UK Gilts 0-5yr) after. IGL5 is the same exposure.

US robustness leg: Shiller S&P 500 total return and 10y bond total return, 1871 to 2023.

Usage: python3 research/build_series.py <data_dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

TER = 0.0020


def rd(path: Path) -> pd.Series:
    s = pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0]
    return pd.to_numeric(s, errors="coerce").dropna()


def shiller(data: Path) -> pd.DataFrame:
    sh = pd.read_excel(data / "ie_data.xls", sheet_name="Data", skiprows=7)
    sh = sh[pd.to_numeric(sh["Date"], errors="coerce").notna()].copy()
    ds = sh["Date"].astype(float).map(lambda x: f"{x:.2f}")
    sh.index = pd.to_datetime(ds.str.replace(".", "-", regex=False) + "-01") + pd.offsets.MonthEnd(0)
    p = pd.to_numeric(sh["P"], errors="coerce")
    d = pd.to_numeric(sh["D"], errors="coerce")
    bond = pd.to_numeric(sh["Returns"], errors="coerce")
    df = pd.DataFrame({"p": p, "d": d, "bond_gross": bond}).dropna()
    df["dy"] = df["d"] / df["p"]
    tr = (df["p"] + df["d"] / 12.0) / df["p"].shift(1)
    df["eq_ret"] = tr - 1.0
    df["bond_ret"] = df["bond_gross"] - 1.0
    df["eq_idx"] = (1.0 + df["eq_ret"].fillna(0.0)).cumprod()
    return df


def world_gbp_daily(data: Path, sh: pd.DataFrame) -> pd.Series:
    px = rd(data / "_990100-USD-STRD.csv")
    urth = rd(data / "URTH.csv")
    fx = rd(data / "fred_DEXUSUK.csv")  # USD per GBP

    # Net dividend yield of MSCI World. Calibrate world minus S&P D/P spread on 2013 to 2022.
    m_px = px.resample("YE").last()
    m_u = urth.resample("YE").last()
    gap = (np.log(m_u).diff() - np.log(m_px).diff()).dropna()
    gap = gap.loc["2013":"2022"] + 0.0024  # add back URTH TER
    sp_dy = sh["dy"].resample("YE").mean().loc["2013":"2022"]
    spread = float(gap.mean() - sp_dy.mean())

    dy_m = (sh["dy"] + spread).clip(lower=0.005)
    days = px.index
    dy_d = dy_m.reindex(days.union(dy_m.index)).ffill().reindex(days).bfill()
    # Use the realised URTH gap after Shiller ends
    recent = float(gap.loc["2019":"2022"].mean())
    dy_d.loc[dy_d.index > sh.index[-1]] = recent

    dt = np.diff(days.values).astype("timedelta64[D]").astype(float) / 365.25
    dt = np.concatenate([[0.0], dt])
    log_px = np.log(px.values)
    log_tr = log_px + np.cumsum(np.log1p(dy_d.values * dt)) - np.cumsum(TER * dt)
    tr_usd = pd.Series(np.exp(log_tr - log_tr[0]) * 100.0, index=days)

    fx_d = fx.reindex(days.union(fx.index)).ffill().reindex(days).bfill()
    tr_gbp = tr_usd / fx_d
    tr_gbp.name = "world_gbp_tr"
    print(f"dividend spread world minus S&P D/P: {spread*100:+.2f}pp, recent net yield {recent*100:.2f}%")
    return tr_gbp


def park_daily(data: Path, days: pd.DatetimeIndex) -> pd.Series:
    rate = rd(data / "fred_IR3TIB01GBM156N.csv") / 100.0  # monthly obs, annual %
    igls = rd(data / "IGLS.L.csv")
    rate_d = rate.reindex(days.union(rate.index)).ffill().reindex(days).bfill()
    dt = np.diff(days.values).astype("timedelta64[D]").astype(float) / 365.25
    dt = np.concatenate([[0.0], dt])
    cash = pd.Series(np.exp(np.cumsum(np.log1p(rate_d.values * dt))), index=days)
    first = igls.index[0]
    ig = igls.reindex(days).ffill()
    scale = cash.loc[:first].iloc[-1] / ig.loc[first:].iloc[0]
    out = cash.copy()
    out.loc[first:] = ig.loc[first:] * scale
    out.name = "park_tr"
    return out


def main() -> None:
    data = Path(sys.argv[1])
    sh = shiller(data)
    world = world_gbp_daily(data, sh)
    park = park_daily(data, world.index)
    daily = pd.concat([world, park], axis=1).dropna()
    daily.to_csv(data / "world_daily.csv")

    swda = rd(data / "SWDA.L.csv")
    j = pd.concat([daily["world_gbp_tr"], swda], axis=1, keys=["syn", "swda"]).dropna()
    yr = j.resample("YE").last()
    r = np.log(yr).diff().dropna() * 100
    print("Annual log return, synthetic vs SWDA.L (pp):")
    print(pd.DataFrame({"syn": r.syn.round(1), "swda": r.swda.round(1), "diff": (r.syn - r.swda).round(2)}).to_string())
    cagr_syn = (j.syn.iloc[-1] / j.syn.iloc[0]) ** (365.25 / (j.index[-1] - j.index[0]).days) - 1
    cagr_sw = (j.swda.iloc[-1] / j.swda.iloc[0]) ** (365.25 / (j.index[-1] - j.index[0]).days) - 1
    wk = np.log(j.resample("W-FRI").last()).diff().dropna()
    print(f"CAGR {j.index[0].date()} to {j.index[-1].date()}: synthetic {cagr_syn*100:.2f}%  SWDA {cagr_sw*100:.2f}%")
    print(f"weekly return correlation {wk.corr().iloc[0,1]:.4f}")

    sh[["eq_ret", "bond_ret", "eq_idx", "dy"]].to_csv(data / "us_monthly.csv")
    print(f"world daily {daily.index[0].date()} to {daily.index[-1].date()}, n={len(daily)}")
    print(f"US monthly {sh.index[0].date()} to {sh.index[-1].date()}, n={len(sh)}")


if __name__ == "__main__":
    main()
