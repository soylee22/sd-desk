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
MARKET_DATA_JSON = ROOT / "public" / "data" / "market_data.json"

CORE_ETFS = [
    {"rank": 1, "id": "CSP1", "ticker": "CSP1.L", "name": "iShares Core S&P 500 (Acc)", "role": "US Large Cap", "currency": "GBX", "splice_mode": None},
    {"rank": 2, "id": "CUKX", "ticker": "CUKX.L", "name": "iShares Core FTSE 100 (Acc)", "role": "UK Large Cap", "currency": "GBX", "splice_mode": None},
    {"rank": 3, "id": "SJPA", "ticker": "SJPA.L", "name": "iShares Core MSCI Japan IMI (Acc)", "role": "Japan", "currency": "GBX", "splice_mode": None},
    # "market_data" reads the corrected daily series from market_data.json (built by fetch_data.py):
    # TMPL needs its dividends added, and Yahoo's XWHS.L is USD-based before Aug 2023.
    {"rank": 4, "id": "TMPL", "ticker": "TMPL.L", "name": "Temple Bar Investment Trust", "role": "UK Value", "currency": "GBX", "splice_mode": "market_data"},
    {"rank": 5, "id": "ATT", "ticker": "ATT.L", "name": "Allianz Technology Trust", "role": "Global Technology", "currency": "GBX", "splice_mode": None},
    {"rank": 6, "id": "XWHS", "ticker": "XWHS.L", "name": "Xtrackers MSCI World Health Care (Acc)", "role": "World Health Care", "currency": "GBP", "splice_mode": "market_data"},
    {"rank": 7, "id": "IGL5", "ticker": "IGL5.L", "name": "iShares UK Gilts 0-5yr (Acc)", "role": "UK Gilts 0-5y", "currency": "GBP", "splice_mode": "yf_splice:IGLS.L"},
    {"rank": 8, "id": "SWDA", "ticker": "SWDA.L", "name": "iShares Core MSCI World (Acc)", "role": "MSCI World", "currency": "GBX", "splice_mode": None},
    {"rank": 9, "id": "VWRP", "ticker": "VWRP.L", "name": "Vanguard FTSE All-World (Acc)", "role": "FTSE All-World", "currency": "GBP", "splice_mode": "yf_splice:VWRL.L"},
]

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
            # Take top 30 investable candidates so we can backfill past <21m IPOs to 20 scannable stocks
            top_cands = deduped[:30]
            for idx, item in enumerate(top_cands, 1):
                item["rank"] = idx
            return top_cands, "companiesmarketcap.com (live)"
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


def _download_ohlc(ticker: str, period: str = "7y") -> pd.DataFrame:
    data = pd.DataFrame()
    for attempt in range(3):
        try:
            data = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=True)
            if data is not None and len(data) >= 2:
                break
        except Exception:
            pass
        time.sleep(0.8 * (attempt + 1))
    if data is None or len(data) < 2:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = [c[0] if isinstance(c, tuple) else c for c in data.columns]
    data = data[["Open", "High", "Low", "Close"]].dropna()
    if data.index.tz is not None:
        data.index = data.index.tz_localize(None)
    return data


