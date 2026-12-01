"""Vectorised monthly backtest engine for SD channel timing rules on one equity asset.

Every rule runs for all start months at once. State per start: E (equity value),
G (gilt or cash pot value). Each month: incoming cash C arrives, the rule sets
E and G, then both grow by that month's returns.

The Z signal is strictly causal. At decision month t it uses only weekly closes
before the decision date, the same Welford log OLS as public/math.js.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd


# ---------------------------------------------------------------- signals

def causal_z(values: np.ndarray, window: int | None, warmup: int) -> np.ndarray:
    """Z of the last point against a log OLS line fitted on the trailing window (None = expanding)."""
    y = np.log(np.asarray(values, dtype=np.float64))
    n = len(y)
    k = np.arange(n, dtype=np.float64)
    cy = np.concatenate([[0.0], np.cumsum(y)])
    cyy = np.concatenate([[0.0], np.cumsum(y * y)])
    cky = np.concatenate([[0.0], np.cumsum(k * y)])
    ck = np.concatenate([[0.0], np.cumsum(k)])
    ckk = np.concatenate([[0.0], np.cumsum(k * k)])
    out = np.full(n, np.nan)
    for i in range(n):
        lo = 0 if window is None else max(0, i - window + 1)
        m = i - lo + 1
        if m < warmup or (window is not None and m < window):
            continue
        sy = cy[i + 1] - cy[lo]
        syy = cyy[i + 1] - cyy[lo]
        sky = cky[i + 1] - cky[lo]
        sk = ck[i + 1] - ck[lo]
        skk = ckk[i + 1] - ckk[lo]
        sxx = skk - sk * sk / m
        sxy = sky - sk * sy / m
        sdd = syy - sy * sy / m
        b = sxy / sxx
        a = (sy - b * sk) / m
        sse = max(sdd - b * sxy, 0.0)
        sd = np.sqrt(sse / (m - 1))
        out[i] = (y[i] - (a + b * i)) / sd if sd > 0 else 0.0
    return out


@dataclass
class Market:
    """Monthly decision grid."""
    dates: pd.DatetimeIndex
    re: np.ndarray          # equity return from decision t to t+1
    rg: np.ndarray          # park asset return from t to t+1
    z: dict[str, np.ndarray]  # signal variants, value known at decision t
    trend: np.ndarray       # month-end close / 10-month SMA - 1, known at t
    mom: np.ndarray         # 12m equity return minus 12m park return, known at t
    label: str = ""


def market_from_daily(daily: pd.DataFrame, eq_col: str, park_col: str, z_specs: dict[str, tuple[int | None, int]],
                      label: str) -> Market:
    daily = daily.dropna()
    eq = daily[eq_col]
    park = daily[park_col]
    # decision dates: first trading day of each month
    first = eq.groupby([eq.index.year, eq.index.month]).head(1).index
    P = eq.reindex(first).values
    Q = park.reindex(first).values
    re = np.append(P[1:] / P[:-1] - 1.0, np.nan)
    rg = np.append(Q[1:] / Q[:-1] - 1.0, np.nan)

    weekly = eq.resample("W-FRI").last().dropna()
    zs = {}
    for name, (win, warm) in z_specs.items():
        zw = pd.Series(causal_z(weekly.values, win, warm), index=weekly.index)
        # value at the last weekly close strictly before the decision date
        idx = np.searchsorted(weekly.index.values, first.values, side="left") - 1
        v = np.where(idx >= 0, zw.values[np.clip(idx, 0, None)], np.nan)
        zs[name] = v

    # month-end close strictly before decision date
    pos = np.searchsorted(eq.index.values, first.values, side="left") - 1
    M = np.where(pos >= 0, eq.values[np.clip(pos, 0, None)], np.nan)
    Mq = np.where(pos >= 0, park.values[np.clip(pos, 0, None)], np.nan)
    Ms = pd.Series(M)
    sma10 = Ms.rolling(10).mean().values
    trend = M / sma10 - 1.0
    mom = (Ms / Ms.shift(12)).values - (pd.Series(Mq) / pd.Series(Mq).shift(12)).values
    return Market(pd.DatetimeIndex(first), re, rg, zs, trend, mom, label)


def market_from_monthly(df: pd.DataFrame, z_specs: dict[str, tuple[int | None, int]], label: str) -> Market:
    """Shiller style monthly data: eq_ret[t] is return from t-1 to t. Decision at t uses data to t-1."""
    df = df.dropna(subset=["eq_ret", "bond_ret"])
    idx = df["eq_idx"].values
    re = np.append(df["eq_ret"].values[1:], np.nan)  # return t -> t+1
    rg = np.append(df["bond_ret"].values[1:], np.nan)
    zs = {}
    for name, (win, warm) in z_specs.items():
        zz = causal_z(idx, win, warm)
        zs[name] = np.concatenate([[np.nan], zz[:-1]])  # known at t from close t-1
    M = np.concatenate([[np.nan], idx[:-1]])
    Ms = pd.Series(M)
    trend = (Ms / Ms.rolling(10).mean() - 1.0).values
    bidx = np.cumprod(1.0 + df["bond_ret"].values)
    B = pd.Series(np.concatenate([[np.nan], bidx[:-1]]))
    mom = ((Ms / Ms.shift(12)) - (B / B.shift(12))).values
    return Market(pd.DatetimeIndex(df.index), re, rg, zs, trend, mom, label)


# ---------------------------------------------------------------- rules

@dataclass
class Rule:
    name: str
    family: str
    fn: Callable  # fn(ctx, E, G, C, st) -> (E, G)
    signal: str = "exp"
    params: dict = field(default_factory=dict)


class Ctx:
    __slots__ = ("t", "k", "z", "trend", "mom", "base")


def rule_dca():
    def fn(c, E, G, C, st):
        return E + C, G
    return Rule("DCA every month", "baseline", fn)


def rule_lump_now():
    def fn(c, E, G, C, st):
        return E + C + G, G * 0.0
    return Rule("Lump now", "baseline", fn)


def rule_gate(g: float, s: float | None, maxwait: int | None = None, signal: str = "exp"):
    """New cash to gilts when z >= g, else equity. Sweep the whole pot when z <= s or after maxwait months."""
    def fn(c, E, G, C, st):
        z = c.z
        to_eq = z < g
        E = E + np.where(to_eq, C, 0.0)
        G = G + np.where(to_eq, 0.0, C)
        sweep = np.zeros_like(E, dtype=bool) if s is None else (z <= s)
        if maxwait is not None:
            w = st.setdefault("wait", np.zeros_like(E))
            w[:] = np.where(G > 1e-12, w + 1, 0)
            sweep = sweep | (w > maxwait)
        E = E + np.where(sweep, G, 0.0)
        G = np.where(sweep, 0.0, G)
        if maxwait is not None:
            st["wait"][sweep] = 0
        return E, G
    sl = "never" if s is None else f"{s:+.1f}"
    mw = "" if maxwait is None else f", max wait {maxwait}m"
    return Rule(f"Gate {g:+.1f} / sweep {sl}{mw}", "gate", fn, signal, {"g": g, "s": s, "maxwait": maxwait})


def rule_ramp(lo: float, hi: float, s: float | None, signal: str = "exp"):
    """Share of new cash to equity falls linearly from 100% at z=lo to 0% at z=hi."""
    def fn(c, E, G, C, st):
        f = np.clip((hi - c.z) / (hi - lo), 0.0, 1.0)
        E = E + f * C
        G = G + (1.0 - f) * C
        if s is not None:
            sweep = c.z <= s
            E = E + np.where(sweep, G, 0.0)
            G = np.where(sweep, 0.0, G)
        return E, G
    sl = "never" if s is None else f"{s:+.1f}"
    return Rule(f"Ramp {lo:+.1f}..{hi:+.1f} / sweep {sl}", "ramp", fn, signal, {"lo": lo, "hi": hi, "s": s})


def rule_formula(beta: float, cap: float, z0: float, signal: str = "exp", n_months: int | None = None):
    """Buy base * exp(-beta * (z - z0)), capped, funded from the pot plus new cash.

    DCA: base = the monthly contribution. Lump: base = lump / n_months (beta=0 gives a plain stagger).
    """
    def fn(c, E, G, C, st):
        A = G + C
        if n_months is None:
            base = C
        else:
            base = st.setdefault("base", None)
            if base is None:
                st["base"] = np.where(C > 0, C / n_months, 0.0)
            st["base"] = np.where(C > 0, C / n_months, st["base"])
            base = st["base"]
        mult = np.minimum(np.exp(-beta * (c.z - z0)), cap)
        buy = np.minimum(base * mult, A)
        return E + buy, A - buy
    if n_months is None:
        nm = f"Formula exp(-{beta:.2f}(z{-z0:+.1f})) cap {cap:g}x"
    elif beta == 0:
        nm = f"Stagger {n_months}m"
    else:
        nm = f"Stagger {n_months}m x exp(-{beta:.2f}(z{-z0:+.1f})) cap {cap:g}x"
    fam = "formula" if n_months is None else ("stagger" if beta == 0 else "stagger_z")
    return Rule(nm, fam, fn, signal, {"beta": beta, "cap": cap, "z0": z0, "n": n_months})


def rule_tactical(g_out: float, g_in: float, w_out: float = 0.0, signal: str = "exp"):
    """Whole portfolio: equity weight w_out once z >= g_out, back to 100% once z <= g_in."""
    def fn(c, E, G, C, st):
        inn = st.setdefault("in", np.ones_like(E, dtype=bool))
        z = c.z
        go_out = inn & (z >= g_out)
        go_in = (~inn) & (z <= g_in)
        inn = (inn & ~go_out) | go_in
        st["in"] = inn
        T = E + G + C
        w = np.where(inn, 1.0, w_out)
        return w * T, (1.0 - w) * T
    return Rule(f"Switch out {g_out:+.1f} / in {g_in:+.1f} / hold {w_out:.0%}", "switch", fn, signal,
                {"g_out": g_out, "g_in": g_in, "w_out": w_out})


def rule_trend_cash():
    """New cash only: park when price < 10m SMA, sweep pot when price > 10m SMA."""
    def fn(c, E, G, C, st):
        up = c.trend > 0
        return np.where(up, E + C + G, E), np.where(up, 0.0, G + C)
    return Rule("Trend 10m SMA, new cash only", "trend", fn)


def rule_trend_switch():
    def fn(c, E, G, C, st):
        T = E + G + C
        up = c.trend > 0
        return np.where(up, T, 0.0), np.where(up, 0.0, T)
    return Rule("Trend 10m SMA, whole portfolio", "trend", fn)


def rule_mom_switch():
    def fn(c, E, G, C, st):
        T = E + G + C
        up = c.mom > 0
        return np.where(up, T, 0.0), np.where(up, 0.0, T)
    return Rule("12m momentum vs gilts, whole portfolio", "trend", fn)


def rule_sd_trend(g_out: float, g_in: float, signal: str = "exp"):
    """Whole portfolio: exit only when z >= g_out AND price < 10m SMA. Re-enter when price > SMA or z <= g_in."""
    def fn(c, E, G, C, st):
        inn = st.setdefault("in", np.ones_like(E, dtype=bool))
        go_out = inn & (c.z >= g_out) & (c.trend < 0)
        go_in = (~inn) & ((c.trend > 0) | (c.z <= g_in))
        inn = (inn & ~go_out) | go_in
        st["in"] = inn
        T = E + G + C
        return np.where(inn, T, 0.0), np.where(inn, 0.0, T)
    return Rule(f"SD+trend: out z>={g_out:+.1f} and below SMA / in {g_in:+.1f} or above SMA", "sd_trend", fn, signal,
                {"g_out": g_out, "g_in": g_in})


# ---------------------------------------------------------------- runner

def run(rule: Rule, mk: Market, starts: np.ndarray, H: int, mode: str, record: bool = False,
        borrow_spread: float = 0.01) -> dict[str, np.ndarray]:
    """Run one rule for every start index in `starts` over H months. mode: 'dca' or 'lump'.

    record=True also returns per-month paths of value, TWR index and gilt share (use with one start).
    """
    S = len(starts)
    path_v, path_twr, path_g = [], [], []
    E = np.zeros(S)
    G = np.zeros(S)
    st: dict = {}
    logtwr = np.zeros(S)
    peak = np.zeros(S)
    mdd = np.zeros(S)
    sx = np.zeros(S)
    sxx = np.zeros(S)
    gil = np.zeros(S)
    sumE = np.zeros(S)
    sumV = np.zeros(S)
    z_all = mk.z[rule.signal]
    c = Ctx()
    t0 = int(starts.min())
    t1 = int(starts.max()) + H
    for t in range(t0, t1):
        k = t - starts
        act = (k >= 0) & (k < H)
        if not act.any():
            continue
        if mode == "dca":
            C = np.where(act, 1.0, 0.0)
        else:
            C = np.where(act & (k == 0), 1.0, 0.0)
        c.t, c.k = t, k
        c.z = np.full(S, z_all[t])
        c.trend = np.full(S, mk.trend[t])
        c.mom = np.full(S, mk.mom[t])
        E2, G2 = rule.fn(c, E, G, C, st)
        E = np.where(act, E2, E)
        G = np.where(act, G2, G)
        V = E + G
        re, rg = mk.re[t], mk.rg[t]
        rgv = rg + np.where(G < 0, borrow_spread / 12.0, 0.0)  # borrowing costs the park rate plus a spread
        with np.errstate(invalid="ignore", divide="ignore"):
            rp = np.where(V > 0, (E * (1 + re) + G * (1 + rgv)) / V - 1.0, rg)
            wg = np.where(V > 0, G / V, 1.0)
        sumE = np.where(act, sumE + E, sumE)
        sumV = np.where(act, sumV + V, sumV)
        E = np.where(act, E * (1 + re), E)
        G = np.where(act, G * (1 + rgv), G)
        lr = np.log1p(rp)
        logtwr = np.where(act, logtwr + lr, logtwr)
        peak = np.where(act, np.maximum(peak, logtwr), peak)
        mdd = np.where(act, np.minimum(mdd, logtwr - peak), mdd)
        ex = rp - rg
        sx = np.where(act, sx + ex, sx)
        sxx = np.where(act, sxx + ex * ex, sxx)
        gil = np.where(act, gil + wg, gil)
        if record:
            path_v.append(float((E + G)[0]))
            path_twr.append(float(np.exp(logtwr[0])))
            path_g.append(float(wg[0]))
    mean = sx / H
    sd = np.sqrt(np.maximum(sxx / H - mean * mean, 1e-18))
    return {
        "V": E + G,
        "twr_cagr": np.exp(logtwr * 12.0 / H) - 1.0,
        "mdd": np.exp(mdd) - 1.0,
        "sharpe": mean / sd * np.sqrt(12.0),
        "gilt_share": gil / H,
        "eq_time": 1.0 - gil / H,
        "eq_value": sumE / np.maximum(sumV, 1e-12),
        "path_v": np.array(path_v),
        "path_twr": np.array(path_twr),
        "path_g": np.array(path_g),
    }


def irr_dca(V: np.ndarray, H: int) -> np.ndarray:
    """Annual IRR for 1 per month paid at months 0..H-1, value V at month H."""
    lo = np.full_like(V, -0.99 / 12)
    hi = np.full_like(V, 0.10)
    kk = np.arange(H, 0, -1, dtype=np.float64)
    for _ in range(80):
        mid = (lo + hi) / 2
        fv = ((1 + mid[:, None]) ** kk[None, :]).sum(axis=1)
        lo = np.where(fv < V, mid, lo)
        hi = np.where(fv >= V, mid, hi)
    return (1 + (lo + hi) / 2) ** 12 - 1


def rule_static(w: float):
    """Benchmark: rebalance the whole portfolio to a fixed equity weight every month."""
    def fn(c, E, G, C, st):
        T = E + G + C
        return w * T, (1.0 - w) * T
    return Rule(f"Static {w:.0%} equity / {1-w:.0%} gilts", "static", fn, params={"w": w})


def rule_tilt(a: float, b: float, lo: float, hi: float, signal: str = "exp"):
    """Whole portfolio equity weight w = clip(a - b*z, lo, hi), rebalanced monthly. hi > 1 borrows."""
    def fn(c, E, G, C, st):
        T = E + G + C
        w = np.clip(a - b * c.z, lo, hi)
        return w * T, (1.0 - w) * T
    return Rule(f"Tilt {a:.2f} - {b:.2f}z in [{lo:.0%}, {hi:.0%}]", "tilt", fn, signal, {"a": a, "b": b, "lo": lo, "hi": hi})
