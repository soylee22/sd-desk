#!/usr/bin/env python3
"""Top 20 Rotation Strategy Scanner (21-Month SMA + ATR Zones + Chande Trend Meter).

Scrapes companiesmarketcap.com for the global Top 20 investable companies by market cap
(USA, UK, Netherlands, France, Germany, Ireland, Denmark, Switzerland, Taiwan, South Korea),
computes the 21-month SMA, 21-month ATR accumulation zones, 200-week SMA, and Monthly/Weekly
Chande Trend Meter (CTM) with 6-period signal-line direction arrows, and writes
public/data/top20_sma.json for the SD Desk Top 20 view.

Recent IPOs in the Top 20 with fewer than 21 monthly bars (e.g. SPCX, ANT) are kept at
their true rank with live price and a NEW IPO (<21M) badge rather than silently dropped.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent
OUT_JSON = ROOT / "public" / "data" / "top20_sma.json"

INVESTABLE_COUNTRIES = {
    "USA", "UK", "Netherlands", "France", "Germany", "Ireland",
    "Denmark", "Switzerland", "Taiwan", "South Korea",
}
COUNTRY_ALIASES = {
    "USA": "USA", "United States": "USA",
    "UK": "UK", "United Kingdom": "UK",
    "Netherlands": "Netherlands",
    "France": "France",
    "Germany": "Germany",
    "Denmark": "Denmark",
    "Switzerland": "Switzerland",
    "Ireland": "Ireland",
    "Taiwan": "Taiwan",
    "S. Korea": "South Korea", "South Korea": "South Korea", "Korea": "South Korea",
}
COUNTRY_TICKER_SUFFIX = {
    "UK": ".L",
    "Netherlands": ".AS",
    "France": ".PA",
    "Germany": ".DE",
    "Denmark": ".CO",
    "Switzerland": ".SW",
    "South Korea": ".KS",
}
# Map primary full-history Yahoo tickers to their Trading 212 ISA ticker where different
T212_TICKER_MAP = {
    "005930.KS": "SMSN",
    "000660.KS": "SKHY",
}
MAG_7 = {"AAPL", "MSFT", "NVDA", "GOOG", "GOOGL", "AMZN", "META", "TSLA"}
SMA_LENGTH = 21
ATR_LENGTH = 21

FALLBACK_TOP_20 = [
    {"ticker": "AAPL", "name": "Apple", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "NVDA", "name": "NVIDIA", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "GOOG", "name": "Alphabet (Google)", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "MSFT", "name": "Microsoft", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "AMZN", "name": "Amazon", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "TSM", "name": "TSMC", "country": "Taiwan", "market_cap_bn": 0.0},
    {"ticker": "SPCX", "name": "SpaceX", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "TSLA", "name": "Tesla", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "META", "name": "Meta Platforms", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "AVGO", "name": "Broadcom", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "ANT", "name": "Anthropic", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "LLY", "name": "Eli Lilly", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "BRK-B", "name": "Berkshire Hathaway", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "WMT", "name": "Walmart", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "005930.KS", "name": "Samsung", "country": "South Korea", "market_cap_bn": 0.0},
    {"ticker": "JPM", "name": "JPMorgan Chase", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "MU", "name": "Micron Technology", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "V", "name": "Visa", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "AMD", "name": "AMD", "country": "USA", "market_cap_bn": 0.0},
    {"ticker": "000660.KS", "name": "SK Hynix", "country": "South Korea", "market_cap_bn": 0.0},
]


def _normalise_ticker(ticker: str, country: str) -> str:
    t = ticker.strip().upper()
    if t.startswith("BRK."):
        t = t.replace("BRK.", "BRK-")
    # TSMC trades on NYSE as TSM (already full-history USD ADR on Yahoo & T212)
    if country == "Taiwan" and t == "TSM":
        return "TSM"
    if country in COUNTRY_TICKER_SUFFIX:
        suf = COUNTRY_TICKER_SUFFIX[country]
        if not t.endswith(suf) and "." not in t:
            t = t + suf
    return t


def _load_prior() -> dict[str, Any]:
    if OUT_JSON.exists():
        try:
            return json.loads(OUT_JSON.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def fetch_top_20_universe(prior: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """Scrape companiesmarketcap.com for top 20 investable companies by market cap."""
    try:
        req = urllib.request.Request(
            "https://companiesmarketcap.com/",
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
                "Accept-Language": "en-GB,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        candidates: list[dict[str, Any]] = []
        for row in re.split(r"</tr>", html):
            name_m = re.search(r'class="company-name"[^>]*>([^<]+)<', row)
            tk_m = re.search(r'class="company-code"[^>]*>(?:<span[^>]*>[^<]*</span>)?([^<]+)<', row)
            cap_m = re.search(r'<td[^>]*class="td-right"[^>]*data-sort="(\d+)"[^>]*>\s*<span[^>]*>\$', row)
            cty_m = re.search(r'<span class="responsive-hidden">([^<]+)</span>', row)
            if name_m and tk_m and cap_m and cty_m:
                cty_raw = cty_m.group(1).strip()
                country = COUNTRY_ALIASES.get(cty_raw, cty_raw)
                if country not in INVESTABLE_COUNTRIES:
                    continue
                tk_yf = _normalise_ticker(tk_m.group(1), country)
                candidates.append({
                    "ticker": tk_yf,
                    "raw_ticker": tk_m.group(1).strip(),
                    "name": name_m.group(1).strip(),
                    "country": country,
                    "market_cap_bn": round(float(cap_m.group(1)) / 1e9, 1),
                })

        seen: set[str] = set()
        deduped: list[dict[str, Any]] = []
        candidates.sort(key=lambda x: -x["market_cap_bn"])
        for c in candidates:
            if c["ticker"] in seen:
                continue
            seen.add(c["ticker"])
            deduped.append(c)

        if len(deduped) >= 20:
            top20 = deduped[:20]
            for idx, item in enumerate(top20, 1):
                item["rank"] = idx
            return top20, "companiesmarketcap.com (live)"
    except Exception as exc:
        print(f"companiesmarketcap.com scrape failed: {exc}")

    prior_rows = prior.get("rows") or []
    if len(prior_rows) >= 15:
        return [
            {
                "rank": i + 1,
                "ticker": r["ticker"],
                "name": r["name"],
                "country": r.get("country", "USA"),
                "market_cap_bn": r.get("market_cap_bn", 0.0),
            }
            for i, r in enumerate(prior_rows[:20])
        ], "cached prior universe"

    return [dict(x, rank=i + 1) for i, x in enumerate(FALLBACK_TOP_20)], "static fallback"


def calculate_ctm_series(ohlc: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Chande Trend Meter (Monthly Investor preset, exact PineScript port)."""
    closes = ohlc["Close"].astype(float)
    highs = ohlc["High"].astype(float)
    lows = ohlc["Low"].astype(float)

    if len(closes) < 54:
        empty = pd.Series(np.nan, index=ohlc.index)
        return empty, empty

    def bb_score(price_series: pd.Series, length: int) -> pd.Series:
        basis = closes.rolling(length).mean()
        dev = closes.rolling(length).std() * 2.0
        upper = basis + dev
        lower = basis - dev
        width = upper - lower
        safe_width = width.where(width > 1e-10, 1.0)
        raw = (price_series - lower) / safe_width
        return raw.where(width > 1e-10, 0.5).clip(0.0, 1.0)

    def rsi(series: pd.Series, length: int = 14) -> pd.Series:
        delta = series.diff()
        gain = delta.clip(lower=0).rolling(length).mean()
        loss = (-delta.clip(upper=0)).rolling(length).mean()
        safe_loss = loss.where(loss > 0, 1e-10)
        rs = gain / safe_loss
        return 100.0 - (100.0 / (1.0 + rs))

    bb_lengths = [12, 24, 36, 48]
    weights = [1.00, 1.15, 1.30, 1.45]
    bb_total = pd.Series(0.0, index=ohlc.index)
    for length, w in zip(bb_lengths, weights):
        bb_total = bb_total + w * (
            bb_score(highs, length) + bb_score(lows, length) + bb_score(closes, length)
        )

    rsi_score = rsi(closes, 14) / 100.0

    price_change = closes - closes.shift(48)
    stdev_48 = closes.rolling(48).std()
    safe_stdev = stdev_48.where(stdev_48 > 1e-10, 1.0)
    stdev_score = (0.5 + np.arctan((price_change / safe_stdev) / 3.0) / np.pi).clip(0.0, 1.0)

    hi = highs.shift(1).rolling(3).max()
    lo = lows.shift(1).rolling(3).min()
    ch_w = hi - lo
    safe_ch = ch_w.where(ch_w > 1e-10, 1.0)
    chn_score = ((closes - lo) / safe_ch).clip(0.0, 1.0)

    w_rsi, w_std, w_chn = 0.90, 1.20, 0.65
    weight_sum = 3.0 * sum(weights) + w_rsi + w_std + w_chn
    ctm_raw = (bb_total + rsi_score * w_rsi + stdev_score * w_std + chn_score * w_chn) / weight_sum * 100.0

    ctm = ctm_raw.ewm(span=3, adjust=False).mean()
    signal = ctm.ewm(span=6, adjust=False).mean()
    return ctm, signal