def _compute_metrics_from_ohlc(
    data: pd.DataFrame,
    *,
    rank: int,
    ticker: str,
    t212_ticker: str,
    name: str,
    country: str,
    currency: str,
    market_cap_bn: float = 0.0,
    mag7: bool = False,
    role: str | None = None,
    spliced_note: str | None = None,
) -> dict[str, Any] | None:
    if data is None or len(data) < 2:
        return None
    current_price = float(data["Close"].iloc[-1])
    asof = data.index[-1].strftime("%Y-%m-%d")
    day_chg_pct = ((current_price / float(data["Close"].iloc[-2])) - 1.0) * 100.0

    monthly = data[["Close", "High", "Low"]].resample("ME").agg(
        {"Close": "last", "High": "max", "Low": "min"}
    ).dropna()
    weekly = data[["Close", "High", "Low"]].resample("W").agg(
        {"Close": "last", "High": "max", "Low": "min"}
    ).dropna()

    if len(monthly) < SMA_LENGTH:
        print(f"  [skip] {ticker}: only {len(monthly)} monthly bars (< {SMA_LENGTH})")
        return None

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

    w_tail = weekly.tail(104)
    m_bands = pd.DataFrame({
        "sma": sma_s,
        "z1": sma_s - atr_s,
        "z2": sma_s - 2.0 * atr_s,
        "z3": sma_s - 3.0 * atr_s,
    })
    w_bands = m_bands.reindex(m_bands.index.union(w_tail.index)).sort_index().ffill().bfill().reindex(w_tail.index)
    w_hist = {
        "t": [idx.strftime("%Y-%m-%d") for idx in w_tail.index],
        "c": [_clean_float(v, 2) for v in w_tail["Close"]],
        "sma": [_clean_float(v, 2) for v in w_bands["sma"]],
        "z1": [_clean_float(v, 2) for v in w_bands["z1"]],
        "z2": [_clean_float(v, 2) for v in w_bands["z2"]],
        "z3": [_clean_float(v, 2) for v in w_bands["z3"]],
        "ctm": [_clean_float(v, 1) for v in w_ctm_s.reindex(w_tail.index)],
        "sig": [_clean_float(v, 1) for v in w_sig_s.reindex(w_tail.index)],
    }

    return {
        "rank": rank,
        "ticker": ticker,
        "t212_ticker": t212_ticker,
        "name": name,
        "country": country,
        "role": role,
        "spliced_note": spliced_note,
        "currency": currency,
        "market_cap_bn": market_cap_bn,
        "mag7": mag7,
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


def scan_ticker(item: dict[str, Any]) -> dict[str, Any] | None:
    ticker = item["ticker"]
    data = _download_ohlc(ticker, period="7y")
    if data.empty:
        print(f"  [skip] {ticker}: no Yahoo price history")
        return None
    return _compute_metrics_from_ohlc(
        data,
        rank=item["rank"],
        ticker=ticker,
        t212_ticker=T212_TICKER_MAP.get(ticker, ticker),
        name=item["name"],
        country=item["country"],
        currency=_guess_currency(ticker),
        market_cap_bn=item["market_cap_bn"],
        mag7=ticker in MAG_7,
    )


def _splice_ohlc_with_proxy(native: pd.DataFrame, proxy: pd.DataFrame) -> pd.DataFrame:
    """Back-splice native ETF OHLC using an older proxy scaled to match native on first overlap."""
    if native.empty:
        return proxy
    if proxy.empty:
        return native
    first_dt = native.index[0]
    pre = proxy.loc[proxy.index < first_dt].copy()
    if pre.empty:
        return native
    # Scale proxy on exact overlap date (or nearest prior bar) so price level is continuous
    overlap = proxy.loc[proxy.index >= first_dt]
    if not overlap.empty:
        ref_proxy = float(overlap["Close"].iloc[0])
    else:
        ref_proxy = float(pre["Close"].iloc[-1])
    ref_native = float(native["Close"].iloc[0])
    if ref_proxy <= 0 or ref_native <= 0:
        return native
    ratio = ref_native / ref_proxy
    for col in ("Open", "High", "Low", "Close"):
        pre[col] = pre[col] * ratio
    combined = pd.concat([pre, native]).sort_index()
    return combined[~combined.index.duplicated(keep="last")]


def scan_core_etfs() -> list[dict[str, Any]]:
    """Scan Lee's 7 SD Desk sleeves plus SWDA and VWRP (back-spliced where needed)."""
    md_series: dict[str, pd.DataFrame] = {}
    if MARKET_DATA_JSON.exists():
        try:
            md = json.loads(MARKET_DATA_JSON.read_text(encoding="utf-8"))
            for e in CORE_ETFS:
                if e.get("splice_mode") != "market_data":
                    continue
                s1d = md.get("assets", {}).get(e["id"], {}).get("series", {}).get("1D")
                if s1d and s1d.get("t") and s1d.get("c"):
                    c = pd.Series(s1d["c"], index=pd.to_datetime(s1d["t"]), dtype=float)
                    md_series[e["id"]] = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c}).dropna()
        except Exception as exc:
            print(f"  market_data series read warning: {exc}")

    etf_rows: list[dict[str, Any]] = []
    for e in CORE_ETFS:
        native = _download_ohlc(e["ticker"], period="10y")
        spliced_note = None
        mode = e.get("splice_mode")
        if mode == "market_data" and e["id"] in md_series:
            md_df = md_series[e["id"]]
            native = md_df.loc[md_df.index >= md_df.index[-1] - pd.DateOffset(years=10)]
            spliced_note = "TMPL with dividends added" if e["id"] == "TMPL" else "Spliced pre-Aug 2023 via IXJ in GBP"
        elif isinstance(mode, str) and mode.startswith("yf_splice:"):
            proxy_sym = mode.split(":", 1)[1]
            proxy = _download_ohlc(proxy_sym, period="10y")
            if not proxy.empty:
                native = _splice_ohlc_with_proxy(native, proxy)
                spliced_note = f"Back-spliced via {proxy_sym.replace('.L', '')}"

        res = _compute_metrics_from_ohlc(
            native,
            rank=e["rank"],
            ticker=e["id"],
            t212_ticker=e["id"],
            name=e["name"],
            country=e["role"],
            currency=e["currency"],
            role=e["role"],
            spliced_note=spliced_note,
        )
        if res is not None:
            etf_rows.append(res)
        time.sleep(0.12)
    return etf_rows


