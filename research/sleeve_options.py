"""Score every plausible extra equity sleeve against a fixed core on long data.

Core: 65% US, 17.5% UK, 17.5% Japan (CSP1, CUKX and the Japan sleeve stay).
Each candidate is scored as a 10% slice: core 90% + candidate 10%, rebalanced monthly,
against the core alone. Two halves are scored apart (Jul 1990 to Jun 2008 and
Jul 2008 to Dec 2025) so a result that only holds in one era shows up.

Data: Ken French library (USD total returns, to GBP with FRED DEXUSUK), less an
assumed fund fee. FTSE 250 total return from data/ftse250_tr_monthly.csv.
Long-short factor premia are reported apart: they show whether a tilt has paid,
not what a fund delivers.

Usage: python3 research/sleeve_options.py <data_dir>
(data_dir holds the Ken French x/ folder and the FRED csv files, as in rotation_check.py)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from rotation_check import french_csv_block, french_dat_mkt, french_factors, load  # noqa: E402

HERE = Path(__file__).parent
END = "2025-12-31"
SPLIT = "2008-06-30"
CORE = {"US": 0.65, "UK": 0.175, "JP": 0.175}
# Rough cap weights for Europe ex UK, held fixed (the French files give returns, not caps).
EXUK = {"FR": .18, "DE": .17, "CH": .17, "NL": .10, "SE": .08, "DK": .06, "ES": .06, "IT": .06,
        "BE": .03, "FI": .03, "NO": .02}
CTRY = {"FR": "France", "DE": "Germany", "CH": "Swtzrlnd", "NL": "Nethrlnd", "SE": "Sweden",
        "DK": "Denmark", "ES": "Spain", "IT": "Italy", "BE": "Belgium", "FI": "Finland",
        "NO": "Norway", "AU": "Austrlia", "CA": "Canada", "SG": "Singapor", "HK": "HongKong",
        "NZ": "NewZland", "AT": "Austria", "IE": "Ireland"}
FEE = {"US_HLTH": .15, "US_ENRG": .15, "US_STAP": .15, "US_UTIL": .15, "US_FIN": .15,
       "EXUK": .10, "EUROPE": .07, "F250": .10, "CH_VAL": .40, "EXUK_VAL": .25}


def french_dat_col(path: Path, col: int) -> pd.Series:
    """Column col (0 = Mkt, 1 = High BE/ME) from a French country .Dat file."""
    out, started = {}, False
    for line in path.read_text(errors="ignore").splitlines():
        p = line.split()
        if p and p[0].isdigit() and len(p[0]) == 6:
            started = True
            out[p[0]] = float(p[1 + col])
        elif started:
            break
    s = pd.Series(out).replace([-99.99, -999], np.nan) / 100.0
    s.index = pd.to_datetime(s.index, format="%Y%m") + pd.offsets.MonthEnd(0)
    return s


def premia(x: Path) -> pd.DataFrame:
    """Developed long-short factor returns, USD, monthly."""
    def block(fn, cols):
        lines = (x / fn).read_text(errors="ignore").splitlines()
        i = next(k for k, l in enumerate(lines) if l.replace(" ", "").startswith(",") and len(l.strip()) > 2)
        hdr = [h.strip() for h in lines[i].split(",")]
        rows = []
        for l in lines[i + 1:]:
            p = [v.strip() for v in l.split(",")]
            if not p[0].isdigit() or len(p[0]) != 6:
                break
            rows.append(p)
        d = pd.DataFrame(rows, columns=hdr).set_index(hdr[0]).astype(float)[cols] / 100
        d.index = pd.to_datetime(d.index, format="%Y%m") + pd.offsets.MonthEnd(0)
        return d
    f5 = block("Developed_5_Factors.csv", ["SMB", "HML", "RMW", "CMA"])
    mo = block("Developed_MOM_Factor.csv", ["WML"])
    f5x = block("Developed_ex_US_5_Factors.csv", ["SMB", "HML", "RMW", "CMA"]).add_prefix("exUS ")
    mox = block("Developed_ex_US_MOM_Factor.csv", ["WML"]).add_prefix("exUS ")
    return pd.concat([f5, mo, f5x, mox], axis=1)


def build(data: Path) -> pd.DataFrame:
    gbp, _ = load(data)
    x = data / "x"
    fx = pd.read_csv(data / "fred_DEXUSUK.csv", index_col=0, parse_dates=True).iloc[:, 0]
    fx = pd.to_numeric(fx, errors="coerce").dropna().resample("ME").last()
    to_gbp = lambda s, fee: (1 + s) * (fx.shift(1) / fx).reindex(s.index) - 1 - fee / 1200  # noqa: E731
    extra = {}
    for k, fn in CTRY.items():
        if k not in gbp:
            extra[k] = to_gbp(french_dat_mkt(x / f"{fn}.Dat"), 0.15)
    for k, fn in {"CH": "Swtzrlnd", "JP": "Japan", "UK": "UK"}.items():
        extra[f"{k}_VAL"] = to_gbp(french_dat_col(x / f"{fn}.Dat", 1), 0.40 if k == "CH" else 0.25)
    ind = french_csv_block(x / "12_Industry_Portfolios.csv", "Average Value Weighted Returns -- Monthly", "Hlth")
    for k, col in {"US_HLTH": "Hlth", "US_ENRG": "Enrgy", "US_STAP": "NoDur", "US_UTIL": "Utils",
                   "US_FIN": "Money", "US_TECH": "BusEq"}.items():
        s = french_csv_block(x / "12_Industry_Portfolios.csv", "Average Value Weighted Returns -- Monthly", col)
        extra[k] = to_gbp(s, 0.15)
    extra["EUROPE"] = to_gbp(french_factors(x / "Europe_3_Factors.csv"), 0.07)
    out = pd.concat([gbp, pd.DataFrame(extra)], axis=1)
    w = pd.Series(EXUK)
    out["EXUK"] = out[w.index].mul(w, axis=1).sum(axis=1, min_count=len(w))
    vals = {k: to_gbp(french_dat_col(x / f"{CTRY[k]}.Dat", 1), 0.25) for k in EXUK}
    out["EXUK_VAL"] = pd.DataFrame(vals).mul(w, axis=1).sum(axis=1, min_count=len(w))
    f = pd.read_csv(HERE / "data" / "ftse250_tr_monthly.csv", index_col=0, parse_dates=True).iloc[:, 0]
    f.index = f.index + pd.offsets.MonthEnd(0)
    out["F250"] = f.pct_change() - 0.10 / 1200
    return out[:END]


def stats(r: pd.Series) -> tuple[float, float]:
    r = r.dropna()
    return ((1 + r).prod() ** (12 / len(r)) - 1) * 100, r.std() * 12 ** .5 * 100


def score(R: pd.DataFrame, cash: pd.Series, k: str, a: str, b: str) -> dict:
    d = R.loc[a:b, ["CORE", k]].dropna()
    if len(d) < 120:
        return {}
    core, c = d["CORE"], d[k]
    mix = 0.9 * core + 0.1 * c
    rf = cash.reindex(d.index).fillna(0)
    sh = lambda s: (s - rf).mean() / s.std() * 12 ** .5  # noqa: E731
    cr, cv = stats(core)
    kr, kv = stats(c)
    mr, mv = stats(mix)
    dd = lambda s: ((1 + s).cumprod() / (1 + s).cumprod().cummax() - 1).min() * 100  # noqa: E731
    return {"ret": kr, "vol": kv, "corr": c.corr(core), "d_ret": mr - cr, "d_vol": mv - cv,
            "d_sharpe": sh(mix) - sh(core), "d_dd": dd(mix) - dd(core)}


def main(data: Path):
    R = build(data)
    _, cash = load(data)
    R["CORE"] = sum(R[k] * w for k, w in CORE.items())
    cands = {
        "Europe ex UK (fixed-weight proxy)": "EXUK", "Europe incl UK": "EUROPE",
        "Europe ex UK value": "EXUK_VAL", "Switzerland": "CH", "Germany": "DE", "France": "FR",
        "Netherlands": "NL", "Sweden": "SE", "Denmark": "DK", "Spain": "ES", "Italy": "IT",
        "Canada": "CA", "Australia": "AU", "Singapore": "SG", "New Zealand": "NZ", "Hong Kong": "HK",
        "Emerging markets": "EM", "EM big value": "EM_BV", "Developed small value": "DEV_SV",
        "Dev ex US small value": "EXUS_SV", "US small value": "US_SV", "FTSE 250": "F250",
        "Japan value": "JP_VAL", "UK value": "UK_VAL", "Swiss value": "CH_VAL",
        "US health care": "US_HLTH", "US staples": "US_STAP", "US utilities": "US_UTIL",
        "US energy": "US_ENRG", "US financials": "US_FIN", "US tech": "US_TECH",
    }
    rows = []
    for name, k in cands.items():
        if k not in R:
            continue
        full = score(R, cash, k, "1990-07-31", END)
        h1 = score(R, cash, k, "1990-07-31", SPLIT)
        h2 = score(R, cash, k, "2008-07-31", END)
        old = score(R, cash, k, "1975-01-31", "1990-06-30")
        if not full:
            continue
        rows.append({"sleeve": name, "ret": full["ret"], "vol": full["vol"], "corr": full["corr"],
                     "dRet": full["d_ret"], "dVol": full["d_vol"], "dSharpe": full["d_sharpe"],
                     "dMaxDD": full["d_dd"],
                     "dSh 90-08": h1.get("d_sharpe"), "dSh 08-25": h2.get("d_sharpe"),
                     "dSh 75-90": old.get("d_sharpe"), "corr 08-25": h2.get("corr")})
    t = pd.DataFrame(rows).set_index("sleeve").sort_values("dSharpe", ascending=False)
    cr, cv = stats(R.loc["1990-07-31":END, "CORE"])
    pd.set_option("display.width", 250)
    print(f"Core 65/17.5/17.5, Jul 1990 to Dec 2025, GBP: {cr:.2f}%/yr, vol {cv:.2f}%")
    print("Each row: the sleeve alone, then core 90% + sleeve 10% minus core (d = change).")
    print(t.round(3).to_string())
    t.to_csv(HERE / "data" / "sleeve_options.csv")

    P = premia(data / "x")[:END]
    print("\nLong-short factor premia, USD, % a year (mean x 12) and t-stat, by half")
    out = []
    for c in P.columns:
        row = {"factor": c}
        for lab, a, b in [("90-08", "1990-07-31", SPLIT), ("08-25", "2008-07-31", END)]:
            s = P[c][a:b].dropna()
            row[f"{lab} %/yr"] = s.mean() * 1200
            row[f"{lab} t"] = s.mean() / s.std() * len(s) ** .5
        out.append(row)
    print(pd.DataFrame(out).set_index("factor").round(2).to_string())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
