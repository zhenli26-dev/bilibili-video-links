# bilibili-video-links

一个 [WorkBuddy](https://www.workbuddy.cn/) Skill：批量抓取哔哩哔哩 UP 主空间的全部视频链接，批量下载字幕（SRT），并为无字幕视频提供本地 ASR 转写兜底。

抓链接无需 B 站登录 Cookie——通过游客标识 `buvid3` 与自研 WBI 签名访问接口，内置频率风控退避重试。字幕走 Kedou（默认，实测无匿名额度限制）与 SnapAny（备用）双链路。

> **免责声明**：本项目仅用于个人学习与研究，请遵守哔哩哔哩及第三方解析站的服务条款，不要用于商业用途或大规模抓取。项目中包含的第三方接口签名常量来自其公开前端资源，如服务方变更策略导致不可用，请停止使用。

---

## 功能

| 脚本 | 能力 |
|---|---|
| `fetch_space_videos.py` | 输入 UP 主空间链接或 mid，导出全量投稿视频清单（JSON / CSV） |
| `fetch_single_video.py` | 输入单个 BV 链接 / BV 号 / b23.tv 短链，生成单条清单 |
| `fetch_subtitles.py` | 批量下载 SRT：Kedou 优先、SnapAny 备用，支持断点续传 |
| `kedou_client.mjs` | Kedou 字幕接口客户端（Node 内置模块，处理 AES + JSEncrypt 风格 RSA 加密） |
| `fetch_audio_transcripts.py` | 无字幕兜底：下载音频 → 本地 ASR 转写 → 输出 SRT |

---

## 安装

### 作为 WorkBuddy Skill 使用

1. 下载本仓库 ZIP（页面右侧 **Code → Download ZIP**），或 `git clone`：

   ```bash
   git clone https://github.com/zhenli26-dev/bilibili-video-links.git
   ```

2. 将仓库中的 `bilibili-video-links` 目录复制到 WorkBuddy Skill 目录：

   - Windows：`C:\Users\<用户名>\.workbuddy\skills\bilibili-video-links\`
   - macOS / Linux：`~/.workbuddy/skills/bilibili-video-links/`

3. 重启 WorkBuddy，在对话中直接描述需求即可自动触发（例如"帮我拿到这个 UP 主的全部视频链接"）。

> Skill 设计有**强制前置提问**：任何抓取/下载前都会先确认目标类型（单个视频 / 系列视频）、具体链接、产物形式与输出位置，确认后才执行。

### 作为独立命令行工具使用

抓链接脚本仅依赖 Python 3 标准库，开箱即用。字幕与 ASR 链路的额外依赖：

```bash
python -m pip install yt-dlp imageio-ffmpeg faster-whisper
python -m pip install "av==13.1.0"   # 修复 faster-whisper 与新版 av 的兼容问题
```

- `kedou_client.mjs` 需要 Node.js 18+（仅用内置模块，无需 `npm install`）。
- SnapAny 备用链路为纯 Python 标准库实现，无需额外依赖。
- `local-asr` 为可选链路，需要 Intel AIPC 硬件；不支持时脚本自动降级到 CPU 版 `faster-whisper`（`small` 模型，中文质量已验证）。

---

## 快速开始

### 1. 抓单个视频

```bash
python scripts/fetch_single_video.py "https://www.bilibili.com/video/BV1ovWi6tEzd" --output videos.json
```

也支持 BV 号、`b23.tv` 短链。

### 2. 抓 UP 主全部视频

```bash
python scripts/fetch_space_videos.py "https://space.bilibili.com/527691105" --format json --output videos.json
```

输出字段：`bvid`、`aid`、`title`、`url`、`published_at`、`duration`、`description`、`play_count`、`is_union_video`。

常用参数：`--page-size`（默认 30）、`--delay`（翻页间隔，默认 2 秒）、`--retries`（默认 5）、`--csv` / `--format csv`、`--quiet`。

### 3. 批量下载字幕

```bash
python scripts/fetch_subtitles.py videos.json --output subtitles/ --provider auto
```

- `--provider`：`auto`（默认，Kedou 失败自动切 SnapAny）、`kedou`、`snapany`
- 输出每个视频一个 `<bvid>.srt`，以及 `manifest.json`（状态：`ok` / `no_subtitle` / `failed`）
- 已成功的文件自动跳过，可断点续传
- SnapAny 匿名额度低，可设置环境变量 `SNAPANY_TOKEN` 提升额度

### 4. 无字幕视频转写

```bash
python scripts/fetch_audio_transcripts.py videos.json --output transcripts/ --manifest subtitles/manifest.json
```

`--manifest` 会自动筛选字幕下载失败或无字幕的视频。可选 `--limit N` 分批、`--model-size small|tiny|medium`、`--keep-video` 保留音频。

流程：yt-dlp 仅下载音频流（m4a，约 10MB/小时）→ 转写 → 输出 SRT → 清理音频。

---

## 技术细节

- **B 站 WBI 签名**：`nav` 接口取 `img_key`/`sub_key` → 固定重排表混合 → 参数过滤排序 + `wts` → MD5 生成 `w_rid`。游客态需先访问首页获取 `buvid3`；纯匿名请求会被 412 拦截。
- **频率风控**：412 / -352 与请求参数无关，是频率型拦截。脚本内置清空 Cookie jar 重建会话、5–20 秒递增退避、页间延迟。
- **Kedou 字幕**：`/api/video/subtitleExtract` 的 POST body 经 AES-128-CBC + JSEncrypt 风格 RSA 加密。标准库 `RSA_PKCS1_PADDING` 与 JSEncrypt 的 `de()` 填充不等价，直接返回 `code:530`；客户端复刻了其填充逻辑。
- **字幕时间码**：Kedou 返回松散格式 `0:0:22,94`，脚本规范化为标准 SRT `00:00:22,940`。
- **ASR 引擎**：优先 `local-asr` Skill，硬件不支持时降级 `faster-whisper`（CPU int8）。模型从 `hf-mirror.com` 镜像下载，脚本已自动设置 `HF_ENDPOINT`。

详细排障见 `references/`：

- `bili_api_notes.md` — WBI 签名算法与风控应对
- `kedou_api_notes.md` — Kedou 接口、加密流程与字幕轨结构
- `snapany_api_notes.md` — SnapAny 接口路径、HMAC 鉴权与额度限制
- `asr_notes.md` — ASR 引擎选型、依赖安装与转写参数

---

## 目录结构

```
bilibili-video-links/
├── SKILL.md                        # WorkBuddy Skill 定义与强制询问规范
├── README.md                       # 本文件
├── LICENSE                         # MIT
├── scripts/
│   ├── fetch_space_videos.py       # 批量抓链接
│   ├── fetch_single_video.py       # 单视频抓链接
│   ├── fetch_subtitles.py          # 批量字幕下载（双链路）
│   ├── kedou_client.mjs            # Kedou 加密客户端
│   └── fetch_audio_transcripts.py  # ASR 兜底
└── references/
    ├── bili_api_notes.md
    ├── kedou_api_notes.md
    ├── snapany_api_notes.md
    └── asr_notes.md
```

---

## License

[MIT](LICENSE) © 2026 zhenli26-dev
