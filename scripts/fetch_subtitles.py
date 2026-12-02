#!/usr/bin/env python3
"""Batch-download Bilibili subtitles via Kedou (primary) or SnapAny (fallback).

Kedou is quota-free in testing; SnapAny supports an optional account token for
higher quotas. Both providers produce the same <bvid>.srt output and a shared
manifest.json, so ASR fallback can consume either one.

Usage:
    python fetch_subtitles.py <videos.json> --output <dir> [--provider auto|kedou|snapany]

Environment:
    SNAPANY_TOKEN   Optional session token from a logged-in SnapAny account.
    SNAPANY_LOCALE  Locale string, defaults to zh.
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HMAC_SECRET = b"a5wU-SVyy5gXIyMbPQIfIz7UP7rCBp76U8Z8i-FtDMU"
API_BASE = "https://api.snapany.com"
EXTRACT_PATH = "/v1/extract/subtitles"
NODE_CLIENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kedou_client.mjs")


# --------------------------------------------------------------------------
# SnapAny provider
# --------------------------------------------------------------------------

def build_headers(url, locale, token=None, timezone="Asia/Shanghai"):
    timestamp = str(int(time.time() * 1000))
    signature = hmac.new(
        HMAC_SECRET, (url + locale + timestamp).encode(), hashlib.sha256
    ).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept-Language": locale,
        "G-Timestamp": timestamp,
        "G-Footer": signature,
        "G-Api-Version": "2",
        "G-Timezone": timezone,
    }
    if token:
        headers["Cookie"] = f"token={token}"
    return headers


def extract_snapany(url, locale, token=None, timeout=60):
    headers = build_headers(url, locale, token)
    body = json.dumps({"url": url}).encode("utf-8")
    request = urllib.request.Request(
        API_BASE + EXTRACT_PATH, data=body, method="POST", headers=headers
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


# --------------------------------------------------------------------------
# Kedou provider
# --------------------------------------------------------------------------

TIMECODE_RE = re.compile(r"\b(\d{1,3}):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\b")


def normalize_srt(text):
    """Convert kedou's loose timecodes (0:0:22,94) to standard SRT (#,##)."""

    def repl(match):
        hours, minutes, seconds, millis = match.groups()
        return f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d},{millis.ljust(3, '0')[:3]}"

    return TIMECODE_RE.sub(repl, text.strip())


def extract_kedou(url, timeout=300):
    """Return (srt_text_or_None, metadata). Uses the Node crypto client."""
    result = subprocess.run(
        ["node", NODE_CLIENT, url],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or "kedou client failed").strip()[:300])
    data = json.loads(result.stdout)
    if data.get("code") != 200:
        raise RuntimeError(f"kedou code {data.get('code')}: {data.get('message')}")
    info = data.get("data") or {}
    subtitles = info.get("subtitleItemVoList") or []
    if not subtitles:
        return None, {}

    # Prefer a Chinese track; otherwise take the first one.
    subtitle = next(
        (
            item for item in subtitles
            if any(
                token in (item.get("lang") or "") + (item.get("langDesc") or "")
                for token in ("中文", "Chinese", "zh", "ZH")
            )
        ),
        subtitles[0],
    )
    content = subtitle.get("content") or ""
    source_url = subtitle.get("srcUrl") or ""
    if not content and source_url.startswith("//"):
        source_url = "https:" + source_url
    if not content and source_url:
        content = download_text(source_url)
    if not content:
        return None, {}

    return normalize_srt(content), {
        "language": subtitle.get("lang") or subtitle.get("langDesc"),
        "auto_generated": "自动" in (subtitle.get("langDesc") or ""),
    }


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------

def parse_srt_time(seconds):
    if seconds is None:
        return "00:00:00,000"
    seconds = float(seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def build_srt(subtitle):
    body = subtitle.get("body") or []
    lines = []
    for index, item in enumerate(body, start=1):
        start = item.get("from") or item.get("start") or 0
        end = item.get("to") or item.get("end") or start
        content = item.get("content") or item.get("text") or ""
        lines.extend([
            str(index),
            f"{parse_srt_time(start)} --> {parse_srt_time(end)}",
            content,
            "",
        ])
    return "\n".join(lines)


def download_text(url, timeout=60):
    with urllib.request.urlopen(
        urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0"}
        ),
        timeout=timeout,
    ) as response:
        return response.read().decode("utf-8", errors="replace")


