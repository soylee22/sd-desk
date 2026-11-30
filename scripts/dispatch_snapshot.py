#!/usr/bin/env python3
"""Extract a verified 5-pillar macro snapshot from SD Desk JSON data and render FT-style PNG charts.

Reads:
  - public/data/market_data.json
  - public/data/global_macro.json
  - public/data/global_stocks.json
  - public/data/global_status.json

Writes:
  - JSON briefing packet (default: /tmp/sd-desk-dispatch-snapshot.json)
  - 3 publication-grade FT-styled PNG charts under public/data/dispatches/charts/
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
import matplotlib.patches as mpatches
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


def _load_json(name: str) -> dict[str, Any]:
    path = DATA_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


def _z_colour(z: float) -> str:
    if z <= -1.0:
        return FT_TEAL
    if z <= 0.0:
        return FT_TEAL_LIGHT
    if z < 1.5:
        return FT_AMBER
    return FT_CLARET


def _stock_row_dict(row: list[Any], fields: list[str], stat_fields: list[str]) -> dict[str, Any]:
    d = {fields[i]: row[i] for i in range(min(len(fields), len(row)))}
    for key in ("d2500_log", "d2500_lin", "max_log", "max_lin"):
        arr = d.get(key)
        if isinstance(arr, list):
            d[key] = {stat_fields[i]: arr[i] for i in range(min(len(stat_fields), len(arr)))}
    return d


def build_snapshot(edition_date: str) -> dict[str, Any]:
    md = _load_json("market_data.json")
    gm = _load_json("global_macro.json")
    gs = _load_json("global_stocks.json")
    gst = _load_json("global_status.json")

    # 1. Core LSE 5-ETF desk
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
        swda_summary = {
            "asof": sw_asset.get("asof"),
            "last": sw_asset.get("last"),
            "day_chg_pct": sw_asset.get("day_chg_pct"),
            "wk_chg_pct": sw_asset.get("wk_chg_pct"),
            "sma40": swda_raw.get("sma40"),
            "windows": {
                k: {wk: wv for wk, wv in v.items() if wk in ("state", "z", "r", "switches_per_yr", "last_switch")}
                for k, v in (swda_raw.get("windows") or {}).items()
                if isinstance(v, dict)
            },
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

    # 4. Stocks (~875 constituents)
    fields = gs.get("fields", [])
    stat_fields = gs.get("stat_fields", [])
    parsed_stocks = [_stock_row_dict(r, fields, stat_fields) for r in gs.get("rows", [])]

    zone_counts = {"le_m2": 0, "m2_m1": 0, "m1_0": 0, "p0_p1": 0, "p1_p2": 0, "ge_p2": 0}
    by_index: dict[str, list[float]] = {}
    by_sector: dict[str, list[float]] = {}
    high_fit_stocks = []

    for s in parsed_stocks:
        st = s.get("d2500_log") or s.get("max_log") or {}
        ml = s.get("max_log") or {}
        z = st.get("z")
        r = st.get("r")
        if z is None:
            continue
        if z <= -2:
            zone_counts["le_m2"] += 1
        elif z <= -1:
            zone_counts["m2_m1"] += 1
        elif z <= 0:
            zone_counts["m1_0"] += 1
        elif z < 1:
            zone_counts["p0_p1"] += 1
        elif z < 2:
            zone_counts["p1_p2"] += 1
        else:
            zone_counts["ge_p2"] += 1

        idx_name = s.get("index") or "OTHER"
        by_index.setdefault(idx_name, []).append(float(z))
        sec = s.get("sector") or "Other"
        by_sector.setdefault(sec, []).append(float(z))

        if r is not None and float(r) >= 0.75:
            high_fit_stocks.append({
                "ticker": s.get("ticker"),
                "name": s.get("name"),
                "index": idx_name,
                "sector": sec,
                "currency": s.get("currency"),
                "close": s.get("close"),
                "asof": s.get("asof"),
                "d2500_z": round(float(z), 3),
                "d2500_dz": st.get("dz"),
                "d2500_r": round(float(r), 4),
                "max_z": ml.get("z"),
                "max_r": ml.get("r"),
                "to_mean_1y_pct": st.get("to_mean_1y_pct"),
            })

    high_fit_sorted = sorted(high_fit_stocks, key=lambda x: x["d2500_z"])
    index_medians = {k: round(statistics.median(v), 3) for k, v in sorted(by_index.items()) if v}
    sector_medians = sorted(
        [{"sector": k, "median_z": round(statistics.median(v), 3), "count": len(v)} for k, v in by_sector.items() if len(v) >= 10],
        key=lambda x: x["median_z"],
    )

    return {
        "edition_date": edition_date,
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_freshness": {
            "market_data_generated_at": md.get("generated_at"),
            "global_macro_generated_at": gst.get("macro_generated_at") or gm.get("generated_at"),
            "global_stocks_generated_at": gst.get("stocks_generated_at") or gs.get("generated_at"),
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
            "sector_medians": sector_medians,
            "cheapest_high_fit_10": high_fit_sorted[:10],
            "richest_high_fit_10": list(reversed(high_fit_sorted[-10:])),
            "crossings_count": len(gs.get("crossings", [])),
            "crossings_sample": gs.get("crossings", [])[:25],
        },
    }


def _style_ft_axes(ax: plt.Axes) -> None:
    ax.set_facecolor(FT_PAPER)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(FT_GRID)
    ax.spines["bottom"].set_color(FT_INK)
    ax.spines["bottom"].set_linewidth(0.8)
    ax.tick_params(colors=FT_INK, labelsize=9.5)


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

    # FT top accent rule & masthead title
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
        "caption": "Full-history weekly log-regression Z-scores across the core 5-ETF desk, sovereign bond benchmarks, commodities, and crypto.",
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
        "caption": "All 28 developed and emerging country indices ranked by full-history log Z-score, with 1-week Z changes in parentheses.",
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Build SD Desk 5-pillar macro snapshot and FT-style charts")
    parser.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"), help="Edition date YYYY-MM-DD")
    parser.add_argument("--out-json", default="/tmp/sd-desk-dispatch-snapshot.json", help="Output snapshot JSON path")
    parser.add_argument("--charts-dir", default=str(DATA_DIR / "dispatches" / "charts"), help="Directory for PNG charts")
    args = parser.parse_args()

    snap = build_snapshot(args.date)
    charts_dir = Path(args.charts_dir)
    charts_dir.mkdir(parents=True, exist_ok=True)

    charts = [
        render_chart_cross_asset(snap, charts_dir / f"{args.date}-01-cross-asset.png"),
        render_chart_countries(snap, charts_dir / f"{args.date}-02-countries.png"),
        render_chart_bond_curves(snap, charts_dir / f"{args.date}-03-bond-curves.png"),
    ]
    snap["generated_charts"] = charts

    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(snap, indent=2), encoding="utf-8")
    print(f"Snapshot written to {out_path}")
    for ch in charts:
        print(f"  chart: {ch['file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
