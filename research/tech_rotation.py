"""Test a tech, semiconductor or cyber sleeve in the SD Desk cheapest-of-N rotation.

Uses the rule, data and chaining in real_rotation.py. Each candidate joins the five live
sleeves (US, UK, JP, AVSG, F250) as a sixth sleeve, uncapped and capped at 15% of the pot.

Candidate histories (justETF GBP total return):
  NDX    Nasdaq 100, Amundi NASL (history from 2002). Buy EQQQ or CNDX.
  USTECH S&P US Technology Select Sector, Invesco XLKQ (from 2010).
  WTECH  MSCI World IT, SPDR TECW (from 2010). Developed markets only, so no TSMC.
  SEMI   MSCI ACWI Semiconductors, Amundi SEMG (from 2007). Holds TSMC.
  CYBER  ISE Cyber Security, L&G ISPY (from 2015).

Usage: python3 research/tech_rotation.py <daily.parquet with DFSVX, DISVX, GBP=X>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import real_rotation as rr  # noqa: E402

TECH = {"NDX": ["NASL"], "USTECH": ["XLKQ"], "WTECH": ["TECW"], "SEMI": ["SEMG"], "CYBER": ["ISPY"]}
rr.CHAIN.update(TECH)
LIVE = ["US", "UK", "JP", "AVSG", "F250"]


def main(daily_path: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]  # flat cash before IGLS history (2009-04)
    print("weekly data", {k: str(W[k].first_valid_index().date()) for k in W})
    rows = []
    for start in ["2005-01-01", "2009-01-01", "2013-01-01", "2016-01-01", "2019-01-01"]:
        sets = {"now: US UK JP AVSG F250": (LIVE, None)}
        for k in TECH:
            if (k == "CYBER" and start < "2016") or (k in ("USTECH", "WTECH") and start < "2013"):
                continue
            sets[f"+ {k}"] = (LIVE + [k], None)
            sets[f"+ {k}, capped 15%"] = (LIVE + [k], {k: 0.15})
        for lab, (sl, cp) in sets.items():
            irr, dd, vol, mix, pk = rr.sim(W, sl, start, cap=cp)
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol,
                         "end mix %": mix, "picks %": pk})
        for lab, k in [("S&P 500 DCA", "US"), ("world SWDA DCA", "SWDA"), ("Nasdaq 100 DCA", "NDX")]:
            irr, dd, vol, _, _ = rr.sim(W, [k], start, rule="equal")
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol})
    t = pd.DataFrame(rows)
    pd.set_option("display.width", 260)
    pd.set_option("display.max_colwidth", 110)
    print(t.round(2).to_string(index=False))
    t.to_csv(rr.rs.DATA / "tech_rotation.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
