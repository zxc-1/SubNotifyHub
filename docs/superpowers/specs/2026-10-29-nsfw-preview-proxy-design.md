# NSFW 预览图代理 + 论坛图床镜像回退 设计

## 背景（2026-10-29 生产只读副本实测）

- 帖子画廊 URL 共 456,258 条，`tu.ymawv.la` 占 43%（196,339），`imgfor80.me` 占 24%。
- `tu.ymawv.la` 从宿主机和容器都连不上：宿主机 TLS 握手成功后服务端空响应，容器里证书链校验失败。
  同路径换成 `tu.ewrewej.la` / `tu.ldkms.la` 两边都返回 200；30/30 抽样两镜像尺寸相同、dHash 距离 0。
- 两个镜像有防盗链：同一批 20 个 ymawv 路径换到镜像，不带 referer 全是 403，带帖子 referer（sehuatang.org）全是 200。
- 其余抽样的 20 个画廊图床和 5 个资料站图床，带不带 referer 结果一致（只有个别超时抖动）。
  它们失败的原因是域名不可达（ymawv、4khdr、tu6.3wk、qpic、z4a）、图已失效（404/503/415），或者站点要求登录（m-team、picturedata）。
- 封面同样受影响：226,316 / 423,570 行的封面候选全部在 ymawv 上，生产里显示的都是占位图。

所以预览图打不开有两层原因：最大的图床域名不可达；能替代它的镜像又要求帖子 referer，而浏览器不能给 `<img>` 设置任意 referer。
前端改写域名解决不了，需要服务端代理：带 referer 下载，并按镜像依次重试。

## 方案

1. `crawler/forum_image_mirrors.py`：镜像组（ymawv / ewrewej / ldkms）。
   - `mirror_candidates(url)` 返回同路径的各镜像 URL，上次成功的域名排第一。
   - `remember_good_host(url)` 记录成功的域名，状态只放在进程内存（部署只有单容器 APP_ROLE=all）。
   - 不在镜像组里的 URL 原样返回。
2. 封面：`_resolve_cover_candidate_pairs` 为每个候选展开镜像，referer 沿用原候选的；下载成功后记住成功的域名。
3. `crawler/preview_images.py`：服务端抓预览图。
   - 只接受 http(s)，拒绝 userinfo、localhost 和私网/回环/链路本地字面 IP。
   - 手动跟随重定向，最多 3 跳，每一跳重新校验目标地址。
   - 流式读取，上限 15 MiB；用魔数判定 jpeg/png/gif/webp，响应的 Content-Type 由判定结果决定。SVG 和 HTML 一律拒绝。
   - 请求的 Accept 只声明这四种格式（不带 avif），免得 CDN 协商返回 avif 后被当成非图片。
4. `services/crawler/preview_source.py`：白名单与 referer。
   - `u` 必须是该帖 `preview_images` 解析出的画廊图之一，referer 用帖子 `detail_url`；
   - 或者是该番号（含别名）任一 `external_metadata_cache` 行 `preview_urls_json` 里的图，referer 用该行的 `provider_url`。
5. 路由 `GET /admin/crawler/api/posters/{id}/preview?u=<url>`，需要管理员登录。
   - 成功返回图片字节，带 `Cache-Control: private, max-age=86400` 和 `X-Content-Type-Options: nosniff`。
   - 不在白名单返回 404；上游失败返回 502 并带 `no-store`。
6. BFF：详情和外部资料刷新接口里的 `previewUrls` / `externalMeta.previewUrls` 改成上面的代理地址，不可抓取的 URL 直接丢掉。
   前端的 `safeExternalUrl` 已经放行 `/admin/crawler/api/` 前缀，前端不用改。

## 不做的事

- 预览图不做服务端磁盘缓存，靠浏览器缓存。预览只在详情弹窗里按需加载，量不大。
- DNS 解析出私网地址的 SSRF 不拦截。本机代理（Surge fake-IP）把所有域名解析到 198.18.0.0/15，按解析结果拦截会误伤全部请求。
  入口已经被白名单限定为库里存的图床地址。
- javdb 抓取器把 `.tile-images a`（相关影片页链接）也收进了 previewUrls，代理会因魔数不符返回 502，前端移除这些格子。抓取器的修正另开处理。
