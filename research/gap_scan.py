"""Score every justETF equity index the desk does not hold against the desk mix.

Steps:
1. Group justETF equity ETFs by index. Keep indexes with at least GBP 100m in
   total and a fund launched by Dec 2019. Drop hedged classes and option
   strategies (buffer, covered call, put write).
2. Download Yahoo LSE prices for every share class. Zero any daily move over
   15% (unit switches between pence and pounds). Convert USD and EUR lines to GBP.
3. Per index, use the class with the most clean weekly data in the window.
4. Score each index on weekly GBP returns, Dec 2019 to Nov 2026, against the
   desk mix (65% CSP1, 12% CUKX, 12% SJPA, 11% VMID).

Writes research/data/gap_scan.csv. Usage: python3 research/gap_scan.py
"""
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

HERE = Path(__file__).parent
DATA = HERE / "data"
START, END = "2019-12-27", "2026-11-27"
DESK = {"CSP1.L": 0.65, "CUKX.L": 0.12, "SJPA.L": 0.12, "VMID.L": 0.11}
SLEEVES = {"CSP1.L": "S&P 500", "CUKX.L": "FTSE 100", "SJPA.L": "Japan", "VMID.L": "FTSE 250"}


def load_funds():
    d = pd.read_csv(DATA / "justetf_equity.csv").merge(
        pd.read_csv(DATA / "justetf_index.csv"), on="isin")
    hedged = d["name"].str.contains(r"hedged|\bh[A-Z]{3}\b", case=False, regex=True)
    opts = d["strategy"].fillna("").str.contains("Buffer|Covered|Put")
    d = d[~hedged & ~opts].copy()
    g = d.groupby("index").agg(total=("fund_size_gbp_m", "sum"), oldest=("inceptionDate", "min"))
    keep = g[(g.total >= 100) & (g.oldest <= "2019-12-01")].index
    return d[d["index"].isin(keep)]


def prices(tickers):
    cache = DATA / "gap_prices.parquet"
    have = pd.read_parquet(cache) if cache.exists() else pd.DataFrame()
    need = [t for t in tickers if t not in have.columns]
    for i in range(0, len(need), 80):
        chunk = need[i:i + 80]
        px = yf.download(chunk, start="2019-06-01", auto_adjust=True, progress=False,
                         threads=True)["Close"]
        if isinstance(px, pd.Series):
            px = px.to_frame(chunk[0])
        have = pd.concat([have, px], axis=1)
        print(f"prices {min(i + 80, len(need))}/{len(need)}", flush=True)
    have = have.loc[:, ~have.columns.duplicated()]
    have.to_parquet(cache)
    return have


def currency(t):
    try:
        return yf.Ticker(t).fast_info["currency"]
    except Exception:
        return None


def weekly_gbp(px, cur, fx):
    r = px.pct_change(fill_method=None)
    r[r.abs() > 0.15] = 0.0
    if cur in ("USD", "EUR"):
        f = fx[cur].reindex(r.index).ffill()
        r = (1 + r) * (f.shift(1) / f) - 1
    w = (1 + r.fillna(0)).resample("W-FRI").prod() - 1
    obs = px.resample("W-FRI").last().notna()
    return w.where(obs)[START:END]


def ann(grp, col, n):
    """Median annualised justETF total return across the index's share classes."""
    v = grp[col].dropna()
    return None if v.empty else ((1 + v.median() / 100) ** (1 / n) - 1) * 100


