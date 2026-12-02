#!/usr/bin/env python3
"""Validate, publish, and email SD Desk Macro Dispatch editions.

Subcommands:
  publish --input <article.json>
      Validates the article payload, writes public/data/dispatches/YYYY-MM-DD.json,
      and refreshes public/data/dispatches/index.json.

  email [--date YYYY-MM-DD] [--dry-run] [--out-html <path>]
      Builds an FT-styled HTML + plain-text email with inline CID-embedded PNG charts
      and sends it via Gmail SMTP using GMAIL_APP_PASSWORD.
"""
from __future__ import annotations

import argparse
import html
import json
import mimetypes
import os
import re
import smtplib
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT / "public"
DISPATCH_DIR = PUBLIC_DIR / "data" / "dispatches"
INDEX_PATH = DISPATCH_DIR / "index.json"
SITE_URL = "https://soylee22.github.io/sd-desk/"

GMAIL_USER = os.environ.get("GMAIL_USER", "leeslater1992@gmail.com")
MAIL_TO = os.environ.get("MAIL_TO", "leeslater1992@gmail.com")

REQUIRED_FIELDS = (
    "date",
    "kicker",
    "title",
    "standfirst",
    "desk_action",
    "desk_tone",
    "summary_points",
    "sections",
    "charts",
    "key_table",
    "academic_box",
    "sources",
)


def _collect_prose(art: dict[str, Any]) -> list[str]:
    texts = [str(art.get("title", "")), str(art.get("standfirst", ""))]
    texts.extend(str(p) for p in art.get("summary_points", []))
    for sec in art.get("sections", []):
        texts.append(str(sec.get("heading", "")))
        texts.extend(str(p) for p in sec.get("paragraphs", []))
    abox = art.get("academic_box") or {}
    if abox.get("title"):
        texts.append(str(abox["title"]))
    texts.extend(str(p) for p in abox.get("paragraphs", []))
    return texts


def _validate_article(art: dict[str, Any]) -> None:
    missing = [k for k in REQUIRED_FIELDS if k not in art or not art[k]]
    if missing:
        raise ValueError(f"Article missing required fields: {', '.join(missing)}")
    if not isinstance(art["sections"], list) or len(art["sections"]) < 3:
        raise ValueError("Article must have at least 3 sections")
    for ch in art.get("charts", []):
        rel = ch.get("file", "")
        full = PUBLIC_DIR / rel
        if not full.exists():
            raise FileNotFoundError(f"Referenced chart does not exist: {full}")

    # Enforce banned punctuation rules (no semicolons, em dashes, or en dashes)
    banned = {";": "semicolon", "\u2014": "em dash", "\u2013": "en dash"}
    prose_all = "\n".join(_collect_prose(art))
    found_banned = [name for ch, name in banned.items() if ch in prose_all]
    if found_banned:
        raise ValueError(f"Article prose contains banned punctuation: {', '.join(found_banned)}")

    # Warn if narrative prose is overloaded with raw SD mentions
    body_paras = "\n".join(
        str(p) for sec in art.get("sections", []) for p in sec.get("paragraphs", [])
    )
    sd_hits = len(re.findall(r"\bSD\b", body_paras))
    if sd_hits > 8:
        print(
            f"[publish_dispatch] Style warning: narrative body mentions 'SD' {sd_hits} times (target <= 6; weave metrics more naturally).",
            file=sys.stderr,
        )


