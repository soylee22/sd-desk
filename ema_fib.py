"""Monthly EMA ribbon (50/100/150/200/250) and Auto Fib position, for the Scanner.

Port of the Pine script "EMA Ribbon (50-250) & Auto Fib Zones", default inputs:

    EMA   ta.ema(close, n) for n = 50, 100, 150, 200, 250. Pine seeds the EMA with the
          SMA of the first n bars, so the EMA is NaN until bar n.
    Fib   swing high and low over the last 150 bars (current bar included, fewer bars
          if the history is shorter). Ties go to the most recent bar, as in the Pine loop.
          Auto direction: uptrend if the high came after the low, downtrend if the low
          came after the high. Linear levels (useLogFib = false).
          Uptrend levels   = hi - r x (hi - lo)   (0 at the high, 1 at the low)
          Downtrend levels = lo + r x (hi - lo)   (0 at the low, 1 at the high)
          Zone = 0.382 to 0.618. "BUY ZONE" in an uptrend, "SELL ZONE" in a downtrend.

Extra outputs that the Pine script does not have:
    fib_r         the Fib level of the close itself, 0..1, in the same frame as the lines
    ribbon_score  0..100. Half is the share of the five EMAs below the close, half is the
                  share of the four adjacent EMA pairs in bullish order (fast above slow).
                  100 = above all five and fully stacked up. 0 = below all and stacked down.
                  Names with fewer than five EMAs score on the EMAs they have.

Prices: Yahoo monthly bars, split-adjusted and NOT dividend-adjusted (auto_adjust=False),
which matches a default TradingView chart. The daily scan uses dividend-adjusted bars,
so this module pulls its own monthly bars. The last bar is the month in progress.
Checked against TradingView monthly technicals (AAPL, SHEL.L, CSP1.L): EMA 50 and 100
within 0.1%. Research copy and full-universe page: research/ema_fib/.
"""
from __future__ import annotations

import sys
import time

import numpy as np
import pandas as pd
import yfinance as yf

EMA_LENGTHS = (50, 100, 150, 200, 250)
FIB_LOOKBACK = 150
ZONE_LO, ZONE_HI = 0.382, 0.618
WICK_MAX = 2.0  # a high above 2x max(close, last close), or a low below half the min, is a bad print


def pine_ema(close: pd.Series, n: int) -> pd.Series:
    v = close.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    if len(v) < n:
        return pd.Series(out, index=close.index)
    a = 2.0 / (n + 1.0)
    out[n - 1] = v[:n].mean()
    for i in range(n, len(v)):
        out[i] = a * v[i] + (1.0 - a) * out[i - 1]
    return pd.Series(out, index=close.index)


def fib_label(r: float, up: bool) -> str:
    """Plain-English reading of the close's Fib level."""
    if up:
        if r < 0.236:
            return "Near high"
        if r < ZONE_LO:
            return "Shallow pullback"
        if r <= ZONE_HI:
            return "Buy zone"
        if r <= 0.786:
            return "Deep pullback"
        return "Near low"
    if r < 0.236:
        return "Near low"
    if r < ZONE_LO:
        return "Weak bounce"
    if r <= ZONE_HI:
        return "Sell zone"
    if r <= 0.786:
        return "Strong bounce"
    return "Near high"