def main():
    d = load_funds()
    tick = sorted({f"{t}.L" for t in d["ticker"]} | set(DESK))
    px = prices(tick)
    fxp = yf.download(["GBPUSD=X", "GBPEUR=X"], start="2019-06-01", progress=False)["Close"]
    fx = pd.DataFrame({"USD": fxp["GBPUSD=X"], "EUR": fxp["GBPEUR=X"]})
    W = {}
    for t in DESK:
        W[t] = weekly_gbp(px[t], currency(t), fx)
    desk = sum(W[t] * w for t, w in DESK.items())
    n_weeks = len(desk)

    def stats(x):
        x = x.dropna()
        yrs = len(x) / 52
        return ((1 + x).prod() ** (1 / yrs) - 1) * 100, x.std() * 52 ** 0.5 * 100

    dR, dV = stats(desk)
    rows = []
    for ix, grp in d.groupby("index"):
        best, best_n, best_acc = None, 0, False
        for t, pol in grp.sort_values("inceptionDate")[["ticker", "distributionPolicy"]].values:
            col = f"{t}.L"
            if col not in px or px[col].dropna().empty:
                continue
            n = px[col][START:END].resample("W-FRI").last().notna().sum()
            acc = pol == "Accumulating" and n >= 0.9 * n_weeks
            if (acc and not best_acc) or (acc == best_acc and n > best_n):
                best, best_n, best_acc = col, n, acc
        if best is None or best_n < 0.9 * n_weeks:
            continue
        cur = currency(best)
        if cur not in ("GBP", "GBp", "USD", "EUR"):
            continue
        w = weekly_gbp(px[best], cur, fx)
        both = pd.concat([w, desk], axis=1, keys=["c", "d"]).dropna()
        cR, cV = stats(both["c"])
        mix = 0.9 * both["d"] + 0.1 * both["c"]
        mR, mV = stats(mix)
        dr, dv = stats(both["d"])
        sleeve_corr = {SLEEVES[s]: both["c"].corr(W[s].reindex(both.index)) for s in DESK}
        top = grp.sort_values(["ter", "fund_size_gbp_m"], ascending=[True, False])
        sized = top[top["fund_size_gbp_m"].fillna(0) >= 100]
        pick = (sized if len(sized) else top).iloc[0]
        rows.append({
            "index": ix, "market": grp["market"].dropna().iloc[0] if grp["market"].notna().any() else None,
            "strategy": "|".join(sorted({s for v in grp["strategy"].dropna() for s in v.split("|")})),
            "sector": "|".join(sorted({s for v in grp["sector"].dropna() for s in v.split("|")})),
            "theme": "|".join(sorted({s for v in grp["theme"].dropna() for s in v.split("|")})),
            "funds": len(grp), "total_gbp_m": grp["fund_size_gbp_m"].sum(),
            "oldest": grp["inceptionDate"].min(),
            "pick": pick["ticker"], "pick_name": pick["name"], "pick_ter": pick["ter"],
            "pick_size": pick["fund_size_gbp_m"], "pick_dist": pick["distributionPolicy"],
            "pick_5y": pick["fiveYearReturnCUR"],
            "yahoo": best, "yahoo_cur": cur, "yahoo_acc": best_acc,
            "tr3": ann(grp, "threeYearReturnCUR", 3), "tr5": ann(grp, "fiveYearReturnCUR", 5),
            "ret": cR, "vol": cV, "corr_desk": both["c"].corr(both["d"]),
            **{f"corr_{k}": v for k, v in sleeve_corr.items()},
            "max_sleeve_corr": max(sleeve_corr.values()),
            "add10_ret": mR - dr, "add10_vol": mV - dv,
        })
    out = pd.DataFrame(rows).sort_values("corr_desk")
    eq = pd.read_csv(DATA / "justetf_equity.csv").set_index("ticker")
    for n in (3, 5):
        col = "threeYearReturnCUR" if n == 3 else "fiveYearReturnCUR"
        desk_tr = sum(w * ((1 + eq.loc[t.replace(".L", "").replace("CUKX", "CSUKX"), col] / 100) ** (1 / n) - 1) * 100
                      for t, w in DESK.items())
        out[f"tr{n}_vs_desk"] = out[f"tr{n}"] - desk_tr
        print(f"desk {n}y total return {desk_tr:.2f}%/yr (justETF)")
    out.to_csv(DATA / "gap_scan.csv", index=False)
    print(f"desk {dR:.2f}%/yr vol {dV:.2f}% | scored {len(out)} indexes -> {DATA / 'gap_scan.csv'}")


if __name__ == "__main__":
    main()