def cmd_publish(input_path: Path) -> int:
    art = json.loads(input_path.read_text(encoding="utf-8"))
    _validate_article(art)

    # Compute word count & estimated reading time
    words = len(str(art.get("standfirst", "")).split())
    for sec in art["sections"]:
        for p in sec.get("paragraphs", []):
            words += len(str(p).split())
    abox = art.get("academic_box") or {}
    for p in abox.get("paragraphs", []):
        words += len(str(p).split())
    art["word_count"] = words
    art["read_time_min"] = max(4, round(words / 225))
    art["published_at"] = art.get("published_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    DISPATCH_DIR.mkdir(parents=True, exist_ok=True)
    edition_date = art["date"]
    out_file = DISPATCH_DIR / f"{edition_date}.json"
    out_file.write_text(json.dumps(art, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Prune any unreferenced candidate charts generated for this edition date
    kept_files = {(PUBLIC_DIR / ch["file"]).resolve() for ch in art.get("charts", []) if ch.get("file")}
    charts_dir = DISPATCH_DIR / "charts"
    if charts_dir.exists():
        for png in charts_dir.glob(f"{edition_date}-*.png"):
            if png.resolve() not in kept_files:
                png.unlink()
                print(f"[publish_dispatch] Pruned unused candidate chart: {png.name}")

    # Rebuild index.json from all edition files
    editions = []
    for p in sorted(DISPATCH_DIR.glob("20*.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            editions.append({
                "date": d["date"],
                "beat": d.get("beat", ""),
                "kicker": d["kicker"],
                "title": d["title"],
                "standfirst": d["standfirst"],
                "desk_action": d.get("desk_action", ""),
                "desk_tone": d.get("desk_tone", "normal"),
                "read_time_min": d.get("read_time_min", 6),
                "word_count": d.get("word_count", 0),
                "published_at": d.get("published_at", ""),
                "file": f"data/dispatches/{p.name}",
            })
        except Exception as exc:
            print(f"[publish_dispatch] Warning: skipped {p.name}: {exc}", file=sys.stderr)

    INDEX_PATH.write_text(
        json.dumps(
            {
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "count": len(editions),
                "latest": editions[0]["date"] if editions else None,
                "editions": editions,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Published {out_file} ({words} words, {art['read_time_min']} min read) and updated {INDEX_PATH}")
    return 0


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _format_inline(text: str) -> str:
    """Escape HTML and convert simple **bold** spans safely."""
    s = _esc(text)
    out = []
    parts = s.split("**")
    for i, part in enumerate(parts):
        if i % 2 == 1:
            out.append(f"<strong style='color:#1f1c1a;'>{part}</strong>")
        else:
            out.append(part)
    return "".join(out)


def build_email_payload(art: dict[str, Any]) -> tuple[str, str, str, list[tuple[str, Path]]]:
    date_str = art["date"]
    url = f"{SITE_URL}#dispatch/{date_str}"
    subject = f"SD Desk Dispatch ({date_str}): {art['title']}"

    # Map chart IDs to CIDs
    chart_map: dict[str, tuple[str, dict[str, Any]]] = {}
    cid_attachments: list[tuple[str, Path]] = []
    for idx, ch in enumerate(art.get("charts", []), start=1):
        cid = f"chart_{idx}_{date_str.replace('-', '')}@sddesk"
        full_path = PUBLIC_DIR / ch["file"]
        chart_map[ch["id"]] = (cid, ch)
        if full_path.exists():
            cid_attachments.append((cid, full_path))

    # Plain-text version
    plain_lines = [
        f"SD DESK MACRO DISPATCH | {date_str}",
        art["kicker"].upper(),
        art["title"],
        "",
        art["standfirst"],
        "",
        f"Desk action: {art['desk_action']} | Read online: {url}",
        "",
        "KEY TAKEAWAYS:",
        *[f"- {pt}" for pt in art.get("summary_points", [])],
        "",
    ]
    for sec in art["sections"]:
        plain_lines.append(sec["heading"].upper())
        plain_lines.append("-" * len(sec["heading"]))
        for p in sec.get("paragraphs", []):
            plain_lines.append(p.replace("**", ""))
            plain_lines.append("")
    abox = art.get("academic_box") or {}
    if abox:
        plain_lines.append(f"ACADEMIC LENS: {abox.get('title', '')}")
        for p in abox.get("paragraphs", []):
            plain_lines.append(p.replace("**", ""))
            plain_lines.append("")
    plain_lines.append("SOURCES & RESEARCH:")
    for src in art.get("sources", []):
        plain_lines.append(f"- {src.get('title', '')} ({src.get('outlet', '')}, {src.get('date', '')}): {src.get('url', '')}")
    plain_text = "\n".join(plain_lines)

    # HTML version (FT warm newsprint palette, email-safe inline styles)
    tone_bg = {"deploy": "#0D7680", "park": "#990F3D", "normal": "#0F5499"}.get(art.get("desk_tone", "normal"), "#0F5499")

    summary_html = "".join(
        f"<li style='margin:0 0 8px 0;line-height:1.5;color:#33302E;'>{_format_inline(pt)}</li>"
        for pt in art.get("summary_points", [])
    )

    # Key table HTML
    kt = art.get("key_table") or {}
    table_html = ""
    if kt.get("headers") and kt.get("rows"):
        th_cells = "".join(
            f"<th align='{'left' if i == 0 else 'right'}' style='padding:8px 10px;border-bottom:2px solid #33302E;font-size:11px;text-transform:uppercase;letter-spacing:0.04em;color:#66605C;font-family:Arial,Helvetica,sans-serif;'>{_esc(h)}</th>"
            for i, h in enumerate(kt["headers"])
        )
        body_rows = []
        for r in kt["rows"]:
            tds = "".join(
                f"<td align='{'left' if i == 0 else 'right'}' style='padding:7px 10px;border-bottom:1px solid #E6D9CE;font-size:12.5px;color:#33302E;font-family:{'Arial,Helvetica,sans-serif;font-weight:600' if i == 0 else 'Menlo,Consolas,monospace'};'>{_esc(c)}</td>"
                for i, c in enumerate(r)
            )
            body_rows.append(f"<tr>{tds}</tr>")
        table_html = f"""
        <div style="margin:22px 0;background:#FFF7F0;border:1px solid #E6D9CE;padding:14px 16px;">
          <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#990F3D;margin-bottom:8px;">{_esc(kt.get('title', 'Macro Tape Snapshot'))}</div>
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">
            <thead><tr>{th_cells}</tr></thead>
            <tbody>{''.join(body_rows)}</tbody>
          </table>
        </div>
        """

    def render_chart_block(chart_id: str) -> str:
        if chart_id not in chart_map:
            return ""
        cid, ch = chart_map[chart_id]
        return f"""
        <div style="margin:24px 0;padding:10px;background:#FFF7F0;border-top:2px solid #33302E;border-bottom:1px solid #E6D9CE;">
          <img src="cid:{cid}" alt="{_esc(ch.get('title', ''))}" style="display:block;width:100%;max-width:640px;height:auto;border:0;" />
          <div style="font-family:Arial,Helvetica,sans-serif;font-size:11.5px;line-height:1.45;color:#66605C;margin-top:8px;">{_esc(ch.get('caption', ''))}</div>
        </div>
        """

    sections_html_parts = []
    rendered_charts: set[str] = set()
    for sec in art["sections"]:
        paras = "".join(
            f"<p style='margin:0 0 15px 0;font-family:Georgia,Times New Roman,serif;font-size:16px;line-height:1.68;color:#33302E;'>{_format_inline(p)}</p>"
            for p in sec.get("paragraphs", [])
        )
        chart_html = ""
        cid_ref = sec.get("chart_id")
        if cid_ref and cid_ref in chart_map:
            chart_html = render_chart_block(cid_ref)
            rendered_charts.add(cid_ref)
        sections_html_parts.append(f"""
        <h2 style="margin:26px 0 12px 0;font-family:Georgia,Times New Roman,serif;font-size:21px;line-height:1.25;color:#1F1C1A;border-top:1px solid #E6D9CE;padding-top:16px;">{_esc(sec['heading'])}</h2>
        {paras}
        {chart_html}
        """)

    # Append any unplaced charts
    for ch in art.get("charts", []):
        if ch["id"] not in rendered_charts:
            sections_html_parts.append(render_chart_block(ch["id"]))

    # Academic lens box
    abox_html = ""
    if abox:
        abox_paras = "".join(
            f"<p style='margin:0 0 11px 0;font-family:Georgia,Times New Roman,serif;font-size:14.8px;line-height:1.6;color:#33302E;'>{_format_inline(p)}</p>"
            for p in abox.get("paragraphs", [])
        )
        abox_html = f"""
        <div style="margin:26px 0;padding:18px 20px;background:#F6E5D6;border-left:4px solid #0D7680;">
          <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#0D7680;margin-bottom:6px;">Academic Lens</div>
          <div style="font-family:Georgia,Times New Roman,serif;font-size:18px;font-weight:700;color:#1F1C1A;margin-bottom:10px;">{_esc(abox.get('title', ''))}</div>
          {abox_paras}
        </div>
        """

    # Sources list
    sources_html = "".join(
        f"<li style='margin:0 0 6px 0;font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.45;color:#66605C;'>"
        f"<a href='{_esc(s.get('url', ''))}' style='color:#0F5499;text-decoration:underline;'>{_esc(s.get('title', ''))}</a>"
        f" ({_esc(s.get('outlet', ''))}{', ' + _esc(s.get('date')) if s.get('date') else ''})</li>"
        for s in art.get("sources", [])
    )

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background-color:#F2DFCE;color:#33302E;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background-color:#F2DFCE;padding:18px 10px;">
    <tr>
      <td align="center">
        <table width="680" cellpadding="0" cellspacing="0" style="max-width:680px;width:100%;background-color:#FFF1E5;border-top:4px solid #33302E;border-bottom:2px solid #33302E;">
          <tr>
            <td style="padding:22px 28px 14px 28px;border-bottom:1px solid #E6D9CE;">
              <table width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="font-family:Georgia,Times New Roman,serif;font-size:20px;font-weight:700;letter-spacing:0.04em;color:#1F1C1A;">SD DESK DISPATCH</td>
                  <td align="right" style="font-family:Arial,Helvetica,sans-serif;font-size:11.5px;color:#66605C;">{_esc(date_str)} &middot; {_esc(art.get('read_time_min', 7))} min read</td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td style="padding:22px 28px 12px 28px;">
              <div style="font-family:Arial,Helvetica,sans-serif;font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#990F3D;margin-bottom:8px;">{_esc(art['kicker'])}</div>
              <h1 style="margin:0 0 12px 0;font-family:Georgia,Times New Roman,serif;font-size:29px;line-height:1.18;color:#1F1C1A;font-weight:700;">{_esc(art['title'])}</h1>
              <p style="margin:0 0 16px 0;font-family:Georgia,Times New Roman,serif;font-size:17px;line-height:1.5;color:#554F4B;">{_esc(art['standfirst'])}</p>
              <div style="display:inline-block;padding:5px 11px;background:{tone_bg};color:#FFFFFF;font-family:Arial,Helvetica,sans-serif;font-size:11.5px;font-weight:700;letter-spacing:0.04em;border-radius:3px;">DESK SIGNAL: {_esc(art['desk_action'])}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:10px 28px 6px 28px;">
              <div style="background:#FFF7F0;border:1px solid #E6D9CE;padding:14px 18px 8px 18px;">
                <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#33302E;margin-bottom:8px;">In today's dispatch</div>
                <ul style="margin:0;padding-left:18px;font-family:Arial,Helvetica,sans-serif;font-size:13.5px;">{summary_html}</ul>
              </div>
            </td>
          </tr>
          <tr>
            <td style="padding:4px 28px 20px 28px;">
              {table_html}
              {''.join(sections_html_parts)}
              {abox_html}
              <div style="margin-top:26px;padding-top:16px;border-top:1px solid #E6D9CE;">
                <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#66605C;margin-bottom:8px;">Sources &amp; Academic References</div>
                <ul style="margin:0;padding-left:18px;">{sources_html}</ul>
              </div>
              <div style="margin-top:24px;padding-top:18px;border-top:1px solid #E6D9CE;text-align:center;">
                <a href="{_esc(url)}" style="display:inline-block;padding:11px 22px;background:#33302E;color:#FFF1E5;text-decoration:none;font-family:Arial,Helvetica,sans-serif;font-size:13px;font-weight:700;border-radius:3px;">Read in SD Desk Dispatch Archive</a>
                <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;color:#7A746E;margin-top:10px;">Generated from live SD Desk Welford OLS scans, current news, and peer-reviewed research. Not regulated financial advice.</div>
              </div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    return subject, plain_text, html_body, cid_attachments


def send_gmail_with_cids(subject: str, plain: str, html_body: str, cids: list[tuple[str, Path]]) -> bool:
    pw = os.environ.get("GMAIL_APP_PASSWORD")
    if not pw:
        print("[publish_dispatch] GMAIL_APP_PASSWORD not set; skipping send")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"SD Desk Dispatch <{GMAIL_USER}>"
    msg["To"] = MAIL_TO
    msg.set_content(plain)
    msg.add_alternative(html_body, subtype="html")
    html_part = msg.get_payload()[1]

    for cid, img_path in cids:
        mime, _ = mimetypes.guess_type(str(img_path))
        maintype, subtype = (mime or "image/png").split("/", 1)
        html_part.add_related(
            img_path.read_bytes(),
            maintype=maintype,
            subtype=subtype,
            cid=f"<{cid}>",
            filename=img_path.name,
        )

    for attempt in range(3):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
                smtp.login(GMAIL_USER, pw.replace(" ", ""))
                rejected = smtp.send_message(msg)
            if not rejected:
                print(f"[publish_dispatch] Sent '{subject}' with {len(cids)} inline charts")
                return True
        except Exception as exc:
            print(f"[publish_dispatch] Email attempt {attempt + 1} failed: {type(exc).__name__}: {exc}")
        if attempt < 2:
            time.sleep(2)
    return False


def cmd_email(edition_date: str | None, dry_run: bool, out_html: Path | None) -> int:
    if edition_date:
        art_path = DISPATCH_DIR / f"{edition_date}.json"
    else:
        idx = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        latest = idx.get("latest")
        if not latest:
            print("[publish_dispatch] No dispatches in index.json")
            return 1
        art_path = DISPATCH_DIR / f"{latest}.json"

    art = json.loads(art_path.read_text(encoding="utf-8"))
    subject, plain, html_body, cids = build_email_payload(art)

    if out_html:
        out_html.write_text(html_body, encoding="utf-8")
        print(f"Wrote preview HTML to {out_html}")

    if dry_run:
        print(f"DRY-RUN SUBJECT: {subject}")
        print(f"DRY-RUN HTML BYTES: {len(html_body)} | INLINE CHARTS: {len(cids)}")
        return 0

    return 0 if send_gmail_with_cids(subject, plain, html_body, cids) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish or email SD Desk Macro Dispatches")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pub = sub.add_parser("publish", help="Validate and publish an article JSON")
    p_pub.add_argument("--input", required=True, help="Path to draft article JSON")

    p_mail = sub.add_parser("email", help="Send an edition via Gmail SMTP with inline charts")
    p_mail.add_argument("--date", default=None, help="Edition YYYY-MM-DD (defaults to latest)")
    p_mail.add_argument("--dry-run", action="store_true", help="Render without sending")
    p_mail.add_argument("--out-html", default=None, help="Optional preview HTML path")

    args = parser.parse_args()
    if args.cmd == "publish":
        return cmd_publish(Path(args.input))
    if args.cmd == "email":
        return cmd_email(args.date, args.dry_run, Path(args.out_html) if args.out_html else None)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
