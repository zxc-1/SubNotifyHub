# NSFW 页面重设计实现计划

- 方案：`docs/superpowers/specs/2026-10-26-nsfw-ui-redesign-design.md`。视觉稿 `…/mockup/index.html` 是像素基准。
- 分支：`feat/nsfw-ui-redesign`（工作树 `.worktrees/nsfw-ui-redesign`，基于 origin/main `14c352ac`）。
- 范围：只改 `frontend/src/features/crawler/` 和必要的共享 `Icon.vue`，后端和 BFF 字段不动。
- 用户已确认（2026-10-26「可以，就这样，先改吧」），§6 待定项按推荐执行：
  - 详情页主 CTA 用反白实心。
  - 海报墙每页 28 张。
  - 任务页去掉健康分和下次运行。
- 保留的既有决策：
  - 趋势图默认档位仍是 month，让迁移进来的历史数据先可见（store.test 锁定）。
  - 库存来源默认仍是 sehuatang。
- 已核实的后端事实（覆盖视觉稿里的近似写法）：
  - `live_run.progress_text` 是「已完成作业 / 总作业」，不是页码。视觉稿里的「第 2/3 页」实现为「进度 2 / 3」。
  - 卡片按 `live_run.plan_id` 匹配任务，不按名称匹配。
  - `range=day` 的 rhythm 是滚动 24 小时、按小时分桶。daily 的最后一桶同样是滚动 24 小时窗口，不是自然日。
  - 任务状态：`healthStatus ∈ idle/running/failed/success/ready`；`runStatus=never` 表示启用后还没跑过，显示为「等待首次运行」，不能误标成暂停。
  - 节律钟的小时桶是 UTC：`strftime('%H', created_at)`，而 `created_at` 由 SQLite `CURRENT_TIMESTAMP` 写入（`crawler/db/sqlite.py` 把 `now()` 改写成它）。前端先用 `localRhythm` 换成本地小时，再点亮当前格和算高峰；否则东八区会整体偏 8 小时（旧节奏条也有这个偏差）。
  - 任务没选板块时，规划器按默认板块抓（`crawler/scheduler/planner.py`），卡片显示「默认板块」。
  - `meta` 可能缺 `sources`（e2e 默认 mock 就是 `{}`），读取处要兜底为空数组。

## 阶段（每步先写失败测试，再实现，见 TDD）

1. 纯函数与 store
   - utils：`ageShort`、`posterPill`、`deliverCtaLabel`、`deliverTargetName`、`taskState`、`parseJobProgress`。
   - `tasksViz.ts`：squarify、ringDash、clockBars、sparkPoints、robustCap。
   - `galleryItems`：给画廊和详情的预览条共用。
   - store
     - 分页大小：wall 28、tasks 24。
     - `dash.day`：始终额外拉一份 `range=day`。
     - 板块排序：海报墙板块按全库存量排序。
     - 结果归一：非数组结果都当空数组处理。
2. 海报墙
   - CrawlerNav：文字 tab，保留 `#btnGotoTasks/#btnGotoWall`。
   - 筛选：分段控件和板块 chip rail。
   - PosterCard：2:3 封面，图下两行信息，单角标，可投时才显示快投。
   - PosterGrid：加骨架屏，分页器重做。
3. 详情
   - PosterDetailModal 拆成 hero + PosterInfoBody + PosterDetailFooter + PosterVersionPicker。
   - PosterGallery 改为 16:9 查看器。
   - PosterSearchLinks 降级为文字链接。
   - 删除 PosterMetaList，它的测试迁移到新组件。
4. 任务页
   - `components/tasks/` 下按 bento 拆成 LiveTile / IngestTile / AttentionTile / RhythmTile / LibraryTile / VolumeTile。
   - TaskCard、TaskCardGrid 加批量条。
   - 删除 TasksTable、AreaChart、HorizontalBars。
5. 收尾
   - e2e 同步：crawler、crawler-deep、mobile。
   - 清理 crawler.css 里的死样式。
   - 截图对照：harness mock，暗色、亮色、1440 / 1100 / 390。
   - 跑 lint、typecheck、build、单测、crawler e2e。

## 验证命令（frontend/，PATH 前置 pnpm shim）

- 单测：`pnpm test:unit tests/unit/features/crawler`；最后全量 `pnpm test:unit`。
- 静态检查：`pnpm typecheck && pnpm lint`；构建：`pnpm build`。
- e2e：避开 4173（另一工作树在用），用临时配置跑 4174 端口：`playwright test --config <tmp> crawler crawler-deep mobile`。临时配置的 webServer 带 `VITE_BACKEND_URL=http://127.0.0.1:9`，让未 mock 的请求得到连接拒绝（和 CI 无后端时一致），不打到别的会话的 18001。

## 进度

- 2026-10-27：阶段 1–5 完成。
- 2026-10-29：真实数据验收。开发实例（18001）的库是空的，改用本地导入快照 `data/crawler/public.db`（42 万条）的副本，
  只挂 crawler BFF 路由、不跑 lifespan（不起调度 / TG / 通知），只放行 GET，封面换占位图。验出并修了：
  - 未补全时 BFF 也带默认 provider（status=missing 时 provider=javbus），眉标因此误写「JavBus」。改为只在 fresh / stale 时显示。
  - 站外预览图多有防盗链（不带帖子 referer 时 403 + CORP same-origin），预览条里是黑格子。加载失败的格子移出预览条与查看器。
    根治需要后端像封面一样代理预览图（带帖子 referer），未做，见 PR 说明。
  - 真实库存第三大板块是窄高块，没有标签；「中文字幕」块只放得下一行，数量被裁半截。标签分三档：名称 + 数量 / 只名称 / 竖排名称。
  - 24 小时入库为 0 时走势贴着卡片底边发光，像描边。改成虚线基线。
- 顶栏滚动遮罩（shell.css，单独提交）：顶栏自 #136 起无底，滚动后内容和品牌字叠在一起。只在 `body.scrolled` 时淡入渐隐 + 轻模糊。
