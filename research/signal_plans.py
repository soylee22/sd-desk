"""Backtest 3Sig, 6Sig and 9Sig against fixed-weight portfolios, GBP, monthly steps with quarterly signals.

Signal rules (Jason Kelly, The 3% Signal, 2015). At each quarter end:
1. Signal line = stock balance after last quarter's action x (1 + g) + half of this quarter's contribution.
   g = 3% (3Sig). 6Sig and 9Sig use the same rules with g = 6% and 9%. The book does not define 6Sig or 9Sig.
2. Stock balance below the line: buy the gap with money from the bond fund. The bond balance caps the buy.
   Stock balance above the line: sell the excess into the bond fund.
3. After a sell, if bonds are at or above the trigger (target + 10pp, 30% for the book's 80/20), set a flag.
   On the next buy signal, move bonds above the target share into stocks.
4. "30 down, stick around": if the trigger index closes a quarter more than 30% below its highest quarterly
   close of the previous 2 years, ignore the next 4 sell signals, for at most 2 years.
The other half of each contribution goes to the bond fund. Trading cost: 0.05% of each amount traded.

Benchmarks: fixed weight at the start ratio (annual and quarterly rebalance), fixed weight at the signal
plan's own average stock share (annual), and the stock fund alone.

Universes:
  etf14  real ETFs, 2014-07 to 2026-10: SWDA, VWRL, IGWD, ISP6 (S&P 600 small cap), R2SC (Russell 2000),
         XS2D (2x S&P 500) x IBTS, IGLS, IGLT, SUSD
  etf18  real ETFs, 2018-08 to 2026-10: adds WLDS (MSCI World Small Cap) and IBTG (GBP-hedged 1-3y UST)
  long   index data, 1972-03 to 2026-10: world, synthetic 2x world x cash, half, global10h, us10h, us10u, gilt10
Synthetic 2x world: daily 2 x MSCI World return in USD, minus 1 x US 3m rate + 0.25% financing, minus
0.6% fees a year, then converted to GBP. Amundi MSCI World 2x (LVWC) has no usable price history.

Usage: python3 research/signal_plans.py <t212 dir> <data dir> <out dir> [rolling]
       "rolling" runs only the rolling 20-year check (rolling_check).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import mcda  # noqa: E402
import sixty_forty_variants as sv  # noqa: E402

COST = 0.0005
STARTS = [0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
GROWTH = {"3Sig": 0.03, "6Sig": 0.06, "9Sig": 0.09}
NEW = {"ISP6": "ISP6.L", "R2SC": "R2SC.L", "WLDS": "WLDS.L", "XS2D": "XS2D.L"}
LEV = {"XS2D": 2.0, "world 2x": 2.0}


def ksig(rs, rb, idx_q, months, g, s0, contrib=0.0, stick=True):
    """Returns (monthly returns or None, value path, stock share path, stats)."""
    S, B = s0, 1.0 - s0
    base = S
    target_b, trig_b = 1.0 - s0, 1.0 - s0 + 0.10
    flag, ignore, stick_left_q = False, 0, 0
    qhist = []
    vals, shares, flows = [], [], []
    short_q = 0
    for i, (a, b, m) in enumerate(zip(rs, rb, months)):
        S *= 1 + a
        B *= 1 + b
        flow = 0.0
        if m in (3, 6, 9, 12):
            if contrib:
                B += contrib
                flow = contrib
            line = base * (1 + g) + contrib / 2
            diff = line - S
            if diff > 0:
                amt = min(diff, B)
                if amt < diff - 1e-12:
                    short_q += 1
                S += amt * (1 - COST)
                B -= amt
                if flag:
                    tot = S + B
                    extra = B - target_b * tot
                    if extra > 0:
                        S += extra * (1 - COST)
                        B -= extra
                    flag = False
            elif diff < 0:
                if ignore > 0:
                    ignore -= 1
                else:
                    S += diff
                    B += -diff * (1 - COST)
                    if B / (S + B) >= trig_b:
                        flag = True
            base = S
            # 30 down, stick around (checked on quarterly closes of the trigger index)
            q = idx_q[i]
            if stick and len(qhist) and q < 0.7 * max(qhist[-8:]) and stick_left_q == 0:
                ignore, stick_left_q = 4, 8
            elif stick_left_q > 0:
                stick_left_q -= 1
                if stick_left_q == 0:
                    ignore = 0
            qhist.append(q)
        vals.append(S + B)
        shares.append(S / (S + B))
        flows.append(flow)
    return np.array(vals), np.array(shares), np.array(flows), short_q


def fixed(rs, rb, months, w, rule, contrib=0.0):
    S, B = w, 1 - w
    vals, shares, flows = [], [], []
    for a, b, m in zip(rs, rb, months):
        S *= 1 + a
        B *= 1 + b
        flow = 0.0
        q = m in (3, 6, 9, 12)
        if contrib and q:
            S += contrib * w
            B += contrib * (1 - w)
            flow = contrib
        tot = S + B
        if (rule == "annual" and m == 12) or (rule == "quarterly" and q):
            tr = abs(S - w * tot)
            tot -= COST * 2 * tr
            S, B = w * tot, (1 - w) * tot
        vals.append(S + B)
        shares.append(S / (S + B))
        flows.append(flow)
    return np.array(vals), np.array(shares), np.array(flows)


def to_returns(vals, flows, idx):
    prev = np.r_[1.0, vals[:-1]]
    return pd.Series((vals - flows) / prev - 1, index=idx)


def irr(vals, flows):
    """Money-weighted annual return for start 1 + quarterly flows."""
    cf = np.r_[-1.0, -flows]
    cf[-1] += vals[-1]
    lo, hi = -0.99, 1.0
    for _ in range(200):
        r = (lo + hi) / 2
        npv = np.sum(cf / (1 + r) ** np.arange(len(cf)))
        lo, hi = (r, hi) if npv > 0 else (lo, r)
    return (1 + r) ** 12 - 1


def fetch_new(t212: Path, cache: Path) -> pd.DataFrame:
    if cache.exists():
        return pd.read_csv(cache, index_col=0, parse_dates=True)
    import etf_grid_data as gd
    fx = {p[3:6]: gd.hist(p)[0] for p in ("GBPUSD=X", "GBPEUR=X")}
    cols = {}
    for code, sym in NEW.items():
        s, cur, _ = gd.hist(sym)
        if cur == "GBp":
            s = s / 100
        elif cur in fx:
            s = s / fx[cur].reindex(s.index.union(fx[cur].index)).ffill().reindex(s.index)
        s, _ = gd.clean(s)
        cols[code] = s.iloc[21:]
    px = pd.DataFrame(cols)
    m = px.resample("ME").last().pct_change(fill_method=None)
    m.to_csv(cache)
    return m


def synth_2x(data: Path) -> pd.Series:
    d = pd.read_csv(data / "world_daily.csv", index_col=0, parse_dates=True)["world_gbp_tr"]
    fx = sv.sf.fred(data, "DEXUSUK")
    fx = fx.reindex(fx.index.union(d.index)).ffill().reindex(d.index)
    us = sv.sf.fred(data, "IR3TIB01USM156N") / 100
    us = us.reindex(us.index.union(d.index)).ffill().reindex(d.index)
    usd = d * fx
    r = usd.pct_change()
    dt = d.index.to_series().diff().dt.days.fillna(1).values / 365.25
    lev = 2 * r - (us.shift(1) + 0.0025) * dt - 0.006 * dt
    gbp = (1 + lev) * (fx.shift(1) / fx) - 1
    lvl = (1 + gbp.fillna(0)).cumprod()
    return lvl.resample("ME").last().pct_change()


def build_universe(stocks: dict, bonds: dict, idx: pd.Series, cash: pd.Series, eqref: pd.Series, contrib: float):
    months = idx.index.month.values
    series, legs, info, extra = {}, {}, {}, {}
    for en, er in stocks.items():
        lv = LEV.get(en, 1.0)
        k = f"{en} 100%"
        series[k] = er
        info[k] = {"stocks": en, "bonds": "-", "plan": "stocks only", "start": 1.0, "avg_share": 1.0, "avg_eff_equity": lv}
        for bn, br in bonds.items():
            for s0 in STARTS:
                tag = f"{en} {round(s0*100)}/{round(100-s0*100)} {bn}"
                runs = {}
                for p, g in GROWTH.items():
                    v, sh, fl, short = ksig(er.values, br.values, idx.values, months, g, s0)
                    runs[p] = (v, sh, fl, short)
                for p, (v, sh, fl, short) in runs.items():
                    k = f"{tag} {p}"
                    series[k] = to_returns(v, fl, er.index)
                    legs[k] = br
                    info[k] = {"stocks": en, "bonds": bn, "plan": p, "start": s0, "avg_share": sh.mean(),
                               "avg_eff_equity": sh.mean() * lv, "end_share": sh[-1], "short_quarters": short}
                    wm = round(sh.mean(), 2)
                    km = f"{tag} fixed {round(wm*100)}% annual (matches {p})"
                    v2, sh2, fl2 = fixed(er.values, br.values, months, wm, "annual")
                    series[km] = to_returns(v2, fl2, er.index)
                    legs[km] = br
                    info[km] = {"stocks": en, "bonds": bn, "plan": f"fixed, matches {p}", "start": wm,
                                "avg_share": sh2.mean(), "avg_eff_equity": sh2.mean() * lv, "matches": k}
                    if contrib:
                        vc, shc, flc, shortc = ksig(er.values, br.values, idx.values, months, GROWTH[p], s0, contrib)
                        vf, _, flf = fixed(er.values, br.values, months, s0, "quarterly", contrib)
                        vm, _, flm = fixed(er.values, br.values, months, round(shc.mean(), 2), "quarterly", contrib)
                        extra[k] = {"irr_plan": irr(vc, flc), "irr_fixed_start_q": irr(vf, flf), "irr_fixed_matched_q": irr(vm, flm),
                                    "avg_share_contrib": shc.mean(),
                                    "end_plan": vc[-1], "end_fixed": vf[-1], "short_q_contrib": shortc}
                for rule in ("annual", "quarterly"):
                    k = f"{tag} fixed {rule}"
                    v, sh, fl = fixed(er.values, br.values, months, s0, rule)
                    series[k] = to_returns(v, fl, er.index)
                    legs[k] = br
                    info[k] = {"stocks": en, "bonds": bn, "plan": f"fixed {rule}", "start": s0,
                               "avg_share": sh.mean(), "avg_eff_equity": sh.mean() * lv}
    df, W = mcda.evaluate(series, legs, eqref, cash, pd.DataFrame(info).T)
    if extra:
        df = df.join(pd.DataFrame(extra).T)
    return df


def main() -> None:
    t212, data, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    cash = pd.to_numeric(pd.read_csv(data / "fred_IR3TIB01GBM156N.csv", index_col=0, parse_dates=True).iloc[:, 0],
                         errors="coerce").dropna() / 100
    cash.index = cash.index + pd.offsets.MonthEnd(0)
    cash = cash.reindex(pd.date_range("1970-01-31", "2026-12-31", freq="ME")).ffill()
    R = pd.read_csv(t212 / "monthly_gbp.csv", index_col=0, parse_dates=True)
    R = R.join(fetch_new(t212, out / "new_prices_monthly.csv"), how="left")
    contrib = 0.025  # 2.5% of the starting balance each quarter (book example: $1,215 a quarter on $10,000)
    for name, (a, b, eqs, bds) in {
        "etf14": ("2014-07", "2026-10", ["SWDA", "VWRL", "IGWD", "ISP6", "R2SC", "XS2D"], ["IBTS", "IGLS", "IGLT", "SUSD"]),
        "etf18": ("2018-08", "2026-10", ["SWDA", "IGWD", "ISP6", "R2SC", "WLDS", "XS2D"], ["IBTS", "IBTG", "IGLS", "SUSD"]),
    }.items():
        X = R.loc[a:b]
        miss = [c for c in eqs + bds if X[c].isna().any()]
        if miss:
            print(name, "missing months for", miss, X[miss].isna().sum().to_dict())
        X = X[eqs + bds].dropna()
        idx = (1 + X["SWDA"]).cumprod()
        df = build_universe({e: X[e] for e in eqs}, {b_: X[b_] for b_ in bds}, idx, cash, X["SWDA"], contrib)
        df.to_csv(out / f"sig_{name}.csv")
        print(name, len(df), f"{X.index[0]:%Y-%m} to {X.index[-1]:%Y-%m}")
    df_l, lcash = sv.build(data)
    w2 = synth_2x(data).reindex(df_l.index)
    stocks = {"world": df_l["eq"], "world 2x": w2}
    bonds = {b_: df_l[b_] for b_ in ["cash", "half", "global10h", "us10h", "us10u", "gilt10"]}
    idx = (1 + df_l["eq"]).cumprod()
    df = build_universe(stocks, bonds, idx, lcash, df_l["eq"], contrib)
    df.to_csv(out / "sig_long.csv")
    print("long", len(df))


if __name__ == "__main__" and not (len(sys.argv) > 4 and sys.argv[4] == "rolling"):
    main()


def rolling_check(data: Path, out: Path, years: int = 20) -> pd.DataFrame:
    """Start each plan every January from 1972 to (2026 - years) and compare with a fixed weight at the
    plan's own average stock share over the same window. Removes the effect of one starting date."""
    df_l, _ = sv.build(data)
    w2 = synth_2x(data).reindex(df_l.index)
    stocks = {"world": df_l["eq"], "world 2x": w2}
    rows = []
    for y0 in range(1972, 2027 - years):
        sub = df_l.loc[f"{y0}-01":f"{y0 + years - 1}-12"]
        months = sub.index.month.values
        idx = (1 + sub["eq"]).cumprod().values
        for en, er_all in stocks.items():
            er = er_all.reindex(sub.index).values
            for bn in ["cash", "half", "global10h", "us10h", "us10u"]:
                br = sub[bn].values
                for s0 in STARTS:
                    for p, g in GROWTH.items():
                        v, sh, fl, short = ksig(er, br, idx, months, g, s0)
                        wm = round(sh.mean(), 2)
                        v2, sh2, _ = fixed(er, br, months, wm, "annual")
                        def dd(v):
                            return (v / np.maximum.accumulate(v) - 1).min()
                        T = len(v)
                        rows.append({"start_year": y0, "stocks": en, "bonds": bn, "start": s0, "plan": p,
                                     "avg_share": sh.mean(), "short_q": short,
                                     "cagr_plan": v[-1] ** (12 / T) - 1, "cagr_fixed": v2[-1] ** (12 / T) - 1,
                                     "dd_plan": dd(v), "dd_fixed": dd(v2)})
    r = pd.DataFrame(rows)
    r.to_csv(out / f"sig_rolling_{years}y.csv", index=False)
    return r


if __name__ == "__main__" and len(sys.argv) > 4 and sys.argv[4] == "rolling":
    rolling_check(Path(sys.argv[2]), Path(sys.argv[3]))