def ctm_summary(ctm: pd.Series, sig: pd.Series) -> dict[str, Any]:
    val = ctm.iloc[-1] if len(ctm) else np.nan
    sval = sig.iloc[-1] if len(sig) else np.nan
    if pd.isna(val):
        return {"value": None, "signal": None, "regime": None, "direction": None}
    v = float(val)
    sv = float(sval) if pd.notna(sval) else None
    if sv is None:
        direction = None
    elif v > sv + 0.1:
        direction = "up"
    elif v < sv - 0.1:
        direction = "down"
    else:
        direction = "flat"

    if v >= 80:
        regime = "STRONG UP"
    elif v >= 60:
        regime = "UPTREND"
    elif v >= 20:
        regime = "BASE"
    else:
        regime = "DOWNTREND"
    return {
        "value": round(v, 1),
        "signal": round(sv, 1) if sv is not None else None,
        "regime": regime,
        "direction": direction,
    }


def _clean_float(v: Any, digits: int = 2) -> float | None:
    if v is None or pd.isna(v) or not np.isfinite(float(v)):
        return None
    return round(float(v), digits)


def _guess_currency(ticker: str) -> str:
    if ticker.endswith(".L"):
        return "GBX"
    if ticker.endswith((".AS", ".PA", ".DE")):
        return "EUR"
    if ticker.endswith(".CO"):
        return "DKK"
    if ticker.endswith(".SW"):
        return "CHF"
    if ticker.endswith(".KS"):
        return "KRW"
    return "USD"