def rate(m: pd.DataFrame) -> dict:
    """m: monthly bars with columns high, low, close (last row = month in progress)."""
    c, h, lo = m["close"], m["high"], m["low"]
    close = float(c.iloc[-1])
    out: dict = {"months": len(m), "first": m.index[0].strftime("%Y-%m"), "close": close}

    emas = {n: pine_ema(c, n).iloc[-1] for n in EMA_LENGTHS}
    valid = [n for n in EMA_LENGTHS if np.isfinite(emas[n])]
    for n in EMA_LENGTHS:
        out[f"ema{n}"] = float(emas[n]) if n in valid else None
        out[f"dist{n}"] = (close / emas[n] - 1.0) * 100.0 if n in valid else None
    out["emas_valid"] = len(valid)
    out["above_n"] = sum(close > emas[n] for n in valid)
    pairs = list(zip(valid, valid[1:]))
    bull_pairs = sum(emas[a] > emas[b] for a, b in pairs)
    bear_pairs = sum(emas[a] < emas[b] for a, b in pairs)
    if valid:
        part_above = out["above_n"] / len(valid)
        part_stack = bull_pairs / len(pairs) if pairs else part_above
        out["ribbon_score"] = round(50.0 * part_above + 50.0 * part_stack, 1)
    else:
        out["ribbon_score"] = None
    if len(valid) < len(EMA_LENGTHS):
        out["stack"] = "Warming up"
    elif bull_pairs == len(pairs):
        out["stack"] = "Full Bullish"
    elif bear_pairs == len(pairs):
        out["stack"] = "Full Bearish"
    else:
        out["stack"] = "Mixed"
    # Partial stack for names with 2 to 4 EMAs, so short histories still get a read.
    if 2 <= len(valid) < len(EMA_LENGTHS):
        out["stack_partial"] = ("Bullish" if bull_pairs == len(pairs)
                                else "Bearish" if bear_pairs == len(pairs) else "Mixed")
        out["stack_partial"] += f" ({len(valid)} EMAs)"
    else:
        out["stack_partial"] = out["stack"]

    look = min(FIB_LOOKBACK, len(m))
    hw, lw = h.iloc[-look:].to_numpy(float), lo.iloc[-look:].to_numpy(float)
    hi_i = look - 1 - int(np.argmax(hw[::-1]))   # most recent bar of the max
    lo_i = look - 1 - int(np.argmin(lw[::-1]))
    hi, lo_v = float(hw[hi_i]), float(lw[lo_i])
    if hi_i != lo_i:
        up = hi_i > lo_i
    else:
        last = m.iloc[-1]
        up = bool(last["close"] >= last.get("open", last["close"]))
    out["fib_dir"] = "Uptrend" if up else "Downtrend"
    out["swing_hi"], out["swing_lo"] = hi, lo_v
    idx = m.index[-look:]
    out["hi_date"], out["lo_date"] = idx[hi_i].strftime("%Y-%m"), idx[lo_i].strftime("%Y-%m")
    if hi > lo_v:
        r = (hi - close) / (hi - lo_v) if up else (close - lo_v) / (hi - lo_v)
        out["fib_r"] = round(float(r), 3)
        lv382 = hi - ZONE_LO * (hi - lo_v) if up else lo_v + ZONE_LO * (hi - lo_v)
        lv618 = hi - ZONE_HI * (hi - lo_v) if up else lo_v + ZONE_HI * (hi - lo_v)
        z_top, z_bot = max(lv382, lv618), min(lv382, lv618)
        out["fib382"], out["fib618"] = lv382, lv618
        if z_bot <= close <= z_top:
            out["fib_pos"] = "In Buy Zone" if up else "In Sell Zone"
        else:
            out["fib_pos"] = "Above Zone" if close > z_top else "Below Zone"
        out["fib_label"] = fib_label(r, up)
    else:
        out.update(fib_r=None, fib382=None, fib618=None, fib_pos="n/a", fib_label="n/a")
    return out


# --------------------------------------------------------------------------------------
# Monthly bars: download, calendar months, unit and wick repair
# --------------------------------------------------------------------------------------

def _pull(symbols: list[str]) -> dict[str, pd.DataFrame]:
    raw = None
    for _ in range(3):
        try:
            raw = yf.download(symbols, period="max", interval="1mo", auto_adjust=False,
                              group_by="ticker", threads=True, progress=False)
            break
        except Exception as exc:  # noqa: BLE001
            print(f"    monthly batch error: {exc}", file=sys.stderr)
            time.sleep(5)
    out: dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    for s in symbols:
        try:
            sub = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
            sub = sub.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna(subset=["close"])
            if len(sub):
                out[s] = sub
        except Exception:  # noqa: BLE001
            continue
    return out


def download_monthly(symbols: list[str], batch: int = 100) -> dict[str, pd.DataFrame]:
    """Unadjusted monthly OHLC for each symbol, with one slower retry pass for drops."""
    got: dict[str, pd.DataFrame] = {}
    for i in range(0, len(symbols), batch):
        got.update(_pull(symbols[i:i + batch]))
    miss = [s for s in symbols if s not in got]
    if miss and len(miss) < len(symbols):
        time.sleep(15)
        for i in range(0, len(miss), 25):
            got.update(_pull(miss[i:i + 25]))
    return got


