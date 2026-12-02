# 音频转写（ASR）技术说明

## 引擎选型

| 引擎 | 硬件要求 | 本机状态 | 说明 |
|------|----------|----------|------|
| `local-asr` Skill | Intel AIPC（NPU/特定驱动） | 不支持 | 本机 CPU 为 Core Ultra 7 155H，但 Skill 检测报 "requires an Intel AIPC platform" |
| `faster-whisper` | 通用 CPU/GPU | 可用 | CTranslate2 推理，int8 量化，`small` 模型，中文效果可用 |

脚本先尝试 `local-asr`，捕获失败后自动降级到 `faster-whisper`，无需人工干预。

## 依赖安装

```bash
python -m pip install --user yt-dlp imageio-ffmpeg faster-whisper "av==13.1.0"
```

`yt-dlp` 用于下载音频流，`imageio-ffmpeg` 提供 ffmpeg 二进制，`faster-whisper` 提供转写能力。

注意：`faster-whisper` 1.2.1 与 `av` 19.x 不兼容（`open() got an unexpected keyword argument 'metadata_errors'`），需固定 `av==13.1.0`。

## 模型下载

`faster-whisper` 默认从 HuggingFace 下载模型，国内网络常被代理拦截（502）。脚本自动设置：

```python
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
```

模型缓存位置：`~/.cache/huggingface/hub/`。首次下载 `tiny` 约 75MB，`small` 约 460MB。Windows 未启用开发者模式时会提示符号链接警告，不影响使用。

## 音频下载优化

ASR 只需音频流，无需视频。yt-dlp 使用 `-f bestaudio/best` 仅下载 m4a：

- 25 分钟视频音频约 12MB（65kbps），相比完整视频 100MB+，带宽与时间成本大幅降低。
- B 站匿名访问下 1080P 高码率格式不可下载，但音频流不受影响。
- 下载后按 BV 号命名，转写完成后默认删除音频文件（`--keep-video` 可保留）。

## 转写参数

- 模型：`small`（默认，`--model-size` 可改为 `tiny`/`base`/`medium`/`large-v3`）
- 设备：CPU，int8 量化
- 语言：默认中文（`--language` 可调整）
- 束搜索：`beam_size=5`
- 输出：SRT 格式，带时间戳

## 性能参考

CPU 转写速度约为音频时长的 0.3–0.5 倍（`small` 模型）：25 分钟音频约需 8–12 分钟。`tiny` 模型更快但准确率下降。批量处理建议用 `--limit` 分批执行。
