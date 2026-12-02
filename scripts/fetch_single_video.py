#!/usr/bin/env python3
"""Fetch one Bilibili video as a one-item video list (same schema as fetch_space_videos.py).

Usage:
    python fetch_single_video.py "<video_url_or_bvid>" --output <videos.json>

Accepts a full bilibili video URL, a bare BV id, or a b23.tv short link.
"""

import argparse
import datetime
import json
import re
import sys
import time
import urllib.request

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from fetch_space_videos import BiliClient  # noqa: E402


def extract_bvid(value):
    value = value.strip()
    match = re.search(r"(BV[0-9A-Za-z]{10})", value)
    if match:
        return match.group(1)
    if "b23.tv" in value:
        with urllib.request.urlopen(
            urllib.request.Request(value, headers={"User-Agent": "Mozilla/5.0"}),
            timeout=20,
        ) as response:
            return extract_bvid(response.geturl())
    raise ValueError(f"Cannot extract BV id from: {value}")


def main():
    parser = argparse.ArgumentParser(description="Fetch a single Bilibili video entry.")
    parser.add_argument("video", help="Video URL, BV id, or b23.tv short link")
    parser.add_argument("--output", required=True, help="Output JSON path")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    bvid = extract_bvid(args.video)
    client = BiliClient(max_retries=5, verbose=not args.quiet)

    data = None
    for attempt in range(1, client.max_retries + 1):
        try:
            data = client._get_json(
                f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}",
                referer=f"https://www.bilibili.com/video/{bvid}",
            )
            if data.get("code") == 0:
                break
            raise RuntimeError(f"API code {data.get('code')}: {data.get('message')}")
        except Exception as exc:
            client._log(f"[attempt {attempt}] {exc}")
            time.sleep(6 * attempt)
            client._refresh_session()
    if not data or data.get("code") != 0:
        raise SystemExit("Failed to fetch video details")

    info = data["data"]
    published = datetime.datetime.fromtimestamp(info.get("pubdate", 0)).strftime("%Y-%m-%d")
    duration_seconds = info.get("duration") or 0
    entry = {
        "bvid": info.get("bvid", bvid),
        "aid": info.get("aid"),
        "title": info.get("title", ""),
        "url": f"https://www.bilibili.com/video/{info.get('bvid', bvid)}",
        "published_at": published,
        "duration": f"{duration_seconds // 60:02d}:{duration_seconds % 60:02d}",
        "description": info.get("desc", ""),
        "play_count": (info.get("stat") or {}).get("view", 0),
        "is_union_video": bool(info.get("ugc_season")),
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump([entry], handle, ensure_ascii=False, indent=2)
    print(f"Saved 1 video: {entry['bvid']} | {entry['title']}")


if __name__ == "__main__":
    main()
