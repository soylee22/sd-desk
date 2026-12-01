"""Global multi-asset market portfolio (GMP) tracker.

Rebuilds and extends Doeswijk, Lam and Swinkels (2014), "The Global Multi-Asset Market
Portfolio, 1959-2012", FAJ 70(2). Data: Doeswijk, Lam and Swinkels (2024), "Data update",
Erasmus University Rotterdam, https://doi.org/10.25397/eur.9371741 (CC BY 4.0).

Layers:
  1. Paper Table B1, 1959-2012, four classes (typed from the PDF, checked against Table 3).
  2. Authors' annual update, 2012-2023, eight classes in US$ bn. The script recomputes each
     class from its index components with the Table A1 arithmetic and checks the totals.
  3. Monthly nowcast after the last annual anchor. Each class follows one measured signal
     plus a drift. The drift is the mean annual gap between the authors' value growth and
     the signal growth over 2013 to the anchor year.
       ETF signal: a free USD price-return ETF blend from Yahoo (price only).
       BIS signal: BIS debt securities at market value in USD, quarterly, so it measures
         issuance as well as price. Used for government bonds and IG credit when it beats
         the ETF signal out of sample. After the last BIS quarter the ETF signal continues it.
       Preqin signal: published private capital AUM figures (manual CSV) for private equity.
     The 80% bands draw correlated errors from the annual residuals of the chosen signals.

The paper's sources (Refinitiv, Bloomberg, J.P. Morgan, Preqin) are paid. The nowcast is an
estimate between annual anchors. Replace the anchor when the authors publish a new update.

Usage:
  python3 research/gmp_tracker.py                 # full run, writes research/data/gmp/*.csv
  python3 research/gmp_tracker.py --check-update  # ask figshare for a newer dataset version
  python3 research/gmp_tracker.py --ods <path>    # use a newer authors' file as the anchor
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gmp_ods import read_ods  # noqa: E402
from gmp_sources import BIS_SECTORS, bis_chain, fetch_bis, preqin_path  # noqa: E402

PE_ANCHOR_DATE = "06-30"  # sheet note: the 2023 private capital figure is from June 2023

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "gmp"
DEFAULT_ODS = DATA / "update_market_portfolio_2023.ods"
FIGSHARE_ARTICLE = 9371741
KNOWN_VERSION = 6  # version 6, 2024-03-06, data to 31 Dec 2023

CLASSES = [
    "equities", "private_equity", "real_estate", "high_yield",
    "emerging_debt", "ig_credit", "government", "inflation_linked",
]
CLASS_HEADERS = {
    "Equities": "equities",
    "Private equity": "private_equity",
    "Real estate": "real_estate",
    "High yield bonds": "high_yield",
    "Emerging debt": "emerging_debt",
    "Investment grade credits": "ig_credit",
    "Government bonds": "government",
    "Inflation-linked bonds": "inflation_linked",
    "Global invested Multi-asset market portfolio": "total",
}

# Four-class mapping used in the paper for 1959-2012 (private equity left out, note 9).
FOUR = {
    "equities": ["equities"],
    "real_estate": ["real_estate"],
    "nongovernment": ["high_yield", "ig_credit"],
    "government": ["government", "emerging_debt", "inflation_linked"],
}

# Table B1, weights in percent: equities, real estate, nongovernment bonds, government bonds.
PAPER_B1 = {
    1959: (51.2, 1.4, 17.7, 29.7), 1960: (49.4, 1.3, 17.9, 31.4), 1961: (53.7, 1.2, 15.7, 29.4),
    1962: (50.4, 1.4, 17.0, 31.2), 1963: (53.7, 1.4, 16.4, 28.5), 1964: (56.2, 1.4, 15.5, 26.9),
    1965: (58.4, 1.5, 14.6, 25.5), 1966: (56.8, 1.7, 15.0, 26.5), 1967: (61.6, 1.6, 13.2, 23.6),
    1968: (64.0, 1.6, 12.6, 21.8), 1969: (63.4, 2.0, 12.8, 21.8), 1970: (60.9, 2.1, 13.6, 23.4),
    1971: (60.0, 2.0, 14.6, 23.5), 1972: (62.9, 1.8, 13.9, 21.4), 1973: (59.4, 2.1, 15.1, 23.4),
    1974: (48.8, 3.1, 18.2, 30.0), 1975: (50.4, 2.6, 18.1, 28.9), 1976: (49.6, 2.2, 17.9, 30.3),
    1977: (44.2, 2.3, 19.0, 34.5), 1978: (42.2, 2.3, 18.8, 36.7), 1979: (45.4, 2.3, 16.5, 35.8),
    1980: (48.3, 2.2, 14.9, 34.6), 1981: (46.5, 2.5, 14.9, 36.1), 1982: (45.2, 2.4, 15.0, 37.4),
    1983: (48.3, 2.1, 13.4, 36.2), 1984: (48.0, 2.2, 13.2, 36.6), 1985: (48.1, 2.8, 12.8, 35.3),
    1986: (52.4, 3.5, 11.7, 32.4), 1987: (54.8, 4.1, 10.9, 30.1), 1988: (58.0, 5.2, 9.8, 27.1),
    1989: (59.9, 5.0, 9.4, 25.7), 1990: (52.0, 4.1, 11.7, 32.1), 1991: (52.2, 3.7, 11.9, 32.1),
    1992: (49.9, 3.6, 12.6, 33.9), 1993: (52.6, 4.4, 8.8, 34.2), 1994: (55.2, 4.6, 7.6, 32.7),
    1995: (56.1, 4.1, 7.7, 32.2), 1996: (56.7, 5.3, 7.3, 30.6), 1997: (59.3, 4.9, 8.2, 27.7),
    1998: (56.6, 3.9, 14.4, 25.1), 1999: (63.2, 3.3, 11.9, 21.6), 2000: (59.7, 3.4, 15.4, 21.5),
    2001: (53.9, 3.8, 18.7, 23.6), 2002: (43.9, 4.0, 22.8, 29.3), 2003: (47.6, 4.4, 20.6, 27.4),
    2004: (48.4, 4.8, 18.9, 27.9), 2005: (51.5, 5.1, 17.4, 25.9), 2006: (52.7, 6.2, 16.5, 24.6),
    2007: (51.9, 5.8, 17.3, 25.1), 2008: (38.0, 3.6, 22.5, 35.9), 2009: (40.3, 4.2, 21.9, 33.7),
    2010: (40.8, 4.4, 20.3, 34.4), 2011: (37.1, 4.7, 21.2, 37.1), 2012: (37.7, 5.3, 20.9, 36.1),
}
# Table 3 of the paper: (min, max, average) per class over 1959-2012.
PAPER_TABLE3 = {
    "equities": (37.1, 64.0, 52.0), "real_estate": (1.2, 6.2, 3.2),
    "nongovernment": (7.3, 22.8, 15.1), "government": (21.4, 37.4, 29.6),
}

# Free USD price-return proxies (Yahoo). Weights sum to 1 per class. Unhedged on purpose:
# the paper measures market value in US dollars.
PROXIES: dict[str, dict[str, float]] = {
    "equities": {"ACWI": 1.0},                              # MSCI ACWI
    "private_equity": {},                                   # no free proxy: drift only
    "real_estate": {"RWO": 1.0},                            # Dow Jones Global Select RE
    "high_yield": {"GHYG": 1.0},                            # US and international HY
    "emerging_debt": {"EMLC": 0.65, "EMB": 0.18, "CEMB": 0.17},
    "ig_credit": {"LQD": 0.35, "MBB": 0.25, "IBND": 0.40},
    "government": {"GOVT": 0.40, "BWX": 0.60},
    "inflation_linked": {"TIP": 0.50, "WIP": 0.50},
}


# ---------------------------------------------------------------- layer 1: paper Table B1

def paper_b1() -> pd.DataFrame:
    df = pd.DataFrame.from_dict(PAPER_B1, orient="index", columns=list(FOUR))
    df.index.name = "year"
    sums = df.sum(axis=1)
    # The published 1985 row sums to 99.0 (checked against the PDF text layer). Kept as printed.
    bad = sums[((sums - 100).abs() > 0.3) & (sums.index != 1985)]
    if len(bad):
        raise ValueError(f"Table B1 rows do not sum to 100: {bad.to_dict()}")
    for cls, (lo, hi, avg) in PAPER_TABLE3.items():
        got = (round(df[cls].min(), 1), round(df[cls].max(), 1), round(df[cls].mean(), 1))
        if got != (lo, hi, avg):
            raise ValueError(f"Table B1 {cls} gives {got}, Table 3 says {(lo, hi, avg)}")
    return df


# ------------------------------------------------------------- layer 2: authors' update

def authors_values(ods: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (class values, components) in US$ bn. Class values are recomputed from components."""
    rows = next(iter(read_ods(ods).values()))
    head = next(i for i, r in enumerate(rows) if len(r) > 3 and r[3] == 2012.0)
    years = [int(v) for v in rows[head][3:] if isinstance(v, float)]
    reported: dict[str, list[float]] = {}
    comps: dict[str, list[tuple[str, str, list[float]]]] = {}
    current = None
    for r in rows[head + 2:]:
        if len(r) < 4 or not isinstance(r[3], float):
            current = None if not r else current
            continue
        label, code, vals = r[1], r[2], [float(v) for v in r[3:3 + len(years)]]
        if label in CLASS_HEADERS:
            current = CLASS_HEADERS[label]
            reported[current] = vals
            comps[current] = []
        elif current:
            comps[current].append((label, code or "-", vals))

    c = {k: [np.array(v[2]) for v in comps[k]] for k in CLASSES}
    rebuilt = {
        "equities": c["equities"][0] + c["equities"][1] - c["equities"][2] - c["equities"][3],
        "private_equity": c["private_equity"][0],
        "real_estate": c["real_estate"][2] * c["real_estate"][0] / c["real_estate"][1],
        "high_yield": c["high_yield"][0],
        "emerging_debt": sum(c["emerging_debt"]),
        "ig_credit": c["ig_credit"][0] - c["ig_credit"][1] - c["ig_credit"][2],
        "government": c["government"][0],
        "inflation_linked": c["inflation_linked"][0],
    }
    out = pd.DataFrame(rebuilt, index=pd.Index(years, name="year"))
    for k in CLASSES:
        gap = np.max(np.abs(out[k].values - np.array(reported[k])))
        if gap > 0.01:
            raise ValueError(f"{k}: Table A1 arithmetic misses the sheet by {gap:.3f} bn")
    gap = np.max(np.abs(out.sum(axis=1).values - np.array(reported["total"])))
    if gap > 0.01:
        raise ValueError(f"total misses the sheet by {gap:.3f} bn")

    comp_rows = [
        {"class": k, "source": lab, "code": code, **dict(zip(years, vals))}
        for k in CLASSES for lab, code, vals in comps[k]
    ]
    return out, pd.DataFrame(comp_rows)


