<script setup lang="ts">
// components/TopBar.vue —— SPA Shell 顶栏：brand + nav + cmd-bar + sync + theme + user-menu。
// 样式由 src/styles/shell.css 统一承载，避免 feature 私有样式重复加载壳层 CSS。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { useTheme } from '@/composables/useTheme'
import { useCmdPalette } from '@/composables/useCmdPalette'
import { useAuthApi } from '@/features/auth/api'
import { topTabs } from '@/features/media/mediaNav'
import { useMediaActivity } from '@/features/media/useMediaActivity'
import { useMediaJobActivity } from '@/features/media/useMediaJobActivity'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import SkinIcon from '@/components/SkinIcon.vue'
import Icon from '@/components/Icon.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const appStore = useAppStore()
const mediaCaps = useMediaCapabilities()
const subscriptionsReady = computed(() => mediaCaps.feature('subscriptions').available)
const strmReady = computed(() => mediaCaps.feature('strm').available)
const { theme, toggleTheme, skin, toggleSkin } = useTheme()
const cmd = useCmdPalette()
const authApi = useAuthApi()

const navOpen = ref(false)
const userOpen = ref(false)
const rootRef = ref<HTMLElement | null>(null)

const ICON_URL = '/static/img/icon.png'
const APP_NAME = 'SubNotifyHub'
const APP_VERSION =
  (window as unknown as { __APP_CONFIG__?: { app_version?: string } }).__APP_CONFIG__
    ?.app_version || 'dev'

const now = ref(new Date())
let tid: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  tid = setInterval(() => (now.value = new Date()), 60_000)
  document.addEventListener('click', onDocClick)
  // 原生媒体后端可用时顶栏换成「媒体 / 任务」；不可用（含后端没有这组接口）时保持原样
  void mediaCaps.load()
})
onBeforeUnmount(() => {
  if (tid) clearInterval(tid)
  document.removeEventListener('click', onDocClick)
  document.body.classList.remove('mobile-nav-open')
})
watch(navOpen, (open) => {
  document.body.classList.toggle('mobile-nav-open', open)
})

