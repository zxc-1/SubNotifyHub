<script setup lang="ts">
// features/config/components/panels/Cloud115Panel.vue —— 115 网盘
// 主体是一条「账号横幅」（登没登录、UID、默认离线目录、谁在用这个 Cookie），
// 下面是登录方式：先选用哪个 115 客户端扫码，再扫码；也可以从 MediaHelp 同步或手动粘贴。
// 「检查 Cookie」检查的是已保存的 Cookie（services/cloud115/usecases.py test_cookie）；
// 这个 Cookie 由媒体去重、Rapid 目标盘、NSFW 投递和 TG 离线下载、分享、账号共用。
// 扫码：开始时后端立即把所选方式写入 .env；状态 0 等待、1 已扫码待确认、2 完成、-1/-2 失效。
// 后端的 {ok:false} 经信封层变成抛错，所以「MediaHelp 未配置」要在 catch 里分辨。

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useWebSocket } from '@/composables/useWebSocket'
import Modal from '@/components/Modal.vue'
import type { Cloud115QrPoll } from '../../api'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTune from '../FieldTune.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import BrandMark from '../BrandMark.vue'
import { useConfigStore } from '../../store'
import { useBackgroundCheck, useProbe } from '../../probe'
import { ICON } from '../../icons'
import {
  QR_WAITING_TEXT,
  describeQrPayload,
  isTerminalQrPollError,
  type QrStep,
} from '../../cloud115Qr'

const store = useConfigStore()
const toast = useToast()
const { confirm } = useConfirm()
const ws = useWebSocket()
const { current, original, services } = storeToRefs(store)
const probe = useProbe('cloud115')
const background = useBackgroundCheck('cloud115')

const CLOUD_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>`
const QR_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><line x1="14" y1="14" x2="14" y2="21"/><line x1="18" y1="14" x2="21" y2="14"/><line x1="14" y1="18" x2="18" y2="18"/><line x1="18" y1="18" x2="18" y2="21"/></svg>`

// 和后端 services/cloud115/usecases.py allowed_apps / CLOUD115_QR_APP_LABELS 一致
const QR_APP_OPTIONS = [
  { value: 'alipaymini', label: '支付宝生活', mark: '支', color: '#1677ff' },
  { value: 'wechatmini', label: '微信生活', mark: '微', color: '#07c160' },
  { value: 'android', label: 'Android', mark: 'A', color: '#3ddc84' },
  { value: 'ios', label: 'iOS', mark: '', color: '#a1a1aa' },
  { value: 'tv', label: 'TV', mark: 'TV', color: '#8b5cf6' },
  { value: 'harmony', label: 'Harmony', mark: 'H', color: '#e63b3b' },
  { value: 'web', label: 'Web', mark: 'W', color: '#2196f3' },
]
// 客户端图块上的白色字形（不是官方标志，只是一眼能认出的样子）；没有的用 mark 文字
const APP_GLYPHS: Record<string, string> = {
  wechatmini: `<svg viewBox="0 0 24 24"><ellipse cx="9.2" cy="9.6" rx="6.6" ry="5.6"/><path d="M5.2 13.6 4.4 17l3.6-2z"/><ellipse cx="15.4" cy="14.6" rx="5.4" ry="4.6" style="stroke: var(--c); stroke-width: 1.6"/><path d="m18.6 18.2 1.6 2.6-3.6-1.4z"/><circle cx="7" cy="8.6" r=".95" style="fill: var(--c)"/><circle cx="11.4" cy="8.6" r=".95" style="fill: var(--c)"/><circle cx="13.6" cy="13.8" r=".8" style="fill: var(--c)"/><circle cx="17.2" cy="13.8" r=".8" style="fill: var(--c)"/></svg>`,
  android: `<svg viewBox="0 0 24 24"><path d="M4 17a8 8 0 0 1 16 0z"/><path d="m7.4 8.4-1.6-2.8m10.8 2.8 1.6-2.8" style="fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round"/><circle cx="8.8" cy="13.2" r="1.05" style="fill: var(--c)"/><circle cx="15.2" cy="13.2" r="1.05" style="fill: var(--c)"/></svg>`,
  ios: `<svg viewBox="0 0 24 24"><path d="M16.37 12.6c-.02-2.1 1.72-3.12 1.8-3.17-.98-1.43-2.5-1.63-3.04-1.65-1.29-.13-2.52.76-3.18.76-.65 0-1.66-.74-2.73-.72-1.4.02-2.7.82-3.42 2.08-1.46 2.53-.37 6.28 1.05 8.33.7 1 1.52 2.13 2.6 2.09 1.05-.04 1.44-.67 2.7-.67 1.26 0 1.62.67 2.72.65 1.13-.02 1.84-1.02 2.52-2.03.8-1.16 1.12-2.29 1.14-2.35-.03-.01-2.18-.84-2.2-3.32zM14.3 6.43c.57-.7.96-1.66.85-2.63-.83.03-1.83.55-2.42 1.24-.53.61-1 1.6-.87 2.54.92.07 1.87-.47 2.44-1.15z"/></svg>`,
  tv: `<svg viewBox="0 0 24 24" style="fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round"><rect x="3" y="7" width="18" height="12" rx="2.5"/><path d="m8.5 3 3.5 4 3.5-4M8 21.5h8"/></svg>`,
  web: `<svg viewBox="0 0 24 24" style="fill: none; stroke: currentColor; stroke-width: 1.8"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.6 2.6 3.8 5.6 3.8 9s-1.2 6.4-3.8 9c-2.6-2.6-3.8-5.6-3.8-9S9.4 5.6 12 3z"/></svg>`,
}
const CONSUMERS = ['媒体去重', 'Rapid 目标盘', 'NSFW 投递', 'TG 离线下载和分享']
const DUP_WINDOW_PRESETS = [
  { value: 0, label: '关闭' },
  { value: 10, label: '10 分钟' },
  { value: 30, label: '30 分钟' },
  { value: 60, label: '1 小时' },
]
const DUP_MODE_OPTIONS = [
  { value: '', label: '默认', desc: '未设置，按时间窗口处理。' },
  { value: 'window', label: '时间窗口', desc: '同一链接在窗口内再次提交会被跳过。' },
  {
    value: 'count',
    label: '计数',
    desc: '同一链接第 2 次自动跳过，第 3 次起询问是否仍要提交；计数不过期。',
  },
]

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

