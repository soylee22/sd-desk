#!/usr/bin/env python3
"""Extract a verified multi-pillar snapshot from all SD Desk datasets and render rotatable FT-style PNG charts.

Reads:
  - public/data/market_data.json       (Core 7-sleeve LSE desk + SWDA Signals & tilt)
  - public/data/global_macro.json      (28 countries, sovereign bond curves, commodities, crypto)
  - public/data/global_stocks.json     (~869 S&P 500, FTSE 100, Euro Stoxx 50, Nikkei 225 stocks)
  - public/data/global_funds.json      (~2,891 Trading 212 ETFs + AIC investment trusts)
  - public/data/top20_sma.json         (Global Top 20 mega-caps + Core 7 ETFs 21M SMA & CTM)
  - public/data/global_status.json
  - public/data/dispatches/index.json  (recent beats/headlines to enforce editorial rotation)

Writes:
  - JSON briefing packet (default: /tmp/sd-desk-dispatch-snapshot.json)
  - Up to 6 publication-grade FT-styled PNG charts under public/data/dispatches/charts/
    (writer picks the 2-3 that belong to today's story; publish_dispatch.py prunes unused ones)
"""
from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "public" / "data"

# Financial Times editorial colour palette
FT_PAPER = "#FFF1E5"
FT_PANEL = "#FFF7F0"
FT_INK = "#33302E"
FT_MUTED = "#66605C"
FT_GRID = "#E6D9CE"
FT_TEAL = "#0D7680"
FT_TEAL_LIGHT = "#5AA6AE"
FT_CLARET = "#990F3D"
FT_CORAL = "#D95F43"
FT_OXFORD = "#0F5499"
FT_AMBER = "#C77D1A"
FT_SLATE = "#7A746E"

ALL_CHART_IDS = (
    "cross-asset",
    "countries",
    "bond-curves",
    "top20-sma",
    "funds-sectors",
    "stocks-sectors",
)


