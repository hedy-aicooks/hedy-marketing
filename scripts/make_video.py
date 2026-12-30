#!/usr/bin/env python3
"""零积分产品视频流水线：产品图 -> Ken Burns 动态画面 + edge-tts 神经配音 + 自动字幕 -> 9:16 / 16:9 MP4。

依赖：edge-tts、imageio-ffmpeg、Pillow（全部开源，本地 CPU 运行，不消耗模型积分）。
示例：
  python scripts/make_video.py --images assets/drive-family.png --title "HD700 Vector Drive" \
    --script "HEDY HD700 delivers 0.5 hertz 100 percent starting torque from 0.4 to 400 kilowatts."
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

import edge_tts
import imageio_ffmpeg
from PIL import Image


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。！？])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()] or [text.strip()]


async def synthesize_tts(text: str, voice: str, rate: str, mp3_path: Path, srt_path: Path) -> None:
    """用 edge-tts 生成神经语音与逐句精确时间轴字幕（免费，无需 GPU）。"""
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate,
                                       boundary="WordBoundary")
    words: list[tuple[str, int]] = []
    with mp3_path.open("wb") as fp:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                fp.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append((chunk["text"], chunk["offset"]))

    if not words:
        lines = split_sentences(text)
        guess = 3.0
        srt_path.write_text(
            "\n\n".join(f"{i}\n00:00:00,000 --> 00:00:{guess * i:04.2f}\n{line}"
                        for i, line in enumerate(lines, 1)),
            encoding="utf-8",
        )
        return

    def ts(micro: int) -> str:
        total_ms = max(0, micro // 10000)
        h, rem = divmod(total_ms, 3600000)
        m, rem = divmod(rem, 60000)
        s, ms = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    boundaries = []
    for word, offset in words:
        if word.strip() in {",", ".", "!", "?", ";", ":", "。", "，", "！", "？"}:
            boundaries.append((word, offset))
    groups: list[tuple[int, int, str]] = []
    cur: list[str] = []
    start = words[0][1]
    for word, offset in words:
        if word.strip() in {",", ".", "!", "?", ";", ":", "。", "，", "！", "？"}:
            cur.append(word)
            groups.append((start, offset + 700000, "".join(cur).strip()))
            cur = []
            start = offset + 700000
        else:
            cur.append(word)
    if cur:
        groups.append((start, words[-1][1] + 1200000, "".join(cur).strip()))

    blocks = []
    for i, (s, e, line) in enumerate(groups, 1):
        if e <= s:
            e = s + 500000
        blocks.append(f"{i}\n{ts(s)} --> {ts(e)}\n{line}")
    srt_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def probe_duration(ffprobe: str, media: Path) -> float:
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(media)],
            text=True, stderr=subprocess.DEVNULL,
        )
        return float(out.strip())
    except (subprocess.CalledProcessError, ValueError):
        info = subprocess.run([ffprobe, "-i", str(media)], capture_output=True, text=True)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", info.stderr)
        if not m:
            raise RuntimeError(f"无法读取媒体时长: {media}")
        return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def prepare_images(images: list[Path], workdir: Path, width: int, height: int) -> list[Path]:
    """统一裁切/缩放素材，避免 ffmpeg 在 4 核 CPU 上做重复高分辨率运算。"""
    prepared = []
    for idx, src in enumerate(images, 1):
        with Image.open(src) as im:
            im = im.convert("RGB")
            target_ratio = width / height
            src_ratio = im.width / im.height
            if src_ratio > target_ratio:
                new_w = int(im.height * target_ratio)
                left = (im.width - new_w) // 2
                im = im.crop((left, 0, left + new_w, im.height))
            else:
                new_h = int(im.width / target_ratio)
                top = (im.height - new_h) // 2
                im = im.crop((0, top, im.width, top + new_h))
            im = im.resize((width, height), Image.Resampling.LANCZOS)
            dst = workdir / f"slide_{idx:02d}.jpg"
            im.save(dst, quality=88)
            prepared.append(dst)
    return prepared


def render(ffmpeg: str, ffprobe: str, slides: list[Path], audio: Path, srt: Path,
           output: Path, width: int, height: int, fps: int, music: Path | None) -> None:
    duration = probe_duration(ffprobe, audio)
    per = duration / len(slides)
    frames = max(1, int(round(per * fps)))
    zoom_step = 0.0012
    inputs: list[str] = []
    filters: list[str] = []
    for i, slide in enumerate(slides):
        inputs += ["-loop", "1", "-t", f"{per:.3f}", "-i", slide.name]
        filters.append(
            f"[{i}:v]zoompan=z='min(1+{zoom_step}*on,1.12)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={width}x{height}:fps={fps},setsar=1,format=yuv420p[v{i}]"
        )
    concat_in = "".join(f"[v{i}]" for i in range(len(slides)))
    filters.append(f"{concat_in}concat=n={len(slides)}:v=1:a=0[bg]")
    audio_idx = len(slides)
    inputs += ["-i", audio.name]
    if music and music.exists():
        music_idx = audio_idx + 1
        inputs += ["-stream_loop", "-1", "-i", music.name]
        filters.append(f"[{audio_idx}:a][{music_idx}:a]amix=inputs=2:duration=first:dropout_transition=0[mix]")
        audio_map = "[mix]"
    else:
        audio_map = f"{audio_idx}:a"
    filters.append(
        f"[bg]subtitles=subs.srt:force_style='Fontname=Arial,FontSize=20,"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=60'[vout]"
    )
    workdir = slides[0].parent
    out_rel = os.path.relpath(output, workdir)
    cmd = [ffmpeg, "-y", *inputs, "-filter_complex", ";".join(filters),
           "-map", "[vout]", "-map", audio_map, "-t", f"{duration:.3f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_rel]
    proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 失败: {proc.stderr[-1500:]}")


def build_caption(title: str, script: str, url: str, platform: str) -> str:
    tags = "#industrialautomation #VFD #OEM #manufacturing #engineering"
    if "solar" in (title + script).lower():
        tags = "#solarpumping #MPPT #offgrid #waterpump #cleanenergy"
    elif "pc" in (title + script).lower() or "display" in (title + script).lower():
        tags = "#OEMmanufacturing #minipc #industrialpanelpc #EMS #hardware"
    cta = f"Get a specification and OEM proposal: {url}" if url else "Contact our engineering team for a tailored proposal."
    return f"{title}\n\n{script}\n\n{cta}\n\n{tags}\n\n[{platform}]"


def main() -> None:
    ap = argparse.ArgumentParser(description="产品图转视频+配音+字幕（零模型积分）")
    ap.add_argument("--images", nargs="+", required=True, help="产品图片路径")
    ap.add_argument("--script", required=True, help="旁白文案")
    ap.add_argument("--title", default="HEDY Product", help="视频标题")
    ap.add_argument("--url", default="", help="产品落地页 URL")
    ap.add_argument("--voice", default="en-US-GuyNeural", help="edge-tts 语音名")
    ap.add_argument("--rate", default="+0%", help="语速，如 +10%")
    ap.add_argument("--music", default="", help="可选背景音乐文件")
    ap.add_argument("--aspect", choices=["9:16", "16:9", "both"], default="both")
    ap.add_argument("--out-dir", default="output", help="输出目录")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    ffprobe = ffmpeg.replace("ffmpeg", "ffprobe")
    if not Path(ffprobe).exists():
        ffprobe = ffmpeg  # imageio-ffmpeg 仅打包 ffmpeg，用 -i 解析时长作为兜底

    work = out_dir / "work"
    work.mkdir(exist_ok=True)
    mp3 = work / "voice.mp3"
    srt = work / "subs.srt"
    asyncio.run(synthesize_tts(args.script, args.voice, args.rate, mp3, srt))
    duration = probe_duration(ffmpeg, mp3)
    print(f"TTS_OK duration={duration:.2f}s voice={args.voice} srt_lines={len(srt.read_text(encoding='utf-8').splitlines())}")

    music = Path(args.music) if args.music else None
    slides_src = [Path(p).resolve() for p in args.images]
    produced = []
    aspects = [("9:16", 720, 1280), ("16:9", 1280, 720)]
    for label, w, h in aspects:
        if args.aspect != "both" and args.aspect != label:
            continue
        slides = prepare_images(slides_src, work, w, h)
        out = out_dir / f"{re.sub(r'[^a-zA-Z0-9_-]+', '_', args.title)[:40]}_{label.replace(':', 'x')}.mp4"
        render(ffmpeg, ffprobe, slides, mp3, srt, out, w, h, 24, music)
        produced.append({"aspect": label, "file": str(out), "size_mb": round(out.stat().st_size / 1048576, 2)})
        print(f"VIDEO_OK {label} -> {out} ({produced[-1]['size_mb']} MB)")

    (out_dir / "caption.txt").write_text(
        build_caption(args.title, args.script, args.url, "Facebook / LinkedIn / YouTube"), encoding="utf-8"
    )
    (out_dir / "video_manifest.json").write_text(
        json.dumps({"title": args.title, "duration_sec": round(duration, 2),
                    "voice": args.voice, "videos": produced}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
