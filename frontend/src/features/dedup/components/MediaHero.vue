<script setup lang="ts">
// features/dedup/components/MediaHero.vue —— 3 个 dedup 子页共享的 hero
// 旧版蓝本：templates/pages/admin_dedup.html .media-hero + static/admin_dedup/src/components/heroStatus.js

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import LocalTopbar from '@/components/LocalTopbar.vue'
import { useDedupStore } from '../store'
import { formatBytes, formatNumber, relativeTime } from '../utils'
import type { ScanTarget } from '../api'
import { useToast } from '@/composables/useToast'

const store = useDedupStore()
const { kpi, scan } = storeToRefs(store)
const toast = useToast()
const route = useRoute()
const router = useRouter()

const brandContext = computed(() => {
  if (route.path.startsWith('/admin/dedup/monitor')) return 'MONITOR'
  if (route.path.startsWith('/admin/dedup/settings')) return 'SETTINGS'
  if (route.path.startsWith('/admin/rapid')) return 'RAPID'
  return 'DUPLICATES'
})

function refreshDedup(): void {
  void store.loadGroups()
}

function gotoSettings(): void {
  if (route.path.startsWith('/admin/dedup/settings')) return
  void router.push('/admin/dedup/settings')
}

const TARGETS: Array<{ id: ScanTarget; label: string }> = [
  { id: '115', label: '115 网盘' },
  { id: 'emby', label: 'Emby 媒体库' },
  { id: 'all', label: '全部 (115 + Emby)' },
]

const running = computed(
  () => scan.value.status === 'running' || scan.value.status === 'queued',
)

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
    await store.startScan(target)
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
  if (typeof document !== 'undefined') {
    document.addEventListener('click', onDocumentClick)
  }
})
onBeforeUnmount(() => {
  if (typeof document !== 'undefined') {
    document.removeEventListener('click', onDocumentClick)
  }
})
</script>

<template>
  <div class="media-hero-root" style="display: contents">
    <LocalTopbar
      brand="MEDIA"
      :context="brandContext"
      search-placeholder="搜索 / 跳转 / 命令"
      sync-title="点击刷新数据"
      @refresh="refreshDedup"
    >
      <template #actions>
        <button
          type="button"
          class="local-icon-btn"
          title="设置"
          aria-label="设置"
          @click="gotoSettings"
        >
          <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
          </svg>
        </button>
      </template>
    </LocalTopbar>

    <section class="media-hero" aria-label="媒体管理状态">
      <div class="hero-left">
        <div v-show="running" class="live-indicator" id="heroLive">
          <span class="live-dot" />
          <span>SCANNING</span>
        </div>
        <div class="hero-title">
          <h1>媒体管理</h1>
          <p>重复清理 · 入库监控 · 自动化运维</p>
        </div>
        <div class="hero-kpis">
          <div class="hero-kpi">
            <div class="hero-kpi-label">重复组</div>
            <div class="hero-kpi-value"><span>{{ formatNumber(kpi.groups) }}</span></div>
          </div>
          <div class="hero-kpi">
            <div class="hero-kpi-label">重复文件</div>
            <div class="hero-kpi-value"><span>{{ formatNumber(kpi.files) }}</span></div>
          </div>
          <div class="hero-kpi releasable">
            <div class="hero-kpi-label">可释空间</div>
            <div class="hero-kpi-value"><span>{{ formatBytes(kpi.reclaimable) }}</span></div>
          </div>
          <div class="hero-kpi">
            <div class="hero-kpi-label">最近扫描</div>
            <div class="hero-kpi-value">
              <span>{{ kpi.last_scan_at ? relativeTime(kpi.last_scan_at) : '从未' }}</span>
            </div>
          </div>
        </div>
      </div>
      <div class="hero-right">
        <div
          id="heroCta"
          ref="rootEl"
          class="hero-cta"
          :class="{ open: popoverOpen }"
        >
          <button
            type="button"
            class="btn btn-primary"
            id="heroCtaMain"
            @click="startScan(scan.target)"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <span>{{ ctaLabel }}</span>
          </button>
          <button
            type="button"
            class="hero-cta-split"
            id="heroCtaSplit"
            aria-label="选择扫描目标"
            @click="togglePopover"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <polyline points="6 9 12 15 18 9" />
            </svg>
          </button>
          <div class="popover" id="heroCtaPopover" role="menu">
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
    </section>
  </div>
</template>
