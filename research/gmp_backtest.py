"""Backtest the global market portfolio (GMP) for a GBP investor against world equities and 60/40.

GMP returns: Doeswijk, Schmalz and Swinkels (2024), "Data: The Risk and Reward of Investing",
DataverseNL doi:10.34894/GSS4PM (CC BY 4.0). Monthly total return of the whole invested market
portfolio, 1970-01 to 2022-12. Gross of costs: this script takes off 0.20%/yr, the same TER as
the world equity leg.

Currency: the script uses the file's USD series and converts it to GBP with FRED DEXUSUK.
The USD series matches the authors' 2019 annual table (correlation 0.998). The file's own GBP
series does not match GBP/USD: in crash months it rises when it should fall (Oct 1987 +0.3%
where USD x FX gives about -13%, 2008 +48% where USD x FX gives about +3%). Its correlation
with MSCI World in GBP is 0.40, against 0.93 for USD x FX. EUR and JPY show the same fault.

Extension 2023-01 onward: class weights from gmp_tracker.py (authors' Dec values, then the
monthly nowcast) times Yahoo total-return ETF proxies in USD, converted to GBP. The script
checks the proxy against the authors' series over 2013-2022 before it uses it.

Comparators come from sixty_forty.py: MSCI World GBP net TR less 0.20% (synthetic before
SWDA), global government bonds hedged to GBP less 0.10%, UK 3m cash, UK CPI.

Usage: python3 research/gmp_backtest.py <data_dir>   (the build_series.py data directory)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gmp_ods import read_ods  # noqa: E402
from gmp_tracker import CLASSES  # noqa: E402
from sixty_forty import bond_leg, fred, portfolio, stats, uk_cpi  # noqa: E402

GMP_FILE = HERE / "data" / "gmp" / "gmp_monthly_returns_1970_2022.ods"
TER = 0.0020
# Total-return proxies (Yahoo adjusted close, USD). Private equity uses listed PE for returns.
RET_PROXIES = {
    "equities": {"ACWI": 1.0},
    "private_equity": {"PSP": 1.0},
    "real_estate": {"RWO": 1.0},
    "high_yield": {"GHYG": 1.0},
    "emerging_debt": {"EMLC": 0.65, "EMB": 0.18, "CEMB": 0.17},
    "ig_credit": {"LQD": 0.35, "MBB": 0.25, "IBND": 0.40},
    "government": {"GOVT": 0.40, "BWX": 0.60},
    "inflation_linked": {"TIP": 0.50, "WIP": 0.50},
}


def load_gmp(ccy: str = "GBP") -> pd.DataFrame:
    rows = next(iter(read_ods(GMP_FILE).values()))
    col = rows[0].index(ccy)
    out = {}
    for r in rows[2:]:
        if len(r) <= col + 6 or not isinstance(r[col], str) or not isinstance(r[col + 1], float):
            continue
        d = pd.Timestamp(r[col][:10]) + pd.offsets.MonthEnd(0)
        out[d] = {"nominal_idx": r[col + 1], "real_idx": r[col + 2], "excess_idx": r[col + 3]}
    df = pd.DataFrame.from_dict(out, orient="index").sort_index()
    df["ret"] = df["nominal_idx"].pct_change()
    return df


def usd_to_gbp(data: Path) -> pd.Series:
    """Monthly GBP return of holding one US dollar (FRED DEXUSUK, then Yahoo GBPUSD=X)."""
    d = pd.read_csv(data / "fred_DEXUSUK.csv", index_col=0, parse_dates=True).iloc[:, 0]
    d = pd.to_numeric(d, errors="coerce").dropna().resample("ME").last()
    import yfinance as yf

    y = yf.download("GBPUSD=X", start="2020-01-01", interval="1mo", auto_adjust=True,
                    progress=False)["Close"].squeeze()
    y.index = pd.to_datetime(y.index).to_period("M").to_timestamp("M")
    d = pd.concat([d, y.loc[y.index > d.index[-1]]])
    return (d.shift(1) / d - 1.0).dropna()


def proxy_returns(start: str = "2012-01-01") -> pd.DataFrame:
    """Monthly USD total returns per class from the ETF proxies."""
    import yfinance as yf

    tickers = sorted({t for p in RET_PROXIES.values() for t in p})
    raw = yf.download(tickers, start=start, interval="1mo", auto_adjust=True, progress=False)
    px = raw["Close"].copy()
    px.index = pd.to_datetime(px.index).to_period("M").to_timestamp("M")
    r = px.pct_change(fill_method=None)
    cls = {k: sum(r[t] * w for t, w in members.items()) for k, members in RET_PROXIES.items()}
    return pd.DataFrame(cls).dropna()


def class_weights(months: pd.DatetimeIndex) -> pd.DataFrame:
    """Start-of-month weights. Authors' December values reset each year; the nowcast after."""
    g = HERE / "data" / "gmp"
    annual = pd.read_csv(g / "gmp_class_values_usd_bn.csv", index_col=0)
    now = pd.read_csv(g / "gmp_nowcast_monthly.csv", parse_dates=["month"]).set_index("month")
    now = now[[f"{k}_usd_bn" for k in CLASSES]].set_axis(CLASSES, axis=1)
    out = {}
    for m in months:
        prev = m - pd.offsets.MonthEnd(1)
        if prev in now.index:
            v = now.loc[prev]
        elif prev.year in annual.index and prev.month == 12:
            v = annual.loc[prev.year, CLASSES]
        else:
            v = None  # mid-year: drifted inside proxy_market()
        out[m] = v
    return out


