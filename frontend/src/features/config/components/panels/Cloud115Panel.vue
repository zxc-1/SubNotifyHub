<script setup lang="ts">
// features/config/components/panels/Cloud115Panel.vue —— 115 网盘
// 旧版蓝本：static/admin_config/src/pages/cloud115.js render() + templates/pages/admin_config.html #cloud115QrModal

import { onBeforeUnmount, ref, watch } from 'vue'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDialogA11y } from '@/composables/useDialogA11y'
import { useWebSocket } from '@/composables/useWebSocket'
import type { Cloud115QrPoll } from '../../api'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSegment from '../FieldSegment.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()
const { confirm } = useConfirm()
const ws = useWebSocket()

const CLOUD_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>`
const QR_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><line x1="14" y1="14" x2="14" y2="21"/><line x1="18" y1="14" x2="21" y2="14"/><line x1="14" y1="18" x2="18" y2="18"/><line x1="18" y1="18" x2="18" y2="21"/></svg>`

const QR_APP_OPTIONS = [
  { value: 'alipaymini', label: '支付宝小程序' },
  { value: 'web', label: 'Web 浏览器' },
  { value: 'android', label: 'Android' },
  { value: 'ios', label: 'iOS' },
]
const DUP_MODE_OPTIONS = [
  { value: '', label: '默认' },
  { value: 'count', label: '计数模式' },
  { value: 'window', label: '时间窗口模式' },
]

