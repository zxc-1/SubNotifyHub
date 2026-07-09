// main.ts —— 应用引导
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { ApiClient } from './api/client'
import { API_KEY } from './composables/useApi'
import { useAuthStore } from './stores/auth'
import { useAuthApi } from './features/auth/api'

// 全局样式：tokens 必须最先，否则后续 base/utilities 引用变量未定义
import './design/tokens.css'
import './design/base.css'
import './design/utilities.css'

// SPA Shell CSS：统一承载顶栏、导航、页面外壳和共享面板样式。
import './styles/shell.css'

const app = createApp(App)

app.use(createPinia())

// router 安装会触发初始导航守卫；在此之前先把后端/测试注入的
// window.__APP_CONFIG__.user 同步进 Pinia，避免首屏被误踢到 /login。
const initialAuth = useAuthStore()
if (window.__APP_CONFIG__?.user) {
  initialAuth.setUser(window.__APP_CONFIG__.user)
  initialAuth.setMustChangePassword(window.__APP_CONFIG__.must_change_password === true)
}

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

// 启动探活：登录态唯一来源是后端注入的 window.__APP_CONFIG__.user（见 _spa_html.py）。
// dev 下 vite 吐静态 index.html 无此注入，且整页刷新会清空内存态 → 若不恢复，守卫直接踢回 /login。
// 后端 httpOnly session cookie 仍在，故未注入 user 时探一次 /admin/session 恢复登录态；
// 已注入（生产）则跳过，避免多余请求。mount 前 await，让首个路由守卫看到恢复后的状态。
async function bootstrap(): Promise<void> {
  const auth = useAuthStore()
  const here = window.location.pathname
  if (!auth.isLoggedIn && here !== '/login') {
    try {
      const s = await useAuthApi().session()
      if (s.ok && s.user) {
        auth.setUser({ name: s.user })
        auth.setMustChangePassword(s.must_change_password === true)
      }
    } catch {
      /* 未登录 / 网络异常：保持登出态，守卫会跳 /login */
    }
  }
  app.mount('#app')
}

void bootstrap()