def _load_json(rel_path: str, optional: bool = False) -> dict[str, Any]:
    path = DATA_DIR / rel_path
    if not path.exists():
        if optional:
            return {}
        raise FileNotFoundError(f"Missing required SD Desk data file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _z_colour(z: float) -> str:
    if z <= -1.0:
        return FT_TEAL
    if z <= 0.0:
        return FT_TEAL_LIGHT
    if z < 1.5:
        return FT_AMBER
    return FT_CLARET


def _row_dict(row: list[Any], fields: list[str], stat_fields: list[str]) -> dict[str, Any]:
    d = {fields[i]: row[i] for i in range(min(len(fields), len(row)))}
    for key in ("d2500_log", "d2500_lin", "max_log", "max_lin"):
        arr = d.get(key)
        if isinstance(arr, list):
            d[key] = {stat_fields[i]: arr[i] for i in range(min(len(stat_fields), len(arr)))}
    return d


def _swda_tilt_target(z: float | None, base: float = 80.0) -> float | None:
    if z is None:
        return None
    lo = max(0.0, base - 20.0)
    hi = min(100.0, base + 15.0)
    return round(max(lo, min(hi, base - 10.0 * float(z))), 1)


def _trim_label(text: str, max_len: int = 34) -> str:
    s = str(text or "").strip()
    return s if len(s) <= max_len else s[: max_len - 1].rstrip() + "..."


def build_snapshot(edition_date: str) -> dict[str, Any]:
    md = _load_json("market_data.json")
    gm = _load_json("global_macro.json")
    gs = _load_json("global_stocks.json")
    gst = _load_json("global_status.json", optional=True)
    gf = _load_json("global_funds.json", optional=True)
    t20 = _load_json("top20_sma.json", optional=True)
    idx_doc = _load_json("dispatches/index.json", optional=True)

    # 1. Core LSE 7-sleeve desk + SWDA Signals
    core_sleeves = []
    for aid in md["order"]:
        a = md["assets"][aid]
        st = a.get("summary_spliced_log_1W") if (aid == "IGL5" and "summary_spliced_log_1W" in a) else a["summary_max_log_1W"]
        core_sleeves.append({
            "id": aid,
            "name": a.get("name", aid),
            "region": a.get("region", ""),
            "role": a.get("role", ""),
            "yf": a.get("yf", ""),
            "currency": a.get("currency", ""),
            "asof": a.get("asof", ""),
            "last": a.get("last"),
            "day_chg_pct": a.get("day_chg_pct"),
            "wk_chg_pct": a.get("wk_chg_pct"),
            "z": round(float(st["z"]), 3),
            "r": round(float(st["r"]), 4),
            "n": int(st["n"]),
            "trend_pct": round(float(st["trend_pct"]), 2),
            "mean_now": round(float(st["mean_now"]), 4),
            "mean_1y": round(float(st["mean_1y"]), 4),
            "to_mean_1y_pct": round(float(st["to_mean_1y_pct"]), 2),
        })

    swda_raw = md.get("swda_signals", {})
    swda_summary = None
    if swda_raw:
        sw_asset = swda_raw.get("asset", {})
        windows_clean = {}
        for k, v in (swda_raw.get("windows") or {}).items():
            if isinstance(v, dict):
                z_val = v.get("z")
                windows_clean[k] = {
                    "state": v.get("state"),
                    "z": z_val,
                    "r": v.get("r"),
                    "switches_per_yr": v.get("switches_per_yr"),
                    "last_switch": v.get("last_switch"),
                    "tilt_80_20_stocks_pct": _swda_tilt_target(z_val, 80.0),
                }
        swda_summary = {
            "asof": sw_asset.get("asof"),
            "last": sw_asset.get("last"),
            "day_chg_pct": sw_asset.get("day_chg_pct"),
            "wk_chg_pct": sw_asset.get("wk_chg_pct"),
            "sma40": swda_raw.get("sma40"),
            "windows": windows_clean,
        }

    # 2. Countries (28)
    countries = []
    for c in gm.get("countries", []):
        ml = c.get("stats", {}).get("max_log") or {}
        d25 = c.get("stats", {}).get("d2500_log") or {}
        countries.append({
            "id": c["id"],
            "country": c.get("country", c["id"]),
            "group": c.get("group", ""),
            "index": c.get("name", ""),
            "yf": c.get("yf_used", c.get("yf", "")),
            "asof": c.get("asof", ""),
            "close": c.get("close"),
            "z": ml.get("z"),
            "dz": ml.get("dz"),
            "r": ml.get("r"),
            "trend_pct": ml.get("trend_pct"),
            "to_mean_1y_pct": ml.get("to_mean_1y_pct"),
            "d2500_z": d25.get("z"),
            "cross": c.get("cross"),
        })
    countries_sorted = sorted([c for c in countries if c["z"] is not None], key=lambda x: x["z"])
    countries_by_dz = sorted([c for c in countries if c["dz"] is not None], key=lambda x: x["dz"])

    # 3. Bonds, Commodities, Crypto
    bonds, commodities, crypto = [], [], []
    for m in gm.get("macro", []):
        ml = m.get("stats", {}).get("max_log") or {}
        d25 = m.get("stats", {}).get("d2500_log") or {}
        item = {
            "id": m["id"],
            "name": m.get("name", m["id"]),
            "category": m.get("category", ""),
            "yf": m.get("yf_used", m.get("yf", "")),
            "currency": m.get("currency", ""),
            "asof": m.get("asof", ""),
            "close": m.get("close"),
            "z": ml.get("z"),
            "dz": ml.get("dz"),
            "r": ml.get("r"),
            "trend_pct": ml.get("trend_pct"),
            "to_mean_1y_pct": ml.get("to_mean_1y_pct"),
            "d2500_z": d25.get("z"),
            "cross": m.get("cross"),
        }
        cat = item["category"].lower()
        if cat == "bond":
            bonds.append(item)
        elif cat == "crypto":
            crypto.append(item)
        else:
            commodities.append(item)

    # 4. Single Stocks (~869 constituents)
    fields = gs.get("fields", [])
    stat_fields = gs.get("stat_fields", [])
    parsed_stocks = [_row_dict(r, fields, stat_fields) for r in gs.get("rows", [])]

    zone_counts = {"le_m2": 0, "m2_m1": 0, "m1_0": 0, "p0_p1": 0, "p1_p2": 0, "ge_p2": 0}
    by_index: dict[str, list[float]] = {}
    by_sector: dict[str, list[float]] = {}
    high_fit_stocks = []
    stock_movers = []

    for s in parsed_stocks:
        st = s.get("d2500_log") or s.get("max_log") or {}
        ml = s.get("max_log") or {}
        z = st.get("z")
        r = st.get("r")
        dz = st.get("dz")
        if z is None:
            continue
        zf = float(z)
        if zf <= -2:
            zone_counts["le_m2"] += 1
        elif zf <= -1:
            zone_counts["m2_m1"] += 1
        elif zf <= 0:
            zone_counts["m1_0"] += 1
        elif zf < 1:
            zone_counts["p0_p1"] += 1
        elif zf < 2:
            zone_counts["p1_p2"] += 1
        else:
            zone_counts["ge_p2"] += 1

        idx_name = s.get("index") or "OTHER"
        by_index.setdefault(idx_name, []).append(zf)
        sec = s.get("sector") or "Other"
        by_sector.setdefault(sec, []).append(zf)

        stock_item = {
            "ticker": s.get("ticker"),
            "name": s.get("name"),
            "index": idx_name,
            "sector": sec,
            "currency": s.get("currency"),
            "close": s.get("close"),
            "asof": s.get("asof"),
            "d2500_z": round(zf, 3),
            "d2500_dz": round(float(dz), 3) if dz is not None else None,
            "d2500_r": round(float(r), 4) if r is not None else None,
            "max_z": ml.get("z"),
            "max_r": ml.get("r"),
            "to_mean_1y_pct": st.get("to_mean_1y_pct"),
        }
        if r is not None and float(r) >= 0.75:
            high_fit_stocks.append(stock_item)
        if dz is not None:
            stock_movers.append(stock_item)

    high_fit_sorted = sorted(high_fit_stocks, key=lambda x: x["d2500_z"])
    stock_movers_sorted = sorted(stock_movers, key=lambda x: x["d2500_dz"])
    index_medians = {k: round(statistics.median(v), 3) for k, v in sorted(by_index.items()) if v}
    index_breadth = {}
    for k, vals in sorted(by_index.items()):
        n_v = len(vals)
        if not n_v:
            continue
        index_breadth[k] = {
            "count": n_v,
            "median_z": round(statistics.median(vals), 3),
            "pct_below_m1": round(100.0 * sum(1 for x in vals if x <= -1.0) / n_v, 1),
            "pct_neutral": round(100.0 * sum(1 for x in vals if -1.0 < x < 1.0) / n_v, 1),
            "pct_above_p1": round(100.0 * sum(1 for x in vals if x >= 1.0) / n_v, 1),
        }
    sector_medians = sorted(
        [{"sector": k, "median_z": round(statistics.median(v), 3), "count": len(v)} for k, v in by_sector.items() if len(v) >= 10],
        key=lambda x: x["median_z"],
    )

    # 5. Global Funds (~2,891 Trading 212 ETFs + AIC Investment Trusts)
    funds_summary: dict[str, Any] = {"available": False}
    if gf.get("rows"):
        f_fields = gf.get("fields", [])
        f_sfields = gf.get("stat_fields", [])
        parsed_funds = [_row_dict(r, f_fields, f_sfields) for r in gf["rows"]]

        etf_sector_vals: dict[str, list[float]] = {}
        it_sector_vals: dict[str, list[float]] = {}
        clean_etfs: list[dict[str, Any]] = []
        aic_its: list[dict[str, Any]] = []
        all_fund_movers: list[dict[str, Any]] = []

        for f in parsed_funds:
            kind = f.get("kind") or "ETF"
            sec = f.get("sector") or "Other"
            st = f.get("d2500_log") or f.get("max_log") or {}
            ml = f.get("max_log") or {}
            z = st.get("z")
            r = st.get("r")
            n = st.get("n") or 0
            dz = st.get("dz")
            if z is None:
                continue
            zf = float(z)
            is_lev = "leveraged" in sec.lower() or "inverse" in sec.lower()
            entry = {
                "ticker": f.get("ticker"),
                "name": f.get("name"),
                "kind": kind,
                "sector": sec,
                "detail": f.get("detail") or "",
                "currency": f.get("currency"),
                "close": f.get("close"),
                "asof": f.get("asof"),
                "z": round(zf, 3),
                "dz": round(float(dz), 3) if dz is not None else None,
                "r": round(float(r), 4) if r is not None else None,
                "n": int(n),
                "max_z": round(float(ml["z"]), 3) if ml.get("z") is not None else None,
                "max_r": round(float(ml["r"]), 4) if ml.get("r") is not None else None,
                "trend_pct": round(float(st["trend_pct"]), 2) if st.get("trend_pct") is not None else None,
            }

            if kind == "IT":
                if int(n) >= 260:
                    it_sector_vals.setdefault(sec, []).append(zf)
                    aic_its.append(entry)
            else:
                if not is_lev and int(n) >= 260:
                    etf_sector_vals.setdefault(sec, []).append(zf)
                    if r is not None and float(r) >= 0.70:
                        clean_etfs.append(entry)
            if not is_lev and int(n) >= 260 and dz is not None:
                all_fund_movers.append(entry)

        clean_etfs.sort(key=lambda x: x["z"])
        aic_its_sorted = sorted(aic_its, key=lambda x: x["z"])
        aic_its_high_fit = sorted([x for x in aic_its if (x["r"] or 0) >= 0.65], key=lambda x: x["z"])
        all_fund_movers.sort(key=lambda x: x["dz"])

        etf_sector_medians = sorted(
            [{"sector": k, "median_z": round(statistics.median(v), 3), "count": len(v)} for k, v in etf_sector_vals.items() if len(v) >= 10],
            key=lambda x: x["median_z"],
        )
        it_sector_medians = sorted(
            [{"sector": k, "median_z": round(statistics.median(v), 3), "count": len(v)} for k, v in it_sector_vals.items() if len(v) >= 5],
            key=lambda x: x["median_z"],
        )

        funds_summary = {
            "available": True,
            "generated_at": gf.get("generated_at"),
            "counts": gf.get("counts"),
            "etf_sector_medians": etf_sector_medians,
            "it_sector_medians": it_sector_medians,
            "cheapest_clean_etfs_10": clean_etfs[:10],
            "richest_clean_etfs_10": list(reversed(clean_etfs[-10:])),
            "cheapest_aic_its_8": aic_its_sorted[:8],
            "richest_aic_its_8": list(reversed(aic_its_sorted[-8:])),
            "cheapest_high_fit_its_8": aic_its_high_fit[:8],
            "richest_high_fit_its_8": list(reversed(aic_its_high_fit[-8:])),
            "biggest_fallers_8": all_fund_movers[:8],
            "biggest_risers_8": list(reversed(all_fund_movers[-8:])),
            "crossings": gf.get("crossings", [])[:25],
        }

    # 6. Top 20 Mega-Cap 21M SMA + CTM Pullback Scanner (+ Core ETFs 7)
    top20_summary: dict[str, Any] = {"available": False}
    if t20.get("rows"):
        def _slim_t20(r: dict[str, Any]) -> dict[str, Any]:
            mc = r.get("m_ctm") or {}
            wc = r.get("w_ctm") or {}
            return {
                "rank": r.get("rank"),
                "ticker": r.get("ticker"),
                "name": r.get("name"),
                "country": r.get("country"),
                "market_cap_bn": r.get("market_cap_bn"),
                "asof": r.get("asof"),
                "price": r.get("price"),
                "day_chg_pct": r.get("day_chg_pct"),
                "sma21m": r.get("sma21m"),
                "pct_sma": r.get("pct_sma"),
                "atr_dist": r.get("atr_dist"),
                "zone": r.get("zone"),
                "signal": r.get("signal"),
                "action": r.get("action"),
                "pct_200w": r.get("pct_200w"),
                "m_ctm": mc.get("value"),
                "m_ctm_dir": mc.get("direction"),
                "m_ctm_regime": mc.get("regime"),
                "w_ctm": wc.get("value"),
                "w_ctm_dir": wc.get("direction"),
                "w_ctm_regime": wc.get("regime"),
                "new_in_top20": r.get("new_in_top20", False),
            }

        t20_rows = [_slim_t20(r) for r in t20["rows"]]
        etf_rows = [_slim_t20(r) for r in (t20.get("etfs") or {}).get("rows", [])]
        top20_summary = {
            "available": True,
            "generated_at": t20.get("generated_at"),
            "counts": t20.get("counts"),
            "picks": t20.get("picks", []),
            "watching": t20.get("watching", []),
            "membership_changes": t20.get("membership_changes"),
            "rows_by_pct_sma": sorted(t20_rows, key=lambda x: x["pct_sma"] if x["pct_sma"] is not None else 999),
            "core_etfs_7": etf_rows,
        }

    recent_editions = [
        {
            "date": e.get("date"),
            "beat": e.get("beat"),
            "kicker": e.get("kicker"),
            "title": e.get("title"),
        }
        for e in (idx_doc.get("editions") or [])[:6]
    ]

    return {
        "edition_date": edition_date,
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "recent_editions": recent_editions,
        "data_freshness": {
            "market_data_generated_at": md.get("generated_at"),
            "global_macro_generated_at": gst.get("macro_generated_at") or gm.get("generated_at"),
            "global_stocks_generated_at": gst.get("stocks_generated_at") or gs.get("generated_at"),
            "global_funds_generated_at": gf.get("generated_at"),
            "top20_generated_at": t20.get("generated_at"),
            "core_asof": core_sleeves[0]["asof"] if core_sleeves else "",
            "us_index_asof": next((c["asof"] for c in countries if c["id"] == "US"), ""),
        },
        "core_desk": {
            "countdown": md.get("countdown"),
            "recommendation": md.get("recommendation"),
            "sleeves": core_sleeves,
            "swda": swda_summary,
        },
        "countries": {
            "count": len(countries_sorted),
            "median_z": round(statistics.median([c["z"] for c in countries_sorted]), 3) if countries_sorted else None,
            "cheapest_6": countries_sorted[:6],
            "richest_6": list(reversed(countries_sorted[-6:])),
            "biggest_fallers_5": countries_by_dz[:5],
            "biggest_risers_5": list(reversed(countries_by_dz[-5:])),
            "all_ranked": countries_sorted,
        },
        "bonds": bonds,
        "commodities": commodities,
        "crypto": crypto,
        "macro_crossings": gm.get("crossings", []),
        "stocks": {
            "total": len(parsed_stocks),
            "counts": gs.get("counts"),
            "zone_counts_d2500_log": zone_counts,
            "index_median_z": index_medians,
            "index_breadth": index_breadth,
            "sector_medians": sector_medians,
            "cheapest_high_fit_10": high_fit_sorted[:10],
            "richest_high_fit_10": list(reversed(high_fit_sorted[-10:])),
            "biggest_fallers_8": stock_movers_sorted[:8],
            "biggest_risers_8": list(reversed(stock_movers_sorted[-8:])),
            "crossings_count": len(gs.get("crossings", [])),
            "crossings_sample": gs.get("crossings", [])[:25],
        },
        "funds": funds_summary,
        "top20": top20_summary,
    }


def _style_ft_axes(ax: plt.Axes) -> None:
    ax.set_facecolor(FT_PAPER)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(FT_GRID)
    ax.spines["bottom"].set_color(FT_INK)
    ax.spines["bottom"].set_linewidth(0.8)
    ax.tick_params(colors=FT_INK, labelsize=9.2)


def render_chart_cross_asset(snap: dict[str, Any], out_path: Path) -> dict[str, str]:
    """Chart 1: Cross-asset Z-score spectrum across Core LSE, Bonds, Commodities, Crypto."""
    rows: list[tuple[str, float, str]] = []
    for s in snap["core_desk"]["sleeves"]:
        rows.append((f"{s['id']} ({s['region'].split('(')[0].strip()})", s["z"], "Core Desk"))
    for b_id in ("GLTL", "INXG", "IEF", "TLT", "IBGL"):
        b = next((x for x in snap["bonds"] if x["id"] == b_id), None)
        if b and b["z"] is not None:
            rows.append((f"{b['id']} ({b['name']})", float(b["z"]), "Bonds"))
    for c_id in ("GOLD", "COPPER", "BRENT", "NATGAS"):
        c = next((x for x in snap["commodities"] if x["id"] == c_id), None)
        if c and c["z"] is not None:
            rows.append((f"{c['name']}", float(c["z"]), "Commodities"))
    for cr in snap["crypto"]:
        if cr["z"] is not None:
            rows.append((f"{cr['name']} ({cr['id']})", float(cr["z"]), "Crypto"))

    rows.sort(key=lambda x: x[1])
    labels = [r[0] for r in rows]
    vals = [r[1] for r in rows]
    colours = [_z_colour(v) for v in vals]

    fig, ax = plt.subplots(figsize=(9.2, 6.2), dpi=180)
    fig.patch.set_facecolor(FT_PAPER)
    _style_ft_axes(ax)

    y = np.arange(len(rows))
    ax.axvspan(-1.0, 1.0, color="#F3E2D2", alpha=0.7, zorder=0)
    ax.axvline(0.0, color=FT_INK, linewidth=1.0, zorder=1)
    ax.axvline(1.5, color=FT_CLARET, linestyle="--", linewidth=1.0, alpha=0.75, zorder=1)
    ax.grid(axis="x", color=FT_GRID, linewidth=0.7, zorder=0)

    ax.barh(y, vals, height=0.62, color=colours, edgecolor="none", zorder=3)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.2, color=FT_INK, fontweight="medium")

    lim = max(3.0, max(abs(v) for v in vals) + 0.55)
    ax.set_xlim(-lim, lim)
    for yi, v in zip(y, vals):
        offset = 0.08 if v >= 0 else -0.08
        ha = "left" if v >= 0 else "right"
        ax.text(v + offset, yi, f"{v:+.2f} SD", va="center", ha=ha, fontsize=8.5, color=FT_INK, fontweight="bold")

    ax.text(1.56, 0.35, "+1.5 SD\ngilt gate", color=FT_CLARET, fontsize=8.4, fontweight="bold", va="bottom", ha="left")

    fig.lines.append(plt.Line2D([0.04, 0.14], [0.965, 0.965], transform=fig.transFigure, color=FT_INK, linewidth=3.0))
    fig.text(0.04, 0.935, "Cross-asset valuation spectrum", fontsize=14.5, fontweight="bold", color=FT_INK, family="serif")
    fig.text(0.04, 0.902, "Full-history weekly log-regression Z-score (standard deviations from trend)", fontsize=9.8, color=FT_MUTED)
    asof = snap["data_freshness"].get("core_asof") or snap["edition_date"]
    fig.text(0.04, 0.018, f"Source: SD Desk / Yahoo Finance Welford OLS · Core as of {asof} · Global Radar as of {snap['data_freshness'].get('us_index_asof', asof)}", fontsize=8.0, color=FT_MUTED)

    ax.set_xlabel("Standard deviations from long-run log trend (SD)", fontsize=9.2, color=FT_MUTED, labelpad=6)
    plt.subplots_adjust(left=0.31, right=0.95, top=0.86, bottom=0.11)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=FT_PAPER)
    plt.close(fig)
    return {
        "id": "cross-asset",
        "file": f"data/dispatches/charts/{out_path.name}",
        "title": "Cross-asset valuation spectrum",
        "caption": "Full-history weekly log-regression Z-scores across the core 7-sleeve desk, sovereign bonds, commodities, and crypto.",
    }


