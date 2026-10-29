# NSFW 预览图代理 实施计划

设计见 `docs/superpowers/specs/2026-10-29-nsfw-preview-proxy-design.md`。每步先写失败测试，再实现。

1. 镜像组 `crawler/forum_image_mirrors.py`
   - 测试 `tests/unit/crawler/test_forum_image_mirrors.py`：非镜像 URL 原样返回、展开顺序、记住成功域名、大小写、带端口不展开。
2. 封面镜像回退 `crawler/cover_cache.py`
   - 测试 `tests/unit/crawler/test_cover_cache_mirror_fallback.py`：真实 SQLite，ymawv 下载失败时改用镜像并缓存真图；之后的请求优先走成功的镜像。
3. 预览图抓取 `crawler/preview_images.py`
   - 测试 `tests/unit/crawler/test_preview_images.py`：用 MockTransport 只替换网络层，覆盖 referer、魔数判定、HTML/SVG/超限拒绝、重定向到私网被拒、镜像回退。
4. 白名单 `services/crawler/preview_source.py` 与 query service、handler、usecase 委托
   - 测试 `tests/unit/crawler/test_preview_source.py`：真实 SQLite，覆盖本地画廊图、外部资料图（番号别名）、不在白名单、帖子不存在。
5. 路由与 BFF 映射：子路由 `admin/routes_crawler_preview_api.py`（主文件 `routes_crawler_api.py` 已贴着 1200 行红线），在 `admin/routes.py` 注册
   - 测试 `tests/integration/test_admin_crawler_api_preview.py`：真实 SQLite 加 MockTransport，覆盖 200/404/502 和响应头；详情与刷新接口的 previewUrls 改成代理地址。
   - 同步更新原来断言原始 previewUrls 的集成测试（契约变更）。
6. 真实数据验收（生产只读副本）
   - 随机抽画廊 URL，对比浏览器直连与经代理抓取的成功率；
   - 最新帖子封面：对比改动前后的占位图比例。

## 验收结果（2026-10-29，宿主机网络）

- 画廊预览：随机 300 篇帖子共 240 个画廊 URL，直连 57/240，经代理 224/240。
  - 差额主要来自 tu.ymawv.la：138 个直连全失败，经镜像全部取到。
  - 直连在 imgfor80 上有 30 次超时；这 85 个 URL 单独重测，直连全部可达。按可达计，直连约 87/240。
  - 代理成功时延迟中位 0.6s、p90 1.5s、最大 2.3s。
- 封面：120 篇（最新 40 篇 + 随机 80 篇），两边各用独立缓存目录。
  - main 有 49/120 是占位图，其中 47 篇的候选全在 ymawv 上；本分支 2/120。
  - 最新 40 篇两边都没有占位图，因为最新的帖子里没有只挂在 ymawv 上的。
- HTTP 端到端：验收服务只挂 crawler 路由、lifespan off、只放行 GET，取 42 篇帖子（12 篇有第三方资料，30 篇随机）。
  - 详情接口 42/42 成功，previewUrls 全部是代理地址。
  - 经代理返回图片：本地预览 36/40，第三方 22/23。
  - 剩余的 502 来自失效图床和 javdb 的 `/login` 链接；没有 404，BFF 给出的地址都在白名单内。