def main() -> None:
    prior = _load_prior()
    prior_by_tk = {r["ticker"]: r for r in (prior.get("rows") or [])}
    universe, source = fetch_top_20_universe(prior)
    print(f"Top 20 investable ({source}): {[x['ticker'] for x in universe]}")

    rows: list[dict[str, Any]] = []
    skipped_short: list[dict[str, Any]] = []
    for item in universe:
        if len(rows) >= 20:
            break
        res = scan_ticker(item)
        if res is None and item["ticker"] in prior_by_tk and prior_by_tk[item["ticker"]].get("sma21m") is not None:
            carried = dict(prior_by_tk[item["ticker"]])
            carried["rank"] = item["rank"]
            carried["market_cap_bn"] = item["market_cap_bn"]
            carried["stale"] = True
            res = carried
        if res is not None:
            rows.append(res)
        else:
            skipped_short.append({
                "rank": item["rank"],
                "ticker": item["ticker"],
                "name": item["name"],
                "market_cap_bn": item["market_cap_bn"],
            })
        time.sleep(0.12)

    for i, r in enumerate(rows, 1):
        r["global_rank"] = r["rank"]
        r["rank"] = i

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

    print("\nScanning Core ETFs (5 SD Desk + SWDA + VWRP)...")
    etf_rows = scan_core_etfs()
    etf_picks = [r for r in etf_rows if r["action"] == "DEPLOY"]
    etf_picks.sort(key=lambda r: (-r["zone"], r["m_ctm"]["value"] if r["m_ctm"]["value"] is not None else 999.0))
    etf_watching = [r for r in etf_rows if r["action"] == "WAIT"]
    etf_watching.sort(key=lambda r: (-r["zone"], r["pct_sma"]))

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
        "skipped_short_history": skipped_short,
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
        "etfs": {
            "counts": {
                "total": len(etf_rows),
                "in_zone": sum(1 for r in etf_rows if r["zone"] >= 1),
                "deploy": len(etf_picks),
                "wait": len(etf_watching),
            },
            "picks": [r["ticker"] for r in etf_picks],
            "watching": [r["ticker"] for r in etf_watching],
            "rows": etf_rows,
        },
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(f"\nWrote {OUT_JSON} ({OUT_JSON.stat().st_size:,} bytes, {len(rows)} stocks + {len(etf_rows)} ETFs)")
    print(f"Stocks in zone: {payload['counts']['in_zone']} | ETFs in zone: {payload['etfs']['counts']['in_zone']}")
    print("\n--- CORE ETFS (21M SMA + CTM) ---")
    for r in etf_rows:
        mc = f"{r['m_ctm']['value']:.0f}{'↑' if r['m_ctm']['direction']=='up' else '↓' if r['m_ctm']['direction']=='down' else ''}" if r['m_ctm']['value'] is not None else "--"
        wc = f"{r['w_ctm']['value']:.0f}{'↑' if r['w_ctm']['direction']=='up' else '↓' if r['w_ctm']['direction']=='down' else ''}" if r['w_ctm']['value'] is not None else "--"
        print(f"  {r['ticker']:5s} ({r['role']:14s}) | {r['price']:8.2f} {r['currency']:3s} | 21M={r['sma21m']:8.2f} ({r['pct_sma']:+5.1f}%) | M-CTM={mc:4s} | W-CTM={wc:4s} | {r['months_history']:3d}m | {r['spliced_note'] or 'native'}")


if __name__ == "__main__":
    main()