def render_chart_countries(snap: dict[str, Any], out_path: Path) -> dict[str, str]:
    """Chart 2: All 28 country benchmarks ranked by Max Log 1W Z-score with 1W dZ tags."""
    rows = snap["countries"]["all_ranked"]
    labels = [
        c["index"] if c["index"].lower().startswith(c["country"].lower()) else f"{c['country']} ({c['index']})"
        for c in rows
    ]
    vals = [float(c["z"]) for c in rows]
    dzs = [c.get("dz") for c in rows]
    colours = [_z_colour(v) for v in vals]

    fig, ax = plt.subplots(figsize=(9.2, 7.8), dpi=180)
    fig.patch.set_facecolor(FT_PAPER)
    _style_ft_axes(ax)

    y = np.arange(len(rows))
    ax.axvspan(-1.0, 1.0, color="#F3E2D2", alpha=0.65, zorder=0)
    ax.axvline(0.0, color=FT_INK, linewidth=1.0, zorder=1)
    ax.grid(axis="x", color=FT_GRID, linewidth=0.65, zorder=0)

    ax.barh(y, vals, height=0.68, color=colours, edgecolor="none", zorder=3)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.3, color=FT_INK)

    lim = max(3.2, max(abs(v) for v in vals) + 0.85)
    ax.set_xlim(-lim, lim)
    for yi, v, dz in zip(y, vals, dzs):
        offset = 0.08 if v >= 0 else -0.08
        ha = "left" if v >= 0 else "right"
        dz_txt = f" ({dz:+.2f})" if isinstance(dz, (int, float)) else ""
        ax.text(v + offset, yi, f"{v:+.2f}{dz_txt}", va="center", ha=ha, fontsize=7.6, color=FT_INK)

    fig.lines.append(plt.Line2D([0.04, 0.14], [0.972, 0.972], transform=fig.transFigure, color=FT_INK, linewidth=3.0))
    fig.text(0.04, 0.946, "Global equity dispersion: 28 national benchmarks", fontsize=14.5, fontweight="bold", color=FT_INK, family="serif")
    med = snap["countries"].get("median_z")
    med_txt = f" · Global median {med:+.2f} SD" if med is not None else ""
    fig.text(0.04, 0.919, f"Full-history weekly log Z-score (parentheses show 1-week change in Z){med_txt}", fontsize=9.5, color=FT_MUTED)
    asof = snap["data_freshness"].get("us_index_asof") or snap["edition_date"]
    fig.text(0.04, 0.015, f"Source: SD Desk Global Radar / Yahoo Finance Welford OLS · Scan as of {asof}", fontsize=8.0, color=FT_MUTED)

    ax.set_xlabel("Standard deviations from long-run log trend (SD)", fontsize=9.0, color=FT_MUTED, labelpad=6)
    plt.subplots_adjust(left=0.33, right=0.95, top=0.89, bottom=0.085)
    fig.savefig(out_path, facecolor=FT_PAPER)
    plt.close(fig)
    return {
        "id": "countries",
        "file": f"data/dispatches/charts/{out_path.name}",
        "title": "Global equity dispersion: 28 national benchmarks",
        "caption": "All 28 developed and emerging country indices ranked by full-history log Z-score, with 1-week changes in parentheses.",
    }


