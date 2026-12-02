#!/usr/bin/env python3
"""Download videos and transcribe audio via local ASR as subtitle fallback.

For videos without subtitles: downloads the video with yt-dlp, then calls the
local-asr skill to produce a transcript. Supports resume via manifest.

Usage:
    python fetch_audio_transcripts.py <videos.json> --output <dir> --limit 1

Note: local-asr requires Windows + Intel AIPC hardware. The ASR step is
invoked through its run.sh / run.ps1 entry point.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

LOCAL_ASR_DIR = os.path.join(
    os.path.expanduser("~"), ".workbuddy", "skills", "local-asr"
)


def run_faster_whisper(media_path, output_path, language="zh", model_size="small"):
    """CPU-based fallback when local-asr AIPC hardware is unavailable."""
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, info = model.transcribe(media_path, language=language, beam_size=5)
    lines = []
    for index, segment in enumerate(segments, start=1):
        start = int(segment.start)
        end = int(segment.end)
        lines.append(
            f"{index}\n00:{start // 60:02d}:{start % 60:02d},000 --> "
            f"00:{end // 60:02d}:{end % 60:02d},000\n{segment.text.strip()}\n"
        )
    with open(output_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    return output_path


def download_audio(url, output_dir):
    """Download audio only — ASR needs no video stream."""
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bestaudio/best",
        "-o", os.path.join(output_dir, "%(id)s.%(ext)s"),
        "--no-playlist",
        url,
    ]
    subprocess.run(cmd, check=True)


def run_asr(video_path, language="zh"):
    script = os.path.join(LOCAL_ASR_DIR, "scripts", "run.sh")
    if os.path.exists(script):
        cmd = ["bash", script, video_path, language]
    else:
        script = os.path.join(LOCAL_ASR_DIR, "scripts", "run.ps1")
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", script, video_path, language]
    subprocess.run(cmd, check=True)


def find_transcript(output_dir, bvid):
    for root, _, files in os.walk(output_dir):
        for name in files:
            if name.lower().endswith((".txt", ".srt", ".json")) and bvid.lower() in name.lower():
                return os.path.join(root, name)
    return None


def main():
    parser = argparse.ArgumentParser(
        description="Download videos and transcribe via local ASR."
    )
    parser.add_argument("videos", help="Video list JSON from fetch_space_videos.py")
    parser.add_argument("--output", required=True, help="Output directory")
    parser.add_argument("--manifest", help="Subtitle manifest to select videos without subtitles")
    parser.add_argument("--language", default="zh")
    parser.add_argument("--model-size", default="small", help="faster-whisper model size")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--keep-video", action="store_true")
    args = parser.parse_args()

    videos = json.load(open(args.videos, encoding="utf-8"))
    if args.manifest and os.path.exists(args.manifest):
        manifest = json.load(open(args.manifest, encoding="utf-8"))
        videos = [v for v in videos if manifest.get(v["bvid"], {}).get("status") != "ok"]

    os.makedirs(args.output, exist_ok=True)
    state_path = os.path.join(args.output, "transcripts.json")
    state = json.load(open(state_path, encoding="utf-8")) if os.path.exists(state_path) else {}

    if args.limit:
        videos = videos[: args.limit]

    for index, video in enumerate(videos, start=1):
        bvid = video["bvid"]
        if state.get(bvid, {}).get("status") == "ok":
            print(f"[{index}/{len(videos)}] {bvid} skipped (exists)")
            continue
        print(f"[{index}/{len(videos)}] {bvid} {video['title'][:30]}")
        try:
            download_audio(video["url"], args.output)
            media_path = None
            for name in os.listdir(args.output):
                if name.startswith(bvid) and name.lower().endswith(
                    (".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".wav", ".flac", ".aac", ".ogg")
                ):
                    media_path = os.path.join(args.output, name)
                    break
            if not media_path:
                raise RuntimeError("downloaded audio not found")
            try:
                run_asr(media_path, args.language)
                transcript = find_transcript(args.output, bvid)
                if not transcript:
                    raise RuntimeError("local-asr produced no output")
            except (subprocess.CalledProcessError, RuntimeError) as asr_error:
                print(f"  local-asr unavailable ({asr_error}); falling back to faster-whisper")
                transcript = os.path.join(args.output, f"{bvid}.srt")
                run_faster_whisper(media_path, transcript, args.language, args.model_size)
            state[bvid] = {
                "status": "ok" if transcript else "asr_output_unknown",
                "title": video["title"],
                "url": video["url"],
                "transcript": transcript,
            }
            if not args.keep_video:
                os.remove(media_path)
        except Exception as exc:
            state[bvid] = {
                "status": "failed",
                "title": video["title"],
                "url": video["url"],
                "error": str(exc),
            }
        json.dump(state, open(state_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)

    ok = sum(1 for v in state.values() if v.get("status") == "ok")
    print(f"\nDone: {ok} transcripts produced, {len(state) - ok} pending/failed")


if __name__ == "__main__":
    main()
