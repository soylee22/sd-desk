"""Download and clean daily prices for the ETF 60/40 grid.

Input: mapped.json (Trading 212 ETF list, mapped to Yahoo by ISIN).
Output: prices_gbp.csv (daily total-return levels in GBP, one column per T212 short name) and meta.csv.

Cleaning:
1. Convert GBp to GBP, and USD or EUR listings to GBP with Yahoo daily FX.
2. A daily move above 25% that reverses within 5 days is a unit glitch. The script deletes those days.
3. A step of about x100 or x0.01 that stays is a pence/pound switch. The script rescales the later part.

Usage: python3 research/etf_grid_data.py <dir with mapped.json>
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf


def hist(sym: str) -> tuple[pd.Series, str, str]:
    t = yf.Ticker(sym)
    h = t.history(period="max", auto_adjust=True)
    if h is None or h.empty:
        return pd.Series(dtype=float), "", ""
    md = t.history_metadata or {}
    s = h["Close"].dropna()
    s.index = s.index.tz_localize(None).normalize()
    return s, md.get("currency", ""), md.get("longName", "") or md.get("shortName", "")


def clean(s: pd.Series) -> tuple[pd.Series, int]:
    s = s[s > 0].copy()
    fixes = 0
    # Persistent x100 steps
    r = s / s.shift(1)
    for d in r.index[(r > 50) | (r < 0.02)]:
        k = 100.0 if r.loc[d] < 0.02 else 0.01
        s.loc[d:] = s.loc[d:] * k
        fixes += 1
    # Spikes that reverse
    for _ in range(3):
        lr = np.log(s).diff()
        bad = []
        vals = lr.values
        for i in np.where(np.abs(vals) > np.log(1.25))[0]:
            back = vals[i + 1:i + 6]
            if len(back) and np.any(np.sign(back) == -np.sign(vals[i])) and abs(np.nansum(vals[i:i + 6])) < 0.10:
                bad.append(s.index[i])
        if not bad:
            break
        s = s.drop(bad)
        fixes += len(bad)
    return s, fixes


def main() -> None:
    d = Path(sys.argv[1])
    mapped = json.loads((d / "mapped.json").read_text())
    fx = {}
    for pair in ("GBPUSD=X", "GBPEUR=X"):
        s, _, _ = hist(pair)
        fx[pair[3:6]] = s
    cols, meta = {}, []
    for m in mapped:
        tries = [m["shortName"] + ".L"]
        if m.get("ysym") and m["ysym"] not in tries:
            tries.append(m["ysym"])
        best = None
        for sym in tries:
            try:
                s, cur, ln = hist(sym)
            except Exception:
                continue
            if len(s) > 250 and (best is None or s.index[0] < best[0].index[0] - pd.Timedelta(days=60)):
                best = (s, cur, ln, sym)
            time.sleep(0.1)
        if best is None:
            print("NO DATA", m["shortName"])
            continue
        s, cur, ln, sym = best
        if cur == "GBp":
            s = s / 100.0
        elif cur in ("USD", "EUR"):
            f = fx[cur].reindex(s.index.union(fx[cur].index)).ffill().reindex(s.index)
            s = s / f
        elif cur != "GBP":
            print("SKIP currency", m["shortName"], cur)
            continue
        s, fixes = clean(s)
        name = m.get("yname") or ln or m["name"]
        cols[m["shortName"]] = s
        meta.append({"code": m["shortName"], "grp": m["grp"], "ysym": sym, "cur": cur, "t212": m["name"], "yname": name,
                     "isin": m["isin"], "start": s.index[0].date(), "n": len(s), "fixes": fixes,
                     "hedged": bool(re.search(r"hedged|hgbp|gbp h\b|gbph|pfhdg|hdg", f"{name} {ln}", re.I))})
        print(f"{m['shortName']:6s} {sym:10s} {cur:4s} {s.index[0].date()} n={len(s)} fixes={fixes} {name}")
    px = pd.DataFrame(cols).sort_index()
    px.to_csv(d / "prices_gbp.csv")
    pd.DataFrame(meta).to_csv(d / "meta.csv", index=False)


if __name__ == "__main__":
    main()
