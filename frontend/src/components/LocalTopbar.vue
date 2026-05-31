<script setup lang="ts">
// components/LocalTopbar.vue —— 页内浮岛 topbar（壳层之外的第二层）
// 旧版蓝本：admin_hotlist.html / admin_config.html / admin_dedup.html / admin_crawler.html 的 .topbar > .topbar-inner
// 与全局 TopBar.vue 同时存在：壳层负责跨页导航，本组件负责当前页 brand/context/页内搜索/刷新/页内动作。
// 用 local-* 类前缀完全独立于 shell.css 的 .topbar 选择器，避免 cascade 冲突。

import { useCmdPalette } from '@/composables/useCmdPalette'
import { useSync } from '@/composables/useSync'
import { useTheme } from '@/composables/useTheme'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { formatCacheAge } from '@/utils/format'

interface Props {
  brand: string
  context?: string
  searchPlaceholder?: string
  syncTitle?: string
}
withDefaults(defineProps<Props>(), {
  context: '',
  searchPlaceholder: '搜索 / 跳转 / 命令',
  syncTitle: '点击刷新数据',
})

const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'search'): void
}>()

const cmd = useCmdPalette()
const { lastSyncTs, triggerRefresh } = useSync()
const { theme, toggleTheme } = useTheme()

const tick = ref(0)
let tid: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  tid = setInterval(() => (tick.value += 1), 30_000)
})
onBeforeUnmount(() => {
  if (tid) clearInterval(tid)
})

const syncCls = computed(() => {
  // eslint-disable-next-line @typescript-eslint/no-unused-expressions
  tick.value
  const min = Math.floor((Date.now() - lastSyncTs.value) / 60_000)
  if (min >= 30) return 'err'
  if (min >= 5) return 'warn'
  return 'ok'
})
const syncLabel = computed(() => {
  // eslint-disable-next-line @typescript-eslint/no-unused-expressions
  tick.value
  if (syncCls.value === 'ok') return `已同步 · ${formatCacheAge(lastSyncTs.value)}`
  return formatCacheAge(lastSyncTs.value)
})

function onSearchClick(): void {
  emit('search')
  cmd.open()
}
function onSyncClick(): void {
  emit('refresh')
  triggerRefresh()
}
</script>

<template>
  <header class="local-topbar" :aria-label="`${brand} 页内工具栏`">
    <div class="local-topbar-inner">
      <div class="local-brand">
        <span class="local-brand-dot" aria-hidden="true"></span>
        <span class="local-brand-text">{{ brand }}</span>
        <span v-if="context" class="local-brand-context">{{ context }}</span>
      </div>

      <button
        class="local-cmd-bar"
        type="button"
        :aria-label="`${searchPlaceholder}（⌘K）`"
        @click="onSearchClick"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
          <circle cx="11" cy="11" r="8" />
          <path d="M21 21l-4.35-4.35" />
        </svg>
        <span class="local-cmd-bar-text">{{ searchPlaceholder }}</span>
        <span class="local-kbd-hint">⌘K</span>
      </button>

      <button
        class="local-sync-pill"
        :class="`is-${syncCls}`"
        type="button"
        :title="syncTitle"
        aria-label="同步状态"
        aria-live="polite"
        @click="onSyncClick"
      >
        <span class="local-sync-dot" :class="syncCls" aria-hidden="true"></span>
        <span class="local-sync-text">{{ syncLabel }}</span>
      </button>

      <div class="local-topbar-actions">
        <button
          class="local-icon-btn local-theme-toggle"
          type="button"
          :title="theme === 'dark' ? '切换到亮色主题' : '切换到暗色主题'"
          :aria-label="theme === 'dark' ? '切换到亮色主题' : '切换到暗色主题'"
          @click="toggleTheme"
        >
          <svg
            v-if="theme === 'dark'"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
          </svg>
          <svg
            v-else
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="4" />
            <path d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707" />
          </svg>
        </button>
        <span class="local-actions-divider" aria-hidden="true"></span>
        <slot name="actions" />
      </div>
    </div>
  </header>
</template>