def render_chart_bond_curves(snap: dict[str, Any], out_path: Path) -> dict[str, str]:
    """Chart 3: Sovereign bond duration curve matrix (UK Gilts, US Treasuries, Euro Govt)."""
    curves = [
        ("UK Gilts", [("0-5y", "IGLS"), ("All Mat.", "IGLT"), ("15y+", "GLTL"), ("Linkers", "INXG")], FT_OXFORD),
        ("US Treasuries", [("1-3y", "SHY"), ("7-10y", "IEF"), ("20y+", "TLT"), ("TIPS", "TIP")], FT_TEAL),
        ("Euro Govt", [("1-3y", "IBGS"), ("7-10y", "IBGM"), ("15-30y", "IBGL"), (None, None)], FT_CLARET),
    ]
    bond_map = {b["id"]: b for b in snap["bonds"]}

    fig, axes = plt.subplots(1, 3, figsize=(9.4, 4.4), dpi=180, sharey=True)
    fig.patch.set_facecolor(FT_PAPER)

    all_zs = [float(b["z"]) for b in snap["bonds"] if b.get("z") is not None]
    y_min = min(-3.2, min(all_zs) - 0.6) if all_zs else -3.2
    y_max = max(1.6, max(all_zs) + 0.6) if all_zs else 1.6

    for ax, (region_title, buckets, accent) in zip(axes, curves):
        _style_ft_axes(ax)
        valid = [(lbl, bond_map[bid]) for lbl, bid in buckets if lbl and bid in bond_map and bond_map[bid].get("z") is not None]
        xs = np.arange(len(valid))
        zs = [float(b["z"]) for _, b in valid]
        lbls = [f"{lbl}\n({b['id']})" for lbl, b in valid]

        ax.axhspan(-1.0, 1.0, color="#F3E2D2", alpha=0.65, zorder=0)
        ax.axhline(0.0, color=FT_INK, linewidth=0.9, zorder=1)
        ax.grid(axis="y", color=FT_GRID, linewidth=0.65, zorder=0)

        bar_cols = [accent if z <= 0 else FT_CORAL for z in zs]
        ax.bar(xs, zs, width=0.56, color=bar_cols, zorder=3)
        ax.set_xticks(xs)
        ax.set_xticklabels(lbls, fontsize=8.3, color=FT_INK)
        ax.set_ylim(y_min, y_max)
        ax.set_title(region_title, fontsize=11.0, fontweight="bold", color=FT_INK, pad=8, family="serif")

        for xi, z, (_, b) in zip(xs, zs, valid):
            va = "bottom" if z >= 0 else "top"
            off = 0.08 if z >= 0 else -0.10
            ax.text(xi, z + off, f"{z:+.2f}", ha="center", va=va, fontsize=8.4, fontweight="bold", color=FT_INK)

    axes[0].set_ylabel("Weekly Log Z-score (SD)", fontsize=9.2, color=FT_MUTED)

    fig.lines.append(plt.Line2D([0.04, 0.14], [0.955, 0.955], transform=fig.transFigure, color=FT_INK, linewidth=3.0))
    fig.text(0.04, 0.905, "Sovereign bond duration curves: front end to long end", fontsize=14.0, fontweight="bold", color=FT_INK, family="serif")
    fig.text(0.04, 0.855, "Full-history weekly log Z-scores across UK Gilts, US Treasuries, and Eurozone sovereign ETFs", fontsize=9.5, color=FT_MUTED)
    asof = snap["data_freshness"].get("us_index_asof") or snap["edition_date"]
    fig.text(0.04, 0.025, f"Source: SD Desk Global Radar / Yahoo Finance Welford OLS · Negative Z indicates price below long-run trend · As of {asof}", fontsize=8.0, color=FT_MUTED)

    plt.subplots_adjust(left=0.08, right=0.97, top=0.76, bottom=0.17, wspace=0.14)
    fig.savefig(out_path, facecolor=FT_PAPER)
    plt.close(fig)
    return {
        "id": "bond-curves",
        "file": f"data/dispatches/charts/{out_path.name}",
        "title": "Sovereign bond duration curves",
        "caption": "Duration-bucketed weekly log Z-scores across UK Gilts, US Treasuries, and Eurozone government bonds.",
    }


