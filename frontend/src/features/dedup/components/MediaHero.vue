<script setup lang="ts">
// features/dedup/components/MediaHero.vue —— 媒体管理统一 hero
// 「热榜 / 去重」模块分段（位置 1，紧贴标题）；KPI 与主操作随当前模块自适应。
// 约束：仅本组件可改，下方 tab-seg（DedupTabSeg / 热榜 tab）保持不动。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useDedupStore } from '../store'
import { useHotlistStore } from '../../hotlist/store'
import { useRapidStore } from '../../rapid/store'
import { formatBytes, formatNumber } from '../utils'
import { isRunningTask } from '../../rapid/utils'
import type { ScanTarget } from '../api'
import { useToast } from '@/composables/useToast'

const dedup = useDedupStore()
const hotlist = useHotlistStore()
const rapid = useRapidStore()
const { kpi, scan } = storeToRefs(dedup)
const { subs } = storeToRefs(hotlist)
const { list: rapidList } = storeToRefs(rapid)
const toast = useToast()
const route = useRoute()
const router = useRouter()

// —— 当前模块：优先 route.meta.group，回退按路径推导 ——
type Group = 'subs' | 'media' | 'rapid'
const SUBS_PREFIXES = [
  '/admin/hotlist',
  '/admin/dedup/subs',
  '/admin/dedup/builtins',
  '/admin/dedup/defaults',
]
const group = computed<Group>(() => {
  const g = route.meta?.group as string | undefined
  if (g === 'subs' || g === 'media' || g === 'rapid') return g
  if (route.path.startsWith('/admin/rapid')) return 'rapid'
  return SUBS_PREFIXES.some((p) => route.path.startsWith(p)) ? 'subs' : 'media'
})

const MODULE_PATH: Record<Group, string> = {
  subs: '/admin/hotlist',
  media: '/admin/dedup',
  rapid: '/admin/rapid',
}
function gotoModule(target: Group): void {
  if (target === group.value) return
  void router.push(MODULE_PATH[target])
}

// —— 热榜 KPI ——
const subsTotal = computed(() => subs.value.length)
const subsActive = computed(
  () => subs.value.filter((s) => (s.filters?.notify_new_items ?? true) !== false).length,
)

// —— 秒传 KPI ——
const rapidTotal = computed(() => rapidList.value.items.length)
const rapidRunning = computed(
  () => rapidList.value.items.filter((t) => isRunningTask(String(t.status))).length,
)

function refresh(): void {
  if (group.value === 'subs') void hotlist.loadList()
  else if (group.value === 'rapid') void rapid.loadTasks()
  else void dedup.loadGroups()
}

function gotoRapidConfig(): void {
  if (route.path.startsWith('/admin/config')) return
  void router.push('/admin/config')
}

function openAddSub(): void {
  hotlist.openAddModal()
}

function gotoSettings(): void {
  if (route.path.startsWith('/admin/dedup/settings')) return
  void router.push('/admin/dedup/settings')
}

// —— 去重扫描（保留 .hero-cta* 结构与 data-target，e2e 依赖）——
const TARGETS: Array<{ id: ScanTarget; label: string }> = [
  { id: '115', label: '115 网盘' },
  { id: 'emby', label: 'Emby 媒体库' },
  { id: 'all', label: '全部 (115 + Emby)' },
]

const running = computed(() => scan.value.status === 'running' || scan.value.status === 'queued')

const ctaLabel = computed(() => {
  const t = TARGETS.find((x) => x.id === scan.value.target)
  return `开始扫描 · ${t ? t.label : '全部'}`
})

const popoverOpen = ref(false)
const rootEl = ref<HTMLElement | null>(null)

function togglePopover(e: MouseEvent): void {
  e.stopPropagation()
  popoverOpen.value = !popoverOpen.value
}

async function startScan(target: ScanTarget): Promise<void> {
  scan.value.target = target
  popoverOpen.value = false
  try {
    await dedup.startScan(target)
    toast.success('扫描已启动')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '扫描启动失败')
  }
}

function onDocumentClick(e: MouseEvent): void {
  if (!popoverOpen.value) return
  if (rootEl.value && rootEl.value.contains(e.target as Node)) return
  popoverOpen.value = false
}

onMounted(() => {
  if (typeof document !== 'undefined') document.addEventListener('click', onDocumentClick)
})
onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.removeEventListener('click', onDocumentClick)
})
</script>

