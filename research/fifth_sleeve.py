"""Test candidates for a fifth desk sleeve next to CSP1, CUKX, SJPA and CSWG.

Candidates and history chains (justETF GBP total return, older fund on the same or a close index first):
  EU50   Euro Stoxx 50: iShares EUE (2000), then HSBC H50A (0.05%, 2022)
  EM     MSCI Emerging Markets: iShares IEEM (2005), then Invesco MXFP (0.09%). Also the proxy for
         Amundi PRAN (Solactive GBS EM, 0.10%, 2021). Both hold China.
  PACXJ  Pacific ex Japan: iShares CPJ1 (MSCI, 2010), then L&G LGAG (Solactive, 0.10%, 2018)
  DAPXJ  FTSE Developed Asia Pacific ex Japan (Korea and Australia): Vanguard VAPX (2013), then VDPG (0.15%)
  ASXCN  FTSE Asia ex Japan ex China (Taiwan, Korea, India): Franklin FRQX (0.14%, 2018 only)
  LATAM  MSCI EM Latin America 10/40: iShares LTAM (0.20%, 2007)
  NORDIC MSCI Nordic Countries: Amundi CN1 (2008), then Xtrackers XDN0 (0.30%, LSE GBX line)
  CAN    MSCI Canada: iShares CSCA (2010), for reference
  F250   FTSE 250 chain from real_rotation, for reference

Usage: python3 research/fifth_sleeve.py <daily.parquet with DFSVX, DISVX, GBP=X>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import real_rotation as rr  # noqa: E402
from swiss_sleeve import stats  # noqa: E402

CAND = {"EU50": ["EUE", "H50A"], "EM": ["IEEM", "MXFP"], "PACXJ": ["CPJ1", "LGAG"], "DAPXJ": ["VAPX", "VDPG"],
        "ASXCN": ["FRQX"], "LATAM": ["LTAM"], "NORDIC": ["CN1", "XDN0"], "CAN": ["CSCA"]}
rr.CHAIN.update({"SWISS": ["CSWG"]} | CAND)
END = "2026-11-30"


def main(daily_path: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
    print("weekly from", {k: f"{W[k].first_valid_index():%Y-%m}" for k in list(CAND) + ["SWISS", "F250"]})

    cols = list(CAND) + ["F250", "SWISS", "UK", "JP", "US"]
    M = W[cols]["2012-09":END].resample("ME").last().pct_change()
    core = 0.65 * M.US + 0.175 * M.UK + 0.175 * M.JP
    four = 0.25 * (M.US + M.UK + M.JP + M.SWISS)
    print("\nGBP TR from 2012-09 or first price (core = 65% US, 17.5% UK, 17.5% JP)")
    t = stats(M, core, cols)
    t["corr 4-sleeve"] = [round(M[k].corr(four), 2) for k in cols]
    t["max corr sleeve"] = [round(max(M[k].corr(M[s]) for s in ["US", "UK", "JP", "SWISS"] if s != k), 2) for k in cols]
    print(t.to_string(index=False))

    print("\nrotation, CSP1 CUKX SJPA CSWG + candidate, DCA to Nov 2026")
    base = ["US", "UK", "JP", "SWISS"]
    out = []
    for st in ["2013-01-01", "2016-01-01", "2019-01-01", "2021-01-01"]:
        for k in [None] + list(CAND) + ["F250"]:
            sl = base + ([k] if k else [])
            irr, dd, vol, mix, _ = rr.sim(W, sl, st)
            out.append({"start": st[:4], "fifth": k or "none", "IRR": round(irr, 2), "maxDD": round(dd, 1),
                        "fifth end %": mix.get(k) if k else None})
        for lab, k in [("S&P 500 DCA", "US"), ("world SWDA DCA", "SWDA")]:
            irr, dd, vol, _, _ = rr.sim(W, [k], st, rule="equal")
            out.append({"start": st[:4], "fifth": lab, "IRR": round(irr, 2), "maxDD": round(dd, 1)})
    r = pd.DataFrame(out)
    r.to_csv(HERE / "data" / "fifth_sleeve.csv", index=False)
    pd.set_option("display.width", 250)
    print(r.pivot(index="fifth", columns="start", values=["IRR", "maxDD", "fifth end %"]).to_string())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
