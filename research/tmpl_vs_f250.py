"""Test whether Temple Bar (TMPL) beat the FTSE 250 and the FTSE 100, by manager era.

TMPL: share price total return from research/health_trusts.trust_tr (Yahoo close plus dividends,
2009-2010 split window fixed). FTSE 250: research/data/ftse250_tr_monthly.csv (real S250 TR from
2009-04, ^FTMC price regression before that). FTSE 100: ISF then CUKX from justETF (from 2000).
Redwheel (Ian Lance, Nick Purves) took over on 2 Nov 2020.

Statistics on monthly returns: mean excess return, simple and Newey-West (12 lags) t-stats,
alpha and beta from an OLS of TMPL on the index, tracking error, share of months and of rolling
36-month windows where TMPL led.

Usage: python3 research/tmpl_vs_f250.py <daily.parquet with DFSVX, DISVX, GBP=X>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import health_trusts as ht  # noqa: E402
import real_rotation as rr  # noqa: E402

LAGS = 12


def monthly(s: pd.Series) -> pd.Series:
    return s.resample("ME").last().pct_change()


def test(tm: pd.Series, ix: pd.Series) -> dict:
    d = pd.concat([tm, ix], axis=1, keys=["t", "i"]).dropna()
    ex = d.t - d.i
    n = len(ex)
    yrs = n / 12
    ols = sm.OLS(ex, np.ones(n)).fit(cov_type="HAC", cov_kwds={"maxlags": LAGS})
    reg = sm.OLS(d.t, sm.add_constant(d.i)).fit(cov_type="HAC", cov_kwds={"maxlags": LAGS})
    roll = ((1 + d.t).rolling(36).apply(np.prod) - (1 + d.i).rolling(36).apply(np.prod)).dropna()
    t_simple = ex.mean() / ex.std() * n ** .5
    return {"months": n,
            "TMPL %/yr": round(((1 + d.t).prod() ** (1 / yrs) - 1) * 100, 1),
            "index %/yr": round(((1 + d.i).prod() ** (1 / yrs) - 1) * 100, 1),
            "excess %/yr": round(ex.mean() * 1200, 1),
            "t": round(t_simple, 2),
            "t NW": round(ols.tvalues.iloc[0], 2),
            "p one-sided": round(1 - stats.norm.cdf(ols.tvalues.iloc[0]), 3),
            "beta": round(reg.params.iloc[1], 2),
            "alpha %/yr": round(reg.params.iloc[0] * 1200, 1),
            "alpha t NW": round(reg.tvalues.iloc[0], 2),
            "TE %": round(ex.std() * 12 ** .5 * 100, 1),
            "months ahead %": round((ex > 0).mean() * 100),
            "3y windows ahead %": round((roll > 0).mean() * 100) if len(roll) else None}


def main(daily_path: Path):
    tm = monthly(ht.trust_tr("TMPL"))
    f250 = pd.read_csv(HERE / "data" / "ftse250_tr_monthly.csv", index_col=0, parse_dates=True).iloc[:, 0]
    f250 = f250.resample("ME").last().pct_change()
    W = rr.series(daily_path)
    f100 = W["UK"].resample("ME").last().pct_change()
    end = "2026-11-30"
    eras = [("1986-01", end, "1986 to 2026, all"), ("1986-01", "2004-03", "1986 to Mar 2004"),
            ("2004-04", "2020-10", "Apr 2004 to Oct 2020"), ("1986-01", "2020-10", "before Redwheel"),
            ("2009-04", end, "2009 to 2026 (real F250 TR)"), ("2016-12", end, "last 10y"),
            ("2021-12", end, "last 5y"), ("2020-11", end, "Redwheel, Nov 2020 on"),
            ("2016-01", "2020-10", "2016 to Oct 2020")]
    for name, ix in [("FTSE 250", f250), ("FTSE 100", f100)]:
        rows = []
        for a, b, lab in eras:
            if ix[a:b].dropna().empty or ix.dropna().index[0] > pd.Timestamp(a) + pd.offsets.MonthEnd(3):
                continue
            rows.append({"period": lab} | test(tm[a:b], ix[a:b]))
        print(f"\nTMPL against {name}")
        print(pd.DataFrame(rows).to_string(index=False))
    y = pd.concat([tm, f250, f100], axis=1, keys=["TMPL", "F250", "F100"])["1999":end]
    y = ((1 + y).resample("YE").prod() - 1).mul(100).round(1)
    y["TMPL-F250"] = y.TMPL - y.F250
    print("\ncalendar year %")
    print(y.to_string())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
