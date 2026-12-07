"""Pull the justETF equity screener (UK view, GBP), sorted by TER.

Writes research/data/justetf_equity.csv with one row per share class.
Usage: python3 research/justetf_cheap.py [max_rows]
"""
import re
import sys
import time
from pathlib import Path

from urllib.parse import unquote_plus, urlencode

import pandas as pd
import requests

BASE = "https://www.justetf.com/uk/search.html"
QS = "search=ETFS&assetClass=class-equity&sortOrder=asc&sortField=ter"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130 Safari/537.36")
COLS = ("|selectCheckbox,name|name,|sparkline,fundCurrency|fundCurrency,fundSize|fundSize,"
        "ter|ter,|bullet,weekReturnCUR|weekReturn,monthReturnCUR|monthReturn,"
        "threeMonthReturnCUR|threeMonthReturn,sixMonthReturnCUR|sixMonthReturn,"
        "yearReturnCUR|yearReturn,threeYearReturnCUR|threeYearReturn,"
        "fiveYearReturnCUR|fiveYearReturn,ytdReturnCUR|ytdReturn,yearReturn1CUR|yearReturn1,"
        "yearReturn2CUR|yearReturn2,yearReturn3CUR|yearReturn3,yearReturn4CUR|yearReturn4,"
        "yearVolatilityCUR|yearVolatility,threeYearVolatilityCUR|threeYearVolatility,"
        "fiveYearVolatilityCUR|fiveYearVolatility,yearReturnPerRiskCUR|yearReturnPerRisk,"
        "threeYearReturnPerRiskCUR|threeYearReturnPerRisk,"
        "fiveYearReturnPerRiskCUR|fiveYearReturnPerRisk,yearMaxDrawdownCUR|yearMaxDrawdown,"
        "threeYearMaxDrawdownCUR|threeYearMaxDrawdown,fiveYearMaxDrawdownCUR|fiveYearMaxDrawdown,"
        "maxDrawdownCUR|maxDrawdown,inceptionDate|inceptionDate,"
        "distributionPolicy|distributionPolicy,sustainable|sustainable,"
        "numberOfHoldings|numberOfHoldings,currentDividendYield|currentDividendYield,"
        "yearDividendYield|yearDividendYield,domicileCountry|domicileCountry,"
        "replicationMethod|replicationMethod,savingsPlanReady|savingsPlanReady,"
        "hasSecuritiesLending|hasSecuritiesLending,isin|isin,ticker|ticker,wkn|wkn,"
        "valorNumber|valorNumber,|addButton").split(",")

KEEP = ["isin", "ticker", "name", "ter", "fundSize", "inceptionDate", "distributionPolicy",
        "fundCurrency", "domicileCountry", "replicationMethod", "hasSecuritiesLending",
        "numberOfHoldings", "sustainable", "currentDividendYield", "ytdReturnCUR",
        "yearReturnCUR", "threeYearReturnCUR", "fiveYearReturnCUR",
        "fiveYearVolatilityCUR", "maxDrawdownCUR"]


def body(start, length, draw):
    p = {"draw": draw}
    for i, c in enumerate(COLS):
        data, name = c.split("|")
        p[f"columns[{i}][data]"] = data
        p[f"columns[{i}][name]"] = name
        p[f"columns[{i}][searchable]"] = "true"
        p[f"columns[{i}][orderable]"] = "false" if not data else "true"
        p[f"columns[{i}][search][value]"] = ""
        p[f"columns[{i}][search][regex]"] = "false"
    p.update({"order[0][column]": 5, "order[0][dir]": "asc", "start": start, "length": length,
              "search[value]": "", "search[regex]": "false", "ajaxsortOrder": "asc",
              "ajaxsortField": "ter", "lang": "en", "country": "GB", "defaultCurrency": "GBP",
              "universeType": "private",
              "etfsParams": "search=ETFS&assetClass=class-equity&query="})
    return p


def num(s):
    s = str(s).replace(",", "").replace("%", "").strip()
    return pd.to_numeric(s, errors="coerce")


# justETF screener categories: (URL parameter, value, label). Values come from the
# screener's own filter menus on 2026-12-06. Categories with zero funds are left out.
REGIONS = ["World", "Europe", "Emerging Markets", "Asia Pacific", "North America",
           "Latin America", "Eastern Europe", "Africa"]
COUNTRIES = {"US": "United States", "JP": "Japan", "CN": "China", "GB": "United Kingdom",
             "IN": "India", "AU": "Australia", "CA": "Canada", "DE": "Germany",
             "KR": "South Korea", "TW": "Taiwan", "SA": "Saudi Arabia", "BR": "Brazil",
             "CH": "Switzerland", "IT": "Italy", "FR": "France", "HK": "Hong Kong",
             "ID": "Indonesia", "MX": "Mexico", "NL": "Netherlands", "TR": "Turkey",
             "BG": "Bulgaria", "KW": "Kuwait", "MY": "Malaysia", "PK": "Pakistan",
             "PH": "Philippines", "PL": "Poland", "SG": "Singapore", "ZA": "South Africa",
             "ES": "Spain", "SE": "Sweden", "TH": "Thailand", "VN": "Vietnam"}
