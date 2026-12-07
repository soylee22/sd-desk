"""Compare healthcare investment trusts with XWHS (MSCI World Health Care ETF) as the desk's
health sleeve.

Trusts: Worldwide Healthcare (WWH), Polar Capital Global Healthcare (PCGH), International
Biotechnology (IBT), Biotech Growth (BIOG), CT Healthcare (CTHT), RTW Biotech (RTW, USD),
Syncona (SYNC), BioPharma Credit (BPCR, USD), plus Primary Health Properties (PHP, a UK REIT).

Total return: Yahoo close plus dividends reinvested on the ex-date, share price basis.
WWH prices on Yahoo are ten times too high from 2009-01-02 to 2011-04-28 and from 2011-05-03
to 2011-12-30, so those windows are divided by 10. USD lines convert to GBP with GBP=X.
The script prints 1, 3, 5 and 10-year returns to 2026-12-04 next to AIC's published figures.

Usage: python3 research/health_trusts.py <daily.parquet with DFSVX, DISVX, GBP=X>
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

HEALTH = ["WWH", "PCGH", "IBT", "BIOG", "CTHT", "RTW", "SYNC", "BPCR", "PHP"]
USD = {"RTW", "BPCR"}
FIX = {"WWH": [("2009-01-02", "2011-04-28", 10), ("2011-05-03", "2011-12-30", 10)],
       "TMPL": [("2009-01-02", "2010-12-31", 5)]}
AIC = {  # share price total return %, 1y / 3y / 5y / 10y, AIC pages read 2026-12-07
    "WWH": (9.8, 41.9, 24.0, 120.5), "PCGH": (17.3, 59.9, 72.9, 194.1), "IBT": (36.0, 138.1, 110.5, 241.5),
    "BIOG": (27.6, 98.2, 37.7, 116.3), "CTHT": (-3.4, 7.0, -17.4, 75.1), "RTW": (42.6, 139.3, 70.5, None),
    "SYNC": (34.3, 2.7, -39.7, 2.8), "BPCR": (17.3, 62.9, 79.4, None), "PHP": (None, None, None, None),
}
BASE = ["US", "UK", "JP", "TMPL", "ATT"]


def trust_tr(tk: str, fx: pd.Series | None = None) -> pd.Series:
    path = rr.rs.DATA / f"{tk.lower()}_yahoo.parquet"
    if path.exists():
        h = pd.read_parquet(path)
    else:
        h = yf.Ticker(f"{tk}.L").history(period="max", auto_adjust=False, actions=True)
        h.to_parquet(path)
    h.index = pd.DatetimeIndex(h.index).tz_localize(None).normalize()
    px = h["Close"].copy()
    for a, b, k in FIX.get(tk, []):
        px[a:b] /= k
    r = (px + h["Dividends"]) / px.shift(1) - 1
    s = (1 + r.fillna(0)).cumprod()
    if fx is not None:
        s = s * fx.reindex(s.index).ffill().bfill()
    return s


def trailing(s: pd.Series) -> list:
    e = s.loc[:"2026-12-04"].iloc[-1]
    return [round((e / s.loc[:f"{2026 - y}-12-04"].iloc[-1] - 1) * 100, 1)
            if s.index[0] < pd.Timestamp(f"{2026 - y}-12-04") else None for y in (1, 3, 5, 10)]


def main(daily_path: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
    fx = pd.read_parquet(daily_path)["GBP=X"].ffill()
    weekly = lambda s: _to_weekly_iso(pd.DataFrame({"close": s, "volume": 0.0}))["close"].reindex(W.index, method="ffill")  # noqa: E731
    for tk in ["TMPL", "ATT"]:
        W[tk] = weekly(trust_tr(tk))
    for tk in HEALTH:
        s = trust_tr(tk, fx if tk in USD else None)
        print(f"{tk:5s} from {s.index[0].date()}  mine {trailing(s)}  AIC {list(AIC[tk])}")
        W[tk] = weekly(s)
    print(f"XWHS  mine {trailing(W['XWHS'].dropna())} (justETF chain, weekly)")

    cols = ["US", "XWHS"] + HEALTH
    M = W[["US", "UK", "JP"] + cols[1:]]["2012-09":].resample("ME").last().pct_change()
    core = 0.65 * M.US + 0.175 * M.UK + 0.175 * M.JP
    bad = core < core.quantile(0.1)
    rows = []
    for k in cols[1:]:
        m = M[k].dropna()
        lvl = W[k]["2012-09":].dropna()
        yrs = (lvl.index[-1] - lvl.index[0]).days / 365.25
        y = lambda yr: round((W[k].loc[yr].iloc[-1] / W[k].loc[yr].iloc[0] - 1) * 100, 1) if W[k].loc[yr].notna().all() else None  # noqa: E731
        rows.append({"sleeve": k, "from": str(m.index[0].date()), "ret %/yr": round(((lvl.iloc[-1] / lvl.iloc[0]) ** (1 / yrs) - 1) * 100, 1),
                     "vol": round(m.std() * 12 ** .5 * 100, 1), "corr core": round(m.corr(core), 2),
                     "crash pp/mo": round((m[bad] - core[bad]).dropna().mean() * 100, 1),
                     "2018": y("2018"), "2020": y("2020"), "2022": y("2022")})
    print("\nfrom 2012-09 or first price")
    print(pd.DataFrame(rows).to_string(index=False))

    out = []
    for start in ["2013-01-01", "2016-01-01", "2019-01-01"]:
        for k in ["XWHS", "WWH", "PCGH", "IBT", "BIOG", "PHP", "CTHT"]:
            if k == "CTHT" and start < "2019":
                continue
            irr, dd, vol, mix, _ = rr.sim(W, BASE + [k], start)
            out.append({"start": start[:4], "health sleeve": k, "IRR": irr, "maxDD": dd, "vol": vol, "health end %": mix.get(k)})
        irr, dd, vol, _, _ = rr.sim(W, BASE, start)
        out.append({"start": start[:4], "health sleeve": "none", "IRR": irr, "maxDD": dd, "vol": vol})
    t = pd.DataFrame(out)
    print("\nrotation with CSP1 CUKX SJPA TMPL ATT + health sleeve")
    print(t.round(2).to_string(index=False))
    t.to_csv(rr.rs.DATA / "health_trusts.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
