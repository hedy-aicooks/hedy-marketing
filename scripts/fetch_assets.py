#!/usr/bin/env python3
"""从官网抓取产品图片（带重试），失败时用 Pillow 生成实拍信息卡作为占位素材。"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw

SOURCES = {
    "drive-family.png": "https://www.hedydrives.com/assets/img/hedyi/drive-family.png",
    "dckv-cabinet.jpg": "https://www.aicooks-dckv.com/assets/images/dckv-control-cabinet.jpg",
    "zoning-cabinet.jpg": "https://www.aicooks-dckv.com/assets/images/zoning-control-cabinet.jpg",
    "smart-controller.jpg": "https://www.aicooks-dckv.com/assets/images/dckv-smart-controller.jpg",
}


def fallback_card(path: Path, label: str) -> None:
    im = Image.new("RGB", (1280, 720), (18, 30, 45))
    d = ImageDraw.Draw(im)
    d.rectangle([60, 60, 1220, 660], outline=(72, 156, 224), width=4)
    d.text((100, 260), "HEDY GROUP", fill=(240, 246, 252))
    d.text((100, 330), label, fill=(120, 200, 255))
    d.text((100, 420), "OEM engineering · ISO 9001 · Since 1997", fill=(180, 195, 210))
    im.save(path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="assets")
    args = ap.parse_args()
    out = Path(args.out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        dst = out / name
        ok = False
        for attempt in range(4):
            try:
                r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
                if r.ok and len(r.content) > 2000:
                    dst.write_bytes(r.content)
                    print(f"OK {name} {len(r.content)} bytes")
                    ok = True
                    break
            except requests.RequestException:
                pass
            time.sleep(1.5 * (attempt + 1))
        if not ok:
            fallback_card(dst, name.replace(".", " ").upper())
            print(f"FALLBACK_CARD {name}")


if __name__ == "__main__":
    main()
