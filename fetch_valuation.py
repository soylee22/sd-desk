"""Valuation data for the SD Desk Valuation view: one valuation series per sleeve.

  US    S&P 500 forward 12m P/E   Fed FSR fig 1.4 (LSEG I/B/E/S) to the last Fed table, then the
                                  Siblis "U.S. Large Cap" forward P/E scaled to the Fed level
  UK    FTSE 100 forward P/E      Siblis month-end (2006 on)
  JP    Nikkei 225 forward P/E    Siblis month-end (2006 on)
  EM    Emerging markets trailing P/E and CAPE, Siblis month-end (1990 on). Forward P/E is the
        latest month only, because Siblis publishes no free forward history.
  F250  FTSE 250 forward P/E, bottom-up from Yahoo forward EPS (investment trusts have none and
        drop out). Logged daily from Dec 2026. A FTSE 100 figure on the same method is logged too.
  GILT  5-year gilt yield (Bank of England nominal zero coupon, 1982 on) and real yield
        (nominal minus implied inflation, 1985 on)

Siblis publishes month-end values on its free pages around the 10th of the next month.
Between updates, each P/E series carries a daily estimate: last month-end P/E x index move since
that month-end. Forward earnings move about 0.5 to 1% a month, so the estimate drifts little.

Writes public/data/valuation.json. The file holds the full history, so each run reads it,
adds what is new, and writes it back. A failed source keeps its old data and sets an error
in "status".

Usage:
  python fetch_valuation.py                 daily update
  python fetch_valuation.py --seed          build the file from research outputs (one time)
  python fetch_valuation.py --fed-csv F     load a new Fed table (month,value) for the US
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "public" / "data" / "valuation.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; sd-desk valuation job)"}
SIBLIS_COUNTRY = "https://siblisresearch.com/data/pe-ratios-by-country/"
SIBLIS_EM = "https://siblisresearch.com/data/emerging-markets-valuations/"
BOE = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes"
       "&Datefrom=01/Jan/1980&Dateto=now&SeriesCodes=IUDSNZC,IUDSIZC&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
INDEX = {"US": "^GSPC", "UK": "^FTSE", "JP": "^N225", "EM": "EEM"}
SIBLIS_ROW = {"US": "U.S. Large Cap", "UK": "FTSE 100 Index", "JP": "Nikkei 225 Index"}
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July",
                                      "August", "September", "October", "November", "December"], 1)}
NUM = r"([+-]?\d+(?:\.\d+)?)"

META = {
    "US": {"name": "S&P 500", "sleeve": "CSP1", "measure": "Forward P/E", "sense": "pe",
           "source": "Fed Financial Stability Report fig 1.4 (LSEG I/B/E/S); Siblis Research after the last Fed table"},
    "UK": {"name": "FTSE 100", "sleeve": "CUKX", "measure": "Forward P/E", "sense": "pe",
           "source": "Siblis Research, month-end"},
    "JP": {"name": "Nikkei 225", "sleeve": "SJPA", "measure": "Forward P/E", "sense": "pe",
           "source": "Siblis Research, month-end"},
    "EM": {"name": "Emerging markets", "sleeve": "SEMA", "measure": "Trailing P/E", "sense": "pe",
           "source": "Siblis Research EM index (1,000 largest EM companies), month-end"},
    "F250": {"name": "FTSE 250 ex trusts", "sleeve": "VMIG", "measure": "Forward P/E (bottom-up)", "sense": "pe",
             "source": "Yahoo forward EPS for each share, logged daily by this job"},
    "GILT": {"name": "5-year gilt", "sleeve": "IGL5", "measure": "Yield %", "sense": "yield",
             "source": "Bank of England 5-year nominal zero coupon yield; real = nominal minus implied inflation"},
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def ym_add(ym: str, k: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + k
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def text_of(html: str) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t).replace("&amp;", "&").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", t)


def through_month(t: str) -> str:
    m = re.search(r"Data through (\d+) (\w+) (\d{4})", t)
    if not m:
        raise ValueError("no 'Data through' date on the page")
    return f"{m.group(3)}-{MONTHS[m.group(2)]:02d}"


def get(url: str) -> str:
    r = requests.get(url, headers=UA, timeout=40)
    r.raise_for_status()
    return r.text


# ---------- sources ----------

def siblis_country() -> dict:
    """Month-end forward P/E for US, UK, JP and the year-ago values, from one table."""
    t = text_of(get(SIBLIS_COUNTRY))
    month = through_month(t)
    out = {"month": month}
    for k, label in SIBLIS_ROW.items():
        m = re.search(re.escape(label) + r" " + " ".join([NUM] * 6), t)
        if not m:
            raise ValueError(f"row {label!r} not found")
        v = [float(x) for x in m.groups()]
        out[k] = {"fwd": v[3], "fwd_yago": v[4], "trail": v[0]}
    return out


def siblis_em() -> dict:
    t = text_of(get(SIBLIS_EM))
    month = through_month(t)
    m = re.search(r"Emerging markets this page " + " ".join([NUM] * 4), t)
    if not m:
        raise ValueError("EM row not found")
    trail, chg, fwd, cape = (float(x) for x in m.groups())
    return {"month": month, "trail": trail, "trail_yago": round(trail - chg, 2), "fwd": fwd, "cape": cape}


def boe() -> dict:
    rows = list(csv.reader(io.StringIO(get(BOE))))
    nom, real, daily = {}, {}, []
    for r in rows[1:]:
        if len(r) < 3 or not r[1]:
            continue
        d = datetime.strptime(r[0], "%d %b %Y")
        n = float(r[1])
        rr = n - float(r[2]) if r[2] else None
        ym = d.strftime("%Y-%m")
        nom[ym] = round(n, 3)  # last day of the month wins = month-end
        if rr is not None:
            real[ym] = round(rr, 3)
        daily.append((d.strftime("%Y-%m-%d"), n, rr))
    last = daily[-1]
    return {"nominal": nom, "real": real,
            "latest": {"date": last[0], "nominal": round(last[1], 3), "real": None if last[2] is None else round(last[2], 3)}}


def index_moves(series: dict) -> dict:
    """Index close at the last stored month-end and the latest close, per P/E series."""
    import yfinance as yf

    out = {}
    for k, tk in INDEX.items():
        last_ym = max(series[k]["monthly"])
        h = yf.Ticker(tk).history(period="2y", auto_adjust=False)["Close"].dropna()
        h.index = h.index.tz_localize(None)
        base = h[h.index.strftime("%Y-%m") == last_ym]
        if base.empty:
            continue
        out[k] = {"from_month": last_ym, "base": float(base.iloc[-1]), "date": h.index[-1].strftime("%Y-%m-%d"),
                  "close": float(h.iloc[-1])}
    return out


def bottom_up(universe: str) -> dict:
    """Index forward P/E = sum of market caps / sum of forward earnings. Price and forward EPS
    are put in the same currency first: Yahoo's own forwardPE ignores reporting currency."""
    import yfinance as yf

    fx: dict[str, float] = {}

    def gbp_to(c):
        if c in (None, "GBP", "GBp"):
            return 1.0
        if c not in fx:
            fx[c] = float(yf.Ticker(f"GBP{c}=X").history(period="5d")["Close"].dropna().iloc[-1])
        return fx[c]

    names = json.loads((ROOT / "universes" / f"{universe}.json").read_text())
    cap_all = cap = earn = 0.0
    n = 0
    for r in names:
        try:
            i = yf.Ticker(r["ticker"]).info
        except Exception:
            continue
        p, e, mc = i.get("currentPrice") or i.get("regularMarketPrice"), i.get("forwardEps"), i.get("marketCap")
        if not (p and mc):
            continue
        cap_all += mc
        if not e:
            continue
        if i.get("currency") == "GBp":
            p = p / 100
        pe = p * gbp_to(i.get("financialCurrency")) / e
        if abs(pe) > 500:
            continue
        cap += mc
        earn += mc / pe
        n += 1
    if n < len(names) * 0.4 or earn <= 0:
        raise ValueError(f"{universe}: only {n} shares with forward EPS")
    return {"pe": round(cap / earn, 2), "n": n, "of": len(names), "cap_cover": round(cap / cap_all * 100, 1)}