def render_chart_top20_sma(snap: dict[str, Any], out_path: Path) -> dict[str, str] | None:
    """Chart 4: Global Top 20 mega-caps distance from 21-month SMA with Weekly CTM labels."""
    t20 = snap.get("top20") or {}
    rows = [r for r in t20.get("rows_by_pct_sma", []) if r.get("pct_sma") is not None]
    if not rows:
        return None

    labels = [f"#{r['rank']} {_trim_label(r['name'], 22)} ({r['ticker']})" for r in rows]
    vals = [float(r["pct_sma"]) for r in rows]

    def _bar_col(r: dict[str, Any]) -> str:
        act = str(r.get("action") or "").upper()
        if act == "DEPLOY":
            return FT_TEAL
        if act == "WAIT" or float(r["pct_sma"]) < 0:
            return FT_CLARET
        if float(r["pct_sma"]) < 10.0:
            return FT_AMBER
        return FT_OXFORD

    colours = [_bar_col(r) for r in rows]

    fig, ax = plt.subplots(figsize=(9.4, 7.0), dpi=180)
    fig.patch.set_facecolor(FT_PAPER)
    _style_ft_axes(ax)

    y = np.arange(len(rows))
    ax.axvspan(min(-25.0, min(vals) - 8.0), 0.0, color="#F3DDD5", alpha=0.55, zorder=0)
    ax.axvline(0.0, color=FT_INK, linewidth=1.1, zorder=1)
    ax.grid(axis="x", color=FT_GRID, linewidth=0.65, zorder=0)

    ax.barh(y, vals, height=0.66, color=colours, edgecolor="none", zorder=3)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.4, color=FT_INK)

    lo = min(-22.0, min(vals) - 6.0)
    hi = max(55.0, max(vals) + 22.0)
    ax.set_xlim(lo, hi)

    for yi, v, r in zip(y, vals, rows):
        wctm = r.get("w_ctm")
        wdir = "^" if r.get("w_ctm_dir") == "up" else "v" if r.get("w_ctm_dir") == "down" else ""
        ctm_txt = f" · W-CTM {wctm:.0f}{wdir}" if isinstance(wctm, (int, float)) else ""
        act = str(r.get("action") or "")
        act_txt = f" [{act}]" if act in ("WAIT", "DEPLOY") else ""
        txt = f"{v:+.1f}%{ctm_txt}{act_txt}"
        if v >= 0:
            ax.text(v + 1.1, yi, txt, va="center", ha="left", fontsize=7.6, color=FT_INK, fontweight="bold" if act in ("WAIT", "DEPLOY") else "normal")
        else:
            # Place negative-bar annotation cleanly to the right of zero so it never collides with y-axis names
            ax.text(1.1, yi, txt, va="center", ha="left", fontsize=7.6, color=FT_CLARET, fontweight="bold")

    fig.lines.append(plt.Line2D([0.04, 0.14], [0.968, 0.968], transform=fig.transFigure, color=FT_INK, linewidth=3.0))
    fig.text(0.04, 0.940, "Global Top 20 mega-caps vs 21-month moving average", fontsize=14.2, fontweight="bold", color=FT_INK, family="serif")
    in_zone = (t20.get("counts") or {}).get("in_zone", 0)
    fig.text(0.04, 0.910, f"Distance from 21-month SMA (%) with Weekly Chande Trend Meter (W-CTM) · {in_zone} of 20 in pullback zone", fontsize=9.4, color=FT_MUTED)
    asof = (t20.get("generated_at") or snap["edition_date"])[:10]
    fig.text(0.04, 0.016, f"Source: SD Desk Top 20 Pullback Scanner / companiesmarketcap.com & Yahoo Finance · Shaded area marks below 21M SMA · As of {asof}", fontsize=8.0, color=FT_MUTED)

    ax.set_xlabel("Percentage distance above or below 21-month SMA (%)", fontsize=9.0, color=FT_MUTED, labelpad=6)
    plt.subplots_adjust(left=0.33, right=0.96, top=0.88, bottom=0.095)
    fig.savefig(out_path, facecolor=FT_PAPER)
    plt.close(fig)
    return {
        "id": "top20-sma",
        "file": f"data/dispatches/charts/{out_path.name}",
        "title": "Global Top 20 mega-caps vs 21-month moving average",
        "caption": "Where the world's 20 largest listed companies trade relative to their 21-month SMA, alongside Weekly CTM momentum readings.",
    }


