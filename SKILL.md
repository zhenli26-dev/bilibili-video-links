---
name: bilibili-video-links
description: 批量抓取哔哩哔哩指定UP主空间的全部视频链接与元数据，并可批量下载字幕（Kedou 主链路、SnapAny 备用）或用本地 ASR 转写无字幕视频。当用户需要提供某B站博主的全部视频地址、导出视频清单、下载视频字幕/SRT、把B站视频转成文字稿，或作为知识蒸馏流水线的前置步骤时，使用本技能。抓链接无需登录Cookie，通过游客标识与WBI签名访问B站接口。使用前必须先询问用户目标是单个视频还是系列视频，确认后再执行。
agent_created: true
---

# Bilibili Video Links

## Overview

批量提取 B 站 UP 主空间（含指定 mid）下的全部投稿视频，输出包含 BV 号、完整视频 URL、标题、发布日期、时长、播放量等字段的结构化清单。采用游客 Cookie（`buvid3`）配合 WBI 请求签名，无需账号登录；针对 412 / -352 风控内置会话刷新与退避重试。

## 何时使用

- 用户给出形如 `https://space.bilibili.com/527691105` 的空间链接，要求拿到该 UP 主的全部视频地址
- 用户给出 mid（纯数字），要求导出视频清单
- 作为字幕下载、语音转写、知识蒸馏等后续流程的前置步骤

## 强制前置：先询问用户（Step 0，不得跳过）

**在任何抓取、下载、转写动作之前，必须先向用户提问并等待明确答复。** 禁止根据上下文猜测目标后直接开始工作。使用 `AskUserQuestion`（或等价的清晰提问）确认以下事项：

1. **目标类型**：是**单个视频**，还是**一系列视频**（某 UP 主全部投稿 / 指定合集 / 用户给出的清单）？
2. **具体目标**：单个视频请提供视频链接或 BV 号；系列请提供空间链接、mid 或合集链接。
3. **需要的产物**：只要视频链接清单？要字幕 SRT？要转录文本？还是进一步做知识蒸馏？
4. **输出位置**：是否使用默认工作区 `bilibili_knowledge/`？如需其他位置请指定。

若用户已在当前对话中明确回答过上述问题，可直接引用其答复并在回复中复述确认，无需重复提问；但**严禁**在用户未回答前运行任何 `scripts/` 下的脚本。用户答复含糊（如"那些视频"）时必须追问。

## 使用流程（Step 0 完成后执行）

1. 按 Step 0 的答复选择入口：
   - **单个视频**（BV 链接 / BV 号 / b23.tv 短链）：

     ```bash
     python scripts/fetch_single_video.py "<video_url_or_bvid>" --output "<videos.json>"
     ```

   - **一系列视频**（UP 主空间 / mid）：若链接带查询参数（如 `?spm_id_from=...`），脚本会自动解析出 mid。

     ```bash
     python scripts/fetch_space_videos.py "<space_url_or_mid>" --format json --output "<videos.json>"
     ```

2. 两条入口输出相同结构的 JSON 清单，后续字幕/转写脚本完全一致。

3. 参数说明：
   - `--format`：`json`（默认）或 `csv`。CSV 使用 `utf-8-sig` 编码，Excel 可直接打开。
   - `--output`：输出文件路径。省略时生成 `bilibili_videos_<mid>.<format>`。
   - `--page-size`：每页条数，默认 30（接口上限）。
   - `--delay`：翻页间隔秒数，默认 2.0。遇到风控时增大该值。
   - `--retries`：单页最大重试次数，默认 5。
   - `--quiet`：关闭进度日志。

4. 读取输出文件，向用户汇总视频总数并列出部分代表性条目。默认输出到当前工作目录，若用户指定路径则遵照执行。

## 输出字段

| 字段 | 说明 |
|------|------|
| `bvid` | BV 号，视频唯一标识 |
| `aid` | 数字 av 号 |
| `title` | 视频标题 |
| `url` | 完整视频地址 `https://www.bilibili.com/video/<bvid>` |
| `published_at` | 发布日期 `YYYY-MM-DD` |
| `duration` | 时长 `MM:SS` |
| `description` | 视频简介 |
| `play_count` | 播放量 |
| `is_union_video` | 是否合集视频 |

## 字幕下载（Kedou 主链路 + SnapAny 备用）

B 站字幕接口需登录 Cookie 才能看到字幕列表，游客态返回空。本技能使用第三方解析站下载字幕，无需 B 站登录：