def four_class(mv: pd.DataFrame) -> pd.DataFrame:
    agg = pd.DataFrame({k: mv[v].sum(axis=1) for k, v in FOUR.items()})
    return agg.div(agg.sum(axis=1), axis=0) * 100


# ------------------------------------------------------------------ layer 3: nowcast

def proxy_prices(start: str = "2008-01-01") -> pd.DataFrame:
    import yfinance as yf

    tickers = sorted({t for p in PROXIES.values() for t in p})
    raw = yf.download(tickers, start=start, interval="1mo", auto_adjust=False, progress=False)
    px = raw["Close"].copy()
    px.index = pd.to_datetime(px.index).to_period("M").to_timestamp("M")
    return px.dropna(how="all")


def composite_index(px: pd.DataFrame) -> pd.DataFrame:
    """Monthly-rebalanced blend of member log price returns. Private equity is a flat line."""
    logret = np.log(px).diff()
    out = {}
    for cls, members in PROXIES.items():
        if not members:
            out[cls] = pd.Series(0.0, index=px.index)
            continue
        r = sum(logret[t] * w for t, w in members.items())
        first = max(px[t].first_valid_index() for t in members)
        out[cls] = r.where(r.index > first).fillna(0.0).cumsum()
    return pd.DataFrame(out)  # cumulative log level


