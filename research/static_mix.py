"""Fixed-mix benchmarks, so drawdown cuts from timing rules can be compared with plain de-risking.
Usage: python3 research/static_mix.py <out_dir>"""
import pickle, sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
from grid import full_period, rolling
OUT = Path(sys.argv[1])
W, U = pickle.load(open(OUT / "markets.pkl", "rb"))
pd.set_option("display.width", 250)
rules = [en.rule_dca()] + [en.rule_static(w) for w in (0.9, 0.8, 0.75, 0.7, 0.6, 0.5)] + [
    en.rule_trend_switch(), en.rule_sd_trend(0.5, -1.0, "exp"), en.rule_sd_trend(0.5, -1.0, "r10"),
    en.rule_sd_trend(1.0, 0.0, "r10"), en.rule_sd_trend(1.5, 0.0, "r10"), en.rule_gate(0.5, None, signal="r10")]
for mk, tag in ((W, "world"),):
    fp = full_period(mk, rules, "exp", "dca")
    h1 = full_period(mk, rules, "exp", "dca", hi="2004-01-01")
    h2 = full_period(mk, rules, "exp", "dca", lo="2004-01-01")
    out = fp[["rule", "irr", "irr_vs_base", "sharpe", "mdd", "gilt_share"]].copy()
    out["h1_irr_vs"] = h1["irr_vs_base"].values; out["h2_irr_vs"] = h2["irr_vs_base"].values
    out["h1_mdd"] = h1["mdd"].values; out["h2_mdd"] = h2["mdd"].values
    for c in ["irr", "irr_vs_base", "mdd", "gilt_share", "h1_irr_vs", "h2_irr_vs", "h1_mdd", "h2_mdd"]:
        out[c] = (out[c] * 100).round(2)
    out["sharpe"] = out["sharpe"].round(3)
    print(f"DCA {tag} {fp['from'][0]} -> {fp['to'][0]}"); print(out.to_string(index=False))
    out.to_csv(OUT / f"static_{tag}_dca.csv", index=False)
    for H in (60, 120):
        lp = rolling(mk, [en.rule_lump_now()] + rules[1:], "exp", "lump", H)
        lp = lp[["rule", "median_cagr", "mean_cagr", "p05_cagr", "mean_ratio", "win_rate", "median_sharpe", "median_mdd", "worst_mdd", "gilt_share"]]
        for c in lp.columns[1:]:
            if c != "median_sharpe": lp[c] = (lp[c] * 100).round(1)
        lp["median_sharpe"] = lp["median_sharpe"].round(2)
        print(f"\nLUMP {tag} H={H//12}y"); print(lp.to_string(index=False))
        lp.to_csv(OUT / f"static_{tag}_lump{H}.csv", index=False)
