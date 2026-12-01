"""Multi-criteria decision analysis (MCDA) of stock/bond portfolios, GBP, monthly.

Universes (every universe crosses each stock/bond pair with WEIGHTS x RULES):
  etf13  real T212 ETFs, 2013-12 to 2026-10. Stocks SWDA, IGWD, VWRL x every clean bond ETF with data
         from 2013-12, plus each stock ETF alone.
  etf19  the same from 2019-06, which adds the GBP-hedged global and US bond ETFs.
  long   index data 1972-03 to 2026-10 (sixty_forty_variants.build). Stocks world / world hedged (USD part)
         x six bond options, plus stocks alone.
Stock weights 40 to 90% in steps of 10. Rebalance rules: never, monthly, quarterly, annual, band 5pp, band 10pp.
A band rule rebalances at a month end when the stock share is more than the band away from the target.

Criteria, in five families (sign: + higher is better, - lower is better):
  return      CAGR (+), trend growth = annualised OLS slope of log wealth on time (+), 5y rolling CAGR 5th pct (+)
  risk        volatility (-), downside deviation (-), max drawdown (+, as a negative number), Ulcer index (-),
              monthly CVaR 5% (+, as a negative number), longest time under water in months (-)
  efficiency  Sharpe (+), Sortino (+), Calmar (+)
  crisis      mean return in the 10 worst stock months (+), worst calendar year (+), 2022 return (+),
              correlation of the bond sleeve with stocks in months when stocks fell (-)
  robustness  block score = mean within-block Sharpe percentile over separate 3-year blocks (+),
              worst block percentile (+)

Methods:
  1. Pareto front on five headline criteria (CAGR, max drawdown, CVaR, crisis return, block score).
  2. Weights: family-equal (each family 20%, split equally inside), CRITIC (Diakoulaki et al. 1995),
     entropy (Shannon). CRITIC and entropy derive weights from the data alone.
  3. Aggregation: TOPSIS (Hwang and Yoon 1981) under each weight set, plus a Borda rank sum.
  4. SMAA-2 (Lahdelma, Hokkanen and Salminen 1998): 20,000 random family weights from a flat Dirichlet.
     Rank acceptability = share of weight draws in which a portfolio ranks first or in the top 5.

Usage: python3 research/mcda.py <t212 dir> <data dir> <out dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty_variants as sv  # noqa: E402
from etf_grid_score import run  # noqa: E402

CRIT = {  # name: (family, direction)
    "CAGR": ("return", 1), "trend_growth": ("return", 1), "roll5y_p5": ("return", 1),
    "vol": ("risk", -1), "downside_dev": ("risk", -1), "maxDD": ("risk", 1), "ulcer": ("risk", -1),
    "CVaR5": ("risk", 1), "underwater_m": ("risk", -1),
    "Sharpe": ("efficiency", 1), "Sortino": ("efficiency", 1), "Calmar": ("efficiency", 1),
    "crash10": ("crisis", 1), "worst_year": ("crisis", 1), "y2022": ("crisis", 1), "bond_corr_down": ("crisis", -1),
    "block_score": ("robustness", 1), "block_worst": ("robustness", 1),
}
HEADLINE = ["CAGR", "maxDD", "CVaR5", "crash10", "block_score"]
WEIGHTS = [0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RULES_ALL = ["never", "monthly", "quarterly", "annual", "band 5pp", "band 10pp"]
FX_EQ = {"SWDA": 0.96, "VWRL": 0.96, "IGWD": 0.0, "world": 0.96, "world hedged": 0.0}  # non-GBP share


def metrics(r: pd.Series, cash: pd.Series, eq: pd.Series, bond: pd.Series | None) -> dict:
    c = cash.reindex(r.index) / 12
    w = (1 + r).cumprod()
    T = len(r)
    ex = r - c
    dd = w / w.cummax() - 1
    down = np.minimum(ex, 0)
    under = (dd < 0).astype(int)
    runs = under.groupby((under != under.shift()).cumsum()).cumsum()
    roll = np.exp(np.log1p(r).rolling(60).sum() / 5) - 1
    yr = (1 + r).groupby(r.index.year).prod() - 1
    yr = yr[r.groupby(r.index.year).size() >= 6]
    worst = eq.reindex(r.index).nsmallest(10).index
    slope = np.polyfit(np.arange(T), np.log(w.values), 1)[0]
    out = {
        "CAGR": w.iloc[-1] ** (12 / T) - 1,
        "trend_growth": np.exp(slope * 12) - 1,
        "roll5y_p5": roll.dropna().quantile(0.05) if roll.notna().sum() > 12 else np.nan,
        "vol": r.std() * np.sqrt(12),
        "downside_dev": np.sqrt((down ** 2).mean()) * np.sqrt(12),
        "maxDD": dd.min(),
        "ulcer": np.sqrt((dd ** 2).mean()),
        "CVaR5": r[r <= r.quantile(0.05)].mean(),
        "underwater_m": int(runs.max()),
        "Sharpe": ex.mean() / ex.std() * np.sqrt(12),
        "Sortino": ex.mean() * 12 / (np.sqrt((down ** 2).mean()) * np.sqrt(12)),
        "Calmar": (w.iloc[-1] ** (12 / T) - 1) / abs(dd.min()) if dd.min() < 0 else np.nan,
        "crash10": r.loc[worst].mean(),
        "worst_year": yr.min(),
        "y2022": (1 + r.loc["2022"]).prod() - 1 if "2022" in r.index.year.astype(str) else np.nan,
        "bond_corr_down": np.nan,
    }
    if bond is not None:
        m = eq.reindex(r.index) < 0
        out["bond_corr_down"] = bond.reindex(r.index)[m].corr(eq.reindex(r.index)[m])
    return out


def block_scores(series: dict, cash: pd.Series, years: int = 3) -> pd.DataFrame:
    idx = next(iter(series.values())).index
    y0, y1 = idx[0].year, idx[-1].year
    rows = {}
    for y in range(y0, y1 + 1, years):
        a, b = str(y), str(min(y + years - 1, y1))
        col = {}
        for k, r in series.items():
            rr = r.loc[a:b]
            if len(rr) >= 12:
                ex = rr - cash.reindex(rr.index) / 12
                col[k] = ex.mean() / ex.std()
        rows[f"{a}-{b}"] = pd.Series(col)
    pct = pd.DataFrame(rows).rank(pct=True) * 100
    return pd.DataFrame({"block_score": pct.mean(axis=1), "block_worst": pct.min(axis=1)})


def pareto(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    x = np.column_stack([df[c].values * CRIT[c][1] for c in cols])  # higher is better
    x = np.nan_to_num(x, nan=-1e9)
    keep = np.ones(len(x), bool)
    for i in range(len(x)):
        if not keep[i]:
            continue
        dom = np.all(x >= x[i], axis=1) & np.any(x > x[i], axis=1)
        if dom.any():
            keep[i] = False
    return pd.Series(keep, index=df.index)


def norm(df: pd.DataFrame) -> pd.DataFrame:
    """Min-max to 0..1 with 1 = best, per criterion."""
    out = {}
    for c in CRIT:
        v = df[c] * CRIT[c][1]
        rng = v.max() - v.min()
        out[c] = (v - v.min()) / rng if rng > 0 else v * 0 + 0.5
    return pd.DataFrame(out, index=df.index).fillna(0.5)


def weights(n: pd.DataFrame) -> dict[str, pd.Series]:
    fam = pd.Series({c: CRIT[c][0] for c in CRIT})
    eqw = fam.map(1 / fam.value_counts()) / fam.nunique()
    sd = n.std()
    corr = n.corr().fillna(0)
    critic = sd * (1 - corr).sum()
    p = (n + 1e-9) / (n + 1e-9).sum()
    ent = -(p * np.log(p)).sum() / np.log(len(n))
    entropy = (1 - ent)
    return {"family": eqw, "CRITIC": critic / critic.sum(), "entropy": entropy / entropy.sum()}


def topsis(n: pd.DataFrame, w: pd.Series) -> pd.Series:
    v = n * w
    best, worst = v.max(), v.min()
    dp = np.sqrt(((v - best) ** 2).sum(axis=1))
    dm = np.sqrt(((v - worst) ** 2).sum(axis=1))
    return dm / (dp + dm)


def smaa(n: pd.DataFrame, draws: int = 20000, seed: int = 1, chunk: int = 500) -> pd.DataFrame:
    fam = pd.Series({c: CRIT[c][0] for c in CRIT})
    F = pd.DataFrame({f: n[fam[fam == f].index].mean(axis=1) for f in fam.unique()}).values
    W = np.random.default_rng(seed).dirichlet(np.ones(F.shape[1]), size=draws)
    first = np.zeros(len(F)); top5 = np.zeros(len(F)); rsum = np.zeros(len(F))
    for i in range(0, draws, chunk):
        S = F @ W[i:i + chunk].T  # alternatives x draws
        ranks = (-S).argsort(axis=0).argsort(axis=0) + 1
        first += (ranks == 1).sum(axis=1); top5 += (ranks <= 5).sum(axis=1); rsum += ranks.sum(axis=1)
    return pd.DataFrame({"smaa_p_first": first / draws * 100, "smaa_p_top5": top5 / draws * 100,
                         "smaa_mean_rank": rsum / draws}, index=n.index)


def evaluate(series: dict, legs: dict, eqref: pd.Series, cash: pd.Series, info: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = pd.DataFrame({k: metrics(r, cash, eqref, legs.get(k)) for k, r in series.items()}).T
    df = df.join(block_scores(series, cash))
    df = df.astype(float)
    n = norm(df)
    W = weights(n)
    for name, w in W.items():
        df[f"topsis_{name}"] = topsis(n, w)
    df["borda"] = sum(n[c].rank() for c in CRIT)
    df = df.join(smaa(n))
    df["pareto5"] = pareto(df, HEADLINE)
    df["pareto2"] = pareto(df, ["CAGR", "maxDD"])
    fam = pd.Series({c: CRIT[c][0] for c in CRIT})
    for f in fam.unique():
        df[f"fam_{f}"] = n[fam[fam == f].index].mean(axis=1) * 100
    df["rank_topsis_family"] = df["topsis_family"].rank(ascending=False).astype(int)
    df = df.join(info)
    return df.sort_values("topsis_family", ascending=False), {k: v.round(4).to_dict() for k, v in W.items()}


def etf_universe(t212: Path, cash: pd.Series, start: str, end: str = "2026-10"):
    R = pd.read_csv(t212 / "monthly_gbp.csv", index_col=0, parse_dates=True).loc[start:end]
    meta = pd.read_csv(t212 / "classes.csv").set_index("code")
    meta = meta[meta["ok"]]
    full = [c for c in meta.index if c in R and R[c].notna().all()]
    bds = [c for c in full if meta.loc[c, "sleeve"] == "bd"]
    eqs = ["SWDA", "IGWD", "VWRL"]
    m = R.index.month.values
    series, legs, info = {}, {}, {}
    for e in eqs:
        series[f"{e} 100%"] = R[e]
        info[f"{e} 100%"] = {"stocks": e, "bonds": "-", "bond_class": "-", "w": 1.0, "rule": "-", "fx_nonGBP": FX_EQ[e]}
        for b in bds:
            hedged = bool(meta.loc[b, "hedged"])
            for w in WEIGHTS:
                for rule in RULES_ALL:
                    k = f"{e} {round(w*100)}/{round(100-w*100)} {b} {rule}"
                    series[k] = pd.Series(run(R[e].values, R[b].values, m, w, rule), index=R.index)
                    legs[k] = R[b]
                    info[k] = {"stocks": e, "bonds": b, "bond_class": meta.loc[b, "cls"] + ("" if hedged else " [unhedged]"),
                               "w": w, "rule": rule, "fx_nonGBP": w * FX_EQ[e] + (1 - w) * (0.0 if hedged else 1.0),
                               "bond_name": meta.loc[b, "yname"], "isin": meta.loc[b, "isin"]}
    return series, legs, R["SWDA"], pd.DataFrame(info).T


def long_universe(data: Path):
    df, cash = sv.build(data)
    fx = sv.sf.fred(data, "DEXUSUK").reindex(df.index).ffill()
    us_s = sv.sf.fred(data, "IR3TIB01USM156N").reindex(df.index).ffill() / 100
    eqs = {"world": df["eq"],
           "world hedged": ((1 + df["eq"]) * (fx / fx.shift(1)) - 1 + (cash.shift(1) - us_s.shift(1)) / 12).fillna(df["eq"])}
    bfx = {"cash": 0, "gilt10": 0, "global10h": 0, "us10h": 0, "us10u": 1, "half": 0}
    m = df.index.month.values
    series, legs, info = {}, {}, {}
    for e, er in eqs.items():
        series[f"{e} 100%"] = er
        info[f"{e} 100%"] = {"stocks": e, "bonds": "-", "bond_class": "-", "w": 1.0, "rule": "-", "fx_nonGBP": FX_EQ[e]}
        for b in bfx:
            for w in WEIGHTS:
                for rule in RULES_ALL:
                    k = f"{e} {round(w*100)}/{round(100-w*100)} {b} {rule}"
                    series[k] = pd.Series(run(er.values, df[b].values, m, w, rule), index=df.index)
                    legs[k] = df[b]
                    info[k] = {"stocks": e, "bonds": b, "bond_class": b, "w": w, "rule": rule,
                               "fx_nonGBP": w * FX_EQ[e] + (1 - w) * bfx[b]}
    return series, legs, df["eq"], cash, pd.DataFrame(info).T


def main() -> None:
    t212, data, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    cash = pd.to_numeric(pd.read_csv(data / "fred_IR3TIB01GBM156N.csv", index_col=0, parse_dates=True).iloc[:, 0],
                         errors="coerce").dropna() / 100
    cash.index = cash.index + pd.offsets.MonthEnd(0)
    cash = cash.reindex(pd.date_range("1970-01-31", "2026-12-31", freq="ME")).ffill()
    weights_out = {}
    for name, start in (("etf13", "2013-12"), ("etf19", "2019-06")):
        s, l, eq, info = etf_universe(t212, cash, start)
        df, W = evaluate(s, l, eq, cash, info)
        df.to_csv(out / f"mcda_{name}.csv")
        weights_out[name] = W
        print(f"{name}: {len(df)} portfolios, Pareto-5 {int(df.pareto5.sum())}, Pareto-2 {int(df.pareto2.sum())}")
    s, l, eq, lcash, info = long_universe(data)
    df, W = evaluate(s, l, eq, lcash, info)
    df.to_csv(out / "mcda_long.csv")
    weights_out["long"] = W
    print(f"long: {len(df)} portfolios, Pareto-5 {int(df.pareto5.sum())}, Pareto-2 {int(df.pareto2.sum())}")
    pd.DataFrame({(u, k): v for u, d in weights_out.items() for k, v in d.items()}).to_csv(out / "mcda_weights.csv")


if __name__ == "__main__":
    main()
