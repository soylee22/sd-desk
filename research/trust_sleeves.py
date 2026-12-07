"""Test investment trusts as desk sleeves: Temple Bar (TMPL), Allianz Technology (ATT),
Scottish Mortgage (SMT), BlackRock World Mining (BRWM) and Seraphim Space (SSIT).

Trust total return: Yahoo close (split-adjusted) plus dividends reinvested on the ex-date.
Share price return, so discount moves are included. TMPL prices from 2009-01-02 to 2010-12-31
are five times too high on Yahoo (split error) and are divided by 5. The script prints each
series' 1, 3, 5 and 10-year return to 2026-12-04 for a check against AIC's published figures.

ETF sleeves use real_rotation.py data and rule. Flat cash stands in for IGLS before 2009-04.
Writes research/data/trust_sleeves.csv.

Usage: python3 research/trust_sleeves.py <daily.parquet with DFSVX, DISVX, GBP=X>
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

TRUSTS = ["TMPL", "ATT", "SMT", "BRWM", "SSIT"]
AIC = {  # share price total return %, 1y / 3y / 5y / 10y, AIC pages read 2026-12-07
    "TMPL": (22.6, 113.9, 148.3, 186.7), "ATT": (20.4, 124.4, 83.3, 715.6),
    "SMT": (43.8, 116.4, 11.7, 425.9), "BRWM": (19.6, 76.3, 107.3, 340.6), "SSIT": (129.9, 455.8, 49.4, None),
}
C = ["US", "UK", "JP"]
SETS = {
    "live 5: US UK JP AVSG F250": C + ["AVSG", "F250"],
    "US UK JP TMPL XWHS": C + ["TMPL", "XWHS"],
    "proposed: US UK JP TMPL ATT": C + ["TMPL", "ATT"],
    "US UK JP TMPL ATT XWHS": C + ["TMPL", "ATT", "XWHS"],
    "US UK JP TMPL SMT": C + ["TMPL", "SMT"],
    "US UK JP TMPL BRWM": C + ["TMPL", "BRWM"],
    "US UK JP TMPL BRWM XWHS": C + ["TMPL", "BRWM", "XWHS"],
    "US UK JP TMPL ATT BRWM XWHS": C + ["TMPL", "ATT", "BRWM", "XWHS"],
}


def trust_tr(tk: str) -> pd.Series:
    path = rr.rs.DATA / f"{tk.lower()}_yahoo.parquet"
    if path.exists():
        h = pd.read_parquet(path)
    else:
        h = yf.Ticker(f"{tk}.L").history(period="max", auto_adjust=False, actions=True)
        h.to_parquet(path)
    h.index = pd.DatetimeIndex(h.index).tz_localize(None).normalize()
    px = h["Close"].copy()
    if tk == "TMPL":
        px["2009-01-02":"2010-12-31"] /= 5
    r = (px + h["Dividends"]) / px.shift(1) - 1
    return (1 + r.fillna(0)).cumprod()


def main(daily_path: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
    for tk in TRUSTS:
        s = trust_tr(tk)
        e = s.loc[:"2026-12-04"].iloc[-1]
        mine = [round((e / s.loc[:f"{2026 - y}-12-04"].iloc[-1] - 1) * 100, 1) if s.index[0] < pd.Timestamp(f"{2026 - y}-12-04") else None
                for y in (1, 3, 5, 10)]
        print(f"{tk} from {s.index[0].date()}  mine {mine}  AIC {list(AIC[tk])}")
        W[tk] = _to_weekly_iso(pd.DataFrame({"close": s, "volume": 0.0}))["close"].reindex(W.index, method="ffill")

    cols = ["US", "UK", "JP", "AVSG", "XWHS"] + TRUSTS
    M = W[cols]["2012-09":].resample("ME").last().pct_change()
    core = 0.65 * M.US + 0.175 * M.UK + 0.175 * M.JP
    print("\nmonthly corr with core and US, 2012-09 to 2026-11 (SSIT from 2021-08)")
    print(pd.DataFrame({"core": M.corrwith(core), "US": M.corrwith(M.US), "TMPL": M.corrwith(M.TMPL)}).round(2).T.to_string())
    bad = core < core.quantile(0.1)
    print("worst 10% core months, sleeve minus core, pp/month:", (M[bad].sub(core[bad], axis=0).mean() * 100).round(1).to_dict())
    for y in ["2008", "2020", "2022"]:
        Y = W[cols].loc[y]
        print(y, (Y.iloc[-1] / Y.iloc[0] * 100 - 100).round(1).to_dict())
    for k in ["ATT", "SMT", "BRWM"]:
        s = W[k].dropna()
        dd = s / s.cummax() - 1
        print(f"{k} worst fall {dd.min() * 100:.0f}% to {dd.idxmin().date()}")

    rows = []
    for start in ["2009-01-01", "2013-01-01", "2016-01-01", "2019-01-01"]:
        for lab, sl in SETS.items():
            irr, dd, vol, mix, pk = rr.sim(W, sl, start)
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol, "end mix %": mix})
        irr, dd, vol, _, _ = rr.sim(W, ["US"], start, rule="equal")
        rows.append({"start": start[:4], "set": "S&P 500 DCA", "IRR": irr, "maxDD": dd, "vol": vol})
    t = pd.DataFrame(rows)
    pd.set_option("display.width", 260)
    pd.set_option("display.max_colwidth", 100)
    print(t.round(2).to_string(index=False))
    t.to_csv(rr.rs.DATA / "trust_sleeves.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