def extract_snapany_srt(url, locale, token):
    """Return (srt_text_or_None, metadata) for SnapAny."""
    data = extract_snapany(url, locale, token)
    subtitles = data.get("subtitles") or (data.get("data") or {}).get("subtitles") or []
    if not subtitles:
        return None, {}
    subtitle = subtitles[0]
    subtitle_url = subtitle.get("subtitle_url") or ""
    urls = subtitle.get("urls") or []
    if not subtitle_url and urls:
        subtitle_url = urls[0].get("url", "")
    if subtitle_url.startswith("//"):
        subtitle_url = "https:" + subtitle_url
    if subtitle_url:
        content = download_text(subtitle_url)
        try:
            srt = build_srt(json.loads(content))
        except json.JSONDecodeError:
            srt = content
    else:
        srt = build_srt(subtitle)
    return srt, {
        "language": subtitle.get("language_tag") or subtitle.get("lan"),
        "auto_generated": "auto" in (subtitle.get("language_name") or "").lower(),
    }


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Batch-download Bilibili subtitles (Kedou / SnapAny)."
    )
    parser.add_argument("videos", help="Video list JSON from fetch_space_videos.py")
    parser.add_argument("--output", required=True, help="Output directory for SRT files")
    parser.add_argument("--provider", choices=["auto", "kedou", "snapany"], default="auto",
                        help="auto: kedou first, snapany fallback (default)")
    parser.add_argument("--locale", default=os.environ.get("SNAPANY_LOCALE", "zh"))
    parser.add_argument("--token", default=os.environ.get("SNAPANY_TOKEN"))
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds between requests")
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--limit", type=int, help="Only process first N videos (for testing)")
    args = parser.parse_args()

    videos = json.load(open(args.videos, encoding="utf-8"))
    if args.limit:
        videos = videos[: args.limit]
    os.makedirs(args.output, exist_ok=True)

    manifest_path = os.path.join(args.output, "manifest.json")
    manifest = {}
    if os.path.exists(manifest_path):
        manifest = json.load(open(manifest_path, encoding="utf-8"))

    providers = ["kedou", "snapany"] if args.provider == "auto" else [args.provider]

    for index, video in enumerate(videos, start=1):
        bvid = video["bvid"]
        srt_path = os.path.join(args.output, f"{bvid}.srt")
        if os.path.exists(srt_path) and manifest.get(bvid, {}).get("status") == "ok":
            print(f"[{index}/{len(videos)}] {bvid} skipped (exists)")
            continue

        print(f"[{index}/{len(videos)}] {bvid} {video['title'][:30]}")
        success = False
        for provider in providers:
            for attempt in range(1, args.retries + 1):
                try:
                    if provider == "kedou":
                        srt, meta = extract_kedou(video["url"])
                    else:
                        srt, meta = extract_snapany_srt(video["url"], args.locale, args.token)
                    if not srt:
                        manifest[bvid] = {
                            "status": "no_subtitle",
                            "title": video["title"],
                            "url": video["url"],
                            "provider": provider,
                        }
                        print(f"  {provider}: no subtitles available")
                        success = True
                        break
                    with open(srt_path, "w", encoding="utf-8") as handle:
                        handle.write(srt)
                    manifest[bvid] = {
                        "status": "ok",
                        "title": video["title"],
                        "url": video["url"],
                        "provider": provider,
                        "language": meta.get("language"),
                        "auto_generated": meta.get("auto_generated", False),
                        "chars": len(srt),
                    }
                    print(f"  {provider}: saved {len(srt)} chars")
                    success = True
                    break
                except Exception as exc:
                    message = str(exc)
                    print(f"  {provider} attempt {attempt}: {message[:160]}")
                    if "free_limit_exceeded" in message:
                        time.sleep(30 * attempt)
                    else:
                        time.sleep(args.delay * attempt)
            if success:
                break

        if not success:
            manifest[bvid] = {
                "status": "failed",
                "title": video["title"],
                "url": video["url"],
            }
        json.dump(manifest, open(manifest_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        time.sleep(args.delay)

    ok = sum(1 for value in manifest.values() if value.get("status") == "ok")
    no_sub = sum(1 for value in manifest.values() if value.get("status") == "no_subtitle")
    failed = sum(1 for value in manifest.values() if value.get("status") == "failed")
    print(f"\nDone: {ok} subtitles downloaded, {no_sub} without subtitles, {failed} failed")


if __name__ == "__main__":
    main()