def year_end(level: pd.DataFrame, years: list[int]) -> pd.DataFrame:
    idx = [pd.Timestamp(f"{y}-12-31") for y in years]
    return level.reindex(idx).set_axis(years)


def bis_monthly(chain: pd.Series, months: pd.DatetimeIndex) -> pd.Series:
    """Quarterly chained BIS log level, interpolated to month ends. NaN after the last quarter."""
    q = chain.copy()
    q.index = pd.DatetimeIndex(q.index).normalize()
    x = np.array([t.value for t in q.index], dtype=float)
    out = pd.Series(np.nan, index=months)
    inside = (months >= q.index[0]) & (months <= q.index[-1])
    out[inside] = np.interp([m.value for m in months[inside]], x, q.values)
    return out


def calibrate(mv: pd.DataFrame, sig_y: pd.DataFrame, upto: int | None = None) -> pd.DataFrame:
    """Per class: drift (mean annual log gap), residual sd, and signal correlation."""
    d_mv = np.log(mv).diff().dropna()
    d_sig = sig_y.diff().reindex(d_mv.index)
    if upto is not None:
        d_mv, d_sig = d_mv.loc[:upto], d_sig.loc[:upto]
    resid = d_mv - d_sig
    rows = {}
    for k in CLASSES:
        corr = np.nan if d_sig[k].std() == 0 else d_mv[k].corr(d_sig[k])
        rows[k] = {"drift": resid[k].mean(), "resid_sd": resid[k].std(ddof=1),
                   "mv_growth": d_mv[k].mean(), "signal_growth": d_sig[k].mean(),
                   "corr": corr, "years": len(resid)}
    return pd.DataFrame(rows).T


