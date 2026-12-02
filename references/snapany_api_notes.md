# SnapAny 字幕接口技术说明

## 接口

- 端点：`POST https://api.snapany.com/v1/extract/subtitles`
- 请求体：`{"url": "https://www.bilibili.com/video/<bvid>"}`
- 注意：路径无 `/api` 前缀，`/api/v1/...` 返回 404。

## 鉴权算法

请求头：

| Header | 值 |
|--------|-----|
| `Accept-Language` | `zh`（或对应 locale） |
| `G-Timestamp` | 当前毫秒级 Unix 时间戳字符串 |
| `G-Footer` | HMAC-SHA256 签名（十六进制） |
| `G-Api-Version` | `2` |
| `G-Timezone` | `Asia/Shanghai` |

签名计算：

```
signature = HMAC-SHA256(
    key = "a5wU-SVyy5gXIyMbPQIfIz7UP7rCBp76U8Z8i-FtDMU",
    message = url + locale + timestamp
)
```

该密钥硬编码于 SnapAny 前端 JS chunk（`5727-*.js` 模块 3915）。若失效需重新从前端提取。

登录用户可附加 `Cookie: token=<session_token>` 头提升额度。

## 响应结构

成功时响应为扁平结构（**非** `data.subtitles`）：顶层含 `id`、`title`、`text`、`duration`、`subtitles`、`site` 等字段。`subtitles` 为字幕轨数组，每条含 `language_tag`、`language_name`、`urls`（数组，元素含 `url` 与 `format`）。`urls[0].url` 指向 B 站 AI 字幕 JSON（结构：`body` 数组，每项含 `from`、`to`、`content`），脚本转换为 SRT。

注意：字幕 URL 带 `auth_key` 时效参数，需下载后尽快使用；脚本每次提取后即刻下载。

## 额度限制

- 匿名额度极低：实测成功下载 1 个视频后，后续请求返回 HTTP 401 `{"code":"free_limit_exceeded","message":"操作太频繁，请休息一下稍后再来哦"}`。
- 等待 1–3 分钟未恢复，疑似按 IP/小时计费的匿名配额。
- 批量下载前需注册 SnapAny 账号并提供 token，或改用 ASR 兜底链路。

## 前端逆向来源

接口路径与鉴权从 SnapAny 页面加载的 49 个 Next.js chunk 中提取：
- `module 3915`（`5727-*.js`）：`VD` 函数实现 HMAC 签名与请求头构造。
- `module 70138`（`8620-*.js`）：请求头常量 `G-Api-Version` / `G-Timestamp` / `G-Footer` / `Accept-Language`。
- `module 86915`（`9920-*.js`）：API base URL `https://api.snapany.com` 与 hono 客户端。
- `module 22807`：字幕提取调用 `v1.extract.subtitles.$post({json:{url}})`。
