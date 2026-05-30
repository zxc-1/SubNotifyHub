// main.ts —— 应用引导
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { ApiClient } from './api/client'
import { API_KEY } from './composables/useApi'
import { useAuthStore } from './stores/auth'

// 全局样式：tokens 必须最先，否则后续 base/utilities 引用变量未定义
import './design/tokens.css'
import './design/base.css'
import './design/utilities.css'

// Legacy shell CSS（旧 templates/dashboard.html 的 admin_dashboard_shell 全局样式）
// 顺序：tokens 必须在前；base 是 reset；topbar/nav/shell/responsive 提供布局类。
// design tokens 已在前面引入；v2 tokens 在后覆盖同名变量，对齐旧版子页 bundle。
// 子页 CSS 由各自 Page.vue 内 import legacy/<page>.bundle.css 按需加载。
import './assets/legacy/shell-v2/tokens.css'
import './assets/legacy/shell-v2/base.css'
import './assets/legacy/shell-v2/topbar.css'
import './assets/legacy/shell-v2/nav.css'
import './assets/legacy/shell-v2/shell.css'
import './assets/legacy/shell-v2/responsive.css'
import './assets/legacy/shell/animations.css'
import './assets/legacy/shell/admin-shared-panels.css'

const app = createApp(App)

app.use(createPinia())
app.use(router)

// 注入 ApiClient（模块级 singleton，让 router 守卫等非组件代码也能拿到）
// base 留空：feature 层使用完整绝对路径（如 /admin/api/dashboard/...、/admin/crawler/api/...）
// 避免 base 与 PREFIX 双拼出 /admin/api/admin/... 的 404。
export const api = new ApiClient({
  base: '',
  headers: () => {
    const csrf = window.__APP_CONFIG__?.csrf
    const h: Record<string, string> = {}
    if (csrf) h['X-CSRF-Token'] = csrf
    return h
  },
  timeoutMs: 15000,
  onUnauthorized: () => {
    const auth = useAuthStore()
    auth.logout()
    const here = window.location.pathname + window.location.search
    if (!here.startsWith('/login')) {
      void router.push({ path: '/login', query: { redirect: here } })
    }
  },
})
app.provide(API_KEY, api)

// 路由切换时取消当前页面残留的请求，避免离开后还在写状态
router.beforeEach(() => {
  api.abortInflight('route-change')
})

app.mount('#app')
