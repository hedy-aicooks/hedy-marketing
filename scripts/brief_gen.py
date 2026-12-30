#!/usr/bin/env python3
"""从官网抓取到的真实产品数据，规则化生成多平台文案与配音稿（零模型调用、零积分）。

用法：python scripts/brief_gen.py
输出：output/content_queue.json 与 output/content_queue.csv
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

TRIGGERS = {
    "hedydrives.com": ("VFD & OEM drive engineering", "#VFD #OEM #industrialdrives #automation"),
    "aicooks-dckv.com": ("demand-controlled kitchen ventilation", "#kitchenventilation #energysaving #HVAC #DCKV"),
    "aicooks-dckv.net": ("smart kitchen exhaust control", "#kitchenventilation #energysaving #HVAC #DCKV"),
    "hedycomputer.com": ("OEM computing, display and power hardware", "#OEM #minipc #industrialpc #EMS"),
}


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def extract_numbers(text: str) -> list[str]:
    return re.findall(r"\b\d+(?:\.\d+)?\s*(?:%|kW|V|Hz|h|mo|month|months|kWh|inch|m²)?", text, flags=re.I)[:8]


def make_entry(item: dict) -> dict:
    domain = item["domain"].replace("www.", "")
    theme, tags = TRIGGERS.get(domain, ("industrial OEM manufacturing", "#OEM #manufacturing"))
    title = clean(item.get("title") or item.get("h1") or "HEDY Industrial Solution")
    name = title.split("|")[0].strip()[:80] or title[:80]
    body = clean(item.get("excerpt") or item.get("description") or "")
    facts = extract_numbers(body + " " + title)
    spec_line = "Key figures: " + ", ".join(facts[:5]) if facts else ""
    url = item["url"]

    linkedin = f"{name}\n\n{body}\n\n{spec_line}\n\n{theme}. Engineering proposal and OEM options: {url}\n\n{tags}"
    facebook = f"{name}\n\n{body[:240]}\n\nTalk to our engineers about your application: {url}"
    voiceover = (f"{name}. {body[:300]} {spec_line} "
                 "Contact HEDY for a specification and OEM proposal.").strip()
    youtube_desc = f"{name}\n\n{body}\n\n{spec_line}\n\nProduct page: {url}\n{tags}"
    return {
        "domain": domain, "url": url, "title": title, "h1": item.get("h1", ""),
        "image": item.get("image", ""),
        "voiceover": voiceover[:900],
        "linkedin": linkedin[:2800],
        "facebook": facebook[:2000],
        "youtube_title": name[:95],
        "youtube_description": youtube_desc[:4000],
        "hashtags": tags,
    }


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    data = json.loads((root / "data" / "audit_results.json").read_text(encoding="utf-8"))
    entries = [make_entry(item) for item in data.get("catalog", []) if item.get("title")]
    seen, unique = set(), []
    for e in entries:
        if e["url"] in seen:
            continue
        seen.add(e["url"])
        unique.append(e)

    (root / "output" / "content_queue.json").write_text(
        json.dumps(unique, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (root / "output" / "content_queue.csv").open("w", newline="", encoding="utf-8-sig") as fp:
        writer = csv.DictWriter(fp, fieldnames=["domain", "url", "title", "youtube_title",
                                                "voiceover", "facebook", "linkedin", "hashtags"])
        writer.writeheader()
        writer.writerows({k: e[k] for k in writer.fieldnames} for e in unique)
    print(f"CONTENT_QUEUE_OK {len(unique)} items -> output/content_queue.json")


if __name__ == "__main__":
    main()
