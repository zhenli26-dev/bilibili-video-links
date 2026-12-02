# B 站空间视频接口技术说明

## 接口与鉴权

空间投稿列表接口为 `https://api.bilibili.com/x/space/wbi/arc/search`。该接口要求 WBI 签名，且不接受纯匿名请求：无 Cookie 直接调用返回 412，签名错误或无签名返回 -403。

可行的最小鉴权组合是游客 Cookie `buvid3`，通过访问 `https://www.bilibili.com/` 由服务器下发，无需账号登录。配合正确 WBI 签名可正常返回数据。

## WBI 签名算法

1. 调用 `https://api.bilibili.com/x/web-interface/nav` 获取 `data.wbi_img.img_url` 与 `sub_url`，从 URL 末段提取不带扩展名的 `img_key` 与 `sub_key`。未登录时该接口返回 code -101，但 `wbi_img` 字段仍可用。
2. 拼接 `raw_key = img_key + sub_key`（32 位），按固定重排表 `MIXIN_KEY_ENC_TAB` 取字符，保留前 32 位得到 `mixin_key`。
3. 请求参数中加入 `wts`（当前 Unix 秒级时间戳）。
4. 对每个参数值过滤 `!'()*` 字符，按参数名排序后 URL 编码，拼接为查询串。
5. `w_rid = MD5(查询串 + mixin_key)`，追加到查询串末尾。

## 风控特征

- HTTP 412 与业务码 -352 均为频率型风控，与参数取值无关；相同参数在间隔足够时可成功。
- 应对策略：每次重试前清空 Cookie jar 并重新获取游客 Cookie 与 WBI 密钥，退避时间递增（5、10、15、20 秒并叠加随机抖动），翻页间隔不低于 2 秒。
- 抓取多个空间时应串行执行，空间之间额外等待 10 秒以上。

## 关键参数

| 参数 | 说明 |
|------|------|
| `mid` | UP 主数字 ID，从空间 URL 路径中提取 |
| `ps` | 每页条数，接口上限 30 |
| `pn` | 页码，从 1 开始 |
| `order` | 排序方式，`pubdate` 为按发布时间 |

响应中 `data.page.count` 为投稿总数，`data.list.vlist` 为视频数组；单条视频的 `bvid`、`aid`、`title`、`created`（Unix 时间戳）、`length`（时长）、`description`、`play` 为常用字段。

## 已知限制

- 仅覆盖空间公开投稿，不含收藏夹、合集详情页中的独立入口、稍后再看。
- `is_union_video` 标记视频是否属于合集，但合集结构与分组信息需调用其他接口获取。
- 字幕与视频下载需另行处理，不在本技能范围内。