- **Kedou（默认主链路）**：`https://www.kedou.life/caption/subtitle/bilibili`，实测连续多次请求无限额，优先中文轨，可返回多语种字幕。其 POST 请求体经 AES + JSEncrypt 风格 RSA 加密，由自包含的 `scripts/kedou_client.mjs`（仅依赖 Node 内置模块）处理。
- **SnapAny（备用）**：`--provider snapany` 时启用，或 `auto` 模式下 Kedou 失败时自动切换。匿名额度低，可设置 `SNAPANY_TOKEN` 提升。

```bash
python scripts/fetch_subtitles.py "<videos.json>" --output "<subtitle_dir>" --provider auto
```

- `--provider`：`auto`（默认，Kedou 优先、失败切 SnapAny）、`kedou`、`snapany`。
- 输入是 `fetch_space_videos.py` 输出的 JSON 清单；**单个视频**也可手工构造 `[{"bvid":"...","url":"...","title":"..."}]`。
- 输出：每个视频一个 `<bvid>.srt`（Kedou 的松散时间码自动规范化为标准 SRT），以及 `manifest.json` 记录状态（`ok` / `no_subtitle` / `failed`）与实际使用的 `provider`。
- 支持断点续传：已成功的文件自动跳过。
- SnapAny 遇到 `free_limit_exceeded` 时自动退避等待（30s / 60s / 90s）。

## ASR 兜底（无字幕视频）

对没有字幕的视频，走音频转写链路：

```bash
python scripts/fetch_audio_transcripts.py "<videos.json>" --output "<transcript_dir>" --manifest "<subtitle_dir>/manifest.json"
```

- `--manifest` 参数自动筛选字幕下载失败或无字幕的视频，避免重复处理。
- 流程：yt-dlp 只下载音频流（m4a，约 10MB/小时）→ 转写 → 输出 SRT → 删除音频文件（可用 `--keep-video` 保留）。
- 转写引擎自动选择：先尝试 `local-asr` Skill；若硬件不支持（实测本机 Core Ultra 7 155H 未通过 AIPC 检测），自动降级到 `faster-whisper`（CPU int8，`small` 模型，可用 `--model-size` 调整）。
- 依赖：`yt-dlp`、`faster-whisper`、`imageio-ffmpeg`、`av==13.1.0`（均已安装）。faster-whisper 模型从 `hf-mirror.com` 镜像下载，脚本已自动设置 `HF_ENDPOINT`。
- 输出 `transcripts.json` 记录每个视频的转写状态与文本文件路径。
- 注意：CPU 转写较慢，25 分钟音频在 `small` 模型下约需数分钟；批量处理建议保持 `--limit` 分批执行。

## 注意事项

- **频率控制**：B 站接口存在频率型风控，短时间连续请求会触发 412 或 -352。脚本已内置退避重试，批量抓取多个空间时应串行、空间之间等待 10 秒以上。
- **投稿范围**：仅抓取空间「投稿」列表，不含收藏夹与稍后再看。
- **字幕源选择**：Kedou 实测无额度限制，作为默认；SnapAny 匿名额度低，仅作备用。若 Kedou 页面结构或加密方式变更，脚本会报错，此时可显式指定 `--provider snapany` 并按 `references/snapany_api_notes.md` 排查。
- **ASR 硬件**：`local-asr` 要求 Intel AIPC 硬件，本机实测不支持；脚本自动降级到 CPU 版 faster-whisper，无需云端服务。
- **数据时效**：视频列表随时间变化，重新抓取即可获得最新清单。

## Resources

### scripts/
- `fetch_space_videos.py`：批量抓取视频链接（Python 标准库）。
- `fetch_single_video.py`：按单个视频链接 / BV 号生成单条清单。
- `fetch_subtitles.py`：批量下载 SRT，Kedou 优先 / SnapAny 备用，支持断点续传。
- `kedou_client.mjs`：Kedou 字幕接口客户端（Node 内置模块，处理 AES + JSEncrypt 加密）。
- `fetch_audio_transcripts.py`：下载音频并调用本地 ASR 转写（无字幕兜底）。

### references/
- `bili_api_notes.md`：B 站 WBI 签名算法与风控应对的技术说明。
- `kedou_api_notes.md`：Kedou 接口路径、加密流程与字幕轨结构说明。
- `snapany_api_notes.md`：SnapAny 接口路径、HMAC 鉴权算法与额度限制说明。
- `asr_notes.md`：ASR 引擎选型、依赖安装、模型镜像与转写参数说明。