def to_months(df: pd.DataFrame) -> pd.DataFrame:
    """Calendar-month bars. Yahoo sometimes adds a dated row for today beside the month row."""
    df = df.copy()
    df.index = pd.to_datetime(df.index).tz_localize(None)
    df = df[df["close"] > 0].sort_index()
    g = df.groupby(df.index.to_period("M"))
    m = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(),
                      "low": g["low"].min(), "close": g["close"].last()})
    m.index = m.index.to_timestamp()
    return m


def clean_monthly(m: pd.DataFrame, check_breaks: bool) -> tuple[pd.DataFrame, int]:
    """Fix Yahoo unit switches and bad wicks.

    1. A one-month close ratio near 100 or 0.01 is a GBX/GBP switch: rescale the history
       before it. With check_breaks (funds that are not leveraged or crypto), any ratio
       outside 0.4..2.5 is a unit or split break too.
    2. A high above 2x max(close, last close), or a low below half min(close, last close),
       is a bad print: clamp it to those closes.
    """
    m = m.copy()
    c = m["close"]
    ratio = (c / c.shift(1)).fillna(1.0)
    br = pd.Series(1.0, index=m.index)
    unit = ((ratio > 70) & (ratio < 140)) | ((ratio > 1 / 140) & (ratio < 1 / 70))
    hard = (ratio < 0.4) | (ratio > 2.5) if check_breaks else unit
    br[unit | hard] = ratio[unit | hard]
    n = int((br != 1.0).sum())
    if n:
        after = br[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
        for col in ("open", "high", "low", "close"):
            m[col] = m[col] * after
    # Judge wicks against this close and the last close. Yahoo's open is bad on some prints.
    prev = m["close"].shift(1).fillna(m["close"])
    ref_hi = np.maximum(prev, m["close"])
    ref_lo = np.minimum(prev, m["close"])
    bad_hi = (m["high"] > WICK_MAX * ref_hi) | m["high"].isna()
    bad_lo = (m["low"] < ref_lo / WICK_MAX) | (m["low"] <= 0) | m["low"].isna()
    m["high"] = np.maximum(m["high"].where(~bad_hi, ref_hi), m["close"])
    m["low"] = np.minimum(m["low"].where(~bad_lo, ref_lo), m["close"])
    m["open"] = m["open"].clip(lower=m["low"], upper=m["high"])
    return m, n


# --------------------------------------------------------------------------------------
# Compact Scanner fields
# --------------------------------------------------------------------------------------

SCAN_FIELDS = ["rib", "rib_st", "rib_ab", "rib_ev", "rib_d50", "rib_d200", "rib_dslow",
               "fib_r", "fib_dir", "fib_hd", "fib_ld"]
_STACK_CODE = {"Full Bullish": "B", "Full Bearish": "R", "Mixed": "X"}


def _r1(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 1)


def scan_fields(raw_monthly: pd.DataFrame | None, check_breaks: bool) -> list:
    """Scanner row values in SCAN_FIELDS order. All None when there is under a year of bars.

    rib_st: B / X / R = bull, mixed or bear stack over the live EMAs (all five or a
    partial stack of 2 to 4), W = fewer than 2 EMAs. fib_dir: U or D.
    """
    if raw_monthly is None or raw_monthly.empty:
        return [None] * len(SCAN_FIELDS)
    m, _ = clean_monthly(to_months(raw_monthly), check_breaks)
    if len(m) < 12:
        return [None] * len(SCAN_FIELDS)
    o = rate(m)
    ev = o["emas_valid"]
    if ev < 2:
        st = "W"
    elif ev == len(EMA_LENGTHS):
        st = _STACK_CODE[o["stack"]]
    else:
        word = o["stack_partial"].split(" ")[0]  # "Bullish (4 EMAs)" -> "Bullish"
        st = {"Bullish": "B", "Bearish": "R"}.get(word, "X")
    slow = EMA_LENGTHS[ev - 1] if ev else None
    return [
        _r1(o["ribbon_score"]), st, int(o["above_n"]), int(ev), _r1(o["dist50"]), _r1(o["dist200"]),
        _r1(o[f"dist{slow}"]) if slow else None,
        o["fib_r"], "U" if o["fib_dir"] == "Uptrend" else "D", o["hi_date"], o["lo_date"],
    ]
