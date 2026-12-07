"""Test a Switzerland sleeve (Amundi CSWG, MSCI Switzerland) and SBUY (Invesco Global Buyback
Achievers) against the live desk sleeves, then in the cheapest-of-N rotation.

Part 1: sleeve stats on justETF GBP total return from 2012-09 or first price.
Part 2: long-run context on Ken French country market returns (USD, 1975 on). Index portfolios,
        not funds. Used only to see Swiss behaviour in crash months before 2010.
Part 3: rotation sets with real_rotation.sim, DCA to Nov 2026.

Usage: python3 research/swiss_sleeve.py <daily.parquet with DFSVX, DISVX, GBP=X> <Ken French dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import health_trusts as ht  # noqa: E402
import real_rotation as rr  # noqa: E402
from fetch_data import _to_weekly_iso  # noqa: E402

rr.CHAIN.update({"SWISS": ["CSWG"], "SBUY": ["SBUY"]})
END = "2026-11-30"


def kf_block(path: Path, col: int) -> pd.Series:
    rec, started = [], False
    for line in path.read_text().splitlines():
        p = line.replace(",", " ").split()
        if p and len(p[0]) == 6 and p[0].isdigit():
            started = True
            rec.append((pd.Timestamp(p[0] + "01") + pd.offsets.MonthEnd(0), float(p[col]) / 100))
        elif started:
            break
    return pd.Series(dict(rec))


def stats(M: pd.DataFrame, core: pd.Series, cols: list[str]) -> pd.DataFrame:
    bad = core < core.quantile(0.1)
    rows = []
    for k in cols:
        m = M[k].dropna()
        nav = (1 + m).cumprod()
        c = core.reindex(m.index)
        y = lambda yr: round(((1 + m.loc[yr]).prod() - 1) * 100, 1) if len(m.loc[yr]) == 12 else None  # noqa: E731
        rows.append({"sleeve": k, "from": f"{m.index[0]:%Y-%m}",
                     "ret %/yr": round((nav.iloc[-1] ** (12 / len(m)) - 1) * 100, 1),
                     "vol": round(m.std() * 12 ** .5 * 100, 1),
                     "maxDD": round((nav / nav.cummax() - 1).min() * 100, 1),
                     "corr core": round(m.corr(c), 2),
                     "crash pp/mo": round((m - c)[bad.reindex(m.index, fill_value=False)].mean() * 100, 1),
                     "2018": y("2018"), "2020": y("2020"), "2022": y("2022")})
    return pd.DataFrame(rows)


def main(daily_path: Path, kf_dir: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
    wk = lambda s: _to_weekly_iso(pd.DataFrame({"close": s, "volume": 0.0}))["close"].reindex(W.index, method="ffill")  # noqa: E731
    for tk in ["TMPL", "ATT"]:
        W[tk] = wk(ht.trust_tr(tk))
    print("weekly from", {k: f"{W[k].first_valid_index():%Y-%m}" for k in ["SWISS", "SBUY", "XWHS", "TMPL", "ATT"]})

    cols = ["SWISS", "SBUY", "XWHS", "TMPL", "ATT", "UK", "JP", "US"]
    M = W[cols]["2012-09":END].resample("ME").last().pct_change()
    core = 0.65 * M.US + 0.175 * M.UK + 0.175 * M.JP
    print("\nPart 1. justETF GBP TR from 2012-09 or first price (core = 65% US, 17.5% UK, 17.5% JP)")
    print(stats(M, core, cols).to_string(index=False))
    print("monthly corr SWISS with XWHS", round(M.SWISS.corr(M.XWHS), 2), " SBUY with US", round(M.SBUY.corr(M.US), 2))

    ff = kf_block(kf_dir / "F-F_Research_Data_Factors.csv", 1) + kf_block(kf_dir / "F-F_Research_Data_Factors.csv", 4)
    K = pd.DataFrame({"SWISS": kf_block(kf_dir / "Swtzrlnd.Dat", 1), "UK": kf_block(kf_dir / "UK.Dat", 1),
                      "JP": kf_block(kf_dir / "Japan.Dat", 1), "US": ff}).dropna()
    kc = 0.65 * K.US + 0.175 * K.UK + 0.175 * K.JP
    print(f"\nPart 2. Ken French country markets, USD, {K.index[0]:%Y-%m} to {K.index[-1]:%Y-%m}")
    print(stats(K, kc, ["SWISS", "UK", "JP", "US"]).drop(columns=["2018", "2020", "2022"]).to_string(index=False))
    for a, b in [("1987-09", "1987-11"), ("2000-04", "2002-09"), ("2007-11", "2009-02"), ("2011-05", "2011-09"),
                 ("2020-01", "2020-03"), ("2022-01", "2022-09")]:
        s = (1 + K.loc[a:b]).prod() - 1
        print(f"  {a} to {b}: Swiss {s.SWISS*100:+.0f}%, core {((1 + kc.loc[a:b]).prod() - 1)*100:+.0f}%")

    print("\nPart 3. rotation, DCA to Nov 2026: IRR / worst fall / end mix %")
    sets = {"now: US UK JP TMPL ATT XWHS": ["US", "UK", "JP", "TMPL", "ATT", "XWHS"],
            "US UK JP": ["US", "UK", "JP"],
            "US UK JP SWISS": ["US", "UK", "JP", "SWISS"],
            "US UK JP SWISS SBUY": ["US", "UK", "JP", "SWISS", "SBUY"],
            "US UK JP SWISS TMPL": ["US", "UK", "JP", "SWISS", "TMPL"],
            "US UK JP SWISS XWHS": ["US", "UK", "JP", "SWISS", "XWHS"],
            "US UK JP XWHS": ["US", "UK", "JP", "XWHS"]}
    out = []
    for st in ["2013-01-01", "2016-01-01", "2019-01-01", "2021-01-01"]:
        for lab, sl in sets.items():
            irr, dd, vol, mix, _ = rr.sim(W, sl, st)
            out.append({"start": st[:4], "set": lab, "IRR": round(irr, 2), "maxDD": round(dd, 1), "vol": round(vol, 1),
                        "mix": " ".join(f"{k}{v}" for k, v in mix.items())})
        for lab, k in [("S&P 500 DCA", "US"), ("world SWDA DCA", "SWDA")]:
            irr, dd, vol, _, _ = rr.sim(W, [k], st, rule="equal")
            out.append({"start": st[:4], "set": lab, "IRR": round(irr, 2), "maxDD": round(dd, 1), "vol": round(vol, 1)})
    t = pd.DataFrame(out)
    pd.set_option("display.width", 250)
    print(t.to_string(index=False))
    t.to_csv(HERE / "data" / "swiss_sleeve.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
