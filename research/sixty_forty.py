"""Backtest a global 60/40 portfolio for a GBP investor.

Stock leg: synthetic MSCI World net TR in GBP, less 0.20% TER (world_daily.csv from build_series.py).
Bond leg: synthetic global government bonds, hedged to GBP, less 0.10% TER.
  Each country holds a 10y par bond, repriced monthly from the FRED OECD 10y yield.
  The hedge adds the UK 3m rate and subtracts the local 3m rate.
  Fixed weights: US 45, JP 12, FR 9, IT 9, DE 9, GB 6, CA 3, AU 2. A country enters when its data starts.
Cash: UK 3m interbank rate. Inflation: UK CPI (OECD before 1988, ONS D7BT after).
US check: Shiller S&P 500 and 10y Treasury, 1871 to 2024, USD.

Usage: python3 research/sixty_forty.py <data_dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

BOND_TER = 0.0010
WEIGHTS = {"US": 45, "JP": 12, "FR": 9, "IT": 9, "DE": 9, "GB": 6, "CA": 3, "AU": 2}
MIXES = [1.0, 0.8, 0.6, 0.4, 0.0]


def fred(data: Path, sid: str) -> pd.Series:
    s = pd.read_csv(data / f"fred_{sid}.csv", index_col=0, parse_dates=True).iloc[:, 0]
    s = pd.to_numeric(s, errors="coerce").dropna()
    s.index = s.index + pd.offsets.MonthEnd(0)
    return s.groupby(level=0).last()


def close(data: Path, name: str) -> pd.Series:
    s = pd.read_csv(data / name, index_col=0, parse_dates=True).iloc[:, 0]
    return pd.to_numeric(s, errors="coerce").dropna()


def par_bond_return(y: pd.Series, years: float = 10.0) -> pd.Series:
    """Monthly total return of a par bond bought at last month's yield and sold one month later."""
    c = y.shift(1)
    t = years - 1.0 / 12.0
    # Annuity factor, exact for negative yields too. Its limit at y = 0 is t.
    small = y.abs() < 1e-8
    yy = y.where(~small, 1e-8)
    annuity = ((1.0 - (1.0 + yy) ** -t) / yy).where(~small, t)
    price = c * annuity + (1.0 + yy) ** -t
    return (price - 1.0 + c / 12.0).dropna()


def bond_leg(data: Path, idx: pd.DatetimeIndex) -> pd.Series:
    uk_short = fred(data, "IR3TIB01GBM156N").reindex(idx).ffill() / 100.0
    jp_short = pd.concat([fred(data, "IRSTCI01JPM156N").loc[:"2002-03"], fred(data, "IR3TIB01JPM156N")])
    rets, wts = {}, {}
    for cc, w in WEIGHTS.items():
        y = fred(data, f"IRLTLT01{cc}M156N") / 100.0
        r = par_bond_return(y)
        short = jp_short if cc == "JP" else fred(data, f"IR3TIB01{cc}M156N")
        short = short.reindex(idx).ffill() / 100.0
        hedge = (uk_short.shift(1) - short.shift(1)) / 12.0
        r = (r.reindex(idx) + hedge).where(short.shift(1).notna())
        rets[cc] = r
        wts[cc] = pd.Series(np.where(r.notna(), w, 0.0), index=idx)
    R = pd.DataFrame(rets).fillna(0.0)
    W = pd.DataFrame(wts)
    out = (R * W).sum(axis=1) / W.sum(axis=1)
    out = out - BOND_TER / 12.0
    first = W.sum(axis=1).gt(0).idxmax()
    cover = (W.sum(axis=1) / sum(WEIGHTS.values())).round(2)
    print("bond weight coverage:", cover.loc[cover.diff().fillna(1) != 0].to_dict())
    return out.loc[first:]


def uk_cpi(data: Path) -> pd.Series:
    oecd = fred(data, "GBRCPIALLMINMEI")
    rows = []
    for line in (data / "ons_d7bt.csv").read_text().splitlines():
        parts = [p.strip('"') for p in line.split(",")]
        if len(parts) == 2 and len(parts[0]) == 8 and parts[0][:4].isdigit():
            rows.append((pd.to_datetime(parts[0], format="%Y %b") + pd.offsets.MonthEnd(0), float(parts[1])))
    ons = pd.Series(dict(rows)).sort_index()
    link = ons.index[0]
    old = oecd.loc[:link] * ons.loc[link] / oecd.loc[link]
    return pd.concat([old.iloc[:-1], ons])


def portfolio(rs: pd.Series, rb: pd.Series, w: float, rebal: str) -> pd.Series:
    """Monthly portfolio return. rebal: 'M' monthly, 'A' each January, 'N' never."""
    if rebal == "M":
        return w * rs + (1.0 - w) * rb
    vs, vb, out = w, 1.0 - w, []
    for d, a, b in zip(rs.index, rs.values, rb.values):
        if rebal == "A" and d.month == 1:
            tot = vs + vb
            vs, vb = w * tot, (1.0 - w) * tot
        before = vs + vb
        vs, vb = vs * (1.0 + a), vb * (1.0 + b)
        out.append((vs + vb) / before - 1.0)
    return pd.Series(out, index=rs.index)


