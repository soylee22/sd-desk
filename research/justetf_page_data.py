"""Build research/justetf_page/data.json from research/data/justetf_equity.csv.

Run research/justetf_cheap.py and research/justetf_index.py first. Usage: python3 research/justetf_page_data.py
justETF tags some factor funds under one strategy only (AVSG is "Small cap", not
"Value"). This script adds a strategy tag when the fund name states the factor.
"""
import json
import re
from datetime import date
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
REP = {"Full replication": "Physical", "Optimized<br />sampling": "Sampled", "Sampling": "Sampled",
       "Swap based<br />Unfunded": "Swap", "Swap based": "Swap", "Physical & Synthetic": "Mixed"}
NAME_TAGS = [
    (r"\bValue\b", "Value"),
    (r"Small[ -]?Cap|Russell 2000|SmallCap", "Small cap"),
    (r"Mid[ -]?Cap|\b250\b|S&P 400", "Mid cap"),
    (r"Momentum", "Momentum"),
    (r"Quality", "Fundamental/quality"),
    (r"Min(imum)? Vol|Low Vol", "Low volatility"),
    (r"Dividend|Yield|Income", "Dividend"),
    (r"Equal Weight", "Equal weight"),
    (r"\bESG\b|\bSRI\b|Screened|Paris|\bCTB\b|\bPAB\b|Climate|Sustainable|Responsible", "ESG"),
]


def split(x):
    return [] if pd.isna(x) or x == "" else str(x).split("|")


def val(x):
    if pd.isna(x):
        return None
    return round(float(x), 2) if isinstance(x, float) else x


def main():
    d = pd.read_csv(HERE / "data" / "justetf_equity.csv")
    ix_path = HERE / "data" / "justetf_index.csv"
    ix = pd.read_csv(ix_path).set_index("isin")["index"] if ix_path.exists() else pd.Series(dtype=str)
    d["ix"] = d["isin"].map(ix)
    rows = []
    for r in d.itertuples():
        st = split(r.strategy)
        for pat, label in NAME_TAGS:
            if re.search(pat, r.name, re.I) and label not in st:
                st.append(label)
        rows.append([
            r.ticker, r.name, r.isin, val(r.ter), val(r.fund_size_gbp_m),
            None if pd.isna(r.inceptionDate) else str(r.inceptionDate)[:10],
            r.distributionPolicy[0], REP.get(r.replicationMethod, r.replicationMethod),
            r.domicileCountry, val(r.numberOfHoldings), val(r.yearReturnCUR),
            val(r.threeYearReturnCUR), val(r.fiveYearReturnCUR), r.fundCurrency,
            None if pd.isna(r.market) else r.market,
            None if pd.isna(r.region) else r.region,
            st, split(r.sector), split(r.theme), None if pd.isna(r.ix) else r.ix,
        ])
    out = {"pulled": date.today().isoformat(),
           "cols": ["t", "n", "i", "ter", "s", "d", "p", "r", "dom", "h", "y1", "y3", "y5", "cur",
                    "m", "rg", "st", "se", "th", "ix"],
           "rows": rows}
    path = HERE / "justetf_page" / "data.json"
    path.write_text(json.dumps(out, separators=(",", ":")))
    print(f"{len(rows)} funds -> {path} ({path.stat().st_size // 1024} KB)")


EM_MKTS = {"Emerging Markets", "China", "India", "South Korea", "Taiwan", "Brazil", "Saudi Arabia",
           "Mexico", "Indonesia", "Turkey", "Poland", "South Africa", "Malaysia", "Thailand",
           "Philippines", "Vietnam", "Kuwait", "Pakistan", "Latin America", "Eastern Europe", "Africa"}
EU_MKTS = {"Europe", "Germany", "France", "Italy", "Spain", "Netherlands", "Switzerland", "Sweden"}
FACTORS = {"Value", "Small cap", "Mid cap", "Momentum", "Fundamental/quality", "Low volatility",
           "Dividend", "Equal weight", "Multi-factor", "Growth"}
HELD = {"S&P 500®", "FTSE 100", "MSCI Japan IMI", "FTSE 250", "Avantis Global Small Cap Value"}
RULED_OUT = r"China|CSI |India|Nifty|Gold|Saudi|Hang Seng"


