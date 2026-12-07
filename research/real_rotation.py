"""SD Desk cheapest-of-N rotation on real fund histories, with candidate extra sleeves.

Rule (fetch_data.compute_recommendation): each month put the contribution into the
equity sleeve with the lowest log OLS channel Z (desk welford_ols on weekly closes).
If the lowest Z >= +1.5, park it in gilts (IGLS). When the lowest Z <= 0, sweep the
parked gilts into that sleeve. No selling.

Data: justETF performance-chart API, GBP total return, daily (research/real_sleeves.py
cache). Each live fund is chained onto the oldest fund on the same index:
IUSA > CSP1, ISF > CUKX, UB02 > SJPA, MIDD > VMIG, HLTW > XWHS, XPXJ > XPEJ, IWRD > SWDA.
AVSG before Sept 2024: 70% DFSVX + 30% DISVX (Dimensional US and international small
value funds, real fund prices in USD, converted to GBP).

Channel fit starts 5 years before the first buy, or at the sleeve's first price if later.
A sleeve joins the rotation once it has 2 years of prices inside the fit.

Usage: python3 research/real_rotation.py <daily.parquet with DFSVX, DISVX, GBP=X>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from fetch_data import _to_weekly_iso, welford_ols  # noqa: E402
from rotation_check import irr_monthly  # noqa: E402
import real_sleeves as rs  # noqa: E402

EXTRA = {"IGLS": "IE00B4WXJK79", "CUKX": "IE00B53HP851"}
CHAIN = {"US": ["IUSA", "CSP1"], "UK": ["ISF", "CUKX"], "JP": ["UB02", "SJPA"], "F250": ["MIDD", "VMIG"],
         "XWHS": ["HLTW", "XWHS"], "XPEJ": ["XPXJ", "XPEJ"], "TDGB": ["TDGB"], "SWDA": ["IWRD", "SWDA"],
         "IGLS": ["IGLS"]}
END = "2026-11-30"


def clean(px: pd.Series) -> pd.Series:
    r = px.dropna().pct_change()
    r[r.abs() > 0.25] = 0.0
    return (1 + r.fillna(0)).cumprod()


def chain(parts: list[pd.Series]) -> pd.Series:
    out = clean(parts[0])
    for p in parts[1:]:
        p = clean(p)
        join = p.index[0]
        if join <= out.index[0]:
            out = p
            continue
        out = pd.concat([out[:join].iloc[:-1], p * out[:join].iloc[-1] / p.iloc[0]])
    return out


def series(daily_path: Path) -> pd.DataFrame:
    eq = pd.read_csv(rs.DATA / "justetf_equity.csv")
    isin = dict(zip(eq["ticker"], eq["isin"])) | EXTRA | {"AVSG": "IE0003R87OG3"}
    need = sorted({isin[t] for v in CHAIN.values() for t in v} | {isin["AVSG"]})
    px = rs.fetch(need)
    S = {k: chain([px[isin[t]] for t in v]) for k, v in CHAIN.items()}
    d = pd.read_parquet(daily_path)
    fx = d["GBP=X"].ffill()
    gbp = lambda s: s.dropna() * fx.reindex(s.dropna().index).ffill().bfill()  # noqa: E731
    b = pd.concat([gbp(d["DFSVX"]).pct_change(), gbp(d["DISVX"]).pct_change()], axis=1).dropna()
    blend = (1 + b.iloc[:, 0] * 0.7 + b.iloc[:, 1] * 0.3).cumprod()
    S["AVSG"] = chain([blend, px[isin["AVSG"]]])
    W = pd.DataFrame({k: _to_weekly_iso(pd.DataFrame({"close": v, "volume": 0.0}))["close"] for k, v in S.items()})
    return W.sort_index()[:END]


def sim(W: pd.DataFrame, sleeves: list[str], start: str, rule: str = "cheapest", gate: float = 1.5,
        cap: dict | None = None):
    """cap: sleeve -> max share of the pot. A capped sleeve at its cap is skipped for the next cheapest."""
    cap = cap or {}
    first = W.groupby([W.index.year, W.index.month]).head(1).index
    months = [t for t in first if t >= pd.Timestamp(start)]
    fit0 = pd.Timestamp(start) - pd.DateOffset(years=5)
    hold = {k: 0.0 for k in sleeves}
    park, flows, vals, picks = 0.0, [], [], []
    for i, t in enumerate(months):
        j = W.index.get_loc(t)
        live = {}
        for k in sleeves:
            s = W[k].iloc[:j + 1]
            s = s[s.index >= fit0].dropna()
            if len(s) >= 104:
                live[k] = welford_ols(s.values)["z"]
        if rule == "equal":
            for k in live:
                hold[k] += 1 / len(live)
        else:
            tot = sum(hold.values()) + park + 1.0
            ok = {k: z for k, z in live.items() if k not in cap or (hold[k] + 1.0) / tot <= cap[k]}
            best = min(ok, key=ok.get)
            if live[best] >= gate:
                park += 1
                picks.append("IGLS")
            else:
                hold[best] += 1
                picks.append(best)
                if live[best] <= 0 and park:
                    hold[best] += park
                    park = 0.0
        flows.append(1.0)
        nxt = months[i + 1] if i + 1 < len(months) else W.index[-1]
        seg = W.loc[t:nxt].ffill()
        g = seg.iloc[-1] / seg.iloc[0]
        for k in sleeves:
            if hold[k]:
                hold[k] *= g[k]
        park *= g["IGLS"]
        vals.append(sum(hold.values()) + park)
    v = np.array(vals)
    twr = v[1:] / (v[:-1] + 1.0) - 1
    nav = np.cumprod(1 + twr)
    dd = (nav / np.maximum.accumulate(nav) - 1).min() * 100
    term = v[-1]
    mix = {k: round(x / term * 100) for k, x in hold.items()}
    pk = pd.Series(picks).value_counts(normalize=True).mul(100).round().to_dict() if picks else {}
    return irr_monthly(np.array(flows), term) * 100, dd, twr.std() * 12 ** .5 * 100, mix, pk


SCEN = {
    "now: US UK JP AVSG F250": ["US", "UK", "JP", "AVSG", "F250"],
    "+ XWHS": ["US", "UK", "JP", "AVSG", "F250", "XWHS"],
    "+ TDGB": ["US", "UK", "JP", "AVSG", "F250", "TDGB"],
    "+ XPEJ": ["US", "UK", "JP", "AVSG", "F250", "XPEJ"],
    "+ XWHS + TDGB": ["US", "UK", "JP", "AVSG", "F250", "XWHS", "TDGB"],
    "+ XWHS + TDGB + XPEJ": ["US", "UK", "JP", "AVSG", "F250", "XWHS", "TDGB", "XPEJ"],
    "XWHS in place of F250": ["US", "UK", "JP", "AVSG", "XWHS"],
    "core 3 only": ["US", "UK", "JP"],
}
CAPS = {
    "+ XWHS, capped 15%": (["US", "UK", "JP", "AVSG", "F250", "XWHS"], {"XWHS": 0.15}),
    "XWHS in place of F250, capped 20%": (["US", "UK", "JP", "AVSG", "XWHS"], {"XWHS": 0.20}),
}


def main(daily_path: Path):
    W = series(daily_path)
    print("weekly data", {k: str(W[k].first_valid_index().date()) for k in W})
    rows = []
    for start in ["2013-01-01", "2016-01-01", "2019-01-01"]:
        for lab, sl in SCEN.items():
            if "TDGB" in sl and start < "2019":
                continue
            irr, dd, vol, mix, pk = sim(W, sl, start)
            eirr, edd, evol, _, _ = sim(W, sl, start, rule="equal")
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol,
                         "equal IRR": eirr, "equal DD": edd, "end mix %": mix, "picks %": pk})
        for lab, (sl, cp) in CAPS.items():
            irr, dd, vol, mix, pk = sim(W, sl, start, cap=cp)
            rows.append({"start": start[:4], "set": lab, "IRR": irr, "maxDD": dd, "vol": vol,
                         "end mix %": mix, "picks %": pk})
        wirr, wdd, wvol, _, _ = sim(W, ["SWDA"], start, rule="equal")
        rows.append({"start": start[:4], "set": "world SWDA", "IRR": wirr, "maxDD": wdd, "vol": wvol})
    t = pd.DataFrame(rows)
    pd.set_option("display.width", 260)
    pd.set_option("display.max_colwidth", 120)
    print(t.round(2).to_string(index=False))
    t.to_csv(rs.DATA / "real_rotation.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