STRATEGIES = {"Buffer": "Buffer", "Covered Call": "Covered call", "Dividend": "Dividend",
              "Equal Weight Strategy": "Equal weight", "Fundamental": "Fundamental/quality",
              "Growth": "Growth", "Large Cap": "Large cap",
              "Minimum Variance Strategy": "Low volatility", "Mid Cap": "Mid cap",
              "Momentum Strategy": "Momentum", "Multi Factor": "Multi-factor",
              "Put Write": "Put write", "Small Cap": "Small cap",
              "Social / Environmental": "ESG", "Value": "Value"}
SECTORS = ["Agribusiness", "Automobile", "Basic Materials", "Consumer Discretionary",
           "Consumer Staples", "Energy", "Financials", "Health Care", "Industrials",
           "Infrastructure", "Insurance", "Sector Strategy", "Technology",
           "Telecommunications", "Travel_Leisure", "Utilities"]
THEMES = ["Ageing_Population", "Alternative_Investments", "Artificial_Intelligence",
          "Battery_Technology", "Biotech", "Blockchain", "Buyback", "Catholic",
          "Circular_Economy", "Clean_Energy", "Climate_Change", "Cloud_Technology",
          "Cyber_Security", "Digitalisation", "Ecommerce", "Electrification", "E_Sports",
          "Fintech", "Mobility", "Food", "Gender_Equality", "Goldminers", "Hydrogen",
          "Innovation", "IPO", "Islamic", "Luxury", "Metaverse", "Defense", "MLP", "Moat",
          "Multi_Asset", "Natural_Resources", "Photonics", "Private_Equity",
          "Quantum_Computing", "Robotics", "Semiconductors", "Space", "Uranium", "Water",
          "Wood"]


def fetch(s, extra="", max_rows=10_000):
    """Return all screener rows for the equity class plus an optional filter."""
    qs = QS + (f"&{extra}" if extra else "")
    html = s.get(f"{BASE}?{qs}", timeout=30).text
    m = re.search(r"(\d+-\d+\.\d+-container-tabsContentContainer-tabsContentRepeater-1-"
                  r"container-content-etfsTablePanel)&", html)
    if not m:
        sys.exit("Table endpoint not found in page. justETF changed its markup.")
    url = f"{BASE}?{m.group(1)}&{qs}&_wicket=1"
    params = "search=ETFS&assetClass=class-equity" + (f"&{unquote_plus(extra)}" if extra else "")
    rows, start, total = [], 0, None
    while start < max_rows:
        b = body(start, 100, start // 100 + 2)
        b["etfsParams"] = params + "&query="
        r = s.post(url, data=b, timeout=30,
                   headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{BASE}?{qs}"})
        js = r.json()
        total = js.get("recordsFiltered")
        if not js["data"]:
            break
        rows += js["data"]
        start += 100
        if total and start >= total:
            break
        time.sleep(0.5)
    return rows, total


def tag(s, param, value):
    rows, _ = fetch(s, urlencode({param: value}))
    time.sleep(0.5)
    return {r["isin"] for r in rows}


def main(max_rows=10_000):
    s = requests.Session()
    s.headers["User-Agent"] = UA
    rows, total = fetch(s, max_rows=max_rows)
    if not rows:
        sys.exit("No rows returned. The session or request format failed.")
    df = pd.DataFrame(rows)[KEEP]
    tags = {k: {} for k in ["region", "country", "strategy", "sector", "theme"]}
    for v in REGIONS:
        for i in tag(s, "region", v):
            tags["region"][i] = v
    for code, name in COUNTRIES.items():
        for i in tag(s, "country", code):
            tags["country"][i] = name
    for key, label, values in [("strategy", "equityStrategy", STRATEGIES),
                               ("sector", "sector", {v: v.replace("_", " & ") for v in SECTORS}),
                               ("theme", "theme", {v: v.replace("_", " ") for v in THEMES})]:
        for v, name in values.items():
            for i in tag(s, label, v):
                tags[key].setdefault(i, []).append(name)
        print(f"tagged {key}: {len(tags[key])} funds")
    df["region"] = df["isin"].map(tags["region"])
    df["country"] = df["isin"].map(tags["country"])
    df["market"] = df["country"].fillna(df["region"])
    for key in ["strategy", "sector", "theme"]:
        df[key] = df["isin"].map(lambda i, k=key: "|".join(tags[k].get(i, [])))
    for c in ["ter", "fundSize", "numberOfHoldings", "currentDividendYield", "ytdReturnCUR",
              "yearReturnCUR", "threeYearReturnCUR", "fiveYearReturnCUR",
              "fiveYearVolatilityCUR", "maxDrawdownCUR"]:
        df[c] = df[c].map(num)
    df["inceptionDate"] = pd.to_datetime(df["inceptionDate"], format="%d/%m/%Y", errors="coerce")
    df = df.rename(columns={"fundSize": "fund_size_gbp_m"})
    out = Path(__file__).parent / "data" / "justetf_equity.csv"
    df.to_csv(out, index=False)
    print(f"{len(df)} of {total} rows -> {out}")
    print("untagged market:", df["market"].isna().sum())


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10_000)