def scan_ticker(item: dict[str, Any]) -> dict[str, Any] | None:
    ticker = item["ticker"]
    data = pd.DataFrame()
    for attempt in range(3):
        try:
            data = yf.download(ticker, period="7y", interval="1d", progress=False, auto_adjust=True)
            if data is not None and len(data) >= 2:
                break
        except Exception:
            pass
        time.sleep(0.8 * (attempt + 1))

    if data is None or len(data) < 2:
        print(f"  [skip] {ticker}: no Yahoo price history")
        return None

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = [c[0] if isinstance(c, tuple) else c for c in data.columns]

    data = data[["Open", "High", "Low", "Close"]].dropna()
    if len(data) < 2:
        return None

    current_price = float(data["Close"].iloc[-1])
    asof = data.index[-1].strftime("%Y-%m-%d")
    day_chg_pct = ((current_price / float(data["Close"].iloc[-2])) - 1.0) * 100.0
    currency = _guess_currency(ticker)
    t212_ticker = T212_TICKER_MAP.get(ticker, ticker)

    monthly = data[["Close", "High", "Low"]].resample("ME").agg(
        {"Close": "last", "High": "max", "Low": "min"}
    ).dropna()
    weekly = data[["Close", "High", "Low"]].resample("W").agg(
        {"Close": "last", "High": "max", "Low": "min"}
    ).dropna()

    # Recent IPOs (<21 monthly bars): keep in Top 20 at true rank with live price & NEW IPO badge
    if len(monthly) < SMA_LENGTH:
        d_tail = data.tail(90)
        return {
            "rank": item["rank"],
            "ticker": ticker,
            "t212_ticker": t212_ticker,
            "name": item["name"],
            "country": item["country"],
            "currency": currency,
            "market_cap_bn": item["market_cap_bn"],
            "mag7": ticker in MAG_7,
            "asof": asof,
            "price": round(current_price, 2),
            "day_chg_pct": round(day_chg_pct, 2),
            "sma21m": None,
            "atr21m": None,
            "pct_sma": None,
            "atr_dist": None,
            "zone": -1,
            "signal": f"NEW IPO ({len(monthly)}m)",
            "sizing": "--",
            "zone1": None,
            "zone2": None,
            "zone3": None,
            "sma200w": None,
            "pct_200w": None,
            "m_ctm": {"value": None, "signal": None, "regime": None, "direction": None},
            "w_ctm": {"value": None, "signal": None, "regime": None, "direction": None},
            "action": "IPO",
            "months_history": len(monthly),
            "monthly": {
                "t": [idx.strftime("%Y-%m-%d") for idx in d_tail.index],
                "c": [_clean_float(v, 2) for v in d_tail["Close"]],
                "sma": [None] * len(d_tail),
                "z1": [None] * len(d_tail),
                "z2": [None] * len(d_tail),
                "z3": [None] * len(d_tail),
                "ctm": [None] * len(d_tail),
                "sig": [None] * len(d_tail),
            },
            "weekly": {
                "t": [idx.strftime("%Y-%m-%d") for idx in weekly.index],
                "c": [_clean_float(v, 2) for v in weekly["Close"]],
                "ctm": [None] * len(weekly),
                "sig": [None] * len(weekly),
            },
        }

    m_close = monthly["Close"]
    m_high = monthly["High"]
    m_low = monthly["Low"]
    sma_s = m_close.rolling(SMA_LENGTH).mean()
    tr = pd.concat([
        m_high - m_low,
        (m_high - m_close.shift(1)).abs(),
        (m_low - m_close.shift(1)).abs(),
    ], axis=1).max(axis=1)
    atr_s = tr.rolling(ATR_LENGTH).mean()

    sma = float(sma_s.iloc[-1])
    atr = float(atr_s.iloc[-1])
    if atr <= 0 or np.isnan(atr) or np.isnan(sma):
        return None

    sma200w = float(weekly["Close"].rolling(200).mean().iloc[-1]) if len(weekly) >= 200 else None
    pct_200w = ((current_price - sma200w) / sma200w) * 100.0 if sma200w else None

    m_ctm_s, m_sig_s = calculate_ctm_series(monthly)
    w_ctm_s, w_sig_s = calculate_ctm_series(weekly)
    m_ctm = ctm_summary(m_ctm_s, m_sig_s)
    w_ctm = ctm_summary(w_ctm_s, w_sig_s)

    pct_from_sma = ((current_price - sma) / sma) * 100.0
    atr_dist = (sma - current_price) / atr

    zone1 = sma - atr
    zone2 = sma - 2.0 * atr
    zone3 = sma - 3.0 * atr

    if current_price < zone3:
        signal, sizing, zone_num = "DEEP VALUE", "4x", 4
    elif current_price < zone2:
        signal, sizing, zone_num = "HEAVY ACC", "3x", 3
    elif current_price < zone1:
        signal, sizing, zone_num = "ACCUMULATE", "2x", 2
    elif current_price < sma:
        signal, sizing, zone_num = "LIGHT ACC", "1x", 1
    else:
        signal, sizing, zone_num = "HOLD ONLY", "0x", 0

    is_brk_override = (zone_num >= 1 and ticker == "BRK-B" and w_ctm["direction"] != "up")
    if zone_num >= 1 and w_ctm["direction"] == "up":
        action = "DEPLOY"
    elif is_brk_override:
        action = "OVERRIDE"
    elif zone_num >= 1:
        action = "WAIT"
    else:
        action = "HOLD"

    m_tail = monthly.tail(60)
    m_hist = {
        "t": [idx.strftime("%Y-%m") for idx in m_tail.index],
        "c": [_clean_float(v, 2) for v in m_tail["Close"]],
        "sma": [_clean_float(v, 2) for v in sma_s.reindex(m_tail.index)],
        "z1": [_clean_float(s - a, 2) if pd.notna(s) and pd.notna(a) else None for s, a in zip(sma_s.reindex(m_tail.index), atr_s.reindex(m_tail.index))],
        "z2": [_clean_float(s - 2 * a, 2) if pd.notna(s) and pd.notna(a) else None for s, a in zip(sma_s.reindex(m_tail.index), atr_s.reindex(m_tail.index))],
        "z3": [_clean_float(s - 3 * a, 2) if pd.notna(s) and pd.notna(a) else None for s, a in zip(sma_s.reindex(m_tail.index), atr_s.reindex(m_tail.index))],
        "ctm": [_clean_float(v, 1) for v in m_ctm_s.reindex(m_tail.index)],
        "sig": [_clean_float(v, 1) for v in m_sig_s.reindex(m_tail.index)],
    }

    w_tail = weekly.tail(78)
    w_hist = {
        "t": [idx.strftime("%Y-%m-%d") for idx in w_tail.index],
        "c": [_clean_float(v, 2) for v in w_tail["Close"]],
        "ctm": [_clean_float(v, 1) for v in w_ctm_s.reindex(w_tail.index)],
        "sig": [_clean_float(v, 1) for v in w_sig_s.reindex(w_tail.index)],
    }

    return {
        "rank": item["rank"],
        "ticker": ticker,
        "t212_ticker": t212_ticker,
        "name": item["name"],
        "country": item["country"],
        "currency": currency,
        "market_cap_bn": item["market_cap_bn"],
        "mag7": ticker in MAG_7,
        "asof": asof,
        "price": round(current_price, 2),
        "day_chg_pct": round(day_chg_pct, 2),
        "sma21m": round(sma, 2),
        "atr21m": round(atr, 2),
        "pct_sma": round(pct_from_sma, 2),
        "atr_dist": round(atr_dist, 2),
        "zone": zone_num,
        "signal": signal,
        "sizing": sizing,
        "zone1": round(zone1, 2),
        "zone2": round(zone2, 2),
        "zone3": round(zone3, 2),
        "sma200w": round(sma200w, 2) if sma200w is not None else None,
        "pct_200w": round(pct_200w, 2) if pct_200w is not None else None,
        "m_ctm": m_ctm,
        "w_ctm": w_ctm,
        "action": action,
        "months_history": len(monthly),
        "monthly": m_hist,
        "weekly": w_hist,
    }