const dupMode = computed(() => {
  const v = String(current.value.cloud115_dup_mode ?? '')
    .trim()
    .toLowerCase()
  return ['count', 'counter', 'cnt'].includes(v) ? 'count' : 'window'
})
const dupWindow = computed(() => Number(current.value.cloud115_dup_window ?? 0) || 0)
const dupMeta = computed(() => {
  if (dupMode.value === 'count') return '计数'
  return dupWindow.value > 0 ? `时间窗口 · ${dupWindow.value} 分钟` : '时间窗口 · 已关闭'
})
const cookieDirty = computed(
  () =>
    String(current.value.cloud115_cookie ?? '') !== String(original.value.cloud115_cookie ?? ''),
)

// 扫码方式：当前值不在列表里时原样保留为一个选项，不改写数据。
const qrApp = computed<string>({
  get: () => String(current.value.cloud115_qr_app ?? '').trim() || 'alipaymini',
  set: (v) => store.setField('cloud115_qr_app', v),
})
const qrAppOptions = computed(() =>
  QR_APP_OPTIONS.some((o) => o.value === qrApp.value)
    ? QR_APP_OPTIONS
    : [
        ...QR_APP_OPTIONS,
        { value: qrApp.value, label: `${qrApp.value}（当前配置值）`, mark: '?', color: '#71717a' },
      ],
)

// 账号横幅：「账号默认离线目录」是 115 账号自己的设置，不是本系统投递的目标目录。
const account = computed(() => {
  const p = probe.value
  const f = services.value.cloud115?.facts
  const hasSaved = !!String(original.value.cloud115_cookie ?? '').trim()
  const uid = String(f?.uid ?? '')
  if (p.status === 'ok') {
    return {
      tone: 'ok',
      title: 'Cookie 可用',
      uid: uid && uid !== '<unknown>' ? uid : '未知',
      dir: String(f?.selected || '未设置'),
      dirs: f?.downpath_count != null ? `共 ${f.downpath_count} 个` : '',
    }
  }
  if (p.status === 'err') return { tone: 'err', title: 'Cookie 不可用', uid: '', dir: '', dirs: '' }
  if (p.status === 'loading')
    return { tone: 'loading', title: '检查中…', uid: '', dir: '', dirs: '' }
  return {
    tone: hasSaved ? 'idle' : 'warn',
    title: hasSaved ? '已保存 Cookie' : '还没登录',
    uid: '',
    dir: '',
    dirs: '',
  }
})