# ---------- build ----------

def pairs(d: dict) -> list:
    return [[k, d[k]] for k in sorted(d)]


def as_dict(p: list) -> dict:
    return {k: v for k, v in p}


def load() -> dict:
    doc = json.loads(OUT.read_text())
    for s in doc["series"].values():
        for key in ("monthly", "cape", "real", "daily", "check_f100"):
            if key in s:
                s[key] = as_dict(s[key])
    doc["us_siblis_raw"] = doc.get("us_siblis_raw", {})
    return doc


def save(doc: dict) -> None:
    out = json.loads(json.dumps(doc))
    for s in out["series"].values():
        for key in ("monthly", "cape", "real", "daily", "check_f100"):
            if key in s:
                s[key] = pairs(s[key])
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")


def seed() -> dict:
    fpe = json.loads((ROOT / "research" / "forward_pe_page" / "data.json").read_text())["series"]
    doc = {"series": {}, "status": {}, "fed_through": None, "us_scale": None, "us_siblis_raw": {}}
    for k, key in [("US", "us"), ("UK", "uk"), ("JP", "jp")]:
        doc["series"][k] = {**META[k], "monthly": {d[:7]: v for d, v in fpe[key]["points"]}}
    doc["fed_through"] = max(doc["series"]["US"]["monthly"])
    em, cape = {}, {}
    with open(ROOT / "research" / "data" / "em_pe_siblis.csv") as f:
        for r in csv.DictReader(f):
            if r["trailing"]:
                em[r["month"]] = float(r["trailing"])
            if r["cape"]:
                cape[r["month"]] = float(r["cape"])
    doc["series"]["EM"] = {**META["EM"], "monthly": em, "cape": cape, "forward_latest": None}
    doc["series"]["F250"] = {**META["F250"], "daily": {}, "check_f100": {}}
    doc["series"]["GILT"] = {**META["GILT"], "monthly": {}, "real": {}}
    return doc