def stats(r: pd.Series, cash: pd.Series, cpi: pd.Series | None) -> dict:
    n = len(r)
    wealth = (1.0 + r).cumprod()
    cagr = wealth.iloc[-1] ** (12.0 / n) - 1.0
    ex = r - cash.reindex(r.index) / 12.0
    peak = wealth.cummax()
    dd = wealth / peak - 1.0
    trough = dd.idxmin()
    rec = wealth.loc[trough:][wealth.loc[trough:] >= peak.loc[trough]]
    pk = wealth.loc[:trough].idxmax()
    months_under = ((rec.index[0] if len(rec) else r.index[-1]).to_period("M") - pk.to_period("M")).n
    yr = (1.0 + r).groupby(r.index.year).prod() - 1.0
    yr = yr.loc[[y for y in yr.index if (r.index.year == y).sum() == 12]]
    out = {
        "CAGR": cagr * 100,
        "vol": r.std() * np.sqrt(12) * 100,
        "Sharpe": ex.mean() / ex.std() * np.sqrt(12),
        "maxDD": dd.min() * 100,
        "DD_peak": pk.strftime("%Y-%m"),
        "underwater_m": months_under,
        "worst_yr": yr.min() * 100,
        "worst_yr_at": int(yr.idxmin()),
        "worst_12m": ((1.0 + r).rolling(12).apply(np.prod, raw=True) - 1.0).min() * 100,
    }
    if cpi is not None:
        infl = cpi.reindex(r.index).pct_change()
        real = ((1.0 + r) / (1.0 + infl)).dropna()
        out["real_CAGR"] = (real.prod() ** (12.0 / len(real)) - 1.0) * 100
        rw = (1.0 + r).cumprod() / cpi.reindex(r.index) * cpi.reindex(r.index).iloc[0]
        rdd = rw / rw.cummax() - 1.0
        out["real_maxDD"] = rdd.min() * 100
    return out


def table(rs, rb, cash, cpi, rebal="A") -> pd.DataFrame:
    rows = {}
    for w in MIXES:
        rows[f"{int(w*100)}/{int(round((1-w)*100))}"] = stats(portfolio(rs, rb, w, rebal), cash, cpi)
    return pd.DataFrame(rows).T


