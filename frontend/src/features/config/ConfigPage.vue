<script setup lang="ts">
// features/config/ConfigPage.vue —— 集成总线主页
// 结构：.legacy-page-config > .hub-shell(ServiceRail[含顶部工具：重载/导入/导出] + workspace) + DirtyDock
// 顶部大 hero 已删除：保存统一走右下 DirtyDock；全局动作（重载/导入/导出）下沉到 ServiceRail 顶部工具条。

import { computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { onBeforeRouteLeave, useRoute, type RouteLocationNormalized } from 'vue-router'

import ServiceRail from './components/ServiceRail.vue'
import Icon from '@/components/Icon.vue'
import DirtyDock from './components/DirtyDock.vue'
import UnreadableSecretsBanner from './components/UnreadableSecretsBanner.vue'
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
import type { ServiceId } from './api'

import '@/styles/shared-base.css'
import './config.css'
import './config-local-topbar.css'
import './config-panels.css'

const store = useConfigStore()
const toast = useToast()
const { confirm, choose } = useConfirm()
const { prompt } = usePrompt()
const { activeService, loading, error, ready, isDirty, saving, dirtyCount, services } = storeToRefs(store)
const route = useRoute()

// 别的页面用 /admin/config?service=<id> 直达某个服务面板（如秒传页的齿轮、失败任务的「去配置」）；
// 认不出的 id 不理会，停在当前面板。已在配置页时只换参数不会重新挂载，所以用 watch 而不是 onMounted。
watch(
  () => route.query.service,
  (raw) => {
    const id = typeof raw === 'string' ? raw : ''
    if (id && Object.prototype.hasOwnProperty.call(services.value, id)) store.setActiveService(id as ServiceId)
  },
  { immediate: true },
)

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

function onBeforeUnload(e: BeforeUnloadEvent): void {
  if (!isDirty.value) return
  e.preventDefault()
  e.returnValue = ''
}

// 关标签页由 beforeunload 拦；在应用内切到别的页面要在这里问：回来时 loadConfig 会用服务器上的配置
// 覆盖表单，没保存的改动就没了。正在保存时不问（保存会等到结果再提示）；去公开页（登录页：登录过期、
// 退出登录）也不问，免得和强制跳转卡住。
onBeforeRouteLeave(async (to: RouteLocationNormalized) => {
  if (!isDirty.value || saving.value) return true
  if (to.meta?.public === true) return true
  return await confirm({
    title: '离开配置页？',
    message: `有 ${dirtyCount.value} 处改动还没保存。离开后这些改动会丢掉，回来时显示的是服务器上的配置。`,
    okText: '放弃改动并离开',
    cancelText: '继续编辑',
    danger: true,
  })
})

async function reloadConfigWithDirtyGuard(): Promise<void> {
  if (isDirty.value) {
    const ok = await confirm({
      title: '重新加载配置？',
      message: '当前未保存改动会被服务器配置覆盖。请先应用变更，或确认放弃这些改动后重载。',
      okText: '放弃并重载',
      cancelText: '继续编辑',
      danger: true,
    })
    if (!ok) return
  }
  await store.loadConfig()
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
  // 是否含明文密钥：真实迁移需要明文，但属高危，二次确认。两个按钮是两种导出；点 × 或按 Esc 什么都不导。
  const choice = await choose({
    title: '导出含明文密钥？',
    message:
      '「含密钥导出」可以在另一个实例上完整迁移（含 Emby/115/Telegram 等密钥明文），文件里有敏感信息，请妥善保管；「仅脱敏导出」的密钥只有掩码，不能直接拿去迁移。',
    okText: '含密钥导出',
    cancelText: '仅脱敏导出',
    danger: true,
  })
  if (choice === 'dismiss') return
  const includeSecrets = choice === 'ok'

  // 含密钥时必须设口令（后端没口令会回 400）：明文密钥不能裸落地。
  let passphrase = ''
  if (includeSecrets) {
    const pw = await prompt({
      title: '设置导出口令',
      message: '用于 AES-256-GCM 加密导出文件，导入时需输入相同口令。含密钥导出必须设置口令。',
      placeholder: '输入口令',
      password: true,
      okText: '导出',
      danger: true,
    })
    if (pw === null) return // 用户取消
    passphrase = pw.trim()
    if (!passphrase) {
      toast.error('导出失败：含密钥导出必须设置口令')
      return
    }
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

      const result = await store.api.migration.import({
        file: raw,
        ...(passphrase ? { passphrase } : {}),
      })
      await store.loadConfig()
      const ignored = Array.isArray(result.ignored_fields) ? result.ignored_fields : []
      toast.success(
        ignored.length > 0
          ? `配置已导入并生效，已忽略 ${ignored.length} 个旧字段`
          : '配置已导入并生效',
      )
    } catch (err: unknown) {
      toast.error(`导入失败：${err instanceof Error ? err.message : String(err)}`)
    }
  }
  input.click()
}

onMounted(() => {
  window.addEventListener('beforeunload', onBeforeUnload)
  void store.loadConfig()
  void store.refreshDeadletterPending()
})
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', onBeforeUnload)
  store.dispose()
})
</script>

<template>
  <div class="legacy-page legacy-page-config">
    <div v-if="error" class="hub-shell hub-shell-single">
      <section class="workspace">
        <div class="empty-state">
          <h2>加载失败</h2>
          <p>{{ error }}</p>
          <button type="button" class="btn btn-secondary" @click="store.loadConfig()">重试</button>
        </div>
      </section>
    </div>
    <div v-else-if="loading && !ready" class="hub-shell hub-shell-single">
      <section class="workspace">
        <div class="empty-state"><h2>加载配置…</h2></div>
      </section>
    </div>
    <main v-else class="hub-shell">
      <ServiceRail>
        <template #toolbar>
          <button
            type="button"
            class="config-local-btn"
            title="重新加载配置"
            aria-label="重新加载配置"
            @click="reloadConfigWithDirtyGuard"
          >
            <Icon name="refresh" />
            <span>重载</span>
          </button>
          <button
            type="button"
            class="config-local-btn"
            title="导入配置"
            aria-label="导入配置"
            @click="importConfig"
          >
            <Icon name="import" />
            <span>导入</span>
          </button>
          <button
            type="button"
            class="config-local-btn"
            title="导出配置"
            aria-label="导出配置"
            @click="exportConfig"
          >
            <Icon name="export" />
            <span>导出</span>
          </button>
        </template>
      </ServiceRail>
      <section class="workspace" id="workspace" aria-live="polite">
        <UnreadableSecretsBanner />
        <component :is="activePanel" v-if="activePanel" />
      </section>
    </main>

    <DirtyDock @discard="onDiscardHero" />
  </div>
</template>

<style scoped>
/* hub-shell rail+workspace 两栏布局容器私有样式。--rail-w 全局变量继承不受 scoped 影响；
   ServiceRail 子组件 rail 样式各自 scoped。加载/失败态用 hub-shell-single 单列。 */
.hub-shell {
  display: grid;
  grid-template-columns: var(--rail-w) 1fr;
  gap: 18px;
  max-width: 1480px;
  margin: 24px auto 0;
  padding: 0 16px 96px;
  align-items: start;
}
.hub-shell-single {
  grid-template-columns: 1fr;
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
