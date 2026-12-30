#!/usr/bin/env python3
"""零积分站点技术 SEO / GEO 诊断 + 产品目录抓取，结果写入 SQLite 与 HTML 报告。

用法：python scripts/site_audit.py [--domains d1 d2 ...] [--max-pages 12]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

DEFAULT_DOMAINS = [
    "www.hedydrives.com",
    "www.aicooks-dckv.com",
    "www.aicooks-dckv.net",
    "www.hedycomputer.com",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; HEDYMarketingBot/1.0; +https://www.hedydrives.com)"}


def fetch(url: str, timeout: float = 15.0, retries: int = 3) -> tuple[requests.Response | None, int]:
    start = time.perf_counter()
    last_error = None
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
            if "charset" not in r.headers.get("Content-Type", "").lower():
                r.encoding = "utf-8"
            if 500 <= r.status_code < 600 and attempt < retries - 1:
                time.sleep(1.0 + attempt)
                continue
            return r, int((time.perf_counter() - start) * 1000)
        except requests.RequestException as exc:
            last_error = exc
            if attempt < retries - 1:
                time.sleep(1.0 + attempt)
    if last_error:
        print(f"  WARN fetch failed {url}: {type(last_error).__name__}")
    return None, int((time.perf_counter() - start) * 1000)


def parse_page(html: str, base_url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta_desc = ""
    for tag in soup.find_all("meta"):
        if (tag.get("name") or "").lower() == "description" or (tag.get("property") or "") == "og:description":
            meta_desc = tag.get("content", "").strip()
            if meta_desc:
                break
    canonical = soup.find("link", rel="canonical")
    og_image = soup.find("meta", property="og:image")
    h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    json_ld = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "{}")
            items = data if isinstance(data, list) else [data]
            for item in items:
                if isinstance(item, dict) and item.get("@type"):
                    json_ld.append(item["@type"])
        except (ValueError, TypeError):
            pass
    imgs = soup.find_all("img")
    missing_alt = sum(1 for img in imgs if not (img.get("alt") or "").strip())
    links = [urljoin(base_url, a.get("href", "")) for a in soup.find_all("a", href=True)]
    host = urlparse(base_url).netloc
    internal = sorted({u.split("#")[0] for u in links if urlparse(u).netloc == host})
    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p") if len(p.get_text(" ", strip=True)) > 60]
    first_img = ""
    for img in imgs:
        src = img.get("src") or img.get("data-src") or ""
        if src:
            first_img = urljoin(base_url, src)
            break
    return {
        "title": title,
        "description": meta_desc,
        "canonical": canonical.get("href", "") if canonical else "",
        "og_image": og_image.get("content", "") if og_image else "",
        "h1": h1s,
        "json_ld": json_ld,
        "img_count": len(imgs),
        "img_missing_alt": missing_alt,
        "internal_links": internal,
        "excerpt": paragraphs[0][:320] if paragraphs else "",
        "image": first_img,
    }


def audit_domain(domain: str, max_pages: int) -> tuple[dict, list[dict]]:
    base = f"https://{domain}/"
    r, ms = fetch(base)
    if r is None:
        return {"domain": domain, "status": "UNREACHABLE", "elapsed_ms": ms}, []
    home = parse_page(r.text, r.url)
    robots, _ = fetch(f"https://{domain}/robots.txt")
    sitemap, _ = fetch(f"https://{domain}/sitemap.xml")
    llms, _ = fetch(f"https://{domain}/llms.txt")
    sitemap_urls = []
    if sitemap and sitemap.ok:
        sitemap_urls = [u.strip() for u in
                        re.findall(r"<loc>\s*(.*?)\s*</loc>", sitemap.text)]
        if "<sitemapindex" in sitemap.text:
            expanded = []
            for sub in sitemap_urls[:20]:
                sub_r, _ = fetch(sub)
                if sub_r and sub_r.ok and "<sitemapindex" not in sub_r.text:
                    expanded.extend(u.strip() for u in
                                    re.findall(r"<loc>\s*(.*?)\s*</loc>", sub_r.text))
            sitemap_urls = expanded

    candidates = [u for u in sitemap_urls if urlparse(u).netloc == domain]
    if not candidates:
        candidates = home["internal_links"]
    priority = [u for u in candidates if any(k in u.lower() for k in
                ("product", "solution", "case", "computing", "display", "oem", "about", "application"))]
    selected = (priority or candidates)[:max_pages]

    catalog = []
    seen = set()
    for url in selected:
        if url in seen:
            continue
        seen.add(url)
        pr, _ = fetch(url, timeout=10.0)
        if not pr or not pr.ok or "text/html" not in pr.headers.get("Content-Type", ""):
            continue
        info = parse_page(pr.text, pr.url)
        catalog.append({
            "domain": domain, "url": pr.url, "title": info["title"],
            "h1": " | ".join(info["h1"][:2]), "description": info["description"],
            "excerpt": info["excerpt"], "image": info["image"],
        })

    score = 0
    score += 20 if 30 <= len(home["title"]) <= 65 else (10 if home["title"] else 0)
    score += 20 if 100 <= len(home["description"]) <= 165 else (8 if home["description"] else 0)
    score += 15 if home["h1"] else 0
    score += 15 if home["canonical"] else 0
    score += 15 if home["og_image"] else 0
    score += 15 if home["json_ld"] else 0
    score += 10 if home["img_missing_alt"] == 0 else (5 if home["img_missing_alt"] <= 3 else 0)
    score += 10 if sitemap and sitemap.ok else 0
    score += 10 if robots and robots.ok else 0
    score += 10 if llms and llms.ok else 0
    score += 10 if ms < 1500 else (5 if ms < 3000 else 0)

    return {
        "domain": domain, "status": r.status_code, "elapsed_ms": ms,
        "title": home["title"], "description": home["description"],
        "h1": home["h1"], "canonical": home["canonical"], "og_image": home["og_image"],
        "json_ld": home["json_ld"], "img_count": home["img_count"],
        "img_missing_alt": home["img_missing_alt"],
        "internal_links": len(home["internal_links"]),
        "sitemap": sitemap.status_code if sitemap else 0,
        "sitemap_urls": len(sitemap_urls),
        "robots": robots.status_code if robots else 0,
        "llms_txt": llms.status_code if llms else 0,
        "pages_sampled": len(catalog),
        "health_score": min(score, 100),
    }, catalog


def init_db(db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE IF NOT EXISTS site_audit (
        domain TEXT, checked_at TEXT, health_score INTEGER, status TEXT,
        elapsed_ms INTEGER, title TEXT, description TEXT, json_ld TEXT,
        img_missing_alt INTEGER, sitemap_urls INTEGER, llms_txt INTEGER, metrics_json TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS catalog (
        domain TEXT, url TEXT PRIMARY KEY, title TEXT, h1 TEXT,
        description TEXT, excerpt TEXT, image TEXT, crawled_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS publish_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT, site TEXT,
        asset TEXT, status TEXT, message TEXT, created_at TEXT)""")
    conn.commit()
    return conn


