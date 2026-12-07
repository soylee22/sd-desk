#!/usr/bin/env python3
"""FTSE 250 momentum ranking.

Reads the constituent table from the Wikipedia FTSE 250 page, downloads
adjusted daily closes from Yahoo Finance, and ranks each name on a
composite of three momentum measures:

- r12_1: total return from 12 months ago to 1 month ago (skips the last month).
- r6_1: total return from 6 months ago to 1 month ago.
- r3: total return over the last 3 months.

The composite score is the mean of the cross-sectional z-scores of the three
measures, each clipped to +/-3. The script also reports 12-1 return divided by
annualised volatility, and whether the price sits above its 200-day average.

Investment trusts (AIC members, from universes/uk_investment_trusts.json)
rank in a separate table, because their returns follow their portfolios.

Outputs:
- universes/ftse250.json
- research/data/ftse250_momentum.csv

Usage: python3 research/ftse250_momentum.py [--html PATH]
"""
from __future__ import annotations

import argparse
import io
import json
import urllib.request
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
UNIVERSE_JSON = ROOT / "universes" / "ftse250.json"
OUT_CSV = ROOT / "research" / "data" / "ftse250_momentum.csv"
WIKI_URL = "https://en.wikipedia.org/wiki/FTSE_250_Index"

TRUSTS_JSON = ROOT / "universes" / "uk_investment_trusts.json"
D1M, D3M, D6M, D12M = 21, 63, 126, 252


def load_universe(html_path: str | None) -> pd.DataFrame:
    if html_path:
        html = Path(html_path).read_text()
    else:
        req = urllib.request.Request(WIKI_URL, headers={"User-Agent": "Mozilla/5.0 research-script"})
        html = urllib.request.urlopen(req, timeout=30).read().decode()
    tables = pd.read_html(io.StringIO(html))
    table = next(t for t in tables if "Ticker" in t.columns and len(t) > 200)
    table.columns = ["name", "code", "sector"]
    table["code"] = table["code"].astype(str).str.strip().str.rstrip(".")
    table["ticker"] = table["code"].str.replace(".", "-", regex=False) + ".L"
    # Wikipedia sector labels mis-tag trusts, so use AIC membership instead.
    aic = {t["ticker"] for t in json.loads(TRUSTS_JSON.read_text())}
    table["is_trust"] = table["ticker"].isin(aic)
    return table


def fetch_prices(tickers: list[str]) -> pd.DataFrame:
    data = yf.download(
        tickers, period="2y", interval="1d", auto_adjust=True,
        repair=True, progress=False, threads=True, group_by="column",
    )
    closes = data["Close"] if isinstance(data.columns, pd.MultiIndex) else data[["Close"]]
    return closes.dropna(how="all").ffill(limit=5)


def window_return(s: pd.Series, start: int, end: int) -> float:
    if len(s) <= start:
        return np.nan
    a, b = s.iloc[-1 - start], s.iloc[-1 - end]
    return b / a - 1 if a > 0 else np.nan


def score(closes: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, u in universe.iterrows():
        s = closes.get(u.ticker)
        s = s.dropna() if s is not None else pd.Series(dtype=float)
        daily = s.pct_change().dropna().iloc[-D12M:]
        rows.append({
            "ticker": u.ticker, "name": u["name"], "sector": u.sector, "is_trust": u.is_trust,
            "obs": len(s),
            "last": s.iloc[-1] if len(s) else np.nan,
            "r12_1": window_return(s, D12M, D1M),
            "r6_1": window_return(s, D6M, D1M),
            "r3": window_return(s, D3M, 0),
            "r1": window_return(s, D1M, 0),
            "vol": daily.std() * np.sqrt(252) if len(daily) > 60 else np.nan,
            "above_200d": bool(s.iloc[-1] > s.iloc[-200:].mean()) if len(s) >= 200 else None,
        })
    df = pd.DataFrame(rows)
    df["risk_adj_12_1"] = df["r12_1"] / df["vol"]
    df["full_history"] = df["obs"] > D12M

    out = []
    for trust, grp in df.groupby("is_trust"):
        grp = grp.copy()
        ok = grp["full_history"] & grp[["r12_1", "r6_1", "r3"]].notna().all(axis=1)
        z = pd.DataFrame(index=grp.index)
        for col in ["r12_1", "r6_1", "r3"]:
            x = grp.loc[ok, col]
            z[col] = ((x - x.mean()) / x.std()).clip(-3, 3)
        grp["score"] = z.mean(axis=1)
        grp["rank"] = grp["score"].rank(ascending=False, method="min")
        out.append(grp)
    return pd.concat(out).sort_values(["is_trust", "rank"], na_position="last")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", help="local copy of the Wikipedia page")
    args = ap.parse_args()

    universe = load_universe(args.html)
    UNIVERSE_JSON.write_text(json.dumps(
        universe[["ticker", "name", "sector"]].to_dict("records"), indent=1))

    closes = fetch_prices(universe["ticker"].tolist())
    ranked = score(closes, universe)
    ranked.insert(0, "as_of", closes.index[-1].date().isoformat())
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    ranked.to_csv(OUT_CSV, index=False, float_format="%.4f")

    missing = ranked.loc[ranked["obs"] == 0, "ticker"].tolist()
    short = ranked.loc[(ranked["obs"] > 0) & ~ranked["full_history"], "ticker"].tolist()
    print(f"as of {closes.index[-1].date()}  run {date.today()}")
    print(f"{len(universe)} names, {len(missing)} with no data: {missing}")
    print(f"{len(short)} with under 12 months of history: {short}")
    print(f"wrote {OUT_CSV}")


if __name__ == "__main__":
    main()
