"""Free measured inputs for the GMP nowcast.

BIS debt securities statistics (dataflow WS_NA_SEC_DSS): amounts outstanding at market value,
in US dollars, quarterly, by country and issuer sector. Free API, no key.
  S13      general government        -> government bonds
  S11+S12  non-financial + financial -> investment-grade credit
The euro area aggregate (U2) replaces its members to avoid double counting. Countries enter
and leave the panel over time, so growth is chain-linked on the countries present in both
quarters.

Preqin growth observations (manual CSV): published private capital AUM figures. Listed
private equity prices do not track Preqin AUM (annual correlation 0.2 over 2013-2023).
"""
from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parent / "data" / "gmp"
BIS_CACHE = DATA / "bis_debt_outstanding_usd_bn.csv"
PREQIN_CSV = DATA / "preqin_growth_observations.csv"
BIS_URL = (
    "https://stats.bis.org/api/v1/data/WS_NA_SEC_DSS/"
    "Q.N..XW.S11+S12+S13.S1.N.L.LE.F3.T._Z.USD._T.M.V.N._T/all"
    "?startPeriod=2010-Q1&format=csv"
)
EURO_MEMBERS = {
    "AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR",
    "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PT", "SI", "SK",
}
BIS_SECTORS = {"government": ["S13"], "ig_credit": ["S11", "S12"]}


def fetch_bis(timeout: int = 180) -> pd.DataFrame:
    """Long table: quarter_end, country, sector, usd_bn. Falls back to the cache on failure."""
    try:
        with urllib.request.urlopen(BIS_URL, timeout=timeout) as resp:
            raw = pd.read_csv(io.BytesIO(resp.read()), low_memory=False)
        df = raw[["TIME_PERIOD", "REF_AREA", "REF_SECTOR", "OBS_VALUE"]].dropna()
        df.columns = ["quarter", "country", "sector", "usd_bn"]
        df["quarter_end"] = pd.PeriodIndex(df["quarter"], freq="Q").to_timestamp("Q").normalize()
        df = df[["quarter_end", "country", "sector", "usd_bn"]].sort_values(
            ["quarter_end", "country", "sector"])
        df.to_csv(BIS_CACHE, index=False)
        df.attrs["origin"] = "live"
    except Exception as exc:  # network or format failure: use the last good copy
        if not BIS_CACHE.exists():
            raise RuntimeError(f"BIS fetch failed and no cache: {exc}") from exc
        df = pd.read_csv(BIS_CACHE, parse_dates=["quarter_end"])
        df.attrs["origin"] = f"cache ({exc.__class__.__name__})"
    return df


def bis_chain(df: pd.DataFrame, sectors: list[str]) -> pd.Series:
    """Cumulative log level of USD market value, chain-linked on a matched country panel."""
    x = df[df.sector.isin(sectors) & ~df.country.isin(EURO_MEMBERS)]
    wide = x.pivot_table(index="quarter_end", columns=["country", "sector"], values="usd_bn")
    # a country counts only when it reports every requested sector
    wide = wide.T.groupby(level=0).sum(min_count=len(sectors)).T
    steps = [0.0]
    for i in range(1, len(wide)):
        a, b = wide.iloc[i - 1], wide.iloc[i]
        m = a.notna() & b.notna() & (a > 0)
        steps.append(float(np.log(b[m].sum() / a[m].sum())))
    return pd.Series(np.cumsum(steps), index=wide.index)


def preqin_path(anchor_value_bn: float, anchor_date: pd.Timestamp, gap_growth: float,
                months: pd.DatetimeIndex) -> tuple[pd.Series, str]:
    """Log growth of private capital from the anchor date to each month.

    Observed half-year ratios are chained in order. Before the first observation the path
    grows at gap_growth (annual log rate). After the last observation it grows at the
    annualised log rate of the last 12 months of observations.
    """
    obs = pd.read_csv(PREQIN_CSV, parse_dates=["from_date", "to_date"]).sort_values("from_date")
    obs["g"] = np.log(obs.to_usd_tn / obs.from_usd_tn)
    knots = [(anchor_date, 0.0)]
    first = obs.from_date.iloc[0]
    if first > anchor_date:
        knots.append((first, gap_growth * (first - anchor_date).days / 365.25))
    level = knots[-1][1]
    for _, r in obs.iterrows():
        level += r.g
        knots.append((r.to_date, level))
    last = obs.to_date.iloc[-1]
    recent = obs[obs.from_date >= last - pd.DateOffset(years=1)]
    span = (recent.to_date.max() - recent.from_date.min()).days / 365.25
    tail_rate = recent.g.sum() / span
    kx = np.array([k[0].value for k in knots], dtype=float)
    ky = np.array([k[1] for k in knots])
    out = []
    for m in months:
        if m <= last:
            out.append(float(np.interp(m.value, kx, ky)))
        else:
            out.append(level + tail_rate * (m - last).days / 365.25)
    note = (f"Preqin observations to {last.date()}, then {tail_rate * 100:.1f}%/yr "
            f"(last 12 months); gap before {first.date()} at {gap_growth * 100:.1f}%/yr")
    return pd.Series(out, index=months), note
