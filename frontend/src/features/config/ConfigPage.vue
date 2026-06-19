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
import Cd2Panel from './components/panels/Cd2Panel.vue'
import HdhivePanel from './components/panels/HdhivePanel.vue'
import { useConfigStore } from './store'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { usePrompt } from '@/composables/usePrompt'
import { relativeTime } from './utils'

import '@/styles/shared-base.css'
import './config.css'
import './config-local-topbar.css'

const store = useConfigStore()
const toast = useToast()
const { confirm } = useConfirm()
const { prompt } = usePrompt()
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
    case 'cd2':
      return Cd2Panel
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

function downloadJson(obj: unknown, includesSecrets: boolean): void {
  const blob = new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  const tag = includesSecrets ? '-secrets' : ''
  a.href = url
  a.download = `subnotifyhub-config${tag}-${new Date().toISOString().slice(0, 10)}.json`
  a.click()
  URL.revokeObjectURL(url)
}

async function exportConfig(): Promise<void> {
  // 是否含明文密钥：真实迁移需要明文，但属高危，二次确认。
  const includeSecrets = await confirm({
    title: '导出含明文密钥？',
    message:
      '选择「含密钥」可在另一实例完整迁移（含 Emby/115/Telegram 等密钥明文）。该文件含敏感信息，请妥善保管。\n\n选择「取消」则仅导出脱敏配置（密钥显示为掩码，无法直接迁移）。',
    okText: '含密钥导出',
    cancelText: '仅脱敏导出',
    danger: true,
  })

  // 含密钥时强制口令加密，避免明文密钥裸落地。
  let passphrase = ''
  if (includeSecrets) {
    const pw = await prompt({
      title: '设置导出口令',
      message:
        '用于 AES-256-GCM 加密导出文件，导入时需输入相同口令。\n留空则不加密、直接明文导出（高危）。',
      placeholder: '输入口令，留空=不加密',
      password: true,
      okText: '导出',
      danger: true,
    })
    if (pw === null) return // 用户取消
    passphrase = pw.trim()
  }

  try {
    const res = await store.api.migration.export({
      include_secrets: includeSecrets,
      ...(passphrase ? { passphrase } : {}),
    })
    downloadJson(res.payload, includeSecrets)
    toast.success(res.encrypted ? '已导出（口令加密）' : '配置已导出')
  } catch (err: unknown) {
    toast.error(`导出失败：${err instanceof Error ? err.message : String(err)}`)
  }
}

function isEncryptedFile(obj: unknown): boolean {
  return (
    typeof obj === 'object' &&
    obj !== null &&
    (obj as Record<string, unknown>).alg === 'AES-256-GCM' &&
    'ciphertext' in (obj as Record<string, unknown>)
  )
}

function importConfig(): void {
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = '.json'
  input.onchange = async (e: Event) => {
    const file = (e.target as HTMLInputElement).files?.[0]
    if (!file) return
    try {
      const raw = JSON.parse(await file.text())
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
        throw new Error('无效的配置文件（应为 JSON 对象）')
      }

      const encrypted = isEncryptedFile(raw)
      let passphrase = ''
      if (encrypted) {
        const pw = await prompt({
          title: '输入导入口令',
          message: '该文件已加密，请输入导出时设置的口令。',
          placeholder: '输入口令',
          password: true,
          okText: '解密导入',
        })
        if (pw === null) return
        passphrase = pw.trim()
        if (!passphrase) {
          toast.error('导入失败：加密文件需要口令')
          return
        }
      }

      // 导入直接落库生效，先二次确认。
      const ok = await confirm({
        title: '确认导入并立即生效？',
        message: '导入的配置将直接保存到当前实例并热重载生效，覆盖同名字段。此操作无法自动撤销。',
        okText: '导入并生效',
        danger: true,
      })
      if (!ok) return

      await store.api.migration.import({
        file: raw,
        ...(passphrase ? { passphrase } : {}),
      })
      await store.loadConfig()
      toast.success('配置已导入并生效')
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

<style scoped>
/* LIVE Hero（原 config.css hero 段迁入，去掉 .legacy-page-config 前缀）。
   .hub-shell 容器与横切层(reduced-transparency / reduced-motion)保留在 config.css 全局层。 */
.hub-hero {
  max-width: 1480px;
  margin: 24px auto 0;
  padding: 18px 22px;
  background: var(--glass-bg);
  backdrop-filter: blur(20px) saturate(1.4);
  -webkit-backdrop-filter: blur(20px) saturate(1.4);
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  box-shadow: var(--shadow-md);
  position: relative;
  overflow: hidden;
}
.hub-hero::before {
  content: '';
  position: absolute;
  inset: 0;
  background:
    radial-gradient(400px 200px at 90% 0%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 60%),
    radial-gradient(300px 160px at 0% 100%, color-mix(in srgb, var(--accent-2) 8%, transparent), transparent 60%);
  pointer-events: none;
}
.hub-hero-content {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  flex-wrap: wrap;
}
.hub-hero-left {
  display: flex;
  align-items: center;
  gap: 16px;
}
.live-indicator {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  background: rgba(239, 68, 68, 0.1);
  border: 1px solid rgba(239, 68, 68, 0.32);
  border-radius: var(--radius-pill);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--state-error);
}
.live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--state-error);
  box-shadow: 0 0 8px rgba(239, 68, 68, 0.7);
  animation: pulseDot 1.4s infinite;
}
.hub-hero-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.hub-hero-title h1 {
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.01em;
  background: linear-gradient(135deg, var(--text-strong), var(--muted));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.hub-hero-title p {
  font-size: var(--fs-sm);
  color: var(--muted);
}
.hub-metrics {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
.hub-metric {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.hub-metric b {
  font-size: 18px;
  font-weight: 700;
  color: var(--text-strong);
  letter-spacing: -0.01em;
}
.hub-metric.ok b {
  color: var(--state-success);
}
.hub-metric.warn b {
  color: var(--state-warning);
}
.hub-metric.err b {
  color: var(--state-error);
}
.hub-metric.dirty b {
  color: var(--accent-text);
}
.hub-metric-divider {
  width: 1px;
  height: 16px;
  background: var(--border);
}
.hub-hero-right {
  display: flex;
  align-items: center;
  gap: 14px;
}
.hub-saved-info {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  font-size: var(--fs-sm);
  color: var(--faint);
}
.hub-saved-info b {
  color: var(--muted);
  font-weight: 600;
}
@media (max-width: 720px) {
  .hub-hero {
    margin: 16px 12px 0;
    padding: 14px 16px;
  }
  .hub-hero-content {
    flex-direction: column;
    align-items: stretch;
  }
  .hub-hero-right {
    justify-content: space-between;
  }
}
@media (max-width: 480px) {
  .hub-hero {
    margin: 12px 8px 0;
    padding: 12px;
  }
}
/* hub-shell rail+workspace 两栏布局容器私有样式（从 config.css 迁入）。--rail-w 全局变量继承不受 scoped 影响；ServiceRail 子组件 rail 样式各自 scoped。 */
.hub-shell {
  display: grid;
  grid-template-columns: var(--rail-w) 1fr;
  gap: 18px;
  max-width: 1480px;
  margin: 18px auto 0;
  padding: 0 16px 96px;
  align-items: start;
}
@media (max-width: 920px) {
  .hub-shell {
    grid-template-columns: 1fr;
    gap: 12px;
    padding: 0 12px 120px;
  }
}
@media (max-width: 480px) {
  .hub-shell {
    padding: 0 8px 120px;
  }
}
</style>
