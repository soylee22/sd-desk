"""Test a four-sleeve desk (US, UK, JP, XWHS) against the live five (US, UK, JP, AVSG, F250).

Uses the rule, data and chaining in real_rotation.py. Flat cash stands in for IGLS before
its history starts (2009-04). Writes research/data/four_sleeve_test.csv.

Usage: python3 research/four_sleeve_test.py <daily.parquet with DFSVX, DISVX, GBP=X>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import real_rotation as rr  # noqa: E402

SETS = {
    "live 5: US UK JP AVSG F250": ["US", "UK", "JP", "AVSG", "F250"],
    "proposed: US UK JP XWHS": ["US", "UK", "JP", "XWHS"],
    "US UK JP AVSG XWHS": ["US", "UK", "JP", "AVSG", "XWHS"],
    "US UK JP F250 XWHS": ["US", "UK", "JP", "F250", "XWHS"],
    "all 6: + XWHS": ["US", "UK", "JP", "AVSG", "F250", "XWHS"],
    "core 3: US UK JP": ["US", "UK", "JP"],
}


def main(daily_path: Path):
    W = rr.series(daily_path)
    g0 = W["IGLS"].first_valid_index()
    W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
    rows = []
    for start in ["2009-01-01", "2013-01-01", "2016-01-01", "2019-01-01"]:
        for lab, sl in SETS.items():
            irr, dd, vol, mix, pk = rr.sim(W, sl, start)
            eirr, edd, _, _, _ = rr.sim(W, sl, start, rule="equal")
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol,
                         "equal IRR": eirr, "equal DD": edd, "end mix %": mix})
        for lab, k in [("S&P 500 DCA", "US"), ("world SWDA DCA", "SWDA")]:
            irr, dd, vol, _, _ = rr.sim(W, [k], start, rule="equal")
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol})
    t = pd.DataFrame(rows)
    pd.set_option("display.width", 260)
    pd.set_option("display.max_colwidth", 90)
    print(t.round(2).to_string(index=False))
    t.to_csv(rr.rs.DATA / "four_sleeve_test.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