def apply_siblis(doc: dict, c: dict | None, e: dict | None) -> None:
    S = doc["series"]
    if c:
        mo, ya = c["month"], ym_add(c["month"], -12)
        for k in ("UK", "JP"):
            S[k]["monthly"][mo] = c[k]["fwd"]
            S[k]["monthly"][ya] = c[k]["fwd_yago"]
        doc["us_siblis_raw"][mo] = c["US"]["fwd"]
        doc["us_siblis_raw"].setdefault(ya, c["US"]["fwd_yago"])
        fed = S["US"]["monthly"]
        if ya <= doc["fed_through"] and ya in fed:
            doc["us_scale"] = {"ratio": round(fed[ya] / c["US"]["fwd_yago"], 4), "month": ya}
        if doc["us_scale"]:
            for m, raw in doc["us_siblis_raw"].items():
                if m > doc["fed_through"]:
                    fed[m] = round(raw * doc["us_scale"]["ratio"], 2)
    if e:
        mo, ya = e["month"], ym_add(e["month"], -12)
        S["EM"]["monthly"][mo] = e["trail"]
        S["EM"]["monthly"][ya] = e["trail_yago"]
        S["EM"]["cape"][mo] = e["cape"]
        S["EM"]["forward_latest"] = {"month": mo, "value": e["fwd"]}


def run(doc: dict) -> dict:
    st = doc.setdefault("status", {})
    stamp = now_iso()

    def step(name, fn):
        try:
            v = fn()
            st[name] = {"ok": True, "checked": stamp, "error": None}
            return v
        except Exception as ex:  # keep old data, report the failure
            st[name] = {"ok": False, "checked": stamp, "error": f"{type(ex).__name__}: {ex}"[:200]}
            print(f"{name} failed: {ex}", file=sys.stderr)
            return None

    c = step("siblis_country", siblis_country)
    e = step("siblis_em", siblis_em)
    apply_siblis(doc, c, e)
    if c:
        st["siblis_country"]["through"] = c["month"]
    if e:
        st["siblis_em"]["through"] = e["month"]

    b = step("boe", boe)
    if b:
        g = doc["series"]["GILT"]
        g["monthly"], g["real"], g["latest"] = b["nominal"], b["real"], b["latest"]

    mv = step("index_moves", lambda: index_moves(doc["series"]))
    for k, m in (mv or {}).items():
        s = doc["series"][k]
        pe0 = s["monthly"][m["from_month"]]
        s["est"] = {"date": m["date"], "from_month": m["from_month"], "index": INDEX[k],
                    "move_pct": round((m["close"] / m["base"] - 1) * 100, 2),
                    "value": round(pe0 * m["close"] / m["base"], 2)}

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    f250 = step("f250", lambda: bottom_up("ftse250"))
    if f250:
        s = doc["series"]["F250"]
        s["daily"][today] = f250["pe"]
        s["coverage"] = f250
    f100 = step("f100_check", lambda: bottom_up("ftse100"))
    if f100:
        doc["series"]["F250"]["check_f100"][today] = f100["pe"]
    doc["updated"] = stamp
    return doc


def load_fed(doc: dict, path: str) -> None:
    fed = doc["series"]["US"]["monthly"]
    last = doc["fed_through"]
    with open(path) as f:
        for r in csv.reader(f):
            if r and re.match(r"\d{4}-\d{2}", r[0]):
                fed[r[0][:7]] = round(float(r[1]), 2)
                last = max(last, r[0][:7])
    doc["fed_through"] = last
    print("Fed table loaded through", last)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--seed" in args:
        doc = seed()
    else:
        doc = load()
    if "--fed-csv" in args:
        load_fed(doc, args[args.index("--fed-csv") + 1])
    doc = run(doc)
    save(doc)
    S = doc["series"]
    print("updated", doc["updated"], "us_scale", doc.get("us_scale"))
    for k in ("US", "UK", "JP", "EM"):
        last = max(S[k]["monthly"])
        print(f"  {k}: {last} {S[k]['monthly'][last]}  est {S[k].get('est')}")
    print("  F250:", S["F250"].get("coverage"), "F100 check", list(S["F250"]["check_f100"].items())[-1:])
    print("  GILT:", S["GILT"].get("latest"))
    bad = [k for k, v in doc["status"].items() if not v["ok"]]
    print("status:", "all ok" if not bad else f"FAILED {bad}")