<template>
  <section ref="rootEl" class="media-hero" :data-group="group" aria-label="媒体管理">
    <div class="mh-row">
      <!-- 段1：标题 + 模块分段（位置 1，紧贴标题） -->
      <div class="mh-id">
        <h1>媒体管理</h1>
        <div class="mh-modseg" role="tablist" aria-label="模块切换">
          <button
            type="button"
            role="tab"
            class="mh-mod"
            :class="{ on: group === 'subs' }"
            :aria-selected="group === 'subs' ? 'true' : 'false'"
            @click="gotoModule('subs')"
          >
            热榜<span class="mh-mod-c">{{ subsTotal }}</span>
          </button>
          <button
            type="button"
            role="tab"
            class="mh-mod"
            :class="{ on: group === 'media' }"
            :aria-selected="group === 'media' ? 'true' : 'false'"
            @click="gotoModule('media')"
          >
            去重<span class="mh-mod-c">{{ formatNumber(kpi.groups) }}</span>
          </button>
          <button
            type="button"
            role="tab"
            class="mh-mod"
            :class="{ on: group === 'rapid' }"
            :aria-selected="group === 'rapid' ? 'true' : 'false'"
            @click="gotoModule('rapid')"
          >
            秒传<span class="mh-mod-c">{{ rapidTotal }}</span>
          </button>
        </div>
      </div>

      <!-- 段2：状态摘要 + 操作区 -->
      <div class="mh-acts">
        <div v-show="group === 'media' && running" class="live-indicator">
          <span class="live-dot" />
          <span>SCANNING</span>
        </div>

        <p v-if="group === 'subs'" class="mh-stat">
          <b>{{ subsActive }}</b> 活跃 · 共 <b>{{ subsTotal }}</b> 订阅
        </p>
        <p v-else-if="group === 'rapid'" class="mh-stat">
          <b>{{ rapidRunning }}</b> 进行中 · 共 <b>{{ rapidTotal }}</b> 任务
        </p>
        <p v-else class="mh-stat">
          <b>{{ formatNumber(kpi.files) }}</b> 重复文件 · 可释
          <b>{{ formatBytes(kpi.reclaimable) }}</b>
        </p>

        <button
          type="button"
          class="icon-btn"
          title="刷新数据"
          aria-label="刷新数据"
          @click="refresh"
        >
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path d="M21 12a9 9 0 1 1-2.64-6.36" />
            <polyline points="21 3 21 9 15 9" />
          </svg>
        </button>
        <button
          v-if="group !== 'rapid'"
          type="button"
          class="icon-btn"
          title="设置"
          aria-label="设置"
          @click="gotoSettings"
        >
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="3" />
            <path
              d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"
            />
          </svg>
        </button>

        <!-- 主操作：热榜 = 添加订阅；去重 = 扫描（保留 .hero-cta* 结构供 e2e） -->
        <button v-if="group === 'subs'" type="button" class="btn btn-primary" @click="openAddSub">
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          <span>添加订阅</span>
        </button>
        <button
          v-else-if="group === 'rapid'"
          type="button"
          class="btn btn-primary"
          @click="gotoRapidConfig"
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="3" />
            <path
              d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"
            />
          </svg>
          <span>去配置</span>
        </button>
        <div v-else class="hero-cta" :class="{ open: popoverOpen }">
          <button type="button" class="btn btn-primary" @click="startScan(scan.target)">
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <span>{{ ctaLabel }}</span>
          </button>
          <button
            type="button"
            class="hero-cta-split"
            aria-label="选择扫描目标"
            @click="togglePopover"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <polyline points="6 9 12 15 18 9" />
            </svg>
          </button>
          <div class="popover" role="menu">
            <button
              v-for="t in TARGETS"
              :key="t.id"
              type="button"
              class="hero-cta-target-row"
              :data-target="t.id"
              @click="startScan(t.id)"
            >
              <span class="hero-cta-target-label">{{ t.label }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 统一 hero —— 自包含布局，不依赖 .legacy-page-* 外壳；原子样式（.btn/.icon-btn/.hero-cta/.popover）由页面 CSS 提供 */
.media-hero {
  margin: 24px 16px 18px;
  max-width: 1400px;
  margin-left: auto;
  margin-right: auto;
  padding: 20px 28px;
  background:
    radial-gradient(800px 280px at 0% 50%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 70%),
    radial-gradient(800px 280px at 100% 50%, color-mix(in srgb, var(--accent-2) 7%, transparent), transparent 70%),
    var(--surface-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-sm);
}
.mh-row {
  display: flex;
  align-items: center;
  gap: 24px;
}
.mh-id {
  display: flex;
  align-items: center;
  gap: 16px;
  min-width: 0;
}
.mh-id h1 {
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.4px;
  line-height: 1.2;
  white-space: nowrap;
  background: linear-gradient(
    135deg,
    var(--hero-grad-start, var(--text)) 0%,
    var(--hero-grad-end, var(--muted)) 100%
  );
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.mh-modseg {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  background: rgba(0, 0, 0, 0.22);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}
.mh-mod {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 18px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-md);
  font-weight: 550;
  color: var(--muted);
  cursor: pointer;
  border: none;
  background: transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.mh-mod:hover {
  color: var(--text);
}
.mh-mod.on {
  background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 18%, transparent), color-mix(in srgb, var(--accent-2) 10%, transparent));
  color: var(--text);
  font-weight: 600;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 32%, transparent);
}
.mh-mod-c {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.mh-mod.on .mh-mod-c {
  color: var(--accent-text);
}
.mh-acts {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: auto;
}
.mh-stat {
  font-size: var(--fs-base);
  color: var(--faint);
  white-space: nowrap;
}
.mh-stat b {
  color: var(--text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 1024px) {
  .mh-row {
    flex-wrap: wrap;
  }
  .mh-acts {
    width: 100%;
    flex-wrap: wrap;
  }
  .mh-stat {
    order: -1;
  }
}
@media (max-width: 768px) {
  .media-hero {
    margin: 16px 8px 16px;
    padding: 16px 18px;
  }
  .mh-id {
    flex-wrap: wrap;
    gap: 10px;
  }
  .mh-id h1 {
    font-size: 20px;
  }
}

/* —— hero 私有样式（原 dedup.css hero 段迁入，去 .legacy-page-dedup 前缀）——
   留在全局 dedup.css 的：@keyframes livePulse（monitor .msh-live .live-dot 亦引用）、
   base .popover 原子（FilterChip 共享）。本组件覆盖规则用 .media-hero 前缀提升特异性，
   确保盖过全局 base .popover，不依赖 CSS 注入顺序。 */
.live-indicator {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px 3px 8px;
  background: rgba(34, 197, 94, 0.12);
  border: 1px solid rgba(34, 197, 94, 0.32);
  border-radius: var(--radius-pill);
  color: var(--state-success);
  font-size: var(--fs-xs);
  font-weight: 700;
  letter-spacing: 0.6px;
  width: fit-content;
}
.live-indicator .live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--state-success);
  box-shadow: 0 0 8px rgba(34, 197, 94, 0.6);
  animation: livePulse 1.6s ease-in-out infinite;
}
.hero-cta {
  position: relative;
  display: inline-flex;
  align-items: stretch;
}
.hero-cta :deep(.btn-primary) {
  padding-right: 14px;
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
.hero-cta-split {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 40px;
  width: 38px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: var(--text-on-accent);
  border-top-right-radius: var(--radius-sm);
  border-bottom-right-radius: var(--radius-sm);
  box-shadow: 0 4px 12px var(--accent-glow);
  position: relative;
  cursor: pointer;
  transition: filter var(--motion-fast) var(--easing);
}
.hero-cta-split::before {
  content: '';
  position: absolute;
  left: 0;
  top: 8px;
  bottom: 8px;
  width: 1px;
  background: rgba(255, 255, 255, 0.25);
}
.hero-cta-split:hover {
  filter: brightness(1.06);
}
.hero-cta-split svg {
  width: 14px;
  height: 14px;
}
.media-hero .hero-cta :deep(.popover) {
  top: calc(100% + 8px);
  right: 0;
  left: auto;
  min-width: 220px;
}
.media-hero .hero-cta.open :deep(.popover) {
  display: flex;
}
.hero-cta-target-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  color: var(--muted);
  transition: all var(--motion-fast) var(--easing);
}
.hero-cta-target-row:hover {
  background: color-mix(in srgb, var(--accent) 10%, transparent);
  color: var(--text);
}
</style>