// 原生可用时命令面板多一条「打开任务中心」；变成不可用（例如后端关了原生接口）就撤掉
let offTasksCommand: (() => void) | null = null
watch(
  () => mediaCaps.available,
  (available) => {
    if (available && !offTasksCommand) {
      offTasksCommand = cmd.registerGlobal([
        {
          id: 'go-tasks',
          title: '打开任务中心',
          group: '导航',
          icon: 'list',
          scope: 'global',
          action: () => void router.push('/admin/tasks'),
        },
      ])
    } else if (!available && offTasksCommand) {
      offTasksCommand()
      offTasksCommand = null
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  offTasksCommand?.()
  offTasksCommand = null
})
// 原生订阅可用时：「打开订阅」「订阅设置」「TMDB 智能目录」；订阅不归 MediaHelp 管时再加「新建订阅」「运行全部启用的订阅」（到订阅页再确认）
let offSubscriptionCommands: (() => void) | null = null
watch(
  () => [subscriptionsReady.value, mediaCaps.subscriptionBackend] as const,
  ([ready, backend]) => {
    offSubscriptionCommands?.()
    offSubscriptionCommands = null
    if (!ready) return
    const go = (to: string) => () => void router.push(to)
    offSubscriptionCommands = cmd.registerGlobal([
      {
        id: 'go-subscriptions',
        title: '打开订阅',
        group: '导航',
        icon: 'tv',
        scope: 'global',
        action: go('/admin/subscriptions'),
      },
      {
        id: 'go-subscription-settings',
        title: '订阅设置',
        group: '导航',
        icon: 'settings',
        scope: 'global',
        action: go('/admin/subscriptions/settings'),
      },
      {
        id: 'go-smart-dirs',
        title: 'TMDB 智能目录',
        group: '导航',
        icon: 'folder',
        scope: 'global',
        action: go('/admin/subscriptions/smart-dirs'),
      },
      ...(backend === 'mediahelp'
        ? []
        : [
            {
              id: 'new-subscription',
              title: '新建订阅',
              group: '订阅',
              icon: 'plus',
              scope: 'global' as const,
              action: go('/admin/subscriptions?new=1'),
            },
            {
              id: 'run-all-subscriptions',
              title: '运行全部启用的订阅',
              group: '订阅',
              icon: 'play',
              scope: 'global' as const,
              action: go('/admin/subscriptions?runAll=1'),
            },
          ]),
    ])
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  offSubscriptionCommands?.()
  offSubscriptionCommands = null
})
// STRM 可用时（和媒体页头的「STRM」一样）：打开 STRM 的四个子页
let offStrmCommands: (() => void) | null = null
watch(
  strmReady,
  (ready) => {
    offStrmCommands?.()
    offStrmCommands = null
    if (!ready) return
    const go = (to: string) => () => void router.push(to)
    const page = (id: string, title: string, icon: string, to: string) => ({
      id,
      title,
      group: '导航',
      icon,
      scope: 'global' as const,
      action: go(to),
    })
    offStrmCommands = cmd.registerGlobal([
      page('go-strm', 'STRM 任务', 'layers', '/admin/strm'),
      page('go-strm-artifacts', 'STRM 产物', 'list', '/admin/strm/artifacts'),
      page('go-strm-share', '分享播放', 'film', '/admin/strm/share-playback'),
      page('go-strm-settings', 'STRM 设置', 'settings', '/admin/strm/settings'),
    ])
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  offStrmCommands?.()
  offStrmCommands = null
})

// 「任务」上的进行中小圆点：原生任务按 /health 的 job_counts，秒传沿用媒体页头的计数（设计第 5 节）。
// 原生可用时每分钟、以及每次换页时刷新；两边都有 5 秒内不重复请求的保护
const ACTIVITY_REFRESH_MS = 60_000
const jobActivity = useMediaJobActivity()
const rapidActivity = useMediaActivity()
let activityTimer: ReturnType<typeof setInterval> | null = null
function refreshActivity(): void {
  void jobActivity.refresh()
  void rapidActivity.refresh()
}
watch(
  () => mediaCaps.available,
  (available) => {
    if (activityTimer) clearInterval(activityTimer)
    activityTimer = null
    if (!available) return
    refreshActivity()
    activityTimer = setInterval(refreshActivity, ACTIVITY_REFRESH_MS)
  },
  { immediate: true },
)
watch(
  () => route.path,
  () => {
    if (mediaCaps.available) refreshActivity()
  },
)
onBeforeUnmount(() => {
  if (activityTimer) clearInterval(activityTimer)
})
const tasksLive = computed(
  () => mediaCaps.available && (jobActivity.active.value || rapidActivity.rapid.value),
)

const greeting = computed(() => {
  const h = now.value.getHours()
  if (h < 6) return '凌晨好'
  if (h < 11) return '早上好'
  if (h < 13) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})
const timeText = computed(() => {
  const hh = String(now.value.getHours()).padStart(2, '0')
  const mm = String(now.value.getMinutes()).padStart(2, '0')
  return `${hh}:${mm}`
})

const userName = computed(() => auth.user?.name ?? 'admin')
const userInitial = computed(() => userName.value.charAt(0).toUpperCase())

const syncLabel = computed(() => {
  const ts = appStore.lastSyncTs
  const diff = Math.max(0, Math.floor((now.value.getTime() - ts) / 1000))
  if (diff < 10) return '已同步 · 刚刚'
  if (diff < 60) return `已同步 · ${diff} 秒前`
  const min = Math.floor(diff / 60)
  if (min < 60) return `已同步 · ${min} 分钟前`
  return `已同步 · ${Math.floor(min / 60)} 小时前`
})

const tabs = computed(() => topTabs(mediaCaps.available, subscriptionsReady.value))

function isActive(match: (p: string) => boolean): boolean {
  return match(route.path)
}

function toggleUserMenu(): void {
  userOpen.value = !userOpen.value
}
function onDocClick(e: MouseEvent): void {
  if (!rootRef.value) return
  if (!rootRef.value.contains(e.target as Node)) userOpen.value = false
}

function openCmdPalette(): void {
  cmd.open()
}

function closeMobileNav(): void {
  navOpen.value = false
}

async function logout(e: Event): Promise<void> {
  e.preventDefault()
  userOpen.value = false
  try {
    await authApi.logout()
  } catch {
    /* ignore */
  }
  auth.logout()
  window.location.href = '/login'
}
</script>

<template>
  <a class="topbar-skip-link" href="#page-home">跳转到主内容</a>
  <header ref="rootRef" class="topbar" :class="{ 'mobile-nav-open': navOpen }" role="banner">
    <div class="topbar-inner">
      <router-link to="/dashboard" class="brand" aria-label="返回首页">
        <span class="brand-icon" aria-hidden="true">
          <img :src="ICON_URL" alt="" width="36" height="36" />
        </span>
        <span class="brand-text">
          <span class="brand-title">
            {{ APP_NAME }}
            <span class="brand-version">v{{ APP_VERSION }}</span>
          </span>
          <span class="brand-greeting">
            <span>{{ greeting }}</span
            >，<span class="time">{{ timeText }}</span>
          </span>
        </span>
      </router-link>

      <button
        class="hamburger-btn"
        type="button"
        :aria-expanded="navOpen"
        aria-label="切换导航菜单"
        aria-controls="mainNav"
        @click="navOpen = !navOpen"
      >
        <svg
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          viewBox="0 0 24 24"
          aria-hidden="true"
          focusable="false"
        >
          <path d="M4 6h16M4 12h16M4 18h16" />
        </svg>
      </button>

      <nav id="mainNav" class="nav" :class="{ open: navOpen }" aria-label="主导航">
        <router-link
          v-for="t in tabs"
          :key="t.to"
          :to="t.to"
          :class="{ active: isActive(t.match) }"
          @click="closeMobileNav"
        >
          {{ t.label }}
          <template v-if="t.to === '/admin/tasks' && tasksLive">
            <i class="nav-live" aria-hidden="true" />
            <span class="sr-only">有进行中的任务</span>
          </template>
        </router-link>
      </nav>

      <div class="topbar-actions">
        <button
          class="cmd-bar"
          id="shellCmdBar"
          type="button"
          aria-label="打开命令面板，快捷键 Command+K"
          title="命令面板（⌘K）"
          @click="openCmdPalette"
        >
          <span class="cmd-bar-icon" aria-hidden="true">
            <svg
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              viewBox="0 0 24 24"
              focusable="false"
            >
              <path
                d="M11 21H6.6a2.6 2.6 0 1 1 2.6-2.6V21M13 3h4.4A2.6 2.6 0 1 1 14.8 5.6V3M3 11V6.6A2.6 2.6 0 1 1 5.6 9.2H3M21 13v4.4a2.6 2.6 0 1 1-2.6-2.6H21M9.2 14.8H3M14.8 9.2H21M14.8 9.2V3M9.2 14.8V21M9.2 9.2h5.6v5.6H9.2z"
              />
            </svg>
          </span>
          <span class="cmd-bar-text">命令面板</span>
          <kbd class="kbd-hint" aria-hidden="true">⌘K</kbd>
        </button>

        <button
          class="sync-pill is-ok"
          id="shellSyncPill"
          type="button"
          aria-label="同步状态"
          title="同步状态"
          aria-live="polite"
        >
          <span class="sync-dot ok" aria-hidden="true"></span>
          <span class="sync-text">{{ syncLabel }}</span>
        </button>

        <span class="actions-divider" aria-hidden="true"></span>

        <button
          class="theme-toggle"
          type="button"
          :title="theme === 'dark' ? '切换到亮色主题' : '切换到暗色主题'"
          :aria-label="theme === 'dark' ? '切换到亮色主题' : '切换到暗色主题'"
          @click="toggleTheme"
        >
          <svg
            v-if="theme === 'dark'"
            class="icon-moon"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            viewBox="0 0 24 24"
            aria-hidden="true"
            focusable="false"
          >
            <path
              d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"
            />
          </svg>
          <svg
            v-else
            class="icon-sun"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            viewBox="0 0 24 24"
            aria-hidden="true"
            focusable="false"
          >
            <circle cx="12" cy="12" r="4" />
            <path
              d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707"
            />
          </svg>
        </button>

        <button
          class="theme-toggle skin-toggle"
          type="button"
          :title="skin === 'spark' ? '切换到经典皮肤' : '切换到火花皮肤'"
          :aria-label="skin === 'spark' ? '切换到经典皮肤' : '切换到火花皮肤'"
          :aria-pressed="skin === 'spark'"
          @click="toggleSkin"
        >
          <SkinIcon :skin="skin" />
        </button>

        <div class="user-menu" id="userMenu">
          <button
            class="user-btn"
            id="userBtn"
            type="button"
            aria-label="账号菜单"
            aria-haspopup="menu"
            :aria-expanded="userOpen"
            aria-controls="userDropdown"
            @click="toggleUserMenu"
          >
            <span class="user-avatar" aria-hidden="true">{{ userInitial }}</span>
            <span class="user-name">{{ userName }}</span>
            <span class="user-caret" aria-hidden="true">
              <Icon name="caret" />
            </span>
          </button>
          <div
            v-show="userOpen"
            id="userDropdown"
            class="user-dropdown"
            role="menu"
            aria-labelledby="userBtn"
          >
            <RouterLink to="/password" role="menuitem" @click="userOpen = false"
              >修改密码</RouterLink
            >
            <a href="/admin/logout" class="danger" role="menuitem" @click="logout">退出登录</a>
          </div>
        </div>
      </div>
    </div>
  </header>
  <div
    class="nav-overlay"
    id="navOverlay"
    :class="{ show: navOpen }"
    aria-hidden="true"
    @click="closeMobileNav"
  ></div>
</template>
