"""Test the SD Desk cheapest-of-N rotation with a fourth equity sleeve.

Rule (fetch_data.compute_recommendation): each month put the contribution into the
equity sleeve with the lowest log OLS channel Z. If the lowest Z >= +1.5, park the
money in cash. When the lowest Z <= 0, sweep all parked cash into that sleeve.

Data: Ken French library, USD total returns with dividends, converted to GBP with
FRED DEXUSUK month-end rates, less an assumed OCF. Cash: UK 3m interbank (FRED).

Usage: python3 research/rotation_check.py <data_dir>   (data_dir holds x/ unzipped files)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OCF = {"US": 0.07, "UK": 0.07, "JP": 0.15, "CA": 0.10, "DE": 0.15, "CH": 0.20, "FR": 0.15,
       "DEV": 0.20, "DEV_SV": 0.39, "EXUS_SV": 0.39, "US_SV": 0.30, "EM": 0.18,
       "EM_BV": 0.90, "EM_SV": 0.90, "AU": 0.15, "HK": 0.20, "SG": 0.20, "NL": 0.15, "SE": 0.15}


def ym_index(s: pd.Series) -> pd.Series:
    s.index = pd.to_datetime(s.index.astype(str), format="%Y%m") + pd.offsets.MonthEnd(0)
    return s


def french_csv_block(path: Path, title: str, col: str) -> pd.Series:
    lines = path.read_text(errors="ignore").splitlines()
    start = next(i for i, l in enumerate(lines) if title in l)
    hdr = [h.strip() for h in lines[start + 1].split(",")]
    rows = []
    for l in lines[start + 2:]:
        parts = [p.strip() for p in l.split(",")]
        if not parts[0].isdigit() or len(parts[0]) != 6:
            break
        rows.append(parts)
    df = pd.DataFrame(rows, columns=hdr).set_index(hdr[0]).astype(float)
    s = df[col].replace(-99.99, np.nan) / 100.0
    return ym_index(s)


def french_factors(path: Path) -> pd.Series:
    lines = path.read_text(errors="ignore").splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip().startswith(",Mkt-RF") or l.replace(" ", "").startswith(",Mkt-RF"))
    hdr = [h.strip() for h in lines[start].split(",")]
    rows = []
    for l in lines[start + 1:]:
        parts = [p.strip() for p in l.split(",")]
        if not parts[0].isdigit() or len(parts[0]) != 6:
            break
        rows.append(parts)
    df = pd.DataFrame(rows, columns=hdr).set_index(hdr[0]).astype(float)
    return ym_index((df["Mkt-RF"] + df["RF"]) / 100.0)


def french_dat_mkt(path: Path) -> pd.Series:
    out = {}
    started = False
    for l in path.read_text(errors="ignore").splitlines():
        m = re.match(r"^\s*(\d{6})\s+(-?\d+\.\d+)", l)
        if m:
            started = True
            out[m.group(1)] = float(m.group(2))
        elif started:
            break
    s = pd.Series(out).replace(-99.99, np.nan) / 100.0
    return ym_index(s)


def load(data: Path) -> tuple[pd.DataFrame, pd.Series]:
    x = data / "x"
    usd = {
        "US": french_factors(x / "F-F_Research_Data_Factors.csv"),
        "US_SV": french_csv_block(x / "6_Portfolios_2x3.csv", "Average Value Weighted Returns -- Monthly", "SMALL HiBM"),
        "DEV": french_factors(x / "Developed_3_Factors.csv"),
        "DEV_SV": french_csv_block(x / "Developed_6_Portfolios_ME_BE-ME.csv", "Average Value Weighted Returns -- Monthly", "SMALL HiBM"),
        "EXUS_SV": french_csv_block(x / "Developed_ex_US_6_Portfolios_ME_BE-ME.csv", "Average Value Weighted Returns -- Monthly", "SMALL HiBM"),
        "EM": french_factors(x / "Emerging_5_Factors.csv"),
        "EM_BV": french_csv_block(x / "Emerging_Markets_6_Portfolios_ME_BE-ME.csv", "Average Value Weighted Returns -- Monthly", "BIG HiBM"),
        "EM_SV": french_csv_block(x / "Emerging_Markets_6_Portfolios_ME_BE-ME.csv", "Average Value Weighted Returns -- Monthly", "SMALL HiBM"),
    }
    for code, fn in {"UK": "UK", "JP": "Japan", "CA": "Canada", "DE": "Germany", "CH": "Swtzrlnd",
                     "FR": "France", "AU": "Austrlia", "HK": "HongKong", "SG": "Singapor", "NL": "Nethrlnd",
                     "SE": "Sweden"}.items():
        usd[code] = french_dat_mkt(x / f"{fn}.Dat")
    usd = pd.DataFrame(usd)

    fx = pd.read_csv(data / "fred_DEXUSUK.csv", index_col=0, parse_dates=True).iloc[:, 0]
    fx = pd.to_numeric(fx, errors="coerce").dropna().resample("ME").last()  # USD per GBP
    fx_ret = fx.shift(1) / fx  # GBP value change of 1 USD
    gbp = (1.0 + usd).mul(fx_ret.reindex(usd.index), axis=0) - 1.0
    for k in gbp.columns:
        gbp[k] = gbp[k] - OCF.get(k, 0.2) / 100.0 / 12.0

    cash = pd.read_csv(data / "fred_IR3TIB01GBM156N.csv", index_col=0, parse_dates=True).iloc[:, 0]
    cash = (pd.to_numeric(cash, errors="coerce").dropna() / 100.0 / 12.0)
    cash.index = cash.index + pd.offsets.MonthEnd(0)
    cash = cash.reindex(gbp.index).ffill()
    return gbp, cash


def channel_z(logp: np.ndarray, t: int, fit_start: int, window: int | None) -> float:
    lo = fit_start if window is None else max(fit_start, t - window + 1)
    y = logp[lo:t + 1]
    n = len(y)
    x = np.arange(n, dtype=float)
    xm, ym = x.mean(), y.mean()
    cxx = ((x - xm) ** 2).sum()
    b = ((x - xm) * (y - ym)).sum() / cxx
    resid = y - (ym + b * (x - xm))
    sd = np.sqrt((resid ** 2).sum() / (n - 1))
    return float(resid[-1] / sd)


def irr_monthly(flows: np.ndarray, terminal: float) -> float:
    """Annualised money-weighted return. flows[i] invested at start of month i."""
    n = len(flows)
    lo, hi = -0.05, 0.05
    for _ in range(200):
        mid = (lo + hi) / 2
        fv = (flows * (1 + mid) ** (n - np.arange(n))).sum()
        if fv > terminal:
            hi = mid
        else:
            lo = mid
    return (1 + lo) ** 12 - 1


def run(ret: pd.DataFrame, cash: pd.Series, sleeves: list[str], fit_start: pd.Timestamp,
        start: pd.Timestamp, end: pd.Timestamp, window: int | None = None, gate: float = 1.5,
        rule: str = "cheapest", init: dict[str, float] | None = None, beta: float = 0.65,
        lump: float = 0.0, haircut: dict[str, float] | None = None) -> dict:
    """Monthly DCA of 1 GBP. Decision at month-end t uses data to t, money earns month t+1 return."""
    r = ret[sleeves].loc[fit_start:end].copy()
    for k, h in (haircut or {}).items():
        if k in r:
            r[k] = r[k] - h / 12.0
    idx = r.index
    logp = {k: np.log((1 + r[k]).cumprod().values) for k in sleeves}
    i0 = idx.get_loc(start)
    i_fit = 0
    hold = {k: 0.0 for k in sleeves}
    if init:
        for k, v in init.items():
            hold[k] = v
    park = 0.0
    flows = []
    tw = []  # time weighted portfolio returns
    picks = []
    for t in range(i0, len(idx) - 1):
        z = {k: channel_z(logp[k], t, i_fit, window) for k in sleeves}
        best = min(z, key=z.get)
        if t == i0 and lump > 0:
            # SD Desk site lump-sum solver: exp(-beta z) softmax, all-gate to gilts
            if rule == "equal":
                for k in sleeves:
                    hold[k] += lump / len(sleeves)
            elif all(z[k] >= gate for k in sleeves):
                park += lump
            else:
                u = {k: np.exp(-beta * z[k]) for k in sleeves}
                tot = sum(u.values())
                for k in sleeves:
                    hold[k] += lump * u[k] / tot
        if rule == "cheapest":
            if z[best] >= gate:
                park += 1.0
                picks.append("CASH")
            else:
                hold[best] += 1.0
                picks.append(best)
            if z[best] <= 0.0 and park > 0:
                hold[best] += park
                park = 0.0
        elif rule == "equal":
            for k in sleeves:
                hold[k] += 1.0 / len(sleeves)
        elif rule == "softmax":
            u = {k: np.exp(-beta * z[k]) for k in sleeves}
            tot = sum(u.values())
            for k in sleeves:
                hold[k] += u[k] / tot
        flows.append(1.0)
        v0 = sum(hold.values()) + park
        nxt = idx[t + 1]
        for k in sleeves:
            hold[k] *= 1 + r[k].loc[nxt]
        park *= 1 + cash.loc[nxt]
        v1 = sum(hold.values()) + park
        tw.append(v1 / v0 - 1)
    terminal = sum(hold.values()) + park
    flows = np.array(flows)
    if init:
        flows[0] += sum(init.values())
    flows[0] += lump
    tw = np.array(tw)
    wealth = np.cumprod(1 + tw)
    dd = float((wealth / np.maximum.accumulate(wealth) - 1).min())
    pk = pd.Series(picks).value_counts(normalize=True).round(3).to_dict() if picks else {}
    return {"irr": irr_monthly(flows, terminal), "terminal": terminal, "paid": flows.sum(),
            "maxdd": dd, "vol": float(tw.std() * np.sqrt(12)), "picks": pk,
            "final_mix": {k: round(v / terminal, 3) for k, v in hold.items()}}


if __name__ == "__main__":
    data = Path(sys.argv[1])
    ret, cash = load(data)
    ret.to_csv(data / "gbp_monthly.csv")
    print(ret.apply(lambda s: f"{s.first_valid_index().date()} to {s.last_valid_index().date()}"))
