<script setup lang="ts">
// features/dedup/components/ScanActions.vue —— 重复清理页头的主操作：规则模板 + 扫描（分体按钮选扫描范围）
// 原来住在 FilterBar 第一行；页头统一后放进 MediaShell 的 actions 插槽。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import { useDedupStore } from '../store'
import { isTerminalScan } from '../utils'
import type { ScanStatus, ScanTarget } from '../api'
import RuleTemplatesModal from './RuleTemplatesModal.vue'

const store = useDedupStore()
const toast = useToast()

const TARGETS: Array<{ id: ScanTarget; label: string }> = [
  { id: 'all', label: '全部（115 + Emby）' },
  { id: '115', label: '115 网盘' },
  { id: 'emby', label: 'Emby 媒体库' },
]

// 扫描进行中：非空闲且非终态。禁用按钮，避免重复点击发起两个任务扫同一库。
const scanning = computed(() => {
  const status = String(store.scan.status ?? '').toLowerCase()
  if (status === 'idle' || status === '') return false
  return !isTerminalScan(store.scan as unknown as ScanStatus)
})

const menuOpen = ref(false)
const rootRef = ref<HTMLElement | null>(null)
const rulesOpen = ref(false)

async function startScan(target: ScanTarget): Promise<void> {
  menuOpen.value = false
  // 前置守卫：扫描进行中直接忽略（后端也有并发闸兜底）
  if (scanning.value) {
    toast.info('扫描进行中，请等待当前任务完成')
    return
  }
  try {
    await store.startScan(target)
    toast.success('扫描已启动')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '扫描启动失败')
  }
}

function onDocClick(e: MouseEvent): void {
  if (menuOpen.value && rootRef.value && !rootRef.value.contains(e.target as Node)) menuOpen.value = false
}
function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape') menuOpen.value = false
}
onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))
</script>

<template>
  <button type="button" class="m-btn m-btn-glass" data-act="open-rules" @click="rulesOpen = true">
    <Icon name="layers" :size="15" />
    <span>规则</span>
  </button>

  <div ref="rootRef" class="scan-cta" @keydown="onKeydown">
    <button
      type="button"
      class="m-btn m-btn-primary scan-cta-main"
      :disabled="scanning"
      @click="startScan(store.scan.target)"
    >
      <Icon name="search" :size="15" />
      <span>{{ scanning ? '扫描中…' : '开始扫描' }}</span>
    </button>
    <button
      type="button"
      class="m-btn m-btn-primary scan-cta-split hero-cta-split"
      aria-label="选择扫描范围"
      aria-haspopup="menu"
      :aria-expanded="menuOpen"
      :disabled="scanning"
      @click.stop="menuOpen = !menuOpen"
    >
      <Icon name="caret" :size="15" />
    </button>
    <div v-if="menuOpen" class="scan-cta-menu" role="menu" aria-label="扫描范围">
      <button
        v-for="t in TARGETS"
        :key="t.id"
        type="button"
        role="menuitemradio"
        class="scan-cta-row hero-cta-target-row"
        :class="{ 'is-current': store.scan.target === t.id }"
        :aria-checked="store.scan.target === t.id"
        :data-target="t.id"
        @click="startScan(t.id)"
      >
        <span>扫描 {{ t.label }}</span>
        <Icon v-if="store.scan.target === t.id" name="check" :size="14" />
      </button>
    </div>
  </div>

  <RuleTemplatesModal :open="rulesOpen" @close="rulesOpen = false" />
</template>

<style scoped>
.scan-cta {
  position: relative;
  display: inline-flex;
}
.scan-cta-main {
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
.scan-cta-split {
  padding: 0 10px;
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
  border-left: 1px solid rgba(0, 0, 0, 0.18);
}
.scan-cta-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: var(--z-popover);
  min-width: 220px;
  padding: 4px;
  border-radius: var(--radius-md);
  background: var(--m-glass);
  border: 1px solid var(--m-line-2);
  box-shadow: var(--shadow-md);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
}
.scan-cta-row {
  width: 100%;
  height: 36px;
  padding: 0 12px;
  border-radius: var(--radius-sm);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font: inherit;
  font-size: var(--fs-base);
  color: var(--m-text-2);
  background: none;
  border: 0;
  cursor: pointer;
  text-align: left;
}
.scan-cta-row:hover,
.scan-cta-row:focus-visible {
  color: var(--m-text);
  background: var(--m-fill-2);
  outline: none;
}
.scan-cta-row.is-current {
  color: var(--m-text);
  font-weight: 600;
}
@media (max-width: 768px) {
  [data-act='open-rules'] span {
    display: none;
  }
}
</style>