def gap_json():
    """Write justetf_page/gap.json from data/gap_scan.csv (research/gap_scan.py)."""
    path = HERE / "data" / "gap_scan.csv"
    if not path.exists():
        return
    g = pd.read_csv(path)
    g = g[g["total_gbp_m"] >= 150]
    rows = []
    for r in g.itertuples():
        strat = set(split(r.strategy)) & FACTORS
        if isinstance(r.sector, str) and r.sector:
            cat = "Sector"
        elif isinstance(r.theme, str) and r.theme:
            cat = "Theme"
        elif r.market in EM_MKTS or re.search(r"Emerging|Asia ex Japan", r.index):
            cat = "Emerging"
        elif strat:
            cat = "Factor"
        elif r.market in EU_MKTS:
            cat = "Europe"
        else:
            cat = "Developed"
        out = bool(re.search(RULED_OUT, r.index)) or r.market in {"China", "India", "Saudi Arabia"}
        rows.append([r.index, cat, r.market, r.pick, r.pick_name, val(r.pick_ter), val(r.total_gbp_m),
                     str(r.oldest)[:4], val(round(r.corr_desk, 3)), val(round(r.max_sleeve_corr, 3)),
                     val(round(r.vol, 2)), val(r.tr3), val(r.tr5), val(r.tr5_vs_desk),
                     val(round(r.add10_vol, 2)), int(out), int(r.index in HELD)])
    cols = ["ix", "cat", "m", "t", "n", "ter", "tot", "yr", "cd", "cs", "vol", "r3", "r5", "rv",
            "dv", "out", "held"]
    p = HERE / "justetf_page" / "gap.json"
    p.write_text(json.dumps({"window": "weekly GBP, Dec 2019 to Nov 2026", "cols": cols, "rows": rows},
                            separators=(",", ":")))
    print(f"{len(rows)} indexes -> {p}")


CORE_IX = {"S&P 500®", "FTSE 100", "MSCI Japan"}
OUT_MKT = {"China", "Hong Kong"}
OUT_IX = r"(?<!ex )China|CSI |Hang Seng|Russia"
FLAG_MKT = {"India", "Vietnam", "Pakistan", "Saudi Arabia", "Kuwait", "Turkey"}
EMR = {"Emerging Markets", "Asia Pacific", "Latin America", "Eastern Europe", "Africa"}


def group(r) -> str:
    """Same groups as the page's top charts (catOf in index.html)."""
    st = set(split(r.strategy))
    for pat, label in NAME_TAGS:
        if re.search(pat, r.index, re.I):
            st.add(label)
    if split(r.theme):
        return "Theme"
    if split(r.sector):
        return "Sector"
    if st & FACTORS:
        return "Factor"
    m = r.market if isinstance(r.market, str) else ""
    if m == "World":
        return "Global"
    if m in ("United States", "North America"):
        return "US"
    if m == "Europe":
        return "Europe"
    if m in EMR or re.search(r"Emerging|Asia ex Japan", r.index):
        return "Emerging and Asia"
    return "Single country" if m else "Other"


def v4(x):
    return None if pd.isna(x) else round(float(x), 4)


def real_json():
    """Write justetf_page/real.json from data/real_sleeves.csv (research/real_sleeves.py)."""
    path = HERE / "data" / "real_sleeves.csv"
    if not path.exists():
        return
    g = pd.read_csv(path).rename(columns={"from": "start"})
    rows = []
    for r in g.itertuples():
        m = r.market if isinstance(r.market, str) else ""
        out = bool(re.search(OUT_IX, r.index)) or m in OUT_MKT
        flag = m in FLAG_MKT
        rows.append([r.index, group(r), m or None, r.buy, r.buy_name, val(r.buy_ter), val(r.total_size),
                     r.hist_fund, r.start, val(r.years), val(r.ret), val(r.excess),
                     val(r.vol), v4(r.corr), v4(r.d_ret), v4(r.d_vol), v4(r.d_sharpe), v4(r.d_sh_h1),
                     v4(r.d_sh_h2), val(r.d_dd), val(r.crash), val(r.y2008),
                     val(r.y2022), int(out), int(flag), int(r.index in CORE_IX)])
    cols = ["ix", "cat", "m", "t", "n", "ter", "tot", "ht", "fr", "yrs", "ret", "ex", "vol", "cr", "dr", "dv",
            "ds", "d1", "d2", "dd", "cx", "y8", "y22", "out", "flag", "core"]
    p = HERE / "justetf_page" / "real.json"
    p.write_text(json.dumps({"cols": cols, "rows": rows}, separators=(",", ":")))
    print(f"{len(rows)} indexes -> {p}")


if __name__ == "__main__":
    main()
    gap_json()
    real_json()
