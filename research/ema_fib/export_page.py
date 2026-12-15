"""Write research/ema_fib_page/data.json from research/data/ema_fib_monthly.csv."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
df = pd.read_csv(ROOT / "research" / "data" / "ema_fib_monthly.csv")
LENS = [50, 100, 150, 200, 250]


def num(v, nd=2):
    return None if pd.isna(v) else round(float(v), nd)


rows = []
for r in df.itertuples(index=False):
    valid = [n for n in LENS if not pd.isna(getattr(r, f"ema{n}"))]
    slow = valid[-1] if valid else None
    rows.append([
        r.ticker, r.name, r.group, r.sector if isinstance(r.sector, str) else "", int(r.months),
        r.stack_partial, int(r.above_n), int(r.emas_valid),
        num(r.dist50, 1), num(r.dist200, 1), slow, num(getattr(r, f"dist{slow}"), 1) if slow else None,
        num(r.ribbon_score, 1), r.fib_dir, num(r.fib_r, 3), r.fib_label, r.hi_date, r.lo_date,
    ])
fields = ["t", "n", "g", "sec", "mo", "st", "ab", "ev", "d50", "d200", "slow", "dslow",
          "rs", "dir", "r", "lab", "hd", "ld"]
out = {"asof": df["last_bar"].max(), "fields": fields, "rows": rows}
p = ROOT / "research" / "ema_fib_page" / "data.json"
p.write_text(json.dumps(out, separators=(",", ":")))
print(p, p.stat().st_size // 1024, "KB", len(rows), "rows")

full = df[df.emas_valid == 5]
print("full-5:", len(full), full["stack"].value_counts().to_dict())
print("uptrend share", round((df.fib_dir == "Uptrend").mean(), 3))
print("labels all", df.fib_label.value_counts().to_dict())
setup = df[(df.fib_dir == "Uptrend") & (df.fib_label == "Buy zone") & (df.above_n == df.emas_valid) & (df.emas_valid >= 1)]
print("buy zone + above every live EMA:", len(setup))
s2 = df[(df.fib_dir == "Uptrend") & (df.fib_label == "Buy zone") & (df.stack_partial.str.startswith(("Full Bullish", "Bullish")))]
print("buy zone + bull stack:", len(s2), s2.group.value_counts().to_dict())
print("below every live EMA (ev>=2):", len(df[(df.above_n == 0) & (df.emas_valid >= 2)]))
