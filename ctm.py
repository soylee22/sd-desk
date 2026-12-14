"""Chande Trend Meter (CTM), rebuilt. Port of research/ctm_rebuild/ctm_rebuild.pine.

Reconstruction of the StockCharts CTM. Not the official formula.

    CTM = 50 + 50 x (0.60 BB + 0.15 Z + 0.15 R + 0.10 BO)

    BB  mean position of high, low and close inside the 2 sd Bollinger Bands at
        20, 50, 75 and 100 bars, each clamped to -1..+1 (-1 lower band, 0 middle, +1 upper)
    Z   (close - close 100 bars ago) / (3 x 100-bar sd), clamped to -1..+1
    R   (RSI 14 - 50) / 50, Wilder RSI as in Pine ta.rsi
    BO  +1 if close > highest high of the 2 bars before, -1 if close < lowest low, else 0

Weights fitted to the StockCharts monthly $SPX CTM, 1982 to Mar 2013. Held-out mean
error 4.0 points. Zones: 90-100 very strong up, 80-90 strong up, 60-80 weak up,
20-60 flat or weak down, 0-20 very strong down.

The score needs 101 bars (the 100-bar change). Shorter series return NaN.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

W_BB, W_Z, W_R, W_BO = 60.0, 15.0, 15.0, 10.0
BB_LENGTHS = (20, 50, 75, 100)
MIN_BARS = 101


def _rma(x: pd.Series, n: int) -> pd.Series:
    """Pine ta.rma: SMA seed over the first n valid values, then alpha = 1/n."""
    v = x.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    valid = np.flatnonzero(~np.isnan(v))
    if len(valid) < n:
        return pd.Series(out, index=x.index)
    start = valid[0]
    seed_end = start + n - 1
    out[seed_end] = np.nanmean(v[start:seed_end + 1])
    a = 1.0 / n
    for i in range(seed_end + 1, len(v)):
        out[i] = a * v[i] + (1.0 - a) * out[i - 1]
    return pd.Series(out, index=x.index)


def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = _rma(d.clip(lower=0), n)
    dn = _rma((-d).clip(lower=0), n)
    rs = 100.0 - 100.0 / (1.0 + up / dn)
    rs = rs.where(dn != 0, 100.0).where(up != 0, 0.0)
    return rs.where(up.notna() & dn.notna())


def ctm_series(df: pd.DataFrame) -> pd.Series:
    """CTM for each bar of an OHLC frame. Columns: high, low, close (any case)."""
    cols = {c.lower(): c for c in df.columns}
    c = df[cols["close"]].astype(float)
    h = df[cols["high"]].astype(float) if "high" in cols else c
    lo = df[cols["low"]].astype(float) if "low" in cols else c
    # Yahoo gives high/low gaps on some funds: fall back to close for that bar.
    h = h.where(h.notna() & (h >= c), np.maximum(h.fillna(c), c))
    lo = lo.where(lo.notna() & (lo <= c), np.minimum(lo.fillna(c), c))
    if len(c) < MIN_BARS:
        return pd.Series(np.nan, index=df.index)

    bb = pd.Series(0.0, index=df.index)
    for n in BB_LENGTHS:
        mid = c.rolling(n).mean()
        w = 2.0 * c.rolling(n).std(ddof=0)
        safe = w.where(w != 0)
        pos = (((h - mid) / safe).clip(-1, 1) + ((lo - mid) / safe).clip(-1, 1)
               + ((c - mid) / safe).clip(-1, 1)) / 3.0
        bb = bb + pos.where(w != 0, 0.0).where(mid.notna())
    bb = bb / len(BB_LENGTHS)

    sd100 = c.rolling(100).std(ddof=0)
    z = ((c - c.shift(100)) / (3.0 * sd100.where(sd100 != 0))).clip(-1, 1)
    z = z.where(sd100 != 0, 0.0).where(c.shift(100).notna())

    r = (_rsi(c, 14) - 50.0) / 50.0

    hh = pd.concat([h.shift(1), h.shift(2)], axis=1).max(axis=1, skipna=False)
    ll = pd.concat([lo.shift(1), lo.shift(2)], axis=1).min(axis=1, skipna=False)
    bo = pd.Series(np.where(c > hh, 1.0, np.where(c < ll, -1.0, 0.0)), index=df.index)

    total = W_BB + W_Z + W_R + W_BO
    return 50.0 + 50.0 * (W_BB * bb + W_Z * z + W_R * r + W_BO * bo) / total


def resample_ohlc(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Daily OHLC (lower-case columns) to weekly ('W-FRI') or monthly ('ME') bars.
    The last bar is the period in progress, as on a TradingView chart of that timeframe."""
    agg = {"high": "max", "low": "min", "close": "last"}
    return df[list(agg)].resample(rule).agg(agg).dropna(subset=["close"])


def ctm_zone(v: float | None) -> str | None:
    if v is None or not np.isfinite(v):
        return None
    if v >= 90:
        return "V.STRONG UP"
    if v >= 80:
        return "STRONG UP"
    if v >= 60:
        return "WEAK UP"
    if v >= 20:
        return "FLAT / WEAK"
    return "STRONG DOWN"


def last_ctm(df_daily: pd.DataFrame) -> dict[str, float | None]:
    """Latest daily, weekly and monthly CTM, rounded to 0.1. None where history is short."""
    out: dict[str, float | None] = {}
    frames = {
        "d": df_daily,
        "w": resample_ohlc(df_daily, "W-FRI"),
        "m": resample_ohlc(df_daily, "ME"),
    }
    for key, f in frames.items():
        v = ctm_series(f).iloc[-1] if len(f) >= MIN_BARS else np.nan
        out[key] = round(float(v), 1) if pd.notna(v) and np.isfinite(v) else None
    return out
