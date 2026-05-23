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

const app = createApp(App)

app.use(createPinia())
app.use(router)

// 注入 ApiClient（模块级 singleton，让 router 守卫等非组件代码也能拿到）
export const api = new ApiClient({
  base: '/admin/api',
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