async function onTest(): Promise<void> {
  store.setServiceState('cloud115', { status: 'loading' })
  const t0 = performance.now()
  try {
    const data = await store.api.tests.cloud115()
    const ms = performance.now() - t0
    const uid = data?.uid ? `UID=${data.uid}` : '在线'
    store.setServiceState('cloud115', {
      status: 'ok',
      latency_ms: ms,
      message: uid,
      facts: {
        uid: String(data?.uid ?? ''),
        selected: String(data?.selected?.name ?? ''),
        downpath_count: typeof data?.downpath_count === 'number' ? data.downpath_count : null,
      },
    })
    toast.success(`115 云盘可用 · ${uid}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('cloud115', { status: 'err', message: msg })
    toast.error(`115 云盘不可用：${msg}`)
  }
}

// ============ 从 MediaHelp 同步 ============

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
    const cookie = String(data.cookie ?? '').trim()
    if (!cookie) {
      toast.error(String(data.detail ?? '').trim() || '未从 MediaHelp 获取到 115 Cookie')
      return
    }
    store.setField('cloud115_cookie', cookie)
    const name = data.account_name ? `（${data.account_name}）` : ''
    toast.success(`已从 MediaHelp 同步 115 Cookie${name}，保存后生效`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '同步失败'
    if (isMediahelpNotConfigured(msg)) {
      mhSyncing.value = false
      await promptGoConfigureMediahelp(msg)
      return
    }
    toast.error(`从 MediaHelp 同步失败：${msg}`)
  } finally {
    mhSyncing.value = false
  }
}

// ============ QR 扫码登录 ============

const QR_STEPS: Array<{ key: Exclude<QrStep, 'failed'>; label: string }> = [
  { key: 'waiting', label: '扫码' },
  { key: 'scanned', label: '在手机上确认' },
  { key: 'done', label: '获取 Cookie' },
]

const qrOpen = ref(false)
const qrImage = ref<string>('')
const qrStep = ref<QrStep>('waiting')
const qrReached = ref(0)
const qrText = ref<string>('')
let qrAborted = false
let qrSessionId = 0
let qrPollTimer: ReturnType<typeof setTimeout> | null = null
let qrTimeoutTimer: ReturnType<typeof setTimeout> | null = null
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
  if (qrTimeoutTimer != null) {
    clearTimeout(qrTimeoutTimer)
    qrTimeoutTimer = null
  }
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

onBeforeUnmount(() => {
  qrAborted = true
  cleanupQrRealtime()
})

function failQr(text: string): void {
  qrStep.value = 'failed'
  qrText.value = text
  cleanupQrRealtime()
}

// 返回 true 表示已到终态，调用方不再轮询。
function applyQrPayload(payload: Cloud115QrPoll): boolean {
  const view = describeQrPayload(payload)
  if (view.step === 'done' && view.cookie) {
    store.setField('cloud115_cookie', view.cookie)
    qrStep.value = 'done'
    qrReached.value = 2
    qrText.value = view.text
    toast.success('扫码成功，Cookie 已填入')
    cleanupQrRealtime()
    qrOpen.value = false
    return true
  }
  if (view.step === 'failed') {
    failQr(view.text)
    toast.error(`扫码失败：${view.text}`)
    return true
  }
  qrStep.value = view.step
  qrReached.value = Math.max(qrReached.value, view.step === 'scanned' ? 1 : 0)
  qrText.value = view.text
  return false
}

const stepIndex = computed(() =>
  qrStep.value === 'failed' ? qrReached.value : QR_STEPS.findIndex((s) => s.key === qrStep.value),
)

async function openQrLogin(): Promise<void> {
  cleanupQrRealtime()
  qrAborted = false
  qrSessionId += 1
  const session = qrSessionId
  qrOpen.value = true
  qrImage.value = ''
  qrStep.value = 'waiting'
  qrReached.value = 0
  qrText.value = '正在生成二维码…'

  const app = String(current.value.cloud115_qr_app ?? 'alipaymini').trim() || 'alipaymini'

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
    qrText.value = QR_WAITING_TEXT
  } catch (err) {
    if (qrAborted || session !== qrSessionId) return
    const msg = err instanceof Error ? err.message : '生成失败'
    failQr(`生成二维码失败：${msg}`)
    toast.error(`扫码登录失败：${msg}`)
    return
  }

  if (!qid) {
    failQr('生成二维码失败：未获取到 qid')
    toast.error('扫码登录失败：未获取到 qid')
    return
  }

  // 前端等待上限 2 分钟；二维码本身可能更早失效，那时后端会推送 -1。
  qrTimeoutTimer = setTimeout(
    () => {
      if (!qrAborted && session === qrSessionId && qrOpen.value && qrStep.value !== 'failed') {
        failQr('等待超时，请重新生成二维码')
      }
    },
    2 * 60 * 1000,
  )

  // 优先使用后端返回的 channel，fallback 到硬拼（兼容旧版本后端）
  const wsChannel = channel || `config.cloud115.qr.${qid}`

  // WebSocket 降级：如果 ws 已标记 degraded，直接启动轮询 fallback
  if (ws.state.degraded) {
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
    startQrPolling(qid, qtoken, session)
  })

  // 监听关闭事件
  const stopWatch = watch(qrOpen, (open) => {
    if (!open && session === qrSessionId) {
      cleanupQrRealtime()
      stopWatch()
    }
  })

  // 即使 WebSocket 连接未显式降级，也可能因为频道订阅/服务端推送缺失而收不到扫码状态。
  // 2 秒内没有实时事件时启动轮询兜底；若实时事件先返回，cleanupQrRealtime 会取消该 timer。
  qrPollTimer = setTimeout(() => {
    qrPollTimer = null
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    startQrPolling(qid, qtoken, session)
  }, 2000)
}

// 轮询 fallback：后端明确回绝就停（会话不存在或已过期）；网络、超时和 5xx 继续重试。
function startQrPolling(qid: string, qtoken: string, session: number): void {
  if (qrPollTimer != null) return
  const pollInterval = 2000

  const poll = async () => {
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    try {
      qrPollTimer = null
      const result = await store.api.cloud115.pollQrRaw(qid, qtoken)
      if (qrAborted || session !== qrSessionId || !qrOpen.value) return
      if (applyQrPayload(result)) return
      qrPollTimer = setTimeout(poll, pollInterval)
    } catch (err) {
      qrPollTimer = null
      if (qrAborted || session !== qrSessionId || !qrOpen.value) return
      const msg = err instanceof Error ? err.message : '轮询失败'
      if (isTerminalQrPollError(err)) {
        failQr(msg)
        return
      }
      qrPollTimer = setTimeout(poll, pollInterval)
    }
  }

  void poll()
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="cloud115">
    <CfgHero
      :icon="CLOUD_ICON"
      title="115 网盘"
      subtitle="Cookie · 扫码登录 · Bot 离线提交"
      service="cloud115"
      ok-text="Cookie 可用"
    />
    <div class="svc-panel-body">
      <section class="svc-section c115-body">
        <div class="cfg-card c115-account" :data-tone="account.tone">
          <span class="c115-cloud"><BrandMark name="cloud115" /></span>
          <div class="c115-account-main">
            <span class="cfg-eyebrow">115 账号</span>
            <strong>{{ account.title }}</strong>
            <dl v-if="account.uid" class="c115-facts">
              <div>
                <dt>UID</dt>
                <dd class="mono">{{ account.uid }}</dd>
              </div>
              <div title="115 账号自己的设置，不是本系统投递的目标目录">
                <dt>账号默认离线目录</dt>
                <dd>{{ account.dir }}</dd>
              </div>
              <div v-if="account.dirs">
                <dt>离线目录</dt>
                <dd>{{ account.dirs }}</dd>
              </div>
            </dl>
            <p v-else-if="probe.message" class="c115-msg">{{ probe.message }}</p>
            <p v-else class="c115-sub">
              {{
                account.tone === 'warn'
                  ? '扫码登录或从 MediaHelp 同步后保存。'
                  : '点右边检查这个 Cookie 还能不能用。'
              }}
            </p>
            <div class="c115-used">
              <span>这个 Cookie 也给</span>
              <i v-for="c in CONSUMERS" :key="c">{{ c }}</i>
              <span>用，更换后一起受影响。</span>
            </div>
          </div>
          <div class="c115-account-side">
            <button
              type="button"
              class="cfg-hero-btn"
              title="检查的是已保存的 Cookie，不是输入框里还没保存的值"
              :disabled="services.cloud115?.status === 'loading'"
              @click="onTest"
            >
              {{ services.cloud115?.status === 'loading' ? '检查中…' : '检查 Cookie' }}
            </button>
            <span class="c115-bg" :data-tone="background.tone"><i />{{ background.text }}</span>
          </div>
        </div>
        <CfgNote v-if="cookieDirty" tone="warn">
          Cookie 有未保存的修改；「检查 Cookie」检查的仍是已保存的那个。
        </CfgNote>

        <div class="cfg-card c115-login">
          <div class="c115-login-head">
            <span id="cloud115_qr_app_label" class="c115-step">1</span>
            <div>
              <h3>用哪个 115 客户端扫码</h3>
              <p>开始扫码时会立即把所选方式写入配置。</p>
            </div>
          </div>
          <div class="c115-apps" role="radiogroup" aria-labelledby="cloud115_qr_app_label">
            <button
              v-for="o in qrAppOptions"
              :key="o.value"
              type="button"
              role="radio"
              class="c115-app"
              :class="{ active: qrApp === o.value }"
              :aria-checked="qrApp === o.value"
              :style="{ '--c': o.color }"
              @click="qrApp = o.value"
            >
              <span
                v-if="APP_GLYPHS[o.value]"
                class="c115-app-mark"
                aria-hidden="true"
                v-html="APP_GLYPHS[o.value]"
              />
              <span v-else class="c115-app-mark" aria-hidden="true">{{ o.mark }}</span>
              <span class="c115-app-name">{{ o.label }}</span>
            </button>
          </div>
          <div class="c115-login-head">
            <span class="c115-step">2</span>
            <div>
              <h3>扫码，或者用别的方式拿到 Cookie</h3>
              <p>扫码、同步、粘贴之后都要点页面底部的「保存」才生效。</p>
            </div>
          </div>
          <div class="c115-actions">
            <button
              class="btn btn-primary"
              type="button"
              data-action="show-qr-login"
              @click="openQrLogin"
            >
              <span class="c115-btn-icon" v-html="QR_ICON" />
              扫码登录
            </button>
            <button
              class="btn btn-secondary"
              type="button"
              data-action="sync-from-mediahelp"
              :disabled="mhSyncing"
              @click="syncFromMediahelp"
            >
              {{ mhSyncing ? '同步中…' : '从 MediaHelp 同步' }}
            </button>
            <span class="c115-or">取 MediaHelp 默认 115 账号的 Cookie，检查可用后填入</span>
          </div>
          <FieldSecret id="cloud115_cookie" label="Cookie" placeholder="扫码、同步或手动粘贴" />
        </div>
      </section>

      <CfgSection
        title="Bot 离线提交"
        :icon="ICON.send"
        :meta="dupMeta"
        collapsible
        footnote="只影响 Telegram Bot 提交的离线链接（磁力、ed2k 等）。"
      >
        <FieldChoice
          id="cloud115_dup_mode"
          label="重复提交检查"
          :options="DUP_MODE_OPTIONS"
          unknown-hint="当前配置值"
        />
        <FieldTune
          id="cloud115_dup_window"
          label="去重窗口"
          unit="分钟"
          :min="0"
          integer
          strict
          :presets="DUP_WINDOW_PRESETS"
          :format="(n) => (n <= 0 ? '关闭' : n % 60 === 0 ? `${n / 60} 小时` : `${n} 分钟`)"
          :disabled="dupMode === 'count'"
          disabled-text="计数模式不用"
          hint="同一链接在窗口内再次提交会被跳过；0 表示关闭。"
        />
        <FieldSwitch
          id="cloud115_poll_on_submit"
          label="提交后确认入队"
          desc="提交后最多查 3 次离线任务列表，结果写进回执；不跟踪下载进度。"
        />
      </CfgSection>

      <CfgSection
        title="后台健康检查"
        :icon="ICON.activity"
        :meta="truthy(current.cloud115_health_enabled) ? '开' : '关'"
        collapsible
        footnote="修改后需要重启服务才能立即生效。"
      >
        <FieldSwitch
          id="cloud115_health_enabled"
          label="定时检查 Cookie"
          desc="每 6 小时检查一次，连续 2 次失败后私聊通知 Bot 白名单用户，恢复时再通知一次。"
        />
      </CfgSection>
    </div>

    <Modal
      :open="qrOpen"
      id="cloud115QrModal"
      feature="config"
      title="115 扫码登录"
      @close="closeQr"
    >
      <ol class="c115-steps" :data-failed="qrStep === 'failed'">
        <li
          v-for="(s, i) in QR_STEPS"
          :key="s.key"
          :class="{
            done: i < stepIndex || (qrStep === 'done' && i === stepIndex),
            current: i === stepIndex && qrStep !== 'done',
          }"
        >
          <span class="c115-step-dot" aria-hidden="true" />
          {{ s.label }}
        </li>
      </ol>
      <p class="c115-qr-text" :data-tone="qrStep === 'failed' ? 'err' : 'idle'" role="status">
        {{ qrText }}
      </p>
      <div v-if="qrImage && qrStep !== 'failed'" class="c115-qr-image">
        <img :src="qrImage" alt="115 扫码登录二维码" />
      </div>
      <p class="form-hint">扫码成功后 Cookie 会自动填入上方输入框，点页面底部的「保存」后生效。</p>

      <template #footer>
        <button
          v-if="qrStep === 'failed'"
          class="btn btn-primary"
          type="button"
          @click="openQrLogin"
        >
          重新生成
        </button>
        <button class="btn btn-secondary" type="button" @click="closeQr">关闭</button>
      </template>
    </Modal>
  </article>
</template>

<style scoped>
.c115-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 20px;
}
/* 账号横幅：一朵大云 + 结论 + 事实 + 用在哪 */
.c115-account {
  --brand: #2196f3;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 22px;
  padding: 22px 24px;
  background:
    radial-gradient(
      560px 200px at 0% 50%,
      color-mix(in srgb, #2196f3 16%, transparent),
      transparent 70%
    ),
    var(--surface-2);
}
.c115-cloud {
  display: inline-grid;
  place-items: center;
  width: 76px;
  height: 76px;
  border-radius: 22px;
  background: var(--surface-1);
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, #2196f3 26%, var(--border)),
    0 14px 30px -18px color-mix(in srgb, #2196f3 80%, transparent);
}
.c115-cloud :deep(.brand-mark svg) {
  width: 70%;
  height: 70%;
}
/* 还没有 Cookie：云图标退成灰色占位 */
.c115-account[data-tone='warn'] .c115-cloud {
  box-shadow: inset 0 0 0 1px var(--border);
}
.c115-account[data-tone='warn'] .c115-cloud :deep(.brand-mark svg) {
  filter: grayscale(1);
  opacity: 0.4;
}
.c115-account-main {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.c115-account-main strong {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--text-strong);
}
/* 结论只在出错时变色；可用 / 未登录用标题前的状态点表达，免得整行一片绿或一片橙 */
.c115-account-main strong {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.c115-account-main strong::before {
  content: '';
  flex: 0 0 auto;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--state-idle);
}
.c115-account[data-tone='ok'] strong::before {
  background: var(--state-success);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--state-success) 18%, transparent);
}
.c115-account[data-tone='warn'] strong::before {
  background: var(--state-warning);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--state-warning) 18%, transparent);
}
.c115-account[data-tone='warn'] strong {
  color: var(--muted);
}
.c115-account[data-tone='err'] strong {
  color: var(--state-error);
}
.c115-account[data-tone='err'] strong::before {
  background: var(--state-error);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--state-error) 18%, transparent);
}
.c115-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 24px;
}
.c115-facts div {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.c115-facts dt {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.c115-facts dd {
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--text);
}
.c115-facts dd.mono {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
}
.c115-sub,
.c115-msg {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.c115-msg {
  color: var(--state-error);
  overflow-wrap: anywhere;
}
.c115-used {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.c115-used i {
  font-style: normal;
  height: 22px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 500;
  line-height: 22px;
  color: var(--text);
  background: color-mix(in srgb, var(--text) 7%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 6%, transparent);
}
.c115-account-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
}
.c115-bg {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  white-space: nowrap;
}
.c115-bg i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle);
}
.c115-bg[data-tone='ok'] i {
  background: var(--state-success);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.c115-bg[data-tone='warn'] i {
  background: var(--state-warning);
}
.c115-bg[data-tone='err'] i {
  background: var(--state-error);
}

/* 登录：第 1 步选客户端（7 个图块），第 2 步扫码或别的方式 */
.c115-login {
  --brand: #2196f3;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 22px 24px 24px;
}
.c115-login-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.c115-step {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  font-size: var(--fs-sm);
  font-weight: 700;
  color: #5ab2f6;
  box-shadow: inset 0 0 0 2px color-mix(in srgb, #2196f3 55%, transparent);
}
.c115-login-head h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.c115-login-head p {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.c115-apps {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 10px;
  padding-left: 38px;
}
.c115-app {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 16px 6px 13px;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  cursor: pointer;
  transition:
    border-color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.c115-app:hover {
  border-color: var(--border-strong);
}
.c115-app.active {
  border-color: color-mix(in srgb, var(--c) 65%, transparent);
  background: color-mix(in srgb, var(--c) 9%, var(--surface-1));
  box-shadow: 0 10px 22px -18px var(--c);
}
/* 选中的图块右上角一个对勾 */
.c115-app.active::after {
  content: '';
  position: absolute;
  top: 7px;
  right: 7px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--c)
    url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='3.4' stroke-linecap='round' stroke-linejoin='round'><polyline points='20 6 9 17 4 12'/></svg>")
    center / 10px no-repeat;
}
.c115-app:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.c115-app-mark {
  display: inline-grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 11px;
  font-size: var(--fs-md);
  font-weight: 700;
  color: #fff;
  background: linear-gradient(160deg, color-mix(in srgb, var(--c) 80%, #fff), var(--c) 60%);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.22),
    0 6px 14px -8px var(--c);
  opacity: 0.92;
  filter: saturate(0.85);
  transition:
    opacity var(--motion-fast) var(--easing),
    filter var(--motion-fast) var(--easing);
}
.c115-app:hover .c115-app-mark,
.c115-app.active .c115-app-mark {
  opacity: 1;
  filter: none;
}
.c115-app-mark :deep(svg) {
  width: 21px;
  height: 21px;
  fill: currentColor;
}
.c115-app-name {
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--muted);
  white-space: nowrap;
}
.c115-app.active .c115-app-name {
  color: var(--text-strong);
  font-weight: 600;
}
.c115-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding-left: 38px;
}
.c115-or {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.c115-login > :deep(.form-group) {
  margin-left: 38px;
}
@media (max-width: 980px) {
  .c115-apps {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .c115-account {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .c115-account-side {
    grid-column: 1 / -1;
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
  }
  .c115-apps,
  .c115-actions {
    padding-left: 0;
  }
  .c115-login > :deep(.form-group) {
    margin-left: 0;
  }
  .c115-apps {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
/* 手机：云图标单独一行在上，文字占满宽度；7 个客户端排成 4 + 3 */
@media (max-width: 560px) {
  .c115-account {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
    padding: 18px;
  }
  .c115-cloud {
    justify-self: start;
    width: 56px;
    height: 56px;
    border-radius: 16px;
  }
  .c115-login {
    padding: 18px;
  }
  .c115-apps {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 8px;
  }
  .c115-app {
    padding: 12px 2px 10px;
  }
  .c115-app-name {
    font-size: var(--fs-xs);
    white-space: normal;
    text-align: center;
    text-wrap: balance;
  }
  .c115-account-side {
    flex-wrap: wrap;
    justify-content: flex-start;
  }
  .c115-bg {
    white-space: normal;
  }
}
.c115-btn-icon {
  display: inline-flex;
}
.c115-btn-icon :deep(svg) {
  width: 14px;
  height: 14px;
}
.c115-steps {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  list-style: none;
  flex-wrap: wrap;
}
.c115-steps li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--faint);
}
.c115-steps li + li::before {
  content: '';
  width: 18px;
  height: 1px;
  background: var(--border-strong);
  margin-right: 2px;
}
.c115-step-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--border-strong);
}
.c115-steps li.done {
  color: var(--state-success);
}
.c115-steps li.done .c115-step-dot {
  background: var(--state-success);
}
.c115-steps li.current {
  color: var(--text-strong);
  font-weight: 600;
}
.c115-steps li.current .c115-step-dot {
  background: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 25%, transparent);
}
.c115-steps[data-failed='true'] li.current {
  color: var(--state-error);
}
.c115-steps[data-failed='true'] li.current .c115-step-dot {
  background: var(--state-error);
  box-shadow: none;
}
.c115-qr-text {
  margin-bottom: 12px;
  font-size: var(--fs-base);
  line-height: 1.55;
  color: var(--text);
}
.c115-qr-text[data-tone='err'] {
  color: var(--state-error);
}
.c115-qr-image {
  display: flex;
  justify-content: center;
  margin-bottom: 12px;
}
.c115-qr-image img {
  max-width: 260px;
  width: 100%;
  border-radius: 12px;
  background: #fff;
}
</style>