def oos_class_error(mv: pd.Series, sig: pd.Series, min_years: int = 3) -> float:
    """Mean absolute 1-year error of class log growth, drift fitted on past years only."""
    d_mv = np.log(mv).diff().dropna()
    d_sig = sig.diff().reindex(d_mv.index)
    errs = []
    for i in range(min_years, len(d_mv)):
        drift = (d_mv.iloc[:i] - d_sig.iloc[:i]).mean()
        errs.append(abs(d_mv.iloc[i] - d_sig.iloc[i] - drift))
    return float(np.mean(errs))


def choose_signals(mv: pd.DataFrame, etf: pd.DataFrame, bis: dict[str, pd.Series],
                   months: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Monthly signal levels per class, and a table of the out-of-sample choice."""
    years = list(mv.index)
    etf_y = year_end(etf, years)
    etf_cal = calibrate(mv, etf_y)
    signal = etf.copy()
    rows = []
    for cls, chain in bis.items():
        bm = bis_monthly(chain, months)
        bis_y = bm.reindex([pd.Timestamp(f"{y}-12-31") for y in years]).set_axis(years)
        e_etf = oos_class_error(mv[cls], etf_y[cls])
        e_bis = oos_class_error(mv[cls], bis_y)
        bis_cal = calibrate(mv, etf_y.assign(**{cls: bis_y}))
        use = "BIS" if e_bis <= e_etf else "ETF"
        rows.append({"class": cls, "oos_err_etf_pp": e_etf * 100, "oos_err_bis_pp": e_bis * 100,
                     "drift_etf_pct": etf_cal.loc[cls, "drift"] * 100,
                     "drift_bis_pct": bis_cal.loc[cls, "drift"] * 100,
                     "bis_last_quarter": bm.last_valid_index().date(), "use": use})
        if use == "BIS":
            last = bm.last_valid_index()
            # After the last BIS quarter: ETF price moves plus the issuance gap between drifts.
            gap = etf_cal.loc[cls, "drift"] - bis_cal.loc[cls, "drift"]
            tail = months > last
            yrs = np.array([(m - last).days / 365.25 for m in months[tail]])
            bm[tail] = bm[last] + (etf[cls][tail] - etf[cls][last]).values + gap * yrs
            signal[cls] = bm
    return signal, pd.DataFrame(rows).set_index("class")


def weights(mv: pd.DataFrame) -> pd.DataFrame:
    return mv.div(mv.sum(axis=1), axis=0) * 100


def backtest(mv: pd.DataFrame, sig_y: pd.DataFrame, min_years: int = 3) -> pd.DataFrame:
    """Out of sample: anchor at year A, drift fitted on years up to A only, predict A+h."""
    years = list(mv.index)
    recs = []
    for a in years:
        if a - years[0] < min_years:
            continue
        cal = calibrate(mv, sig_y, upto=a)
        for b in years:
            if b <= a:
                continue
            h = b - a
            step = sig_y.loc[b] - sig_y.loc[a]
            pred = {
                "signal+drift": mv.loc[a] * np.exp(step + cal["drift"] * h),
                "signal only": mv.loc[a] * np.exp(step),
                "hold weights": mv.loc[a],
            }
            actual = weights(mv.loc[[b]]).iloc[0]
            for name, p in pred.items():
                w = p / p.sum() * 100
                err = (w - actual).abs()
                recs.append({"anchor": a, "target": b, "h": h, "method": name,
                             "mae_pp": err.mean(), "max_pp": err.max(),
                             "eq_err_pp": (w - actual)["equities"],
                             "gov_err_pp": (w - actual)["government"]})
    return pd.DataFrame(recs)


def residual_cov(mv: pd.DataFrame, sig_y: pd.DataFrame, shrink: float = 0.5) -> np.ndarray:
    """Annual residual covariance across classes, shrunk toward its diagonal (11 years, 8 classes)."""
    d_mv = np.log(mv).diff().dropna()
    resid = d_mv - sig_y.diff().reindex(d_mv.index)
    resid = resid - resid.mean()
    s = np.cov(resid[CLASSES].values.T, ddof=1)
    return (1 - shrink) * s + shrink * np.diag(np.diag(s))


def nowcast(mv: pd.DataFrame, signal: pd.DataFrame, cal: pd.DataFrame, cov: np.ndarray,
            pe_path: pd.Series, draws: int = 4000, seed: int = 7) -> pd.DataFrame:
    anchor_year = int(mv.index[-1])
    anchor = pd.Timestamp(f"{anchor_year}-12-31")
    months = signal.index[signal.index > anchor]
    rng = np.random.default_rng(seed)
    z = rng.multivariate_normal(np.zeros(len(CLASSES)), cov, size=draws)
    base = mv.loc[anchor_year].values
    drift = cal["drift"].values.copy()
    pe = CLASSES.index("private_equity")
    drift[pe] = 0.0  # the Preqin path carries private equity growth
    rows = []
    for m in months:
        h = (m - anchor).days / 365.25
        step = (signal.loc[m] - signal.loc[anchor]).values
        step[pe] = pe_path.loc[m]
        central = base * np.exp(step + drift * h)
        sim = central * np.exp(z * np.sqrt(h))
        w_sim = sim / sim.sum(axis=1, keepdims=True) * 100
        lo, hi = np.percentile(w_sim, [10, 90], axis=0)
        row = {"month": m.date(), "total_usd_bn": central.sum()}
        for i, k in enumerate(CLASSES):
            row[f"{k}_usd_bn"] = central[i]
            row[f"{k}_pct"] = central[i] / central.sum() * 100
            row[f"{k}_p10"], row[f"{k}_p90"] = lo[i], hi[i]
        rows.append(row)
    return pd.DataFrame(rows)


def check_update() -> int:
    url = f"https://api.figshare.com/v2/articles/{FIGSHARE_ARTICLE}"
    with urllib.request.urlopen(url, timeout=30) as resp:
        meta = json.load(resp)
    v = int(meta.get("version", 0))
    print(f"figshare version {v} (known {KNOWN_VERSION}), modified {meta.get('modified_date')}")
    for f in meta.get("files", []):
        print(f"  {f['name']}  {f['size']} bytes  {f['download_url']}")
    if v > KNOWN_VERSION:
        print("NEW VERSION. Download the zip, pass the .ods with --ods, then raise KNOWN_VERSION.")
        return 1
    print("No newer version.")
    return 0


# ---------------------------------------------------------------------------- report

def fmt(df: pd.DataFrame, nd: int = 1) -> str:
    return df.round(nd).to_string()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ods", type=Path, default=DEFAULT_ODS)
    ap.add_argument("--out", type=Path, default=DATA)
    ap.add_argument("--check-update", action="store_true")
    args = ap.parse_args()
    if args.check_update:
        return check_update()
    args.out.mkdir(parents=True, exist_ok=True)

    b1 = paper_b1()
    mv, comps = authors_values(args.ods)
    w8 = weights(mv)
    w4_auth = four_class(mv)
    years = list(mv.index)
    print("1. Table B1 transcription matches paper Table 3 (min, max, mean): OK")
    print("2. Table A1 arithmetic rebuilds every class total 2012-%d to 0.01 bn: OK" % years[-1])
    print("   2012 rebuilt vs paper Table B1 (four classes, pp):")
    print("   " + fmt((w4_auth.loc[[2012]] - b1.loc[[2012]]), 2).replace("\n", "\n   "))

    px = proxy_prices()
    etf = composite_index(px)
    bis_raw = fetch_bis()
    bis = {cls: bis_chain(bis_raw, sec) for cls, sec in BIS_SECTORS.items()}
    signal, choice = choose_signals(mv, etf, bis, etf.index)
    sig_y = year_end(signal, years)
    cal = calibrate(mv, sig_y)
    bt = backtest(mv, sig_y)
    cov = residual_cov(mv, sig_y)

    pe_anchor = pd.Timestamp(f"{years[-1]}-{PE_ANCHOR_DATE}")
    pe_gap = float(np.log(mv.private_equity.iloc[-1] / mv.private_equity.iloc[-2]))
    months = signal.index[signal.index > pd.Timestamp(f"{years[-1]}-12-31")]
    pe_path, pe_note = preqin_path(mv.private_equity.iloc[-1], pe_anchor, pe_gap, months)
    now = nowcast(mv, signal, cal, cov, pe_path)

    w4 = pd.concat([b1.loc[:2011], w4_auth]).round(2)
    w4["source"] = ["paper_B1" if y <= 2011 else "authors_update" for y in w4.index]
    mv.round(3).to_csv(args.out / "gmp_class_values_usd_bn.csv")
    comps.to_csv(args.out / "gmp_components_usd_bn.csv", index=False)
    w8.round(3).to_csv(args.out / "gmp_weights_8class.csv")
    w4.to_csv(args.out / "gmp_weights_4class_1959_on.csv")
    cal.to_csv(args.out / "gmp_signal_calibration.csv")
    choice.to_csv(args.out / "gmp_signal_choice.csv")
    bt.to_csv(args.out / "gmp_backtest.csv", index=False)
    now.round(3).to_csv(args.out / "gmp_nowcast_monthly.csv", index=False)

    print("\n3. Eight-class weights, authors' data (%):")
    print(fmt(w8[CLASSES].assign(total_tn=mv.sum(axis=1) / 1000)))
    print(f"\n4. Bond signal choice, 1-year out-of-sample error of class growth "
          f"(BIS data: {bis_raw.attrs.get('origin')}):")
    print(fmt(choice, 2))
    print("\n5. Signal calibration, annual log changes %d-%d (chosen signals):" % (years[1], years[-1]))
    show = cal[["mv_growth", "signal_growth", "drift", "resid_sd", "corr"]].astype(float)
    show[["mv_growth", "signal_growth", "drift", "resid_sd"]] *= 100
    print(fmt(show, 2))
    print(f"   Private equity nowcast: {pe_note}")
    print("\n6. Out-of-sample weight error, mean absolute pp across 8 classes, by horizon:")
    piv = bt.pivot_table(index="h", columns="method", values="mae_pp", aggfunc="mean")
    piv["n"] = bt[bt.method == "hold weights"].groupby("h").size()
    print(fmt(piv.loc[:5], 2))
    sub = bt[(bt.method == "signal+drift") & (bt.h <= 3)]
    print("   Equity weight error, h=1..3: mean %.2f pp, worst %.2f pp" % (
        sub.eq_err_pp.mean(), sub.eq_err_pp.abs().max()))
    print("   Government weight error, h=1..3: mean %.2f pp, worst %.2f pp" % (
        sub.gov_err_pp.mean(), sub.gov_err_pp.abs().max()))
    last = now.iloc[-1]
    print(f"\n7. Nowcast {last['month']} (anchor Dec {years[-1]}), total "
          f"${last['total_usd_bn'] / 1000:.1f} tn:")
    for k in CLASSES:
        print(f"   {k:<17} {last[k + '_pct']:5.1f}%   80% band {last[k + '_p10']:5.1f} "
              f"to {last[k + '_p90']:5.1f}   ${last[k + '_usd_bn'] / 1000:5.1f} tn")
    fc = {k: sum(last[c + "_pct"] for c in v) for k, v in FOUR.items()}
    tot = sum(fc.values())
    print("   Four-class view (ex private equity): " + ", ".join(
        f"{k} {v / tot * 100:.1f}%" for k, v in fc.items()))
    print(f"\nWrote CSVs to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
