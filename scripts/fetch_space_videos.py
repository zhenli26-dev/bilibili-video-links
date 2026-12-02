#!/usr/bin/env python3
"""Batch-extract all video links from a Bilibili user space.

Uses guest cookies (buvid3/buvid4) plus WBI request signing — no login
credentials required. Handles 412/403 anti-bot responses by refreshing the
guest session and retrying with exponential backoff.

Usage:
    python fetch_space_videos.py <space_url_or_mid> [options]

Examples:
    python fetch_space_videos.py https://space.bilibili.com/527691105
    python fetch_space_videos.py 527691105 --format csv --output videos.csv
"""

import argparse
import csv
import hashlib
import http.cookiejar
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
]


def extract_mid(value):
    """Extract numeric mid from a space URL, a short link, or a bare number."""
    value = value.strip()
    if value.isdigit():
        return value
    match = re.search(r"space\.bilibili\.com/(\d+)", value)
    if match:
        return match.group(1)
    match = re.search(r"(?:^|/)(\d{3,})(?:\?|/|$)", value)
    if match:
        return match.group(1)
    raise ValueError(f"Cannot extract mid from: {value}")


class BiliClient:
    def __init__(self, max_retries=4, verbose=True):
        self.max_retries = max_retries
        self.verbose = verbose
        self.cookiejar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookiejar)
        )
        self.img_key = None
        self.sub_key = None
        self._refresh_session()

    def _log(self, message):
        if self.verbose:
            print(message, file=sys.stderr)

    def _headers(self, referer="https://www.bilibili.com/"):
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Referer": referer,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }

    def _refresh_session(self):
        """Acquire fresh guest cookies and WBI signing keys."""
        self.cookiejar.clear()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookiejar)
        )
        try:
            self.opener.open(
                urllib.request.Request(
                    "https://www.bilibili.com/",
                    headers=self._headers(),
                ),
                timeout=20,
            )
        except urllib.error.HTTPError as exc:
            if exc.code not in (412, 403):
                raise

        if not any(cookie.name == "buvid3" for cookie in self.cookiejar):
            self.cookiejar.set(
                http.cookiejar.Cookie(
                    0, "buvid3", "infoc" + str(int(time.time() * 1000)),
                    None, False, ".bilibili.com", True, False,
                    "/", True, False, None, False, None, None, {},
                )
            )

        nav = self._get_json(
            "https://api.bilibili.com/x/web-interface/nav",
            referer="https://www.bilibili.com/",
        )
        wbi = (nav.get("data") or {}).get("wbi_img") or {}
        self.img_key = wbi["img_url"].rsplit("/", 1)[-1].split(".")[0]
        self.sub_key = wbi["sub_url"].rsplit("/", 1)[-1].split(".")[0]
        self._log("[session] guest cookies and WBI keys refreshed")

    def _get_json(self, url, referer="https://www.bilibili.com/"):
        request = urllib.request.Request(url, headers=self._headers(referer))
        with self.opener.open(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))

    def _sign_params(self, params):
        raw_key = self.img_key + self.sub_key
        mixin_key = "".join(raw_key[i] for i in MIXIN_KEY_ENC_TAB)[:32]
        clean = {
            key: "".join(ch for ch in str(value) if ch not in "!'()*")
            for key, value in params.items()
        }
        query = urllib.parse.urlencode(sorted(clean.items()))
        w_rid = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
        return f"{query}&w_rid={w_rid}"

    def fetch_page(self, mid, page, page_size=30):
        params = {
            "mid": mid,
            "ps": page_size,
            "pn": page,
            "order": "pubdate",
            "wts": int(time.time()),
        }
        url = "https://api.bilibili.com/x/space/wbi/arc/search?" + self._sign_params(params)
        data = self._get_json(url, referer=f"https://space.bilibili.com/{mid}")
        code = data.get("code")
        if code == 0:
            return data.get("data") or {}
        raise RuntimeError(f"API code {code}: {data.get('message')}")

    def fetch_all(self, mid, page_size=30, delay=2.0):
        videos = []
        page = 1
        total = None
        while True:
            data = None
            for attempt in range(1, self.max_retries + 1):
                try:
                    data = self.fetch_page(mid, page, page_size)
                    break
                except (urllib.error.HTTPError, RuntimeError) as exc:
                    self._log(f"[page {page}] attempt {attempt} failed: {exc}")
                    if attempt == self.max_retries:
                        raise
                    time.sleep(min(5 * attempt, 20) + random.uniform(0, 3))
                    self._refresh_session()

            page_info = data.get("page") or {}
            if total is None:
                total = page_info.get("count", 0)
                self._log(f"[space] mid={mid} total videos={total}")

            vlist = (data.get("list") or {}).get("vlist") or []
            for item in vlist:
                bvid = item.get("bvid", "")
                videos.append({
                    "bvid": bvid,
                    "aid": item.get("aid"),
                    "title": item.get("title", ""),
                    "url": f"https://www.bilibili.com/video/{bvid}" if bvid else "",
                    "published_at": time.strftime(
                        "%Y-%m-%d", time.localtime(item.get("created", 0))
                    ),
                    "duration": item.get("length", ""),
                    "description": item.get("description", ""),
                    "play_count": item.get("play"),
                    "is_union_video": bool(item.get("is_union_video")),
                })

            self._log(f"[page {page}] got {len(vlist)} videos, cumulative {len(videos)}/{total}")
            if not vlist or len(videos) >= total:
                break
            page += 1
            time.sleep(delay + random.uniform(0, 0.4))

        seen = set()
        unique = []
        for video in videos:
            if video["bvid"] not in seen:
                seen.add(video["bvid"])
                unique.append(video)
        return unique


def write_output(videos, output_path, output_format):
    if output_format == "json":
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(videos, handle, ensure_ascii=False, indent=2)
    elif output_format == "csv":
        fields = [
            "bvid", "aid", "title", "url", "published_at",
            "duration", "description", "play_count", "is_union_video",
        ]
        with open(output_path, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(videos)
    else:
        raise ValueError(f"Unsupported format: {output_format}")


def main():
    parser = argparse.ArgumentParser(
        description="Batch-extract all video links from a Bilibili user space."
    )
    parser.add_argument("space", help="Space URL or numeric mid")
    parser.add_argument("--format", choices=["json", "csv"], default="json")
    parser.add_argument("--output", help="Output file path")
    parser.add_argument("--page-size", type=int, default=30)
    parser.add_argument("--delay", type=float, default=2.0)
    parser.add_argument("--retries", type=int, default=5)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    mid = extract_mid(args.space)
    client = BiliClient(max_retries=args.retries, verbose=not args.quiet)
    videos = client.fetch_all(mid, args.page_size, args.delay)

    output_path = args.output or f"bilibili_videos_{mid}.{args.format}"
    directory = os.path.dirname(os.path.abspath(output_path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    write_output(videos, output_path, args.format)

    print(f"Wrote {len(videos)} videos to {os.path.abspath(output_path)}")
    for video in videos[:5]:
        print(f"  {video['bvid']}  {video['title']}")
    if len(videos) > 5:
        print(f"  ... and {len(videos) - 5} more")


if __name__ == "__main__":
    main()