def html_report(results: list[dict], catalog: list[dict], out: Path) -> None:
    rows = []
    for x in results:
        rows.append(
            f"<tr><td><b>{x['domain']}</b></td><td>{x.get('health_score', 0)}</td>"
            f"<td>{x.get('status', '-')}</td><td>{x.get('elapsed_ms', 0)} ms</td>"
            f"<td>{len(x.get('h1', []))}</td><td>{x.get('img_missing_alt', 0)}</td>"
            f"<td>{x.get('sitemap_urls', 0)}</td><td>{x.get('llms_txt', 0)}</td>"
            f"<td>{', '.join(x.get('json_ld', [])) or '-'}</td></tr>"
        )
    cat_rows = "".join(
        f"<tr><td>{c['domain']}</td><td><a href='{c['url']}'>{c['title'][:85] or c['url']}</a></td>"
        f"<td>{c['h1'][:60]}</td></tr>" for c in catalog[:80]
    )
    out.write_text(
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>HEDY 站点诊断</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:32px auto;padding:0 20px;color:#18212b}"
        "h1{font-size:22px}h2{font-size:17px;margin-top:28px}table{border-collapse:collapse;width:100%;font-size:13px}"
        "th,td{border:1px solid #dde3ea;padding:8px 10px;text-align:left}th{background:#f3f6f9}"
        "a{color:#1a63c9;text-decoration:none}</style>"
        "<h1>HEDY 四站点技术 SEO / GEO 诊断</h1>"
        f"<p>生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')} · 完全本地运行，0 模型积分</p>"
        "<table><tr><th>域名</th><th>健康分</th><th>HTTP</th><th>响应</th><th>H1</th>"
        "<th>缺 alt 图</th><th>站点地图 URL</th><th>llms.txt</th><th>JSON-LD</th></tr>"
        + "".join(rows) + "</table>"
        f"<h2>已采样产品/方案页面（{len(catalog)} 条）</h2>"
        "<table><tr><th>站点</th><th>页面</th><th>H1</th></tr>" + cat_rows + "</table></html>",
        encoding="utf-8",
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domains", nargs="+", default=DEFAULT_DOMAINS)
    ap.add_argument("--max-pages", type=int, default=12)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    args = ap.parse_args()

    root = Path(args.root)
    conn = init_db(root / "data" / "marketing.db")
    now = datetime.now(timezone.utc).isoformat()
    results, catalog = [], []
    for domain in args.domains:
        res, pages = audit_domain(domain, args.max_pages)
        results.append(res)
        catalog.extend(pages)
        conn.execute(
            "INSERT INTO site_audit VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (domain, now, res.get("health_score", 0), str(res.get("status", "")),
             res.get("elapsed_ms", 0), res.get("title", ""), res.get("description", ""),
             json.dumps(res.get("json_ld", []), ensure_ascii=False),
             res.get("img_missing_alt", 0), res.get("sitemap_urls", 0),
             res.get("llms_txt", 0), json.dumps(res, ensure_ascii=False)),
        )
        for p in pages:
            conn.execute(
                "INSERT OR REPLACE INTO catalog VALUES (?,?,?,?,?,?,?,?)",
                (p["domain"], p["url"], p["title"], p["h1"], p["description"],
                 p["excerpt"], p["image"], now),
            )
        print(f"AUDIT {domain}: score={res.get('health_score')} pages={len(pages)} "
              f"sitemap={res.get('sitemap_urls')} ms={res.get('elapsed_ms')}")
    conn.commit()
    conn.close()
    (root / "data" / "audit_results.json").write_text(
        json.dumps({"generated_at": now, "sites": results, "catalog": catalog}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    html_report(results, catalog, root / "output" / "audit_report.html")
    print(f"REPORT -> {root / 'output' / 'audit_report.html'}")


if __name__ == "__main__":
    main()
