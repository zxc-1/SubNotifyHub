<script setup lang="ts">
// features/config/ConfigPage.vue —— 集成总线主页
// 旧版蓝本：templates/pages/admin_config.html (hub-hero + hub-shell + dirty-dock)
// 区块：.legacy-page-config > .hub-hero(live-indicator + title + 5 hub-metric + hub-saved-info + 应用变更) + .hub-shell(service-rail + workspace) + DirtyDock

import { computed, onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'

import ServiceRail from './components/ServiceRail.vue'
import DirtyDock from './components/DirtyDock.vue'
import EmbyPanel from './components/panels/EmbyPanel.vue'
import TmdbPanel from './components/panels/TmdbPanel.vue'
import WebhookPanel from './components/panels/WebhookPanel.vue'
import NotifierPanel from './components/panels/NotifierPanel.vue'
import TelegramPanel from './components/panels/TelegramPanel.vue'
import ForwardPanel from './components/panels/ForwardPanel.vue'
import Cloud115Panel from './components/panels/Cloud115Panel.vue'
import RapidPanel from './components/panels/RapidPanel.vue'
import HdhivePanel from './components/panels/HdhivePanel.vue'
import { useConfigStore } from './store'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { relativeTime } from './utils'

import '@/styles/shared-base.css'
import './config.css'
import './config-local-topbar.css'

const store = useConfigStore()
const toast = useToast()
const { confirm } = useConfirm()
const { activeService, loading, error, ready, services, dirtyCount, isDirty, saving, lastSavedAt } =
  storeToRefs(store)

const activePanel = computed(() => {
  switch (activeService.value) {
    case 'emby':
      return EmbyPanel
    case 'tmdb':
      return TmdbPanel
    case 'webhook':
      return WebhookPanel
    case 'notifier':
      return NotifierPanel
    case 'telegram':
      return TelegramPanel
    case 'forward':
      return ForwardPanel
    case 'cloud115':
      return Cloud115Panel
    case 'rapid':
      return RapidPanel
    case 'hdhive':
      return HdhivePanel
    default:
      return null
  }
})

const metricTotal = 9
const metricOk = computed(
  () => Object.values(services.value).filter((s) => s?.status === 'ok').length,
)
const metricWarn = computed(
  () =>
    Object.values(services.value).filter((s) => s?.status === 'warn' || s?.status === 'idle')
      .length,
)
const metricErr = computed(
  () => Object.values(services.value).filter((s) => s?.status === 'err').length,
)
const savedLabel = computed(() => (lastSavedAt.value ? relativeTime(lastSavedAt.value) : '从未'))

async function onApply(): Promise<void> {
  if (!isDirty.value || saving.value) return
  const count = dirtyCount.value
  const r = await store.saveConfig()
  if (r.ok) toast.success(`已保存 ${count} 处变更`)
  else toast.error(`保存失败：${r.detail ?? ''}`)
}

async function onDiscardHero(): Promise<void> {
  if (!isDirty.value) return
  const ok = await confirm({
    title: '放弃未保存的更改？',
    message: '所有当前服务的未保存改动都会被丢弃，且无法恢复。',
    okText: '放弃改动',
    danger: true,
  })
  if (!ok) return
  store.discard()
  toast.info('已放弃所有未保存改动')
}

function exportConfig(): void {
  const data = store.getConfigSnapshot()
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `config-${new Date().toISOString().slice(0, 10)}.json`
  a.click()
  URL.revokeObjectURL(url)
  toast.success('配置已导出')
}

function importConfig(): void {
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = '.json'
  input.onchange = async (e: Event) => {
    const file = (e.target as HTMLInputElement).files?.[0]
    if (!file) return
    try {
      const text = await file.text()
      const raw = JSON.parse(text)
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
        throw new Error('无效的配置文件（应为 JSON 对象）')
      }
      store.applyImportedConfig(raw)
      toast.success('配置已导入，请检查后保存')
    } catch (err: unknown) {
      toast.error(`导入失败：${err instanceof Error ? err.message : String(err)}`)
    }
  }
  input.click()
}

