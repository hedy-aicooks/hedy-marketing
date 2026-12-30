#!/usr/bin/env python3
"""Staggered multi-platform distribution with approval gate and receipt ledger.

Default is dry-run. Nothing is ever posted unless --approve (or APPROVE_PUBLISH=1)
is explicitly set AND the platform's official OAuth token is in the environment.
WhatsApp Cloud API is intentionally excluded from unsolicited broadcasts;
it is handled by scripts/inbound_webhook.py for opt-in / inbound conversations.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish import dispatch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "marketing.db"
QUEUE = ROOT / "output" / "content_queue.csv"

# (UTC weekdays, UTC hour, platform, type of content)
SLOTS = [
    ("mon", 8, "meta", "text"),
    ("tue", 10, "linkedin", "text"),
    ("wed", 8, "meta", "text"),
    ("thu", 10, "linkedin", "text"),
    ("fri", 8, "meta", "text"),
    ("mon", 12, "instagram_reel", "video"),
    ("thu", 12, "instagram_reel", "video"),
    ("tue", 14, "youtube", "video"),
    ("fri", 14, "youtube", "video"),
    ("wed", 16, "vk", "text"),
    ("sat", 16, "vk", "text"),
    ("mon", 18, "zalo", "text"),
    ("wed", 18, "zalo", "text"),
    ("fri", 18, "zalo", "text"),
]
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def load_queue() -> list[dict]:
    if not QUEUE.exists():
        return []
    with QUEUE.open(encoding="utf-8-sig", newline="") as fp:
        return [row for row in csv.DictReader(fp) if row.get("url")]


def log_result(platform: str, site: str, asset: str, status: str, message: str) -> None:
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS publish_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT, site TEXT,
        asset TEXT, status TEXT, message TEXT, created_at TEXT,
        post_id TEXT)""")
    conn.execute("INSERT INTO publish_log (platform, site, asset, status, message, created_at) VALUES (?,?,?,?,?,?)",
                 (platform, site, asset, status, message, datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()


def pick_content(rows: list[dict], platform: str, day_num: int) -> dict:
    if not rows:
        return {"url": "", "domain": "", "title": "", "facebook": "", "linkedin": "", "voiceover": ""}
    # Deterministic rotation so every slot advances through the catalog without repeats.
    offset = (day_num * 3 + sum(ord(c) for c in platform)) % len(rows)
    return rows[offset]


def platform_text(row: dict, platform: str) -> str:
    if platform == "linkedin":
        return (row.get("linkedin") or row.get("facebook") or row.get("title") or "").strip()
    if platform in ("vk", "zalo"):
        return (row.get("facebook") or row.get("title") or "").strip()
    return (row.get("facebook") or row.get("title") or "").strip()


def build_report(results: list[dict], approve: bool, day: str) -> None:
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "weekday": day, "mode": "execute" if approve else "dry-run",
        "results": results,
    }
    (ROOT / "output" / "distribution_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = "".join(
        f"<tr><td>{r['platform']}</td><td>{r['site']}</td><td>{r['status']}</td>"
        f"<td>{r['url']}</td><td>{r['detail'][:160]}</td></tr>" for r in results
    )
    html = (f"<html><meta charset='utf-8'><title>HEDY Distribution</title>"
            f"<body style='font-family:Segoe UI,Arial;padding:24px'>"
            f"<h2>多平台分发台账 · {day} · {'正式执行' if approve else '审核预演'}</h2>"
            f"<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse'>"
            f"<tr><th>平台</th><th>站点</th><th>状态</th><th>落地页</th><th>详情</th></tr>{rows}</table></body></html>")
    (ROOT / "output" / "distribution_report.html").write_text(html, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", choices=WEEKDAYS, default=WEEKDAYS[datetime.now(timezone.utc).weekday()])
    ap.add_argument("--slot", choices=["morning", "noon", "evening", "all"], default="all")
    ap.add_argument("--approve", action="store_true", help="允许真实发布（默认只做 dry-run）")
    ap.add_argument("--video", default="", help="YouTube / Instagram Reels 视频路径或公开 URL")
    ap.add_argument("--image-url", default="")
    ap.add_argument("--dry-platforms", default="", help="逗号分隔，仅预演这些平台")
    args = ap.parse_args()

    approve = args.approve or os.getenv("APPROVE_PUBLISH") == "1"
    dry_only = set(filter(None, args.dry_platforms.split(",")))
    rows = load_queue()
    day_num = datetime.now(timezone.utc).timetuple().tm_yday
    results = []

    for wd, hour, platform, kind in SLOTS:
        if wd != args.day:
            continue
        if args.slot == "morning" and not (6 <= hour < 12):
            continue
        if args.slot == "noon" and not (12 <= hour < 17):
            continue
        if args.slot == "evening" and not (17 <= hour < 22):
            continue
        row = pick_content(rows, platform, day_num)
        text = platform_text(row, platform)
        link = row.get("url", "")
        title = row.get("youtube_title") or row.get("title") or ""
        video = args.video if kind == "video" else ""
        dry = (not approve) or (platform in dry_only)
        if platform == "instagram_reel" and not video.startswith("http"):
            dry = True  # Reels requires a publicly reachable video URL
        if platform == "youtube" and not Path(video).is_file():
            dry = True
        res = dispatch(platform, text, link, args.image_url, video, title, dry=dry)
        status = "dry-run" if dry else ("ok" if res.get("ok") else "failed")
        detail = json.dumps(res, ensure_ascii=False)[:600]
        log_result(platform, row.get("domain", ""), link or video, status, detail)
        results.append({"platform": platform, "site": row.get("domain", ""),
                        "url": link, "status": status, "detail": detail})
        print(f"{platform:16s} {status:8s} {detail[:160]}", flush=True)

    build_report(results, approve, args.day)
    print(f"DISTRIBUTION_DONE slots={len(results)} mode={'execute' if approve else 'dry-run'}", flush=True)


if __name__ == "__main__":
    main()
