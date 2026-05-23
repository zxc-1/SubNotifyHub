# Dashboard 外壳 ↔ 子页 通信协议

> Path: [static/admin_dashboard_shell/PROTOCOL.md](./PROTOCOL.md)
> Owner: 外壳 ([templates/dashboard.html](../../../templates/dashboard.html) + [static/js/dashboard.js](../../js/dashboard.js))
> Scope: 五个子页 `admin_dashboard` / `admin_crawler` / `admin_dedup` / `admin_config` / `admin_hotlist` 在被外壳 iframe 嵌入时的协作约定。

## 运行模式

子页面同时支持两种模式：

| 模式 | 触发 | 行为 |
|---|---|---|
| 独立 (standalone) | 直接访问 `/admin/config` 等 URL | 完整 floating-toolbar / topbar 显示，自管主题/同步状态 |
| 嵌入 (embedded) | 被外壳 iframe 加载 | `<html data-embedded="1">`；toolbar 内重复组件隐藏；状态通过 postMessage 上报外壳 |

判定方式：iframe load 完成时由**外壳**给 `iframe.contentDocument.documentElement.dataset.embedded = '1'` 注入。子页 CSS 仅判定 `html[data-embedded]`，不主动检测 `window.self !== window.top`。

> 由外壳注入而非子页自检的理由：iframe `.page-iframe { opacity: 0 }` is-loading 状态下用户不可见，外壳 load 后注入 → 切换 is-loaded 渐显，无 FOUC；同时避免 5 个 HTML 模板各加 inline 脚本的样板。

## 嵌入模式下隐藏的元素

5 个子页 `src/styles/base.css` 末尾添加：

```css
html[data-embedded] .floating-toolbar,        /* admin_dashboard 子页 hero 下方那套 */
html[data-embedded] .topbar .cmd-bar,         /* 4 页 topbar 内重复组件 */
html[data-embedded] .topbar .sync-pill,
html[data-embedded] .topbar .theme-toggle {
    display: none !important;
}
```

**保留**：brand 区（页面身份信息如 `CONFIG · HUB`）、icon-btn（子页专属操作如导入/导出/刷新）。

## 消息协议（子页 → 外壳）

### 信封

```js
window.parent.postMessage({
    source: 'snh-subpage',  // 必填，外壳过滤入口
    kind: 'sync',           // 消息类型
    ...payload              // kind 决定的字段
}, '*');
```

### kind: `sync`

子页同步状态变更时上报。

```js
{
    source: 'snh-subpage',
    kind: 'sync',
    state: 'ok' | 'loading' | 'warn' | 'err',
    text: '已同步 · 12 秒前'   // 子页自己算的人类可读文本
}
```

触发时机（在每个子页的 `syncStatus.js` 中）：
- `markLoading()` 末尾 → `state: 'loading'`
- `markSynced()` 末尾 → `state: 'ok'`（或 `warn` / `err`，由 dot class 决定）
- `markError()` 末尾 → `state: 'err'`
- 内部 `update()` 自动刷文案的 30 秒 tick → `state: 'ok'/'warn'/'err'` 由 pill class 决定

### kind: `theme`

子页主动改变明暗主题时（典型场景：admin_dashboard 在独立访问降级路径下点击 toggle）上报外壳，外壳收到后通过 `ThemeManager.apply(theme)` 持久化并同步给所有 iframe。

```js
{
    source: 'snh-subpage',
    kind: 'theme',
    theme: 'dark' | 'light'
}
```

注：同源场景下子页 `theme.js` 优先走 `window.parent.ThemeManager.apply()` 直接调用（更快、无序列化），`postMessage` 仅作为跨域兜底路径。

### kind: `accent`

子页（典型为 admin_dashboard 子页的 accent 轮播 / 手动切换）改变强调色时上报外壳。外壳收到后通过 `ThemeManager.applyAccent(index)` 持久化（写 `snh_accent`）并广播到所有 iframe。

```js
{
    source: 'snh-subpage',
    kind: 'accent',
    index: 0 | 1 | 2 | 3 | 4 | 5    // 索引 ACCENT_THEMES（在 static/js/accent-palette.js 中定义）
}
```

同源优先 → 跨域 postMessage 兜底，逻辑同 `kind: 'theme'`。

### 未来扩展（占位，本轮不实现）

- `kind: 'toast'`：子页想让外壳级 toast 显示（跨页持续）
- `kind: 'navigate'`：子页请求外壳切换到另一个 tab（例如 hotlist → config 跳转）

## 外壳 → 子页广播

同源场景外壳直接写子文档 `dataset.theme` / 根元素 `style.--accent`（在 `dashboard.js` iframe load 完成后调用 `ThemeManager.syncToIframes` + `syncAccentToIframes`）。

跨域兜底信封：

```js
iframe.contentWindow.postMessage({
    source: 'snh-shell',
    kind: 'theme' | 'accent',
    theme: 'dark' | 'light',   // kind === 'theme' 时
    index: 0..5                 // kind === 'accent' 时
}, '*');
```

各子页 `theme.js` 监听 `'snh-shell'` 消息并应用——本轮所有子页都在同源，monitor 仅作兜底。

## 外壳接收

```js
window.addEventListener('message', (e) => {
    const d = e.data;
    if (!d || d.source !== 'snh-subpage') return;
    const active = getActiveIframe();
    if (d.kind === 'sync') {
        if (!active || e.source !== active.contentWindow) return;  // sync 仅接受 active
        setShellSyncStatus(d.state, d.text);
        return;
    }
    if (d.kind === 'theme')  ThemeManager.apply(d.theme);          // 任何 iframe 都可触发
    if (d.kind === 'accent') ThemeManager.applyAccent(d.index);
});
```

`sync` 只接受**来自当前 active iframe** 的消息（避免后台 iframe 串扰）；`theme` / `accent` 不限制来源 iframe——后台 iframe 的轮播 tick 也可以推动全局 accent 推进。

## 安全考虑

- `postMessage(..., '*')` targetOrigin 用 `*`：同源 iframe，不存在跨源泄漏；用 `'*'` 是为简化（外壳可能从 file:// 或 dev server 访问）
- 外壳必查 `e.data.source === 'snh-subpage'`：浏览器扩展 / 第三方 iframe（登录跳转等）的 postMessage 不会被误识别
- 外壳必查 `e.source === activeIframe.contentWindow`：防后台 iframe 的定时器消息覆盖当前 tab 状态

## 向后兼容

- 子页独立访问（未被嵌入）：`postMessage(..., '*')` 发到 `window.parent === window`，等于自己发自己——无外壳监听，无副作用
- 旧版子页（未实现协议）：外壳收不到消息，sync-pill 退回基于 iframe load 状态的反映（loading/ok/err）
- 浏览器禁用 postMessage（极罕见）：try/catch 兜底，子页不崩
