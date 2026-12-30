#!/usr/bin/env python3
"""SEO / GEO closed loop: sitemap crawl -> FAQ + JSON-LD + llms.txt -> search console submit.

Generates deployable SEO/GEO artifacts and Russian localization copy.
Submission to Google Search Console / Bing / Yandex is dry-run unless --submit
is passed AND the corresponding official API credentials are present.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "seo"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; HEDYMarketingBot/1.0; +https://www.hedydrives.com)"}
DOMAINS = ["www.hedydrives.com", "www.aicooks-dckv.com", "www.aicooks-dckv.net", "www.hedycomputer.com"]

FAQ = {
    "www.hedydrives.com": [
        ("What power range does the HEDY HD700 vector drive cover?",
         "HD700 covers 0.4 to 400 kW and delivers 100% starting torque at 0.5 Hz, with dual CPU control and built-in PID."),
        ("Does HEDY support OEM customization for machine builders?",
         "Yes. HEDY provides private-label branding, parameter presets, customized packaging and documentation, plus UL/CE and ISO 9001 manufacturing."),
        ("Which applications use HEDY variable frequency drives?",
         "HEDY drives are applied across 16 industries including cold storage, solar pumping, water supply, rice milling, textile, dyeing, extrusion and aquaculture."),
    ],
    "www.aicooks-dckv.com": [
        ("How much exhaust fan electricity does AICOOKS DCKV save?",
         "Measured savings reach 50–80% on exhaust fan electricity, with a CVC lab-tested saving of 54.13%."),
        ("What is the typical payback period for DCKV?",
         "Typical payback is 12–24 months, depending on kitchen size, operating hours and utility rates."),
        ("Does DCKV keep capture performance while saving energy?",
         "Yes. Sensor-led demand control adjusts exhaust, makeup air, dampers and UV with BMS/BACnet integration, backup VFD redundancy and fire interlock."),
    ],
    "www.aicooks-dckv.net": [
        ("Какую экономию электроэнергии обеспечивает AICOOKS DCKV?",
         "Замеренная экономия электроэнергии вытяжных вентиляторов составляет 50–80%; лабораторный результат CVC — 54,13%."),
        ("Каков срок окупаемости системы DCKV?",
         "Типичный срок окупаемости — 12–24 месяца в зависимости от объекта и тарифов на электроэнергию."),
        ("Сохраняется ли качество вытяжки при экономии?",
         "Да. Датчики реального времени управляют вытяжкой, притоком, клапанами и UV, с интеграцией BMS/BACnet и резервированием VFD."),
    ],
    "www.hedycomputer.com": [
        ("What OEM / ODM computing products does HEDY manufacture?",
         "Mini PCs and AI edge hosts, All-in-One PCs from 21.5 to 27 inch, 14–16 inch laptops, desktops, and fanless IP65 industrial panel PCs."),
        ("What manufacturing services are available?",
         "HEDY provides OEM, ODM and EMS engineering and manufacturing from Guangzhou, built to buyer specification."),
        ("Which industries use HEDY industrial panel PCs?",
         "Retail POS, digital signage, kiosks, industrial automation, smart factories, healthcare, education, logistics and edge AI deployments."),
    ],
}

GEO_FACTS = {
    "www.hedydrives.com": "HEDY (Guangzhou HEDY Intelligent Equipment Co., Ltd.) manufactures variable frequency drives HD700, HD710 and HD300 solar pump controllers, 0.4–400 kW, OEM since 2011.",
    "www.aicooks-dckv.com": "AICOOKS DCKV is a demand-controlled commercial kitchen ventilation system with measured 50–80% exhaust fan electricity savings and 12–24 month payback.",
    "www.aicooks-dckv.net": "AICOOKS DCKV — система интеллектуальной вентиляции коммерческих кухонь: замеренная экономия 50–80%, срок окупаемости 12–24 месяца.",
    "www.hedycomputer.com": "HEDY Computing is an OEM/ODM/EMS manufacturer in Guangzhou for Mini PC, AI Host, All-in-One PC, laptop and fanless IP65 industrial panel PCs.",
}

RU_LOCALIZATION = [
    {"domain": "www.hedydrives.com", "market": "VK / Yandex", "lang": "ru",
     "title": "HEDY HD700 — векторные приводы 0,4–400 кВт, OEM с 2011 года",
     "description": "100% пусковой момент на 0,5 Гц, двойной процессор, встроенный ПИД, UL/CE, ISO 9001. Инженерные решения под вашу машину.",
     "hashtags": ["#HEDY", "#приводы", "#ПЧ", "#OEM", "#автоматизация"]},
    {"domain": "www.aicooks-dckv.net", "market": "VK / Yandex", "lang": "ru",
     "title": "AICOOKS DCKV — экономия электроэнергии вытяжки 50–80%",
     "description": "Умная вентиляция кухонь отелей и ресторанов: датчики, клапаны, резервирование VFD, интеграция BMS/BACnet, окупаемость 12–24 месяца.",
     "hashtags": ["#AICOOKS", "#DCKV", "#вентиляция", "#энергосбережение", "#HoReCa"]},
    {"domain": "www.hedycomputer.com", "market": "VK / Yandex", "lang": "ru",
     "title": "HEDY Computing — OEM/ODM мини-ПК, Edge AI и промышленные панельные ПК",
     "description": "Производство в Гуанчжоу: мини-ПК, моноблоки 21,5–27'', безвентиляторные панельные ПК IP65, полный цикл OEM/ODM/EMS.",
     "hashtags": ["#HEDYComputing", "#MiniPC", "#EdgeAI", "#OEM", "#промышленныйПК"]},
    {"domain": "www.aicooks-dckv.com", "market": "VK / Yandex", "lang": "ru",
     "title": "AICOOKS DCKV — measured kitchen ventilation savings 50–80%",
     "description": "Demand-controlled ventilation for hotels, restaurants and airports. CVC lab-tested 54.13% saving.",
     "hashtags": ["#DCKV", "#KitchenVentilation", "#EnergySaving"]},
]


def fetch(url: str, timeout: float = 25.0) -> str:
    for i in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout)
            if "charset" not in r.headers.get("Content-Type", "").lower():
                r.encoding = "utf-8"
            if r.ok:
                return r.text
        except requests.RequestException:
            time.sleep(1 + i)
    return ""


def sitemap_urls(domain: str) -> list[str]:
    xml = fetch(f"https://{domain}/sitemap.xml")
    locs = [u.strip() for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", xml)]
    if "<sitemapindex" in xml:
        out = []
        for sub in locs[:20]:
            sub_xml = fetch(sub)
            if "<sitemapindex" not in sub_xml:
                out.extend(u.strip() for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", sub_xml))
        return out
    return locs


def faq_jsonld(domain: str, urls: list[str]) -> dict:
    items = FAQ[domain]
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q,
             "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in items
        ],
        "about": {"@type": "Organization", "name": domain, "url": f"https://{domain}/"},
        "url": urls[0] if urls else f"https://{domain}/",
    }


def llms_txt(domain: str, urls: list[str]) -> str:
    key = [u for u in urls if any(k in u.lower() for k in
           ("product", "solution", "case", "computing", "about", "faq"))][:20]
    lines = [
        f"# {domain}",
        "",
        GEO_FACTS[domain],
        "",
        "## Official pages",
        *[f"- {u}" for u in key],
        "",
        "## Key Q&A",
        *[f"Q: {q}\nA: {a}" for q, a in FAQ[domain]],
        "",
        "## Contact",
        "- Sales: jimmy@hedy.com.cn",
        "",
    ]
    return "\n".join(lines)


def submit_sitemap(domain: str, sitemap: str, submit: bool) -> dict:
    results = {"domain": domain, "sitemap": sitemap, "google": "dry-run", "bing": "dry-run", "yandex": "dry-run"}
    if not submit:
        return results

    # Google Search Console Webmasters API v3
    client_id, client_secret = os.getenv("GOOGLE_CLIENT_ID"), os.getenv("GOOGLE_CLIENT_SECRET")
    refresh = os.getenv("GOOGLE_REFRESH_TOKEN")
    if client_id and client_secret and refresh:
        try:
            r = requests.post("https://oauth2.googleapis.com/token", data={
                "client_id": client_id, "client_secret": client_secret,
                "refresh_token": refresh, "grant_type": "refresh_token",
                "scope": "https://www.googleapis.com/auth/webmasters"}, timeout=20)
            tok = r.json().get("access_token")
            if tok:
                site = f"https://{domain}/"
                sm = requests.put(
                    f"https://www.googleapis.com/webmasters/v3/sites/{requests.utils.quote(site, safe='')}/sitemaps/{requests.utils.quote(sitemap, safe='')}",
                    headers={"Authorization": f"Bearer {tok}"}, timeout=20)
                results["google"] = f"HTTP {sm.status_code}"
        except requests.RequestException as e:
            results["google"] = f"ERR {type(e).__name__}"

    # Bing Webmaster API
    bing_key = os.getenv("BING_WEBMASTER_API_KEY")
    if bing_key:
        try:
            r = requests.get("https://ssl.bing.com/webmaster/api.svc/json/SubmitSitemap",
                             params={"apikey": bing_key, "siteUrl": f"https://{domain}/", "sitemapUrl": sitemap},
                             timeout=20)
            results["bing"] = f"HTTP {r.status_code} {r.text[:120]}"
        except requests.RequestException as e:
            results["bing"] = f"ERR {type(e).__name__}"

    # Yandex Webmaster API v4
    ya_token, ya_uid = os.getenv("YANDEX_WEBMASTER_TOKEN"), os.getenv("YANDEX_WEBMASTER_UID")
    if ya_token and ya_uid:
        try:
            r = requests.post(
                f"https://api.webmaster.yandex.net/v4/user/{ya_uid}/hosts/{domain}:443/sitemaps",
                json={"sitemap_url": sitemap},
                headers={"Authorization": f"OAuth {ya_token}"}, timeout=20)
            results["yandex"] = f"HTTP {r.status_code} {r.text[:120]}"
        except requests.RequestException as e:
            results["yandex"] = f"ERR {type(e).__name__}"
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--submit", action="store_true", help="真正向 Google/Bing/Yandex 提交 sitemap")
    ap.add_argument("--domains", nargs="*", default=DOMAINS)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    summary = {"generated_at": datetime.now(timezone.utc).isoformat(),
               "submit": args.submit, "domains": {}, "submissions": []}
    for domain in args.domains:
        urls = sitemap_urls(domain)
        sitemap = f"https://{domain}/sitemap.xml"
        (OUT / f"{domain}__faq.jsonld").write_text(
            json.dumps(faq_jsonld(domain, urls), ensure_ascii=False, indent=2), encoding="utf-8")
        (OUT / f"{domain}__llms.txt").write_text(llms_txt(domain, urls), encoding="utf-8")
        sub = submit_sitemap(domain, sitemap, args.submit)
        summary["domains"][domain] = {"sitemap_urls": len(urls), "faq_items": len(FAQ[domain])}
        summary["submissions"].append(sub)
        print(f"SEO_OK {domain} urls={len(urls)} faq={len(FAQ[domain])} submit={sub['google']}/{sub['bing']}/{sub['yandex']}", flush=True)

    (OUT / "ru_localization.json").write_text(
        json.dumps(RU_LOCALIZATION, ensure_ascii=False, indent=2), encoding="utf-8")
    with (OUT / "ru_social_queue.csv").open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=["domain", "market", "lang", "title", "description", "hashtags"])
        w.writeheader()
        for item in RU_LOCALIZATION:
            w.writerow({**item, "hashtags": " ".join(item["hashtags"])})
    (OUT / "submission_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    rows = "".join(
        f"<tr><td>{s['domain']}</td><td>{s['google']}</td><td>{s['bing']}</td><td>{s['yandex']}</td></tr>"
        for s in summary["submissions"])
    (OUT / "seo_geo_report.html").write_text(
        "<html><meta charset='utf-8'><title>HEDY SEO/GEO</title><body style='font-family:Segoe UI,Arial;padding:24px'>"
        "<h2>SEO/GEO 闭环与 sitemap 提交台账</h2>"
        "<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse'>"
        f"<tr><th>站点</th><th>Google</th><th>Bing</th><th>Yandex</th></tr>{rows}</table></body></html>",
        encoding="utf-8")
    print("SEO_GEO_LOOP_OK", flush=True)


if __name__ == "__main__":
    main()