def main() -> None:
    data = Path(sys.argv[1])
    pd.set_option("display.width", 220)
    daily = pd.read_csv(data / "world_daily.csv", index_col=0, parse_dates=True)
    stock_lvl = daily["world_gbp_tr"].resample("ME").last()
    rs = stock_lvl.pct_change().dropna().loc["1972-02":]
    idx = rs.index
    rb = bond_leg(data, idx)
    cash = fred(data, "IR3TIB01GBM156N").reindex(idx).ffill() / 100.0
    cpi = uk_cpi(data)
    cpi = cpi.reindex(cpi.index.union(idx)).interpolate(limit_area="inside").reindex(idx)
    start = max(rs.index[0], rb.index[0])
    end = min(idx[-1], cpi.dropna().index[-1])
    rs, rb = rs.loc[start:end], rb.loc[start:end]
    print(f"\nGBP world {start:%Y-%m} to {end:%Y-%m}, {len(rs)} months")

    # Check the synthetic bond leg against real GBP hedged ETFs
    for t in ("IGLH.L", "AGBP.L"):
        e = close(data, t + ".csv").resample("ME").last().pct_change().dropna().iloc[1:]
        j = pd.concat([rb, e], axis=1, keys=["syn", "etf"]).dropna()
        ann = lambda x: ((1 + x).prod() ** (12 / len(x)) - 1) * 100
        beta = np.cov(j.syn, j.etf)[0, 1] / j.syn.var()
        print(f"{t} {j.index[0]:%Y-%m} to {j.index[-1]:%Y-%m}: synthetic {ann(j.syn):.2f}%/yr, ETF {ann(j.etf):.2f}%/yr, "
              f"corr {j.corr().iloc[0,1]:.3f}, vol {j.syn.std()*np.sqrt(12)*100:.1f} vs {j.etf.std()*np.sqrt(12)*100:.1f}, beta etf on syn {beta:.2f}")
        yr = (1 + j).groupby(j.index.year).prod() - 1
        print((yr * 100).round(1).T.to_string())

    print("\nRebalance each January")
    t = table(rs, rb, cash, cpi, "A")
    print(t.round(2).to_string())
    for reb, name in (("M", "monthly"), ("N", "never")):
        p = stats(portfolio(rs, rb, 0.6, reb), cash, cpi)
        print(f"60/40 rebalanced {name}: CAGR {p['CAGR']:.2f}  vol {p['vol']:.1f}  Sharpe {p['Sharpe']:.2f}  maxDD {p['maxDD']:.1f}")
    eq = (1 + portfolio(rs, rb, 0.6, "N")).cumprod()
    print(f"  never-rebalanced stock share at end: {((1+rs).cumprod().iloc[-1]*0.6)/(eq.iloc[-1])*100:.0f}%")

    # Decades
    p60 = portfolio(rs, rb, 0.6, "A")
    infl = cpi.pct_change(fill_method=None).reindex(rs.index)
    dec = pd.DataFrame({"stocks": rs, "bonds": rb, "60/40": p60, "cash": cash / 12, "cpi": infl})
    g = dec.groupby((dec.index.year // 10) * 10)
    out = g.apply(lambda x: ((1 + x).prod() ** (12 / len(x)) - 1) * 100)
    out["months"] = g.size()
    print("\nCAGR by decade, nominal GBP %")
    print(out.round(1).to_string())

    # Rolling windows
    for H in (60, 120, 240):
        lr = np.log1p(pd.DataFrame({"100/0": rs, "60/40": p60, "0/100": rb}))
        real = lr.sub(np.log1p(infl), axis=0)
        roll = (np.exp(lr.rolling(H).sum() * 12 / H) - 1).dropna() * 100
        rroll = (np.exp(real.rolling(H).sum() * 12 / H) - 1).dropna() * 100
        print(f"\nRolling {H//12}y ({len(roll)} windows): "
              f"60/40 beat 100% stocks {(roll['60/40'] > roll['100/0']).mean()*100:.0f}%  | "
              f"60/40 nominal min {roll['60/40'].min():.1f} median {roll['60/40'].median():.1f}  | "
              f"60/40 real min {rroll['60/40'].min():.1f} median {rroll['60/40'].median():.1f} below 0 {(rroll['60/40'] < 0).mean()*100:.0f}%  | "
              f"stocks real min {rroll['100/0'].min():.1f} below 0 {(rroll['100/0'] < 0).mean()*100:.0f}%")

    # Crisis episodes
    print("\nEpisodes, peak-to-trough of each series inside the window (%)")
    eps = {"1973-74 oil": ("1972-12", "1975-01"), "1987 crash": ("1987-08", "1987-12"),
           "2000-03 tech": ("2000-01", "2003-03"), "2008 GFC": ("2007-06", "2009-03"),
           "2020 Covid": ("2020-01", "2020-03"), "2022 rates": ("2021-12", "2022-12")}
    rows = {}
    for k, (a, b) in eps.items():
        row = {}
        for nm, s in (("stocks", rs), ("bonds", rb), ("60/40", p60)):
            w = (1 + s.loc[a:b]).cumprod()
            w = pd.concat([pd.Series([1.0]), w.reset_index(drop=True)])
            row[nm] = (w / w.cummax() - 1).min() * 100
        row["stock-bond corr"] = rs.loc[a:b].corr(rb.loc[a:b])
        rows[k] = row
    print(pd.DataFrame(rows).T.round(1).to_string())
    print(f"\nFull-period monthly stock-bond correlation {rs.corr(rb):.2f}; "
          f"before 2000 {rs.loc[:'1999'].corr(rb.loc[:'1999']):.2f}; 2000-2020 {rs.loc['2000':'2020'].corr(rb.loc['2000':'2020']):.2f}; "
          f"2021 on {rs.loc['2021':].corr(rb.loc['2021':]):.2f}")

    # Since 2000 (closer to the start of most investors' holding periods)
    print("\nRebalance each January, 2000-01 on")
    print(table(rs.loc["2000":], rb.loc["2000":], cash, cpi, "A").round(2).to_string())

    # US long check
    us = pd.read_csv(data / "us_monthly.csv", index_col=0, parse_dates=True).dropna()
    sh = pd.read_excel(data / "ie_data.xls", sheet_name="Data", skiprows=7)
    sh = sh[pd.to_numeric(sh["Date"], errors="coerce").notna()].copy()
    sh.index = pd.to_datetime(sh["Date"].astype(float).map(lambda x: f"{x:.2f}").str.replace(".", "-", regex=False) + "-01") + pd.offsets.MonthEnd(0)
    us_cpi = pd.to_numeric(sh["CPI"], errors="coerce")
    us_cash = pd.to_numeric(sh["Rate GS10"], errors="coerce") * 0 + 0.0  # no long T-bill series here, Sharpe vs zero
    print(f"\nUS check, Shiller, USD, {us.index[0]:%Y-%m} to {us.index[-1]:%Y-%m}, Sharpe vs zero")
    print(table(us["eq_ret"], us["bond_ret"], us_cash.reindex(us.index).fillna(0.0), us_cpi, "A").round(2).to_string())


if __name__ == "__main__":
    main()
