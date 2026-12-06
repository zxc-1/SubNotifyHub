// router.ts —— SPA 路由配置 + 全局守卫

import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
  type RouteRecordRaw,
} from 'vue-router'
import { useCmdPalette } from '@/composables/useCmdPalette'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/dashboard' },

  // —— 老 URL 兼容 ——
  { path: '/admin', redirect: '/dashboard' },
  { path: '/admin/dashboard', redirect: '/dashboard' },
  { path: '/admin/login', redirect: '/login' },
  { path: '/admin/password', redirect: '/password' },

  {
    path: '/login',
    name: 'login',
    component: () => import('@/features/auth/LoginPage.vue'),
    meta: { public: true, layout: 'blank' },
  },
  {
    path: '/password',
    name: 'password',
    component: () => import('@/features/auth/PasswordPage.vue'),
    meta: { layout: 'blank', title: '修改密码' },
  },

  {
    path: '/dashboard',
    name: 'dashboard',
    component: () => import('@/features/dashboard/DashboardPage.vue'),
    meta: { title: '总览' },
  },

  {
    path: '/admin/crawler',
    name: 'crawler-wall',
    component: () => import('@/features/crawler/WallPage.vue'),
    meta: { title: '海报墙' },
  },
  {
    path: '/admin/crawler/tasks',
    name: 'crawler-tasks',
    component: () => import('@/features/crawler/TasksPage.vue'),
    meta: { title: '任务' },
  },

  {
    path: '/admin/config',
    name: 'config',
    component: () => import('@/features/config/ConfigPage.vue'),
    meta: { title: '集成总线' },
  },

  // 原生订阅；后端没有原生接口时页面自己说明不可用，顶栏和页头也不出这个入口
  {
    path: '/admin/subscriptions',
    name: 'subscriptions',
    component: () => import('@/features/subscriptions/SubscriptionsPage.vue'),
    meta: { title: '订阅', group: 'media' },
  },
  // 静态路径排在 :id 前面；vue-router 也按静态段优先匹配
  {
    path: '/admin/subscriptions/settings',
    name: 'subscription-settings',
    component: () => import('@/features/subscriptions/settings/SubscriptionSettingsPage.vue'),
    meta: { title: '订阅设置', group: 'media' },
  },
  {
    path: '/admin/subscriptions/smart-dirs',
    name: 'subscription-smart-dirs',
    component: () => import('@/features/subscriptions/smartDirs/SmartDirsPage.vue'),
    meta: { title: 'TMDB 智能目录', group: 'media' },
  },
  {
    path: '/admin/strm',
    name: 'strm',
    component: () => import('@/features/strm/StrmTasksPage.vue'),
    meta: { title: 'STRM', group: 'media' },
  },
  {
    path: '/admin/strm/artifacts',
    name: 'strm-artifacts',
    component: () => import('@/features/strm/StrmArtifactsPage.vue'),
    meta: { title: 'STRM 产物', group: 'media' },
  },
  {
    path: '/admin/strm/share-playback',
    name: 'strm-share-playback',
    component: () => import('@/features/strm/StrmSharePlaybackPage.vue'),
    meta: { title: '分享播放', group: 'media' },
  },
  {
    path: '/admin/strm/settings',
    name: 'strm-settings',
    component: () => import('@/features/strm/StrmSettingsPage.vue'),
    meta: { title: 'STRM 设置', group: 'media' },
  },
  {
    path: '/admin/subscriptions/:id',
    name: 'subscription-detail',
    component: () => import('@/features/subscriptions/SubscriptionDetailPage.vue'),
    meta: { title: '订阅详情', group: 'media' },
  },

  {
    path: '/admin/dedup',
    name: 'dedup',
    component: () => import('@/features/dedup/DuplicatesPage.vue'),
    meta: { title: '重复检测', group: 'media' },
  },
  {
    path: '/admin/dedup/monitor',
    name: 'dedup-monitor',
    component: () => import('@/features/dedup/MonitorPage.vue'),
    meta: { title: '去重监控', group: 'media' },
  },

  // 原生媒体后端的任务中心；后端没有原生接口时页面自己说明不可用，顶栏也不出这个入口
  {
    path: '/admin/tasks',
    name: 'tasks',
    component: () => import('@/features/tasks/TaskCenterPage.vue'),
    meta: { title: '任务中心', group: 'tasks' },
  },
  {
    path: '/admin/tasks/deliveries',
    name: 'tasks-deliveries',
    component: () => import('@/features/tasks/DeliveriesPage.vue'),
    meta: { title: '投递记录', group: 'tasks' },
  },
  {
    path: '/admin/tasks/settings',
    name: 'tasks-settings',
    component: () => import('@/features/tasks/TaskSettingsPage.vue'),
    meta: { title: '任务设置', group: 'tasks' },
  },

  {
    path: '/admin/rapid',
    name: 'rapid-tasks',
    component: () => import('@/features/rapid/RapidTasksPage.vue'),
    meta: { title: '秒传任务', group: 'rapid' },
  },

  {
    path: '/admin/hotlist',
    name: 'hotlist',
    component: () => import('@/features/hotlist/MySubsPage.vue'),
    meta: { title: '订阅', group: 'subs' },
  },
  {
    path: '/admin/hotlist/builtins',
    name: 'hotlist-builtins',
    component: () => import('@/features/hotlist/BuiltinsPage.vue'),
    meta: { title: '内置榜单', group: 'subs' },
  },
  {
    path: '/admin/hotlist/defaults',
    name: 'hotlist-defaults',
    component: () => import('@/features/hotlist/DefaultsPage.vue'),
    meta: { title: '默认订阅', group: 'subs' },
  },

  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/features/NotFoundPage.vue'),
  },
]

// SPA base 取自 Vite 的 BASE_URL（生产为 '/'）
const BASE = import.meta.env.BASE_URL ?? '/'

export const router = createRouter({
  history: createWebHistory(BASE),
  routes,
  scrollBehavior(to, from, saved) {
    // 只改查询串（海报墙筛选写进 URL）还在同一页，别把用户拉回顶部
    if (to.path === from.path) return false
    return saved ?? { left: 0, top: 0 }
  },
})

router.afterEach((to: RouteLocationNormalized) => {
  // 路由切换时清掉路由级命令（cmdPalette 全局命令保留）
  useCmdPalette().clearRoute()

  const title = (to.meta?.title as string | undefined) ?? 'SubNotifyHub'
  document.title = title === 'SubNotifyHub' ? title : `${title} · SubNotifyHub`
})

// —— Auth 守卫：未登录禁止进入除 public 之外的页面 ——
router.beforeEach((to: RouteLocationNormalized) => {
  if (to.meta?.public) return true
  const auth = useAuthStore()
  if (auth.isLoggedIn) {
    // 初始/默认密码未改时,任何入口(含直接访问/刷新)都强制停留改密页,直到改完。
    if (auth.mustChangePassword && to.path !== '/password') {
      return { path: '/password', query: { must: '1' } }
    }
    return true
  }
  if (to.path === '/login') return true
  const redirect = to.path === '/' ? '/dashboard' : to.fullPath
  return { path: '/login', query: { redirect } }
})
