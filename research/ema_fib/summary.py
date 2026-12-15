"""Print the headline tables from research/data/ema_fib_monthly.csv."""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
df = pd.read_csv(ROOT / "research" / "data" / "ema_fib_monthly.csv")
pd.set_option("display.width", 220, "display.max_columns", 30, "display.max_colwidth", 34)

DESK = ["CSP1.L", "CUKX.L", "SJPA.L", "SEMA.L", "IGL5.L"]
cols = ["ticker", "name", "months", "stack", "above_n", "emas_valid", "dist50", "dist200",
        "ribbon_score", "fib_dir", "fib_r", "fib_label", "hi_date", "lo_date"]

print("rows", len(df), "| groups", df["group"].value_counts().to_dict())
print("\nEMA valid count:", df["emas_valid"].value_counts().sort_index().to_dict())
print("\nDesk sleeves")
print(df[df.ticker.isin(DESK)][cols].round(2).to_string(index=False))

print("\nStack by group (share of rows)")
print(pd.crosstab(df["group"], df["stack"], normalize="index").round(2))
print("\nFib label by group (share of rows)")
print(pd.crosstab(df["group"], df["fib_label"], normalize="index").round(2))

full = df[df.emas_valid == 5]
setup = full[(full.fib_dir == "Uptrend") & (full.fib_label == "Buy zone") & (full.dist200 > 0)]
print(f"\nUptrend + Fib buy zone + above EMA 200 (all 5 EMAs live): {len(setup)}")
print(setup.sort_values("fib_r", ascending=False)[cols].round(2).head(25).to_string(index=False))