def render_chart_funds_sectors(snap: dict[str, Any], out_path: Path) -> dict[str, str] | None:
    """Chart 5: Two-panel fund tape — T212 ETF sector medians + AIC Investment Trust extremes."""
    funds = snap.get("funds") or {}
    if not funds.get("available"):
        return None
    etf_secs = funds.get("etf_sector_medians") or []
    cheap_its = (funds.get("cheapest_high_fit_its_8") or funds.get("cheapest_aic_its_8") or [])[:5]
    rich_its = (funds.get("richest_high_fit_its_8") or funds.get("richest_aic_its_8") or [])[:5]
    if not etf_secs:
        return None

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.0, 5.4), dpi=180, gridspec_kw={"width_ratios": [1.0, 1.05]})
    fig.patch.set_facecolor(FT_PAPER)

    # Left panel: non-leveraged ETF sector medians
    _style_ft_axes(ax1)
    y1 = np.arange(len(etf_secs))
    v1 = [float(s["median_z"]) for s in etf_secs]
    l1 = [f"{s['sector']} ({s['count']})" for s in etf_secs]
    ax1.axvspan(-0.5, 0.5, color="#F3E2D2", alpha=0.65, zorder=0)
    ax1.axvline(0.0, color=FT_INK, linewidth=0.9, zorder=1)
    ax1.grid(axis="x", color=FT_GRID, linewidth=0.65, zorder=0)
    ax1.barh(y1, v1, height=0.62, color=[_z_colour(v) for v in v1], zorder=3)
    ax1.set_yticks(y1)
    ax1.set_yticklabels(l1, fontsize=8.1, color=FT_INK)
    lim1 = max(1.8, max(abs(v) for v in v1) + 0.65)
    ax1.set_xlim(-lim1, lim1)
    for yi, v in zip(y1, v1):
        ax1.text(v + (0.06 if v >= 0 else -0.06), yi, f"{v:+.2f}", va="center", ha="left" if v >= 0 else "right", fontsize=7.9, color=FT_INK, fontweight="bold")
    ax1.set_title("T212 ETF sector medians (non-leveraged)", fontsize=10.3, fontweight="bold", color=FT_INK, family="serif", pad=8)
    ax1.set_xlabel("Median 2500D log Z-score", fontsize=8.5, color=FT_MUTED)

    # Right panel: established AIC Investment Trust extremes
    _style_ft_axes(ax2)
    it_rows = list(cheap_its) + list(reversed(rich_its))
    seen = set()
    uniq_its = []
    for item in it_rows:
        if item["ticker"] not in seen:
            seen.add(item["ticker"])
            uniq_its.append(item)
    uniq_its.sort(key=lambda x: x["z"])
    y2 = np.arange(len(uniq_its))
    v2 = [float(x["z"]) for x in uniq_its]
    l2 = [f"{_trim_label(x['name'], 20)} ({x['ticker'].replace('.L', '')})" for x in uniq_its]
    ax2.axvspan(-1.0, 1.0, color="#F3E2D2", alpha=0.65, zorder=0)
    ax2.axvline(0.0, color=FT_INK, linewidth=0.9, zorder=1)
    ax2.grid(axis="x", color=FT_GRID, linewidth=0.65, zorder=0)
    ax2.barh(y2, v2, height=0.62, color=[_z_colour(v) for v in v2], zorder=3)
    ax2.set_yticks(y2)
    ax2.set_yticklabels(l2, fontsize=7.9, color=FT_INK)
    lim2 = max(3.2, max(abs(v) for v in v2) + 0.95) if v2 else 3.2
    ax2.set_xlim(-lim2, lim2)
    for yi, v in zip(y2, v2):
        ax2.text(v + (0.08 if v >= 0 else -0.08), yi, f"{v:+.2f}", va="center", ha="left" if v >= 0 else "right", fontsize=7.9, color=FT_INK, fontweight="bold")
    ax2.set_title("AIC investment trust extremes (R >= 0.65)", fontsize=10.3, fontweight="bold", color=FT_INK, family="serif", pad=8)
    ax2.set_xlabel("2500D log Z-score (SD)", fontsize=8.5, color=FT_MUTED)

    counts = funds.get("counts") or {}
    fig.lines.append(plt.Line2D([0.03, 0.12], [0.96, 0.96], transform=fig.transFigure, color=FT_INK, linewidth=3.0))
    fig.text(0.03, 0.922, "Inside the fund tape: ETF sectors and London investment trusts", fontsize=14.0, fontweight="bold", color=FT_INK, family="serif")
    fig.text(0.03, 0.882, f"Scanned across {counts.get('ETF', 0):,} Trading 212 ETFs and {counts.get('IT', 0):,} AIC investment trusts (funds with >= 5y history)", fontsize=9.3, color=FT_MUTED)
    asof = (funds.get("generated_at") or snap["edition_date"])[:10]
    fig.text(0.03, 0.02, f"Source: SD Desk Global Funds Scanner / Yahoo Finance Welford OLS · Excludes leveraged & inverse ETPs on left · As of {asof}", fontsize=8.0, color=FT_MUTED)

    plt.subplots_adjust(left=0.19, right=0.97, top=0.80, bottom=0.13, wspace=0.76)
    fig.savefig(out_path, facecolor=FT_PAPER)
    plt.close(fig)
    return {
        "id": "funds-sectors",
        "file": f"data/dispatches/charts/{out_path.name}",
        "title": "Inside the fund tape: ETF sectors and London investment trusts",
        "caption": "Median Z-scores by category across non-leveraged Trading 212 ETFs (left) alongside the most stretched and depressed established AIC investment trusts (right).",
    }


