"""Read the Siblis emerging markets chart (trailing P/E and CAPE, month-end 1990 to 2026) into numbers.

Chart: https://siblisresearch.com/charts/emerging-markets-valuations-history.webp (reuse with attribution).
Calibration from the chart itself: gridlines 0 to 40 at y 635.5 to 237.5, year labels 1992 to 2028
at x 235.5 + 31.875 per year. Points sit at month-ends.

Usage: python3 research/em_pe_digitise.py <chart.png> <out.csv>
"""
from __future__ import annotations

import sys

import numpy as np
from PIL import Image

Y0, Y40 = 635.5, 237.5
X1990, PX_YEAR = 235.5 - 2 * 31.875, 31.875
COLOURS = {"trailing": (0, 147, 166), "cape": (235, 104, 52)}


def read(path: str) -> dict[str, dict[str, float]]:
    a = np.asarray(Image.open(path).convert("RGB")).astype(int)
    out: dict[str, dict[str, float]] = {k: {} for k in COLOURS}
    for k, (r, g, b) in COLOURS.items():
        mask = (abs(a[..., 0] - r) < 30) & (abs(a[..., 1] - g) < 30) & (abs(a[..., 2] - b) < 30)
        mask[:225] = False
        mask[640:] = False
        for y in range(1990, 2027):
            for m in range(1, 13):
                if (y, m) > (2026, 11):
                    break
                x = X1990 + (y - 1990 + m / 12) * PX_YEAR
                cols = [int(round(x)) - 1, int(round(x)), int(round(x)) + 1]
                rows = np.concatenate([np.nonzero(mask[:, c])[0] for c in cols])
                if len(rows) == 0:
                    continue
                out[k][f"{y}-{m:02d}"] = round((Y0 - float(np.median(rows))) * 40 / (Y0 - Y40), 2)
    return out


if __name__ == "__main__":
    d = read(sys.argv[1])
    months = sorted(set(d["trailing"]) | set(d["cape"]))
    with open(sys.argv[2], "w") as f:
        f.write("month,trailing,cape\n")
        for mo in months:
            f.write(f"{mo},{d['trailing'].get(mo, '')},{d['cape'].get(mo, '')}\n")
    print(len(d["trailing"]), len(d["cape"]))
    for mo in ["2008-10", "2009-02", "2021-02", "2025-11", "2026-11"]:
        print(mo, d["trailing"].get(mo), d["cape"].get(mo))
