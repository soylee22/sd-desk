"""Test Temple Bar Investment Trust (TMPL) as a desk sleeve against AVSG and VMIG (F250).

Temple Bar total return: Yahoo TMPL.L close (split-adjusted) plus dividends reinvested on the
ex-date. Yahoo prices from 2009-01-02 to 2010-12-31 are five times too high (split error),
so that window is divided by 5. Share price return, so the discount is included.

Other sleeves use real_rotation.py data and rule. Flat cash stands in for IGLS before 2009-04.
Writes research/data/temple_bar_test.csv.

Usage: python3 research/temple_bar_test.py <daily.parquet with DFSVX, DISVX, GBP=X>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import yfinance as yf

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import real_rotation as rr  # noqa: E402
from fetch_data import _to_weekly_iso  # noqa: E402

CACHE = rr.rs.DATA / "tmpl_yahoo.parquet"
SETS = {
    "live 5: US UK JP AVSG F250": ["US", "UK", "JP", "AVSG", "F250"],
    "US UK JP AVSG XWHS": ["US", "UK", "JP", "AVSG", "XWHS"],
    "US UK JP F250 XWHS": ["US", "UK", "JP", "F250", "XWHS"],
    "US UK JP TMPL XWHS": ["US", "UK", "JP", "TMPL", "XWHS"],
    "US UK JP AVSG F250 XWHS": ["US", "UK", "JP", "AVSG", "F250", "XWHS"],
    "US UK JP AVSG TMPL XWHS": ["US", "UK", "JP", "AVSG", "TMPL", "XWHS"],
}


def temple_bar() -> pd.Series:
    if CACHE.exists():
        h = pd.read_parquet(CACHE)
    else:
        h = yf.Ticker("TMPL.L").history(period="max", auto_adjust=False, actions=True)
        h.to_parquet(CACHE)
    h.index = pd.DatetimeIndex(h.index).tz_localize(None).normalize()
    px = h["Close"].copy()
    px["2009-01-02":"2010-12-31"] /= 5
    r = (px + h["Dividends"]) / px.shift(1) - 1
    return (1 + r.fillna(0)).cumprod()


def main(daily_path: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
    tb = temple_bar()
    W["TMPL"] = _to_weekly_iso(pd.DataFrame({"close": tb, "volume": 0.0}))["close"].reindex(W.index, method="ffill")

    M = W[["US", "UK", "JP", "AVSG", "F250", "XWHS", "TMPL"]]["2012-09":].resample("ME").last().pct_change().dropna()
    core = 0.65 * M.US + 0.175 * M.UK + 0.175 * M.JP
    print("monthly corr 2012-09 to 2026-11")
    print(M.assign(core=core).corr().round(2).to_string())
    bad = core < core.quantile(0.1)
    print("worst 10% core months, sleeve minus core, pp/month:",
          (M[bad].sub(core[bad], axis=0).mean() * 100).round(1).to_dict())
    for y in ["2008", "2018", "2020", "2022"]:
        Y = W[["UK", "AVSG", "F250", "TMPL"]].loc[y].dropna(how="all")
        print(y, (Y.iloc[-1] / Y.iloc[0] * 100 - 100).round(1).to_dict())
    for a, b in [("2005", "2026-11"), ("2009", "2026-11"), ("2016", "2020-10"), ("2020-11", "2026-11")]:
        Y = W[["UK", "AVSG", "F250", "TMPL"]].loc[a:b].dropna()
        yrs = (Y.index[-1] - Y.index[0]).days / 365.25
        print(f"{a} to {b} %/yr", ((Y.iloc[-1] / Y.iloc[0]) ** (1 / yrs) * 100 - 100).round(1).to_dict())

    rows = []
    for start in ["2009-01-01", "2013-01-01", "2016-01-01", "2019-01-01"]:
        for lab, sl in SETS.items():
            irr, dd, vol, mix, pk = rr.sim(W, sl, start)
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol, "end mix %": mix})
    t = pd.DataFrame(rows)
    pd.set_option("display.width", 260)
    pd.set_option("display.max_colwidth", 90)
    print(t.round(2).to_string(index=False))
    t.to_csv(rr.rs.DATA / "temple_bar_test.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