onMounted(() => {
  void store.loadConfig()
  // 后台并发探测各服务连接（与 legacy probeAllServices 行为一致）
  setTimeout(() => void store.probeAll(), 200)
})
onBeforeUnmount(() => {
  store.dispose()
})
</script>

<template>
  <div class="legacy-page legacy-page-config">
    <section class="hub-hero" aria-label="集成总线状态">
      <div class="hub-hero-content">
        <div class="hub-hero-left">
          <div class="live-indicator" aria-hidden="true">
            <span class="live-dot"></span>
            <span>LIVE</span>
          </div>
          <div class="hub-hero-title">
            <h1>集成总线</h1>
            <p>统一管理 Emby / TMDB / Telegram / 115 / Forward / HDHive 等服务连接</p>
          </div>
        </div>

        <div class="hub-metrics">
          <span class="hub-metric"
            ><b id="metricTotal">{{ metricTotal }}</b> 服务</span
          >
          <span class="hub-metric-divider" aria-hidden="true"></span>
          <span class="hub-metric ok"
            ><b id="metricOk">{{ metricOk }}</b> 在线</span
          >
          <span class="hub-metric-divider" aria-hidden="true"></span>
          <span class="hub-metric warn"
            ><b id="metricWarn">{{ metricWarn }}</b> 待测</span
          >
          <span class="hub-metric-divider" aria-hidden="true"></span>
          <span class="hub-metric err"
            ><b id="metricErr">{{ metricErr }}</b> 失败</span
          >
          <span class="hub-metric-divider" aria-hidden="true"></span>
          <span class="hub-metric dirty"
            ><b id="metricDirty">{{ dirtyCount }}</b> 待保存</span
          >
        </div>

        <div class="hub-hero-right">
          <div class="hub-hero-tools">
            <button
              type="button"
              class="config-local-btn"
              title="重新加载"
              aria-label="重新加载"
              @click="store.loadConfig()"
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
                <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                <polyline points="21 3 21 9 15 9" />
              </svg>
              <span>重载</span>
            </button>
            <button
              type="button"
              class="config-local-btn"
              title="导入配置"
              aria-label="导入配置"
              @click="importConfig"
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
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </svg>
              <span>导入</span>
            </button>
            <button
              type="button"
              class="config-local-btn"
              title="导出配置"
              aria-label="导出配置"
              @click="exportConfig"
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
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="17 8 12 3 7 8" />
                <line x1="12" y1="3" x2="12" y2="15" />
              </svg>
              <span>导出</span>
            </button>
          </div>
          <div class="hub-saved-info">
            <span>上次保存</span>
            <b id="hubSavedAt">{{ savedLabel }}</b>
          </div>
          <button
            class="btn btn-primary"
            id="btnApplyChanges"
            type="button"
            :disabled="!isDirty || saving"
            @click="onApply"
          >
            <svg
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              viewBox="0 0 24 24"
              aria-hidden="true"
            >
              <path d="M5 13l4 4L19 7" />
            </svg>
            {{ saving ? '保存中…' : '应用变更' }}
          </button>
        </div>
      </div>
    </section>

    <div v-if="error" class="hub-shell">
      <section class="workspace">
        <div class="empty-state">
          <h2>加载失败</h2>
          <p>{{ error }}</p>
          <button type="button" class="btn btn-secondary" @click="store.loadConfig()">重试</button>
        </div>
      </section>
    </div>
    <div v-else-if="loading && !ready" class="hub-shell">
      <section class="workspace">
        <div class="empty-state"><h2>加载配置…</h2></div>
      </section>
    </div>
    <main v-else class="hub-shell">
      <ServiceRail />
      <section class="workspace" id="workspace" aria-live="polite">
        <component :is="activePanel" v-if="activePanel" />
      </section>
    </main>

    <DirtyDock @discard="onDiscardHero" />
  </div>
</template>