def proxy_market(cls_ret: pd.DataFrame) -> pd.Series:
    """Buy-and-hold inside each year from the last known class values; reset when known."""
    w0 = class_weights(cls_ret.index)
    vals, out = None, []
    for m in cls_ret.index:
        if w0[m] is not None:
            vals = w0[m].astype(float).values.copy()
        if vals is None:
            out.append(np.nan)
            continue
        before = vals.sum()
        vals = vals * (1.0 + cls_ret.loc[m, CLASSES].values)
        out.append(vals.sum() / before - 1.0)
    return pd.Series(out, index=cls_ret.index)


def main() -> int:
    data = Path(sys.argv[1])
    pd.set_option("display.width", 220)
    gmp_usd = load_gmp("USD")
    fx = usd_to_gbp(data)

    # 1. Check the proxy extension against the authors' USD series where both exist.
    cls_ret = proxy_returns()
    prox_usd = proxy_market(cls_ret).dropna()
    j = pd.concat([gmp_usd["ret"], prox_usd], axis=1, keys=["authors", "proxy"]).dropna().loc["2013":"2022"]
    yr = (1 + j).groupby(j.index.year).prod() - 1
    te = (j.proxy - j.authors).std() * np.sqrt(12) * 100
    print(f"1. Proxy check {j.index[0]:%Y-%m} to {j.index[-1]:%Y-%m} (USD): monthly corr "
          f"{j.corr().iloc[0, 1]:.3f}, tracking error {te:.2f}%/yr, annual return gap mean "
          f"{(yr.proxy - yr.authors).mean() * 100:+.2f}pp, worst {(yr.proxy - yr.authors).abs().max() * 100:.2f}pp")

    # 2. Spliced USD series (authors to 2022-12, proxy after), to GBP, less TER.
    usd = pd.concat([gmp_usd["ret"].dropna(), prox_usd.loc["2023-01":]])
    ext = prox_usd.loc["2023-01":]
    r_gmp = ((1 + usd) * (1 + fx.reindex(usd.index)) - 1).dropna() - TER / 12.0
    r_gmp.name = "GMP"

    daily = pd.read_csv(data / "world_daily.csv", index_col=0, parse_dates=True)
    rs = daily["world_gbp_tr"].resample("ME").last().pct_change().dropna()
    idx = rs.index
    rb = bond_leg(data, idx)
    cash = fred(data, "IR3TIB01GBM156N").reindex(idx).ffill() / 100.0
    cpi = uk_cpi(data)
    cpi = cpi.reindex(cpi.index.union(idx)).interpolate(limit_area="inside").reindex(idx)
    start = max(rs.index[0], rb.index[0], r_gmp.index[0])
    end = min(rs.index[-1], rb.index[-1], r_gmp.index[-1], cpi.dropna().index[-1])
    rs, rb, rg = rs.loc[start:end], rb.loc[start:end], r_gmp.loc[start:end]
    print(f"\n2. GBP, {start:%Y-%m} to {end:%Y-%m}, {len(rg)} months. Extension from 2023-01 "
          f"({len(ext.loc[:end])} months). All net of TER.")

    # Fully GBP-hedged variant: USD return plus the UK minus US 3m rate gap (one-month forward).
    us3m = fred(data, "IR3TIB01USM156N").reindex(idx).ffill() / 100.0
    carry = (cash.shift(1) - us3m.shift(1)) / 12.0
    rg_h = (usd.reindex(idx) + carry - TER / 12.0).loc[start:end]

    strategies = {
        "Market portfolio": rg,
        "Market portfolio hedged": rg_h,
        "World equity 100%": rs,
        "60/40 annual": portfolio(rs, rb, 0.6, "A"),
        "50/50 annual": portfolio(rs, rb, 0.5, "A"),
        "60/40 never rebal.": portfolio(rs, rb, 0.6, "N"),
        "Global govt bonds (hedged)": rb,
    }
    rows = {k: stats(v, cash, cpi) for k, v in strategies.items()}
    t = pd.DataFrame(rows).T
    cols = ["CAGR", "real_CAGR", "vol", "Sharpe", "maxDD", "DD_peak", "underwater_m",
            "worst_yr", "worst_yr_at", "real_maxDD"]
    print(t[cols].to_string(float_format=lambda x: f"{x:.2f}"))

    # 3. Sub-periods.
    print("\n3. CAGR % by period:")
    periods = [("1972", "1979"), ("1980", "1989"), ("1990", "1999"), ("2000", "2009"),
               ("2010", "2019"), ("2020", f"{end.year}")]
    sub = {}
    for a, b in periods:
        sub[f"{a}-{b}"] = {k: ((1 + v.loc[a:b]).prod() ** (12 / len(v.loc[a:b])) - 1) * 100
                           for k, v in strategies.items()}
    print(pd.DataFrame(sub).round(1).to_string())

    # 4. Rolling 10-year: how often the market portfolio beat each comparator.
    print("\n4. Rolling 10-year windows (monthly steps):")
    wealth = {k: (1 + v).cumprod() for k, v in strategies.items()}
    n = 120
    g10 = {k: (w / w.shift(n)) ** (1 / 10) - 1 for k, w in wealth.items()}
    base = g10["Market portfolio"].dropna()
    for k in strategies:
        if k == "Market portfolio":
            continue
        d = (base - g10[k].reindex(base.index)) * 100
        print(f"   vs {k:<27} market ahead in {(d > 0).mean() * 100:4.0f}% of windows, "
              f"median gap {d.median():+.2f}pp/yr, range {d.min():+.1f} to {d.max():+.1f}")

    # 5. Correlation and currency view.
    print("\n5. Monthly correlation with the market portfolio:")
    print(pd.DataFrame(strategies).corr()["Market portfolio"].round(2).to_string())
    u = gmp_usd["ret"].loc["1972":"2022"]
    gb = r_gmp.loc["1972":"2022"] + TER / 12.0
    print(f"\n6. Same market portfolio 1972-2022: vol in USD {u.std() * np.sqrt(12) * 100:.1f}%, "
          f"in GBP {gb.std() * np.sqrt(12) * 100:.1f}%. CAGR USD "
          f"{((1 + u).prod() ** (12 / len(u)) - 1) * 100:.2f}%, GBP {((1 + gb).prod() ** (12 / len(gb)) - 1) * 100:.2f}%")

    out = pd.DataFrame(strategies)
    out.to_csv(HERE / "data" / "gmp" / "gmp_backtest_monthly_gbp.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
