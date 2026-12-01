"""Classify the grid ETFs and screen out bad Yahoo series.

Each ETF gets: sleeve (eq/bd), cls (exposure class), dur (duration bucket), hedged, region.
Screen:
1. Drop the first 21 trading days (launch-day prices are often wrong).
2. Compare each fund's monthly returns with the median of its class (same hedge status).
   Drop a fund if its annual return gap is above 0.6pp, or its monthly tracking error is above 1.5pp a month.
   A Dist series without dividends shows up here as a steady lag.

Usage: python3 research/etf_grid_classes.py <dir>   (writes monthly_gbp.csv and classes.csv)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# (pattern on the Yahoo/T212 name, class, region, duration bucket). The first match wins.
BOND_RULES = [
    (r"ultrashort|0-3 months|0-1 year|floating", "cash-like", "mixed", "cash"),
    (r"index-linked gilt|uk government inflation", "UK linkers", "UK", "long"),
    (r"15\+ year gilt|gilt 15\+", "UK gilts 15y+", "UK", "long"),
    (r"gilts? 0-5|gilt 1-5|1-5 year gilt|government bond 0-5|gilt 1-5 yr", "UK gilts 0-5y", "UK", "short"),
    (r"gilts? 1-10", "UK gilts 1-10y", "UK", "mid"),
    (r"uk gilt|uk government bond|core uk gilts|u\.k\. gilt|invesco uk gilts", "UK gilts all", "UK", "long"),
    (r"£ corp bond 0-5|0-5 year sterling", "GBP corp 0-5y", "UK", "short"),
    (r"£ corp|sterling corp|gbp corp", "GBP corp all", "UK", "mid"),
    (r"€ inflation", "EUR linkers", "EUR", "mid"),
    (r"€ govt bond 1-3", "EUR govt 1-3y", "EUR", "short"),
    (r"€ govt bond 3-5|€ govt bond 3-7", "EUR govt 3-7y", "EUR", "short"),
    (r"€ govt bond 5-7", "EUR govt 5-7y", "EUR", "mid"),
    (r"€ govt bond 7-10|euro government bond 7-10", "EUR govt 7-10y", "EUR", "mid"),
    (r"€ govt bond 15-30", "EUR govt 15-30y", "EUR", "long"),
    (r"germany govt", "Germany govt", "EUR", "mid"),
    (r"france govt|italy govt|spain govt", "Euro country govt", "EUR", "mid"),
    (r"core € govt|eurozone government|€ govt bond climate", "EUR govt all", "EUR", "mid"),
    (r"€ corp bond 0-3|€ corp bond 1-5", "EUR corp short", "EUR", "short"),
    (r"€ corp|eur corp|euro green", "EUR corp all", "EUR", "mid"),
    (r"€ aggregate", "EUR agg", "EUR", "mid"),
    (r"tips 0-5", "US TIPS 0-5y", "US", "short"),
    (r"tips 1-10", "US TIPS 1-10y", "US", "mid"),
    (r"tips", "US TIPS all", "US", "mid"),
    (r"treasury bond 1-3|treasury bd 1-3|1-3 year u\.s\. treasury", "US treasury 1-3y", "US", "short"),
    (r"treasury bond 3-7|treasury bd 3-7", "US treasury 3-7y", "US", "short"),
    (r"treasury bond 7-10", "US treasury 7-10y", "US", "mid"),
    (r"treasury bond 20\+", "US treasury 20y+", "US", "long"),
    (r"treasury bond", "US treasury all", "US", "mid"),
    (r"short duration corp|corporate 1-3|corp bond 0-3|0-3 year u\.s\. corp|corporate bond 1-5|corp.*0-2y", "USD/global corp short", "US", "short"),
    (r"\$ corp|usd corp|usd investment grade", "US corp all", "US", "mid"),
    (r"us aggregate", "US agg", "US", "mid"),
    (r"inflation linked govt|inflation-linked bond", "Global linkers", "Global", "mid"),
    (r"global corp|global investment grade", "Global corp", "Global", "mid"),
    (r"global aggregate|aggregatebond", "Global agg", "Global", "mid"),
    (r"global govt|global government|aaa-aa govt", "Global govt", "Global", "mid"),
]

EQ_RULES = [
    (r"all.?world|all country|acwi|ac world", "All-World"),
    (r"msci world|developed world", "Developed"),
]


def classify(meta: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, m in meta.iterrows():
        name = f"{m['yname']} | {m['t212']}"
        if m["grp"] == "eq":
            cls = next((c for p, c in EQ_RULES if re.search(p, name, re.I)), None)
            rows.append({"code": m["code"], "sleeve": "eq", "cls": cls, "region": "World", "dur": "-"})
        else:
            hit = next(((c, r, d) for p, c, r, d in BOND_RULES if re.search(p, name, re.I)), (None, None, None))
            rows.append({"code": m["code"], "sleeve": "bd", "cls": hit[0], "region": hit[1], "dur": hit[2]})
    out = meta.merge(pd.DataFrame(rows), on="code")
    # Funds in GBP markets are GBP already. Mark them so the hedge label does not split classes.
    out["hedged"] = out["hedged"].astype(bool) | out["region"].eq("UK") | out["yname"].str.contains("GBPH", case=False)
    return out


def main() -> None:
    d = Path(sys.argv[1])
    px = pd.read_csv(d / "prices_gbp.csv", index_col=0, parse_dates=True)
    meta = classify(pd.read_csv(d / "meta.csv"))
    unk = meta[meta["cls"].isna()]
    if len(unk):
        print("UNCLASSIFIED:\n", unk[["code", "yname"]].to_string())
    meta = meta.dropna(subset=["cls"])
    # Yahoo lists dividends for these Dist funds but its adjusted close leaves them out (checked 2026-11-30).
    no_adj = {"FWSD", "SUSS", "TIGB", "GILI", "IBTL", "TP05"}
    meta = meta[~meta["code"].isin(no_adj)]

    # Trim launch days, then month-end returns
    mon = {}
    for c in meta["code"]:
        s = px[c].dropna().iloc[21:]
        m = s.resample("ME").last()
        # Use only complete months
        m = m.loc[m.index > s.index[0] + pd.offsets.MonthEnd(0)]
        mon[c] = m.pct_change().iloc[1:]
    R = pd.DataFrame(mon)

    meta["key"] = meta["cls"] + np.where(meta["hedged"], " (GBP)", " (unhedged)")
    keep, why = [], {}
    for key, g in meta.groupby("key"):
        codes = list(g["code"])
        if len(codes) == 1:
            keep += codes
            continue
        med = R[codes].median(axis=1, skipna=True)
        for c in codes:
            j = pd.concat([R[c], med], axis=1).dropna()
            if len(j) < 12:
                why[c] = "too short vs peers"
                continue
            gap = (j.iloc[:, 0] - j.iloc[:, 1]).mean() * 12 * 100
            te = (j.iloc[:, 0] - j.iloc[:, 1]).std() * 100
            if gap < -0.6 or te > 1.5:
                why[c] = f"gap {gap:+.2f}pp/yr, TE {te:.2f}pp/m vs {key}"
            else:
                keep.append(c)
    meta["ok"] = meta["code"].isin(keep)
    meta["drop_reason"] = meta["code"].map(why)
    meta["m_start"] = [R[c].first_valid_index() for c in meta["code"]]
    print("Dropped:")
    print(meta.loc[~meta.ok, ["code", "key", "drop_reason"]].to_string(index=False))
    print("\nKept by class:")
    k = meta[meta.ok].groupby("key").agg(n=("code", "size"), codes=("code", lambda x: " ".join(x)), first=("m_start", "min"))
    print(k.to_string())
    R.to_csv(d / "monthly_gbp.csv")
    meta.to_csv(d / "classes.csv", index=False)


if __name__ == "__main__":
    main()
