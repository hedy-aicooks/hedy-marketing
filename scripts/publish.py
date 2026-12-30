#!/usr/bin/env python3
"""官方 API 发布适配层（仅读取环境变量令牌，支持 dry-run 内容审核）。

环境变量约定（绝不写入代码或对话）：
  META_PAGE_ID / META_PAGE_TOKEN / META_IG_USER_ID
  YOUTUBE_CLIENT_SECRETS / YOUTUBE_REFRESH_TOKEN
  LINKEDIN_ACCESS_TOKEN / LINKEDIN_AUTHOR_URN
  WHATSAPP_PHONE_ID / WHATSAPP_TOKEN / WHATSAPP_TEMPLATE
  ZALO_OA_TOKEN
  VK_ACCESS_TOKEN / VK_OWNER_ID
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import requests

LINKEDIN_VERSION = os.getenv("LINKEDIN_VERSION", "202511")
VK_API_VERSION = "5.199"


def publish_meta(text: str, link: str, dry: bool) -> dict:
    page_id, token = os.getenv("META_PAGE_ID"), os.getenv("META_PAGE_TOKEN")
    if not (page_id and token):
        return {"ok": False, "error": "缺少 META_PAGE_ID / META_PAGE_TOKEN"}
    payload = {"message": text, "link": link}
    if dry:
        return {"ok": True, "dry_run": True, "endpoint": f"graph.facebook.com/v27.0/{page_id}/feed", "payload": payload}
    r = requests.post(f"https://graph.facebook.com/v27.0/{page_id}/feed",
                      data=payload, params={"access_token": token}, timeout=30)
    return {"ok": r.ok, "response": r.json()}


def publish_instagram(image_url: str, caption: str, dry: bool) -> dict:
    ig_id, token = os.getenv("META_IG_USER_ID"), os.getenv("META_PAGE_TOKEN")
    if not (ig_id and token):
        return {"ok": False, "error": "缺少 META_IG_USER_ID / META_PAGE_TOKEN"}
    payload = {"image_url": image_url, "caption": caption}
    if dry:
        return {"ok": True, "dry_run": True, "endpoint": f"graph.facebook.com/v27.0/{ig_id}/media", "payload": payload}
    r = requests.post(f"https://graph.facebook.com/v27.0/{ig_id}/media",
                      data={**payload, "access_token": token}, timeout=30)
    return {"ok": r.ok, "response": r.json()}


def publish_youtube(video_file: str, title: str, description: str, dry: bool) -> dict:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    client_secrets = os.getenv("YOUTUBE_CLIENT_SECRETS")
    refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN")
    if not (client_secrets and refresh_token):
        return {"ok": False, "error": "缺少 YOUTUBE_CLIENT_SECRETS / YOUTUBE_REFRESH_TOKEN"}
    if dry:
        return {"ok": True, "dry_run": True, "file": video_file, "title": title, "description": description[:120]}
    cfg = json.loads(Path(client_secrets).read_text(encoding="utf-8")).get("installed", {})
    creds = Credentials(client_id=cfg.get("client_id"), client_secret=cfg.get("client_secret"),
                        refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token")
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)
    body = {"snippet": {"title": title, "description": description, "tags": ["HEDY", "OEM"]},
            "status": {"privacyStatus": "unlisted"}}
    req = youtube.videos().insert(part="snippet,status", body=body,
                                  media_body=MediaFileUpload(video_file, chunksize=-1, resumable=True))
    return {"ok": True, "response": req.execute()}


def publish_linkedin(text: str, link: str, dry: bool) -> dict:
    token, urn = os.getenv("LINKEDIN_ACCESS_TOKEN"), os.getenv("LINKEDIN_AUTHOR_URN")
    if not (token and urn):
        return {"ok": False, "error": "缺少 LINKEDIN_ACCESS_TOKEN / LINKEDIN_AUTHOR_URN"}
    payload = {
        "author": urn, "lifecycleState": "PUBLISHED",
        "specificContent": {"com.linkedin.ugc.ShareContent": {
            "shareCommentary": {"text": text},
            "shareMediaCategory": "ARTICLE" if link else "NONE",
            "media": [{"status": "READY", "originalUrl": link}] if link else []}},
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    if dry:
        return {"ok": True, "dry_run": True, "endpoint": "api.linkedin.com/rest/posts", "payload": payload}
    r = requests.post("https://api.linkedin.com/rest/posts", json=payload,
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json",
                               "X-Restli-Protocol-Version": "2.0.0",
                               "LinkedIn-Version": LINKEDIN_VERSION}, timeout=30)
    return {"ok": r.ok, "response": r.text[:500]}


def publish_whatsapp(phone: str, template: str, dry: bool) -> dict:
    phone_id, token = os.getenv("WHATSAPP_PHONE_ID"), os.getenv("WHATSAPP_TOKEN")
    tpl = os.getenv("WHATSAPP_TEMPLATE", template)
    if not (phone_id and token):
        return {"ok": False, "error": "缺少 WHATSAPP_PHONE_ID / WHATSAPP_TOKEN"}
    payload = {"messaging_product": "whatsapp", "to": phone, "type": "template",
               "template": {"name": tpl, "language": {"code": "en"}}}
    if dry:
        return {"ok": True, "dry_run": True, "endpoint": f"graph.facebook.com/v21.0/{phone_id}/messages", "payload": payload}
    r = requests.post(f"https://graph.facebook.com/v21.0/{phone_id}/messages", json=payload,
                      headers={"Authorization": f"Bearer {token}"}, timeout=30)
    return {"ok": r.ok, "response": r.json()}


def publish_zalo(text: str, dry: bool) -> dict:
    token = os.getenv("ZALO_OA_TOKEN")
    if not token:
        return {"ok": False, "error": "缺少 ZALO_OA_TOKEN"}
    payload = {"recipient": {"user_id": os.getenv("ZALO_USER_ID", "")},
               "message": {"text": text}}
    if dry:
        return {"ok": True, "dry_run": True, "endpoint": "openapi.zalo.me/v3.0/oa/message/cs", "payload": payload}
    r = requests.post("https://openapi.zalo.me/v3.0/oa/message/cs?access_token=" + token,
                      json=payload, timeout=30)
    return {"ok": r.ok, "response": r.json()}


def publish_vk(text: str, link: str, dry: bool) -> dict:
    token, owner = os.getenv("VK_ACCESS_TOKEN"), os.getenv("VK_OWNER_ID", "")
    if not token:
        return {"ok": False, "error": "缺少 VK_ACCESS_TOKEN"}
    payload = {"owner_id": owner, "message": text, "attachments": link,
               "access_token": token, "v": VK_API_VERSION}
    if dry:
        return {"ok": True, "dry_run": True, "endpoint": "api.vk.com/method/wall.post", "payload": {k: v for k, v in payload.items() if k != "access_token"}}
    r = requests.post("https://api.vk.com/method/wall.post", data=payload, timeout=30)
    return {"ok": r.ok, "response": r.json()}


ADAPTERS = {
    "meta": publish_meta, "instagram": publish_instagram, "youtube": publish_youtube,
    "linkedin": publish_linkedin, "whatsapp": publish_whatsapp,
    "zalo": publish_zalo, "vk": publish_vk,
}


def main() -> None:
    ap = argparse.ArgumentParser(description="官方 API 多平台发布（dry-run 默认开启）")
    ap.add_argument("--platform", choices=list(ADAPTERS), required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--link", default="")
    ap.add_argument("--image-url", default="")
    ap.add_argument("--video", default="")
    ap.add_argument("--phone", default="")
    ap.add_argument("--template", default="")
    ap.add_argument("--execute", action="store_true", help="真正发布；不加此参数仅 dry-run")
    args = ap.parse_args()
    dry = not args.execute

    if args.platform == "youtube":
        result = publish_youtube(args.video, args.text, args.link or args.text, dry)
    elif args.platform == "instagram":
        result = publish_instagram(args.image_url, args.text, dry)
    elif args.platform == "whatsapp":
        result = publish_whatsapp(args.phone, args.template, dry)
    elif args.platform in ("meta", "linkedin", "vk"):
        result = ADAPTERS[args.platform](args.text, args.link, dry)
    else:
        result = ADAPTERS[args.platform](args.text, dry)
    print(json.dumps(result, ensure_ascii=False, indent=2))

    root = Path(__file__).resolve().parent.parent
    conn = sqlite3.connect(root / "data" / "marketing.db")
    conn.execute("""CREATE TABLE IF NOT EXISTS publish_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT, site TEXT,
        asset TEXT, status TEXT, message TEXT, created_at TEXT)""")
    conn.execute("INSERT INTO publish_log (platform, site, asset, status, message, created_at) VALUES (?,?,?,?,?,?)",
                 (args.platform, "", args.video or args.link or args.text[:60],
                  "dry-run" if dry else ("ok" if result.get("ok") else "failed"),
                  json.dumps(result, ensure_ascii=False)[:1000], datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()


if __name__ == "__main__":
    main()
