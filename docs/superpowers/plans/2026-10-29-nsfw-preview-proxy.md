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
7. 第二轮（剩余风险）
   - javdb 预览图：`test_external_metadata_providers.py` 用含相关影片、`/login`、预告片锚点的页面断言只剩样张。
   - 镜像偏好落盘：`test_forum_image_mirrors.py` 模拟重启后仍先试记住的镜像；坏文件 / 外来域名被忽略；淘汰不删状态文件。
   - 预览缓存：`test_preview_cache.py` 覆盖命中不走网络、镜像命中按请求 URL 存、冷却期不重试、过期后重试、成功清掉失败标记、坏文件重下。
   - 解析校验：`test_public_host_guard.py` 用假 DNS + MockTransport，覆盖内网应答被拒、混合应答被拒、fake-IP 放行并钉住地址、IPv4 优先、字面内网 IP、重定向逐跳复核、代理模式、封面下载走同一道校验。
   - `tests/conftest.py` 的 `_isolate_state` 给每个用例单独的 `COVER_CACHE_DIR`，并清掉进程内镜像偏好。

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

## 第二轮验收（2026-10-29）

- 解析校验在真实网络上不改变取图结果：从生产库副本挑 8 个图床共 24 个 URL，加两条内网探测。
  - 宿主机（走 Surge 系统代理）：不加校验 11/24，加校验 11/24，失败的 URL 两边相同（上游 404 / 403 / 超时）。
  - 宿主机强制直连（钉住 fake-IP 地址）：11/24。
  - 用生产镜像起一次性容器（无代理，走钉住地址）：不加校验 11/24，加校验 11/24。
  - `host.docker.internal:18001`：容器里不加校验能连到宿主机开发后端（200），加校验后拒绝。
  - `localtest.me:18001`：两边都能连到 Mac 本机，属于上面的 fake-IP 限制。
- 单元 + 集成 + 契约测试 10160 个通过。

## 第三轮：fake-IP 下查真实地址（2026-10-30）

- 测试 `test_public_host_guard.py`：假 DNS + 假 DoH（MockTransport），覆盖 DoH 给出回环 / 私网 / fake-IP 段 / 混合时拒绝、钉到真实地址且 Host / SNI 不变、三家都不可用（HTTP 503 / SERVFAIL）时拒绝、一家挂了换下一家、应答格式不对换下一家、没有 A 记录查 AAAA、TTL 下限缓存、失败缓存、代理模式同样查 DoH。
  - 原来「fake-IP 应答放行并钉在 fake-IP 上」的用例删掉，它断言的正是这个漏洞。
- 真实网络（生产库副本，同 8 个图床 24 个 URL，改前 / 改后）：
  - 宿主机自动（走 Surge 系统代理）：14/24 → 14/24。
  - 宿主机强制直连：14/24 → 17/24；生产镜像一次性容器（无代理，生产走的路径）：14/24 → 17/24。多出的 3 条都是 b221.fijipic.xyz：钉 fake-IP 时连不上，钉真实 IP 能取到。其余 URL 结果相同。
  - 容器里扩大到 40 个图床 80 个 URL：26/80 → 27/80。唯一少的一条（b23.10xpjmg.com）复测两轮各 12 次，改前改后都是 12/12，属偶发。
  - `localtest.me:18001`：改前所有模式都是 200（连到 Mac 本机），改后都拒绝（`real DNS answer is non-public 127.0.0.1`）。`host.docker.internal`：容器里仍按本机解析结果拒绝，宿主机上它也是 fake-IP，DoH 查不到，拒绝。
- Surge 嗅探实测：直连 1.1.1.1:18001、Host 写 `localtest.me` 超时，没被改连到本机；直连 1.1.1.1:443、SNI 写 `localtest.me` 拿到 Cloudflare 证书（主机名不匹配）。所以钉住的真实地址不会被 Surge 按 Host / SNI 换掉。

## 第四轮：库里旧 javdb 资料、缓存淘汰节流（2026-10-30）

- 旧 javdb 资料：`test_external_metadata_cache.py` 用一行过期的 javdb 资料（样张夹着 `/v/` 和 `/login`）断言详情只剩样张；`test_preview_source.py` 断言 `/preview` 白名单放行样张、拒绝 `/v/` 链接。
  - 生产副本只读核对：javdb 只有 1 行资料，27 条预览链接筛掉 18 条，留下的 9 条都是图片；avwiki / fc2 / javbus 共 185 条不变。
- 淘汰节流：`test_cache_eviction_throttle.py` 用真实 SQLite 和真实缓存目录，只替换网络和时钟。
  - 3 张卡片的墙页连刷 5 次再存一张预览图，一分钟内只扫一次目录；改前封面每次存储、每次命中都扫，这个场景扫 15 次。
  - 过了一分钟，下一次预览图存储会扫描并按访问时间删掉最旧的封面；再过一分钟，封面命中也会触发扫描。
  - 变异检查（逐个改回、测试都失败）：去掉节流；预览图改回直接扫描；预览图不再淘汰；封面命中不再淘汰；conftest 不重置节流时间。
- 合成目录量扫描耗时：2 万个文件（默认上限）一次 568–572 ms。生产容器和开发机目前都还没有封面缓存目录，这个停顿还没在实际环境里出现过。