def render_chart_stocks_sectors(snap: dict[str, Any], out_path: Path) -> dict[str, str] | None:
    """Chart 6: Single-stock sector medians and index breadth across the ~869 scanned equities."""
    st = snap.get("stocks") or {}
    secs = st.get("sector_medians") or []
    breadth = st.get("index_breadth") or {}
    if not secs or not breadth:
        return None

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 5.4), dpi=180, gridspec_kw={"width_ratios": [1.15, 1.0]})
    fig.patch.set_facecolor(FT_PAPER)

    # Left: Sector medians
    _style_ft_axes(ax1)
    y1 = np.arange(len(secs))
    v1 = [float(s["median_z"]) for s in secs]
    l1 = [f"{_trim_label(s['sector'], 22)} ({s['count']})" for s in secs]
    ax1.axvspan(-0.5, 0.5, color="#F3E2D2", alpha=0.65, zorder=0)
    ax1.axvline(0.0, color=FT_INK, linewidth=0.9, zorder=1)
    ax1.grid(axis="x", color=FT_GRID, linewidth=0.65, zorder=0)
    ax1.barh(y1, v1, height=0.64, color=[_z_colour(v) for v in v1], zorder=3)
    ax1.set_yticks(y1)
    ax1.set_yticklabels(l1, fontsize=8.2, color=FT_INK)
    lim1 = max(1.75, max(abs(v) for v in v1) + 0.55)
    ax1.set_xlim(-lim1, lim1)
    for yi, v in zip(y1, v1):
        ax1.text(v + (0.05 if v >= 0 else -0.05), yi, f"{v:+.2f}", va="center", ha="left" if v >= 0 else "right", fontsize=8.0, color=FT_INK, fontweight="bold")
    ax1.set_title("Sector median Z-scores", fontsize=10.5, fontweight="bold", color=FT_INK, family="serif", pad=8)
    ax1.set_xlabel("Median 2500D log Z-score", fontsize=8.5, color=FT_MUTED)

    # Right: Stacked horizontal breadth by index
    _style_ft_axes(ax2)
    idx_names = list(breadth.keys())
    y2 = np.arange(len(idx_names))
    b_low = np.array([breadth[k]["pct_below_m1"] for k in idx_names])
    b_mid = np.array([breadth[k]["pct_neutral"] for k in idx_names])
    b_hi = np.array([breadth[k]["pct_above_p1"] for k in idx_names])

    ax2.barh(y2, b_low, height=0.52, color=FT_TEAL, label="Below -1 SD", zorder=3)
    ax2.barh(y2, b_mid, left=b_low, height=0.52, color="#DCC9B8", label="-1 to +1 SD", zorder=3)
    ax2.barh(y2, b_hi, left=b_low + b_mid, height=0.52, color=FT_CLARET, label="Above +1 SD", zorder=3)
    ax2.set_yticks(y2)
    ax2.set_yticklabels([f"{k}\n(med {breadth[k]['median_z']:+.2f})" for k in idx_names], fontsize=8.4, color=FT_INK)
    ax2.set_xlim(0, 100)
    ax2.set_xlabel("Share of constituents (%)", fontsize=8.5, color=FT_MUTED)
    ax2.set_title("Index breadth breakdown", fontsize=10.5, fontweight="bold", color=FT_INK, family="serif", pad=8)
    for yi, lo, mid, hi in zip(y2, b_low, b_mid, b_hi):
        if lo >= 12:
            ax2.text(lo / 2, yi, f"{lo:.0f}%", va="center", ha="center", fontsize=8.0, color="white", fontweight="bold")
        if mid >= 15:
            ax2.text(lo + mid / 2, yi, f"{mid:.0f}%", va="center", ha="center", fontsize=8.0, color=FT_INK, fontweight="bold")
        if hi >= 12:
            ax2.text(lo + mid + hi / 2, yi, f"{hi:.0f}%", va="center", ha="center", fontsize=8.0, color="white", fontweight="bold")
    ax2.legend(loc="upper center", bbox_to_anchor=(0.45, -0.17), ncol=3, frameon=False, fontsize=7.9)

    fig.lines.append(plt.Line2D([0.03, 0.12], [0.96, 0.96], transform=fig.transFigure, color=FT_INK, linewidth=3.0))
    fig.text(0.03, 0.922, f"Under the surface of {st.get('total', 0)} global equities", fontsize=14.0, fontweight="bold", color=FT_INK, family="serif")
    fig.text(0.03, 0.882, "Sector leadership and constituent breadth across the S&P 500, FTSE 100, Euro Stoxx 50, and Nikkei 225", fontsize=9.3, color=FT_MUTED)
    asof = (snap["data_freshness"].get("global_stocks_generated_at") or snap["edition_date"])[:10]
    fig.text(0.03, 0.018, f"Source: SD Desk Global Stock Scanner / Yahoo Finance Welford OLS (2500D log channel) · As of {asof}", fontsize=8.0, color=FT_MUTED)

    plt.subplots_adjust(left=0.25, right=0.96, top=0.80, bottom=0.18, wspace=0.40)
    fig.savefig(out_path, facecolor=FT_PAPER)
    plt.close(fig)
    return {
        "id": "stocks-sectors",
        "file": f"data/dispatches/charts/{out_path.name}",
        "title": f"Under the surface of {st.get('total', 0)} global equities",
        "caption": "Median sector Z-scores (left) and the share of constituents stretched above +1 SD or depressed below -1 SD in each major index (right).",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build full SD Desk snapshot and rotatable FT-style charts")
    parser.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"), help="Edition date YYYY-MM-DD")
    parser.add_argument("--out-json", default="/tmp/sd-desk-dispatch-snapshot.json", help="Output snapshot JSON path")
    parser.add_argument("--charts-dir", default=str(DATA_DIR / "dispatches" / "charts"), help="Directory for PNG charts")
    parser.add_argument(
        "--charts",
        default="all",
        help="Comma-separated chart IDs to render (default: all). Choices: " + ",".join(ALL_CHART_IDS),
    )
    args = parser.parse_args()

    snap = build_snapshot(args.date)
    charts_dir = Path(args.charts_dir)
    charts_dir.mkdir(parents=True, exist_ok=True)

    requested = list(ALL_CHART_IDS) if args.charts.strip().lower() == "all" else [c.strip() for c in args.charts.split(",") if c.strip()]

    renderers = {
        "cross-asset": lambda: render_chart_cross_asset(snap, charts_dir / f"{args.date}-01-cross-asset.png"),
        "countries": lambda: render_chart_countries(snap, charts_dir / f"{args.date}-02-countries.png"),
        "bond-curves": lambda: render_chart_bond_curves(snap, charts_dir / f"{args.date}-03-bond-curves.png"),
        "top20-sma": lambda: render_chart_top20_sma(snap, charts_dir / f"{args.date}-04-top20-sma.png"),
        "funds-sectors": lambda: render_chart_funds_sectors(snap, charts_dir / f"{args.date}-05-funds-sectors.png"),
        "stocks-sectors": lambda: render_chart_stocks_sectors(snap, charts_dir / f"{args.date}-06-stocks-sectors.png"),
    }

    charts = []
    for cid in requested:
        fn = renderers.get(cid)
        if fn is None:
            print(f"[dispatch_snapshot] Warning: unknown chart id '{cid}', skipping")
            continue
        res = fn()
        if res:
            charts.append(res)

    snap["generated_charts"] = charts

    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(snap, indent=2), encoding="utf-8")
    print(f"Snapshot written to {out_path}")
    for ch in charts:
        print(f"  chart: {ch['id']} -> {ch['file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
