# Kedou 字幕接口技术说明

## 入口

- 页面：`https://www.kedou.life/caption/subtitle/bilibili`
- API base：`https://www.kedou.life/api/`（页面 `__NUXT__.config.public.baseUrl`）
- 提取接口：`POST /api/video/subtitleExtract`
- 密钥接口：`GET /api/auth/keys` → `{code:200, data:{k1, k2}}`
  - `k1`：RSA 2048 公钥（base64 DER SubjectPublicKeyInfo）
  - `k2`：用服务端私钥加密的 AES 密钥（base64）

## 请求体加密流程

前端 store 的 `extractSubtitle` 调用 `POST /video/subtitleExtract`，body 为 `{"url": "<视频链接>"}`，经两层加密：

1. `decryptByPublicKey(k2)`：用 k1 做 **RSA 公钥解密**（`c^e mod n`），得到 16 字节 AES key，实测形如 `zhesen#790321@09`。
2. `aesEncryptString(JSON.stringify(body), aesKey, IV)`：AES-128-CBC + PKCS#7，输出 base64。
   - IV：`base64decode("a2Vkb3VAODk4OSE2MzIzMw==")` → `kedou@8989!63233`
3. `encryptLongByPublicKey(aesBase64, k1)`：JSEncrypt 风格 RSA 公钥加密，输出 base64 字符串作为最终 HTTP body。

**关键坑**：JSEncrypt 的 PKCS#1 v1.5 填充实现与 `node:crypto` 的 `RSA_PKCS1_PADDING` / pycryptodome `PKCS1_v1_5` 不完全等价，直接使用标准库会得到 `code:530 数据处理异常`。必须按其 `de()` 函数复刻：`0x00 0x02 <非零随机字节> 0x00 < UTF-8 消息 >`，从数组末端填充。`scripts/kedou_client.mjs` 已实现，验证通过。

请求头需包含 `KdSystem: Kedou`、`Content-Type: application/json`。返回 `code:530` 时重新获取密钥并重试（客户端自身逻辑）。

## 响应结构

成功：

```json
{
  "code": 200,
  "data": {
    "vid": "BV1ovWi6tEzd",
    "host": "bilibili_zm",
    "title": "视频标题.srt",
    "status": "解析完成",
    "subtitleItemVoList": [
      {
        "lang": "中文",
        "langDesc": "中文",
        "content": "1\n0:0:22,94 --> 0:0:26,96\n字幕文本...",
        "srcUrl": "",
        "isTranslatable": true
      }
    ]
  }
}
```

- `subtitleItemVoList` 可能含多语种轨（中文/英语/日语等），脚本优先选择 `lang` 含「中文 / Chinese / zh」的条目。
- `content` 为 SRT 文本，但时间码格式松散（如 `0:0:22,94`），`fetch_subtitles.py` 的 `normalize_srt()` 会转为 `00:00:22,940`。
- 无字幕时 `subtitleItemVoList` 为空或 `status` 为「解析失败」。

## 额度与稳定性

- 实测：同一 IP 连续 4 次请求（含重复视频）均返回 `code:200`，无限额提示；远优于 SnapAny 匿名额度（1 次即 `free_limit_exceeded`）。
- 依赖 Node.js（客户端脚本仅用内置 `node:crypto` / `fetch`），无需 npm 包。
- 若站点更换加密方式，`kedou_client.mjs` 会报错退出，批量脚本 `auto` 模式会自动回退到 SnapAny。
