<script setup lang="ts">
// components/SyncPill.vue —— 顶栏同步状态 pill
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useSync } from '@/composables/useSync'
import { formatCacheAge } from '@/utils/format'

const { lastSyncTs, triggerRefresh } = useSync()
const tick = ref(0)

let timer: number | undefined
onMounted(() => {
  timer = window.setInterval(() => tick.value++, 30_000)
})
onBeforeUnmount(() => {
  if (timer !== undefined) window.clearInterval(timer)
})

const cls = computed(() => {
  // eslint-disable-next-line @typescript-eslint/no-unused-expressions
  tick.value
  const min = Math.floor((Date.now() - lastSyncTs.value) / 60000)
  if (min >= 30) return 'err'
  if (min >= 5) return 'warn'
  return 'ok'
})

const label = computed(() => {
  // eslint-disable-next-line @typescript-eslint/no-unused-expressions
  tick.value
  if (cls.value === 'ok') return `已同步 · ${formatCacheAge(lastSyncTs.value)}`
  return formatCacheAge(lastSyncTs.value)
})
</script>

<template>
  <button
    class="sync-pill"
    :class="`is-${cls}`"
    type="button"
    :title="`上次同步：${new Date(lastSyncTs).toLocaleString('zh-CN')}（点击刷新）`"
    @click="triggerRefresh"
  >
    <span class="sync-dot" :class="cls" />
    <span class="sync-text">{{ label }}</span>
  </button>
</template>

<style scoped>
.sync-pill {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 32px;
  padding: 0 var(--space-3);
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  color: var(--text-muted);
  transition: all var(--motion-fast) var(--easing);
}
.sync-pill:hover {
  background: var(--surface-2);
  color: var(--text);
}
.sync-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-idle);
}
.sync-dot.ok {
  background: var(--state-success);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--state-success) 20%, transparent);
}
.sync-dot.warn {
  background: var(--state-warning);
}
.sync-dot.err {
  background: var(--state-error);
}
.is-warn {
  color: var(--state-warning);
}
.is-err {
  color: var(--state-error);
}
</style>
