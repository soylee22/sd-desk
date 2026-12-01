"""Check the 'rolling 5y line, cash park, gate +g, gobble at s' variant on SWDA, world GBP and US.
Usage: python3 research/gobble_check.py <data_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
from grid import full_period, rolling
D = Path(sys.argv[1])
rd = lambda f: pd.to_numeric(pd.read_csv(D / f, index_col=0, parse_dates=True).iloc[:, 0], errors="coerce").dropna()

def cash_index(days):
    rate = rd("fred_IR3TIB01GBM156N.csv") / 100.0
    rt = rate.reindex(days.union(rate.index)).ffill().reindex(days).bfill().values
    dt = np.concatenate([[0.0], np.diff(days.values).astype("timedelta64[D]").astype(float) / 365.25])
    return pd.Series(np.exp(np.cumsum(np.log1p(rt * dt))), index=days)

s = rd("SWDA.L.csv").loc["2009-11-06":]
r = s.pct_change(); s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
ig = rd("IGLS.L.csv")
sw = pd.concat([s.rename("eq"), ig.rename("gilt")], axis=1).ffill().dropna()
sw["cash"] = cash_index(sw.index)
wd = pd.read_csv(D / "world_daily.csv", index_col=0, parse_dates=True).rename(columns={"world_gbp_tr": "eq", "park_tr": "gilt"})
wd["cash"] = cash_index(wd.index)
specs = {"r5": (260, 260), "exp": (None, 104)}

def rules(sig):
    R = [en.rule_dca()]
    for g in (0.5, 1.0, 1.5):
        for sv in (0.0, -0.5, -1.0):
            R.append(en.rule_gate(g, sv, signal=sig))
    return R

rows = []
def run(label, mk, sig, lo=None, hi=None):
    mk.z.setdefault("exp", mk.z.get("exp", mk.z[sig]))
    fp = full_period(mk, rules(sig), sig, "dca", lo=lo, hi=hi)
    n = fp.months[0]
    for x in fp.itertuples():
        if x.rule == "DCA every month":
            continue
        rows.append({"test": label, "Z line": sig, "period": f"{x._11[:7]}..{x.to[:7]}" if False else f"{fp['from'][0][:7]} to {fp['to'][0][:7]}",
                     "rule": x.rule.replace("Gate ", "park >= ").replace(" / sweep ", ", gobble <= "),
                     "vs DCA pp/yr": round(x.irr_vs_base * 100, 2), "end value vs DCA %": round(x.V_vs_base * 100, 2),
                     "GBP vs DCA at 1000/m": round(x.V_vs_base * fp.V[0] * 1000), "avg parked %": round(x.gilt_share * 100, 1)})

for park in ("cash", "gilt"):
    mk = en.market_from_daily(sw, "eq", park, specs, "SWDA")
    run(f"SWDA, park {park}", mk, "r5")
    if park == "cash":
        run("SWDA, park cash", mk, "exp", lo="2014-11-01")
mkw = en.market_from_daily(wd, "eq", "cash", specs, "World")
run("World, park cash", mkw, "r5", lo="1977-02-01")
run("World, park cash", mkw, "r5", lo="1977-02-01", hi="2002-01-01")
run("World, park cash", mkw, "r5", lo="2002-01-01")
run("World, park cash", mkw, "r5", lo="1999-01-01")
run("World, park cash", mkw, "r5", lo="2014-11-01")
us = pd.read_csv(D / "us_monthly.csv", index_col=0, parse_dates=True)
mku = en.market_from_monthly(us, {"r5": (60, 60), "exp": (None, 120)}, "US")
run("US, park 10y bonds", mku, "r5", lo="1877-02-01")
run("US, park 10y bonds", mku, "r5", lo="1877-02-01", hi="1950-01-01")
run("US, park 10y bonds", mku, "r5", lo="1950-01-01")
df = pd.DataFrame(rows)
df.to_csv(D / "gobble_check.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 300)
piv = df.pivot_table(index="rule", columns=["test", "period", "Z line"], values="vs DCA pp/yr", sort=False)
for (t, p, z), col in piv.items():
    pass
for key, g in df.groupby(["test", "period", "Z line"], sort=False):
    print(f"\n{key[0]} | {key[1]} | Z line {'rolling 5y' if key[2]=='r5' else 'expanding'}")
    print(g[["rule", "vs DCA pp/yr", "end value vs DCA %", "GBP vs DCA at 1000/m", "avg parked %"]].to_string(index=False))
