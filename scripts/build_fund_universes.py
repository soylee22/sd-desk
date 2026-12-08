"""Build the fund universes for the Global Radar scanner.

Writes two files that fetch_global.py reads:

- universes/t212_etfs.json: every ETF, ETC and ETN that Trading 212 lists, one line per ISIN.
  Source: the T212 public API instrument list (metadata/instruments). It needs T212_KEY_ID
  and T212_SECRET, but the list itself is the public catalogue and holds no account data.
- universes/uk_investment_trusts.json: every AIC member investment company except VCTs.
  Source: the data table embedded in the AIC "find and compare" page.

For each ETF ISIN the script picks one listing in this order: London in GBP or GBX, London in
USD, London in another currency, Xetra, Amsterdam, Paris, Milan, SIX, then the US line.

If a source fails, the script keeps the committed file and exits 0.

Usage: python3 scripts/build_fund_universes.py [--etfs] [--trusts]   (no flag builds both)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
UNIVERSES = ROOT / "universes"
sys.path.insert(0, str(ROOT))

AIC_URL = "https://www.theaic.co.uk/aic/find-compare-investment-companies"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

# T212 venue letter -> (Yahoo suffix, preference rank). A missing letter is decided by currency.
VENUES = {"l": (".L", 0), "d": (".DE", 3), "a": (".AS", 4), "p": (".PA", 5), "m": (".MI", 6), "s": (".SW", 7)}
TICKER_RE = re.compile(r"^(.*?)([a-z])?(\d)?_(US_)?EQ$")

# One "type" scheme for ETFs and trusts. ETFs are typed from the fund name, first match wins.
# Anything that matches no rule is a broad market fund (world, region or country index).
TYPE_RULES = [
    ("Leveraged / inverse", r"(^|[\s(-])-?\d+(\.\d+)?x\b|leveraged|inverse|short daily|daily short"),
    ("Crypto", r"bitcoin|ethereum|\bcrypto|solana|\bxrp\b|cardano|polkadot|litecoin|avalanche|chainlink|\bbtc\b|\beth\b|digital asset"),
    ("Cash / money market", r"money market|overnight|\bsonia\b|\bestr\b|\bsofr\b|\beonia\b|t-bill|treasury bill|0-3 ?m|0-1 ?y|ultrashort|ultra short|\bcash\b"),
    ("Bonds and debt", r"\bbond|\bgov\b|govies|\bgbi\b|sukuk|treasur|\bgilt|govt|government|sovereign|corporate|\bcorp\b|aggregate|high yield|\btips\b|inflation[- ]linked|floating rate|\bfrn\b|\bcredit\b|fixed income|duration|target maturity|\bloan|\bclo\b|\bmbs\b|securiti[sz]ed"),
    ("Sector", r"miners|mining|oil (&|and) gas|exploration|\benergy\b(?! enhanced)"),
    ("Commodity", r"\bgold\b|silver|platinum|palladium|\boil\b|brent|\bwti\b|natural gas|copper|commodit|wheat|\bcorn\b|soybean|sugar|coffee|cocoa|nickel|aluminium|aluminum|\bzinc\b|precious metal|industrial metal|agricultur|livestock|physical carbon|carbon (credit|emission|eua)"),
    ("Property", r"real estate|\breit|property|nareit|epra"),
    ("Infrastructure", r"infrastructure"),
    ("Multi-asset", r"multi[- ]asset|lifestrategy|allocation|portfolio|balanced|\d\d/\d\d|conservative|moderate|aggressive"),
    ("Technology", r"technology|\btech\b|semiconductor|software|cloud|internet|cyber|artificial intelligence|\bai\b|digital|data cent|big data|5g|fintech|e-commerce|ecommerce|metaverse|blockchain|quantum"),
    ("Sector", r"health|biotech|pharma|medical|genomic|financial|\bbanks?\b|insurance|utilit|industrial|materials|consumer|staples|discretionary|telecom|communication|media|defen[cs]e|aerospace|transport|retail|food|beverage|chemical|automobile|homebuilder|construction|luxury|leisure|travel"),
    ("Thematic", r"clean|renewable|solar|wind\b|hydrogen|battery|lithium|electric vehicle|\bev\b|mobility|water|agribusiness|space|gaming|esports|cannabis|uranium|nuclear|robot|automation|ageing|aging|millennial|future|innovation|disrupt|climate|transition|circular|smart city|security|pet care|sport|education|cleantech|rare earth|strategic metals"),
    ("Factor / style", r"value|small ?cap|mid ?cap|smaller|dividend|income|yield|quality|momentum|min(imum)? vol|low vol|equal weight|growth|multi[- ]?factor|factor|aristocrat|buyback|moat|size\b"),
]

# AIC sector -> the same type scheme. Unlisted sectors fall back to Broad market.
AIC_TYPES = {
    "UK Equity Income": "Factor / style", "Global Equity Income": "Factor / style",
    "Asia Pacific Equity Income": "Factor / style", "UK Smaller Companies": "Factor / style",
    "Global Smaller Companies": "Factor / style", "European Smaller Companies": "Factor / style",
    "Japanese Smaller Companies": "Factor / style", "North American Smaller Companies": "Factor / style",
    "Asia Pacific Smaller Companies": "Factor / style",
    "Technology & Technology Innovation": "Technology",
    "Healthcare & Biotechnology": "Sector", "Financials & Financial Innovation": "Sector",
    "Commodities & Natural Resources": "Sector",
    "Renewable Energy Infrastructure": "Infrastructure", "Infrastructure": "Infrastructure",
    "Infrastructure Securities": "Infrastructure", "Environmental": "Thematic",
    "Private Equity": "Private equity", "Growth Capital": "Private equity",
    "Flexible Investment": "Multi-asset", "UK Equity & Bond Income": "Multi-asset",
    "Hedge Funds": "Alternatives", "Leasing": "Alternatives", "Insurance & Reinsurance Strategies": "Alternatives",
    "Property Securities": "Property",
}


def classify(name: str) -> str:
    low = name.lower()
    for label, pattern in TYPE_RULES:
        if re.search(pattern, low):
            return label
    return "Broad market"


def classify_trust(sector: str) -> str:
    if sector in AIC_TYPES:
        return AIC_TYPES[sector]
    if sector.startswith("Property"):
        return "Property"
    if sector.startswith("Debt"):
        return "Bonds and debt"
    return "Broad market"


def write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------------------
# Trading 212 ETFs
# --------------------------------------------------------------------------------------

def listing(inst: dict[str, Any]) -> tuple[int, str, str] | None:
    """Return (rank, primary Yahoo symbol, fallback Yahoo symbol) for one T212 line."""
    m = TICKER_RE.match(inst.get("ticker", ""))
    if not m:
        return None
    root, venue, digit = m.group(1), m.group(2), m.group(3)
    ccy = inst.get("currencyCode", "")
    short = (inst.get("shortName") or root).strip()
    if venue in VENUES:
        suffix, rank = VENUES[venue]
    elif venue is None and ccy in ("GBX", "GBP"):
        suffix, rank = ".L", 0
    elif venue is None and ccy == "USD":
        suffix, rank = "", 8
    else:
        return None
    if suffix == ".L":
        rank = 0 if ccy in ("GBX", "GBP") else (1 if ccy == "USD" else 2)
    if digit:
        rank += 0.5  # secondary line of the same venue
    primary = f"{short}{suffix}"
    fallback = f"{root}{suffix}" if root != short else ""
    return rank, primary, fallback


def build_etfs() -> list[dict[str, Any]] | None:
    import server

    try:
        inst = server._t212_get("metadata/instruments")
    except Exception as exc:
        print(f"  T212 instrument list failed ({type(exc).__name__}); keeping committed ETF list")
        return None
    by_isin: dict[str, list[tuple[float, str, str, dict[str, Any]]]] = defaultdict(list)
    for i in inst:
        if i.get("type") != "ETF" or not i.get("isin"):
            continue
        got = listing(i)
        if got:
            by_isin[i["isin"]].append((*got, i))
    rows = []
    for isin, cands in by_isin.items():
        rank, primary, fallback, i = sorted(cands, key=lambda c: (c[0], c[3]["ticker"]))[0]
        name = (i.get("name") or primary).strip()
        rows.append({
            "ticker": primary,
            "alt": fallback,
            "name": name,
            "kind": "ETF",
            "sector": classify(name),
            "detail": "",
            "currency": i.get("currencyCode", ""),
            "isin": isin,
            "t212": i["ticker"],
        })
    rows.sort(key=lambda r: r["ticker"])
    return rows


# --------------------------------------------------------------------------------------
# AIC investment trusts
# --------------------------------------------------------------------------------------

def _objects_with(html: str, key: str) -> list[dict[str, Any]]:
    out, seen = [], set()
    for m in re.finditer(re.escape(f'"{key}":'), html):
        a = html.rfind("{", 0, m.start())
        while a > 0 and not (html[a] == "{" and html[a - 1] in ",["):
            a = html.rfind("{", 0, a)
        if a <= 0 or a in seen:
            continue
        depth = 0
        for j in range(a, len(html)):
            c = html[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
        try:
            out.append(json.loads(html[a:j + 1]))
            seen.add(a)
        except ValueError:
            continue
    return out


def build_trusts() -> list[dict[str, Any]] | None:
    try:
        req = urllib.request.Request(AIC_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as resp:
            html = resp.read().decode("utf-8", "replace")
    except Exception as exc:
        print(f"  AIC page failed ({type(exc).__name__}); keeping committed trust list")
        return None
    recs = _objects_with(html, "EPICCode")
    rows, seen = [], set()
    for r in recs:
        epic = (r.get("EPICCode") or "").strip().upper()
        sector = (r.get("SectorName") or "").strip()
        if not epic or epic in seen or sector.startswith("VCT"):
            continue
        seen.add(epic)
        rows.append({
            "ticker": f"{epic.replace('.', '')}.L",
            "name": (r.get("Name") or epic).strip(),
            "kind": "IT",
            "sector": classify_trust(sector),
            "detail": sector,
            "currency": (r.get("TradedCCY") or "GBX").strip(),
            "isin": (r.get("ISIN") or "").strip(),
        })
    if len(rows) < 150:
        print(f"  AIC parse found only {len(rows)} trusts; keeping committed trust list")
        return None
    rows.sort(key=lambda r: r["ticker"])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--etfs", action="store_true")
    ap.add_argument("--trusts", action="store_true")
    args = ap.parse_args()
    both = not (args.etfs or args.trusts)
    if both or args.etfs:
        rows = build_etfs()
        if rows:
            write_rows(UNIVERSES / "t212_etfs.json", rows)
            print(f"  t212_etfs.json: {len(rows)} ETFs (one line per ISIN)")
    if both or args.trusts:
        rows = build_trusts()
        if rows:
            write_rows(UNIVERSES / "uk_investment_trusts.json", rows)
            print(f"  uk_investment_trusts.json: {len(rows)} trusts (VCTs excluded)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