async function onTest(): Promise<void> {
  store.setServiceState('cloud115', { status: 'loading' })
  const t0 = performance.now()
  try {
    const data = (await store.api.tests.cloud115()) as { uid?: string | number; message?: string }
    const ms = performance.now() - t0
    const uid = data?.uid ? `UID=${data.uid}` : '在线'
    store.setServiceState('cloud115', { status: 'ok', latency_ms: ms, message: uid })
    toast.success(`115 云盘可用 · ${uid}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('cloud115', { status: 'err', message: msg })
    toast.error(`115 云盘不可用：${msg}`)
  }
}

const mhSyncing = ref(false)

// MediaHelp 未配置（缺 BASE/TOKEN）时后端返回的 detail 关键字。
function isMediahelpNotConfigured(detail: string): boolean {
  return detail.includes('MEDIAHELP_BASE') || detail.includes('MEDIAHELP_TOKEN')
}

// 未配置时弹确认框：点「去配置」切换到 Forward(MediaHelp) 面板，点「取消」留在原地。
async function promptGoConfigureMediahelp(detail: string): Promise<void> {
  const go = await confirm({
    title: '尚未配置 MediaHelp',
    message: `${detail}。是否前往配置？`,
    okText: '去配置',
    cancelText: '取消',
  })
  if (go) store.setActiveService('forward')
}

// 从 MediaHelp 拉取默认 115 账号的 cookie，探活通过后填入表单（与扫码一致，需点保存生效）。
async function syncFromMediahelp(): Promise<void> {
  if (mhSyncing.value) return
  mhSyncing.value = true
  try {
    const data = await store.api.cloud115.syncFromMediahelp()
    const detail = String(data.detail ?? '').trim()
    if (data.ok === false) {
      if (isMediahelpNotConfigured(detail)) {
        await promptGoConfigureMediahelp(detail)
      } else {
        toast.error(detail || '从 MediaHelp 同步失败')
      }
      return
    }
    const cookie = String(data.cookie ?? '').trim()
    if (!cookie) {
      toast.error(detail || '未从 MediaHelp 获取到 115 Cookie')
      return
    }
    store.setField('cloud115_cookie', cookie)
    const name = data.account_name ? `（${data.account_name}）` : ''
    toast.success(`已从 MediaHelp 同步 115 Cookie${name}，请点击保存`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '同步失败'
    toast.error(`从 MediaHelp 同步失败：${msg}`)
  } finally {
    mhSyncing.value = false
  }
}

// ============ QR 扫码登录 ============

const qrOpen = ref(false)
const qrImage = ref<string>('')
const qrStatus = ref<string>('')
let qrAborted = false
let qrSessionId = 0
let qrPollTimer: ReturnType<typeof setTimeout> | null = null
let qrWsUnsubscribe: (() => void) | null = null
let qrWsDegradedUnsubscribe: (() => void) | null = null

function stopQrPolling(): void {
  if (qrPollTimer != null) {
    clearTimeout(qrPollTimer)
    qrPollTimer = null
  }
}

function cleanupQrRealtime(): void {
  stopQrPolling()
  if (qrWsUnsubscribe != null) {
    qrWsUnsubscribe()
    qrWsUnsubscribe = null
  }
  if (qrWsDegradedUnsubscribe != null) {
    qrWsDegradedUnsubscribe()
    qrWsDegradedUnsubscribe = null
  }
}

function closeQr(): void {
  qrAborted = true
  cleanupQrRealtime()
  qrOpen.value = false
}

const qrModalRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => qrOpen.value,
  container: qrModalRef,
  onClose: closeQr,
  lockScroll: false,
})

watch(qrOpen, (open) => {
  if (typeof document === 'undefined') return
  document.body.classList.toggle('modal-open', open)
})

onBeforeUnmount(() => {
  qrAborted = true
  cleanupQrRealtime()
  if (typeof document !== 'undefined') document.body.classList.remove('modal-open')
})

function applyQrPayload(payload: Cloud115QrPoll): boolean {
  const st = Number(payload.status ?? 0)
  const detail = String(payload.detail ?? payload.message ?? '')
  const cookie = String(payload.cookie ?? '')

  if (st === 2 && cookie) {
    store.setField('cloud115_cookie', cookie)
    qrStatus.value = '扫码成功，Cookie 已自动填入（请点击保存）'
    toast.success('扫码成功，Cookie 已填入')
    cleanupQrRealtime()
    qrOpen.value = false
    return true
  }
  if (st === 2 && !cookie) {
    qrStatus.value = `扫码完成，但未拿到 Cookie：${detail || 'unknown'}`
    toast.error('扫码完成但未获取到 Cookie')
    cleanupQrRealtime()
    return true
  }
  if (st === -1 || st === -2) {
    qrStatus.value = `扫码失败：${detail || '已过期/已取消'}`
    toast.error(`扫码失败：${detail || '已过期/已取消'}`)
    cleanupQrRealtime()
    return true
  }
  if (detail) qrStatus.value = detail
  return false
}

async function openQrLogin(): Promise<void> {
  cleanupQrRealtime()
  qrAborted = false
  qrSessionId += 1
  const session = qrSessionId
  qrOpen.value = true
  qrImage.value = ''
  qrStatus.value = '正在生成二维码…'

  const app = String(store.current.cloud115_qr_app ?? 'alipaymini').trim() || 'alipaymini'

  let qid = ''
  let channel = ''
  let qtoken = ''
  try {
    const data = await store.api.cloud115.startQr(app)
    if (qrAborted || session !== qrSessionId) return
    qid = String(data.qid ?? '')
    qtoken = String(data.qtoken ?? '')
    channel = String(data.channel ?? '')
    if (data.png_base64) qrImage.value = 'data:image/png;base64,' + String(data.png_base64)
    else if (data.image) qrImage.value = String(data.image)
    qrStatus.value = '请使用 115 App 扫码（二维码有效期较短，请尽快完成）'
  } catch (err) {
    if (qrAborted || session !== qrSessionId) return
    const msg = err instanceof Error ? err.message : '生成失败'
    qrStatus.value = `生成二维码失败：${msg}`
    toast.error(`扫码登录失败：${msg}`)
    return
  }

  if (!qid) {
    qrStatus.value = '生成二维码失败：未获取到 qid'
    toast.error('扫码登录失败：未获取到 qid')
    return
  }

  // 优先使用后端返回的 channel，fallback 到硬拼（兼容旧版本后端）
  const wsChannel = channel || `config.cloud115.qr.${qid}`

  // WebSocket 降级：如果 ws 已标记 degraded，直接启动轮询 fallback
  if (ws.state.degraded) {
    qrStatus.value = '实时推送不可用，使用轮询模式…'
    startQrPolling(qid, qtoken, session)
    return
  }

  // 订阅 WebSocket 频道接收实时状态
  qrWsUnsubscribe = ws.subscribe(wsChannel, (event) => {
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    applyQrPayload(event?.data ?? {})
  })

  qrWsDegradedUnsubscribe = ws.onDegradedChange((degraded) => {
    if (!degraded || qrAborted || session !== qrSessionId || !qrOpen.value) return
    stopQrPolling()
    qrStatus.value = '实时推送中断，切换到轮询模式…'
    startQrPolling(qid, qtoken, session)
  })

  // 监听关闭事件
  const stopWatch = watch(qrOpen, (open) => {
    if (!open && session === qrSessionId) {
      cleanupQrRealtime()
      stopWatch()
    }
  })

  // 超时保护（2 分钟）
  setTimeout(
    () => {
      if (!qrAborted && session === qrSessionId && qrOpen.value) {
        qrStatus.value = '扫码超时，请关闭后重试'
        cleanupQrRealtime()
      }
    },
    2 * 60 * 1000,
  )

  // 即使 WebSocket 连接未显式降级，也可能因为频道订阅/服务端推送缺失而收不到扫码状态。
  // 2 秒内没有实时事件时启动轮询兜底；若实时事件先返回，cleanupQrRealtime 会取消该 timer。
  qrPollTimer = setTimeout(() => {
    qrPollTimer = null
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    qrStatus.value = '实时推送未返回，使用轮询模式…'
    startQrPolling(qid, qtoken, session)
  }, 2000)
}

// 轮询 fallback（WebSocket 降级时使用）
function startQrPolling(qid: string, qtoken: string, session: number): void {
  if (qrPollTimer != null) return
  const pollInterval = 2000
  let pollCount = 0
  const maxPolls = 60 // 2 分钟超时

  const poll = async () => {
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    if (pollCount >= maxPolls) {
      qrStatus.value = '轮询超时，请关闭后重试'
      stopQrPolling()
      return
    }

    pollCount++
    try {
      qrPollTimer = null
      const result = await store.api.cloud115.pollQrRaw(qid, qtoken)
      if (qrAborted || session !== qrSessionId || !qrOpen.value) return

      if (applyQrPayload(result)) {
        return
      }

      // 继续轮询
      qrPollTimer = setTimeout(poll, pollInterval)
    } catch (err) {
      qrPollTimer = null
      if (qrAborted || session !== qrSessionId || !qrOpen.value) return
      const msg = err instanceof Error ? err.message : '轮询失败'
      qrStatus.value = `轮询失败：${msg}`
      // 失败后继续重试
      qrPollTimer = setTimeout(poll, pollInterval)
    }
  }

  void poll()
}

void isPhantom // suppress unused
</script>

<template>
  <article class="svc-panel" data-panel="cloud115">
    <PanelHeader
      :icon="CLOUD_ICON"
      service="cloud115"
      title="115 网盘"
      subtitle="Cookie · 扫码登录 · 去重策略"
      can-test
      test-text="健康检查"
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">凭证</span>
        </div>
        <FieldSecret
          id="cloud115_cookie"
          label="115 Cookie"
          placeholder="115 登录 Cookie"
          hint="可从浏览器开发者工具复制；或使用下方扫码登录自动填入"
        />
        <div class="svc-grid-2">
          <FieldSegment id="cloud115_qr_app" label="扫码登录方式" :options="QR_APP_OPTIONS" />
          <div class="form-group">
            <label class="form-label">登录操作</label>
            <div style="display: flex; gap: 8px">
              <button
                class="btn btn-secondary"
                type="button"
                style="flex: 1; justify-content: center"
                data-action="show-qr-login"
                @click="openQrLogin"
              >
                <span v-html="QR_ICON" />
                扫码登录
              </button>
              <button
                class="btn btn-secondary"
                type="button"
                style="flex: 1; justify-content: center"
                data-action="sync-from-mediahelp"
                :disabled="mhSyncing"
                @click="syncFromMediahelp"
              >
                {{ mhSyncing ? '同步中…' : '从 MediaHelp 同步' }}
              </button>
            </div>
          </div>
        </div>
      </section>

      <details class="svc-section" open>
        <summary>去重</summary>
        <div class="svc-grid-2">
          <FieldSegment id="cloud115_dup_mode" label="去重模式" :options="DUP_MODE_OPTIONS" />
          <FieldInput id="cloud115_dup_window" label="去重窗口（分钟）" type="number" :min="1" />
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="cloud115_health_enabled" label="启用健康检查" />
          <FieldCheckbox id="cloud115_poll_on_submit" label="提交后轮询状态" />
        </div>
      </details>
    </div>

    <Teleport to="body">
      <div class="legacy-page legacy-page-config">
        <div
          class="modal-overlay"
          id="cloud115QrModal"
          :class="{ open: qrOpen }"
          @click.self="closeQr"
        >
          <div
            ref="qrModalRef"
            class="modal modal-md"
            role="dialog"
            aria-modal="true"
            aria-labelledby="cloud115QrModalTitle"
            tabindex="-1"
          >
            <div class="modal-header">
              <h3 id="cloud115QrModalTitle">115 扫码登录</h3>
              <button class="modal-close" type="button" aria-label="关闭" @click="closeQr">
                ×
              </button>
            </div>
            <div class="modal-body">
              <div class="form-hint" style="margin-bottom: 12px">{{ qrStatus }}</div>
              <div style="display: flex; justify-content: center">
                <img
                  v-if="qrImage"
                  :src="qrImage"
                  alt="115 QR"
                  style="max-width: 260px; width: 100%; border-radius: 12px; background: #fff"
                />
              </div>
              <div class="form-hint" style="margin-top: 12px">
                扫码成功后会自动把 Cookie 填入上方输入框（请记得点击应用变更保存）。
              </div>
            </div>
            <div class="modal-footer">
              <button class="btn btn-secondary" type="button" @click="closeQr">关闭</button>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
  </article>
</template>
