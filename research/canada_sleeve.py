"""Test a Canada sleeve (MSCI Canada, iShares CSCA history) in place of VMIG next to CSP1, CUKX,
SJPA and CSWG.

Part 1: sleeve stats on justETF GBP total return from 2012-09, plus a correlation matrix.
Part 2: Ken French country market returns, USD, 1975 on (index portfolios, context only).
Part 3: rotation sets with real_rotation.sim, DCA to Nov 2026.

Usage: python3 research/canada_sleeve.py <daily.parquet with DFSVX, DISVX, GBP=X> <Ken French dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import real_rotation as rr  # noqa: E402
from swiss_sleeve import kf_block, stats  # noqa: E402

rr.CHAIN.update({"SWISS": ["CSWG"], "CAN": ["CSCA"]})
END = "2026-11-30"


def main(daily_path: Path, kf_dir: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]

    cols = ["CAN", "SWISS", "F250", "UK", "JP", "US"]
    M = W[cols]["2012-09":END].resample("ME").last().pct_change()
    core = 0.65 * M.US + 0.175 * M.UK + 0.175 * M.JP
    print("Part 1. justETF GBP TR from 2012-09 (core = 65% US, 17.5% UK, 17.5% JP)")
    print(stats(M, core, cols).to_string(index=False))
    print("\nmonthly correlation")
    print(M.corr().round(2).to_string())

    ff = kf_block(kf_dir / "F-F_Research_Data_Factors.csv", 1) + kf_block(kf_dir / "F-F_Research_Data_Factors.csv", 4)
    K = pd.DataFrame({"CAN": kf_block(kf_dir / "Canada.Dat", 1), "SWISS": kf_block(kf_dir / "Swtzrlnd.Dat", 1),
                      "UK": kf_block(kf_dir / "UK.Dat", 1), "JP": kf_block(kf_dir / "Japan.Dat", 1), "US": ff}).dropna()
    kc = 0.65 * K.US + 0.175 * K.UK + 0.175 * K.JP
    print(f"\nPart 2. Ken French country markets, USD, {K.index[0]:%Y-%m} to {K.index[-1]:%Y-%m}")
    print(stats(K, kc, list(K.columns)).drop(columns=["2018", "2020", "2022"]).to_string(index=False))
    print("corr CAN with UK", round(K.CAN.corr(K.UK), 2), " with US", round(K.CAN.corr(K.US), 2),
          " SWISS with UK", round(K.SWISS.corr(K.UK), 2))
    for a, b in [("1987-09", "1987-11"), ("2000-04", "2002-09"), ("2007-11", "2009-02"), ("2014-07", "2016-01"),
                 ("2020-01", "2020-03"), ("2022-01", "2022-09")]:
        s = (1 + K.loc[a:b]).prod() - 1
        print(f"  {a} to {b}: Canada {s.CAN*100:+.0f}%, Swiss {s.SWISS*100:+.0f}%, UK {s.UK*100:+.0f}%, "
              f"core {((1 + kc.loc[a:b]).prod() - 1)*100:+.0f}%")

    print("\nPart 3. rotation, DCA to Nov 2026: IRR / worst fall / end mix %")
    sets = {"US UK JP SWISS CAN": ["US", "UK", "JP", "SWISS", "CAN"],
            "US UK JP SWISS F250 (live)": ["US", "UK", "JP", "SWISS", "F250"],
            "US UK JP SWISS": ["US", "UK", "JP", "SWISS"],
            "US UK JP CAN": ["US", "UK", "JP", "CAN"]}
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
    t.to_csv(HERE / "data" / "canada_sleeve.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