def main() -> None:
    prior = _load_prior()
    prior_by_tk = {r["ticker"]: r for r in (prior.get("rows") or [])}
    universe, source = fetch_top_20_universe(prior)
    print(f"Top 20 investable ({source}): {[x['ticker'] for x in universe]}")

    rows: list[dict[str, Any]] = []
    for item in universe:
        res = scan_ticker(item)
        if res is None and item["ticker"] in prior_by_tk:
            carried = dict(prior_by_tk[item["ticker"]])
            carried["rank"] = item["rank"]
            carried["market_cap_bn"] = item["market_cap_bn"]
            carried["stale"] = True
            res = carried
        if res is not None:
            rows.append(res)
        time.sleep(0.12)

    prev_tickers = set(prior_by_tk.keys())
    curr_tickers = {r["ticker"] for r in rows}
    added = sorted(curr_tickers - prev_tickers) if prev_tickers else []
    dropped = sorted(prev_tickers - curr_tickers) if prev_tickers else []
    for r in rows:
        r["new_in_top20"] = r["ticker"] in added

    picks = [r for r in rows if r["action"] == "DEPLOY"]
    picks.sort(key=lambda r: (-r["zone"], r["m_ctm"]["value"] if r["m_ctm"]["value"] is not None else 999.0))
    watching = [r for r in rows if r["action"] in ("WAIT", "OVERRIDE")]
    watching.sort(key=lambda r: (-r["zone"], r["pct_sma"]))

    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "rules": {
            "sma_months": SMA_LENGTH,
            "atr_months": ATR_LENGTH,
            "ctm_preset": "Monthly Investor (BB 12/24/36/48 + RSI 14 + StdDev 48 + Ch 3, EMA3/EMA6)",
            "gate": "In Top 20 by Market Cap -> Below 21M SMA (ATR zone) -> Weekly CTM > Signal (up arrow)",
        },
        "membership_changes": {"added": added, "dropped": dropped},
        "counts": {
            "total": len(rows),
            "in_zone": sum(1 for r in rows if r["zone"] >= 1),
            "deploy": len(picks),
            "wait": sum(1 for r in rows if r["action"] == "WAIT"),
            "override": sum(1 for r in rows if r["action"] == "OVERRIDE"),
            "ipo": sum(1 for r in rows if r["action"] == "IPO"),
        },
        "picks": [r["ticker"] for r in picks],
        "watching": [r["ticker"] for r in watching],
        "rows": rows,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(f"\nWrote {OUT_JSON} ({OUT_JSON.stat().st_size:,} bytes, {len(rows)} stocks)")
    print(f"In zone: {payload['counts']['in_zone']} | Deploy: {payload['picks']} | Wait: {payload['watching']} | New IPOs: {payload['counts']['ipo']}")
    print("\n--- LIVE TOP 20 SCAN (ALL INVESTABLE INCL. TAIWAN & S. KOREA) ---")
    print(f"{'#':>2s} {'Ticker':10s} {'T212':6s} {'Cap$B':>6s} {'Price':>10s} {'21M SMA':>10s} {'%21M':>7s} {'Zone':14s} {'M-CTM':>7s} {'W-CTM':>7s} {'Action':8s}")
    for r in rows:
        mc = f"{r['m_ctm']['value']:.0f}{'↑' if r['m_ctm']['direction']=='up' else '↓' if r['m_ctm']['direction']=='down' else ''}" if r['m_ctm']['value'] is not None else "--"
        wc = f"{r['w_ctm']['value']:.0f}{'↑' if r['w_ctm']['direction']=='up' else '↓' if r['w_ctm']['direction']=='down' else ''}" if r['w_ctm']['value'] is not None else "--"
        sma_s = f"{r['sma21m']:10.2f}" if r['sma21m'] is not None else "        --"
        pct_s = f"{r['pct_sma']:+6.1f}%" if r['pct_sma'] is not None else "     --"
        print(f"{r['rank']:2d} {r['ticker']:10s} {r['t212_ticker']:6s} {r['market_cap_bn']:6.0f} {r['price']:10.2f} {sma_s} {pct_s} {r['signal']:14s} {mc:>7s} {wc:>7s} {r['action']:8s}")


if __name__ == "__main__":
    main()
