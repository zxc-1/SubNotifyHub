<script setup lang="ts">
// features/config/components/panels/Cloud115Panel.vue —— 115 网盘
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
import CfgTile from '../CfgTile.vue'
import CfgHero from '../CfgHero.vue'
import CfgFlow, { type FlowNode } from '../CfgFlow.vue'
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
  { value: 'alipaymini', label: '支付宝生活' },
  { value: 'wechatmini', label: '微信生活' },
  { value: 'android', label: 'Android' },
  { value: 'ios', label: 'iOS' },
  { value: 'tv', label: 'TV' },
  { value: 'harmony', label: 'Harmony' },
  { value: 'web', label: 'Web' },
]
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
    : [...QR_APP_OPTIONS, { value: qrApp.value, label: `${qrApp.value}（当前配置值）` }],
)

// 概览：扫码登录 → 得到 Cookie → 被这些功能共用。
// 「账号默认离线目录」是 115 账号自己的设置，不是本系统投递的目标目录。
const nodes = computed<FlowNode[]>(() => {
  const p = probe.value
  const f = services.value.cloud115?.facts
  const hasSaved = !!String(original.value.cloud115_cookie ?? '').trim()
  const appLabel = qrAppOptions.value.find((o) => o.value === qrApp.value)?.label ?? qrApp.value
  const login: FlowNode = {
    key: 'login',
    label: '登录方式',
    icon: ICON.qr,
    text: true,
    value: `扫码 · ${appLabel}`,
    lines: [
      { text: '开始扫码时立即写入所选方式', tone: 'accent' },
      { text: '也可以从 MediaHelp 同步' },
    ],
  }
  const cookie: FlowNode = {
    key: 'cookie',
    label: '115 COOKIE',
    brand: 'cloud115',
    focus: true,
    text: true,
    value:
      p.status === 'ok'
        ? 'Cookie 可用'
        : p.status === 'err'
          ? 'Cookie 不可用'
          : p.status === 'loading'
            ? '检查中…'
            : hasSaved
              ? 'Cookie 已保存'
              : '未登录',
    tone: p.status === 'ok' ? 'ok' : p.status === 'err' ? 'err' : hasSaved ? undefined : 'warn',
    lines: [],
    cta: p.status === 'ok' ? undefined : '扫码登录',
  }
  if (p.status === 'ok') {
    const uid = String(f?.uid ?? '')
    cookie.lines!.push({
      text: [
        uid && uid !== '<unknown>' ? `UID ${uid}` : '',
        p.latency != null ? `${p.latency}ms` : '',
        p.when,
      ]
        .filter(Boolean)
        .join(' · '),
      tone: 'ok',
    })
    const count = f?.downpath_count != null ? `（共 ${f.downpath_count} 个）` : ''
    cookie.lines!.push({ text: `账号默认离线目录：${String(f?.selected || '未设置')}${count}` })
  } else if (p.message) {
    cookie.lines!.push({ text: p.message, tone: 'err' })
  } else {
    cookie.lines!.push({ text: hasSaved ? '点右上角「检查 Cookie」' : '扫码或从 MediaHelp 同步' })
  }
  cookie.lines!.push({ text: background.value.text, tone: background.value.tone })
  const shared: FlowNode = {
    key: 'shared',
    label: '共用这个 COOKIE',
    icon: ICON.share,
    value: '4',
    unit: '处',
    lines: [{ text: '媒体去重 · Rapid 目标盘' }, { text: 'NSFW 投递 · TG 离线下载和分享' }],
  }
  return [login, cookie, shared]
})

function onFlowCta(key: string): void {
  if (key === 'cookie') void openQrLogin()
}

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
      action-text="检查 Cookie"
      action-title="检查的是已保存的 Cookie，不是输入框里还没保存的值"
      :action-busy="services.cloud115?.status === 'loading'"
      @action="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section cfg-overview">
        <CfgFlow :nodes="nodes" label="115 Cookie 从哪来、给谁用" @cta="onFlowCta" />
        <CfgNote v-if="cookieDirty" tone="warn">
          Cookie 有未保存的修改；「检查 Cookie」检查的仍是已保存的那个。
        </CfgNote>
      </section>

      <CfgSection title="登录凭据" meta="扫码、同步或粘贴后都要点「保存」">
        <CfgTile
          label="扫码登录"
          label-for="cloud115_qr_app"
          hint="选你要用来扫码的 115 客户端。开始扫码时会立即把所选方式写入配置。"
        >
          <div class="c115-qr-row">
            <select id="cloud115_qr_app" v-model="qrApp" class="form-select c115-app">
              <option v-for="o in qrAppOptions" :key="o.value" :value="o.value">
                {{ o.label }}
              </option>
            </select>
            <button
              class="btn btn-primary"
              type="button"
              data-action="show-qr-login"
              @click="openQrLogin"
            >
              <span class="c115-btn-icon" v-html="QR_ICON" />
              扫码登录
            </button>
          </div>
        </CfgTile>
        <CfgTile
          label="从 MediaHelp 同步"
          hint="取 MediaHelp 默认 115 账号的 Cookie，检查可用后填入下面的输入框。"
        >
          <div class="c115-sync-row">
            <button
              class="btn btn-secondary"
              type="button"
              data-action="sync-from-mediahelp"
              :disabled="mhSyncing"
              @click="syncFromMediahelp"
            >
              {{ mhSyncing ? '同步中…' : '从 MediaHelp 同步' }}
            </button>
          </div>
        </CfgTile>
        <FieldSecret
          id="cloud115_cookie"
          label="Cookie"
          placeholder="扫码、同步或手动粘贴"
          wide
          hint="这个 Cookie 由媒体去重、Rapid 目标盘、NSFW 投递和 TG 离线下载、分享、账号共用，更换后这些功能会同时受影响。"
        />
      </CfgSection>

      <CfgSection
        title="Bot 离线提交"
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
          disabled-readout="计数模式不用"
          hint="同一链接在窗口内再次提交会被跳过；0 表示关闭。"
        />
        <FieldSwitch
          id="cloud115_poll_on_submit"
          label="提交后确认入队"
          wide
          desc="提交后最多查 3 次离线任务列表，结果写进回执；不跟踪下载进度。"
        />
      </CfgSection>

      <CfgSection
        title="后台健康检查"
        :meta="truthy(current.cloud115_health_enabled) ? '开' : '关'"
        collapsible
        footnote="修改后需要重启服务才能立即生效。"
      >
        <FieldSwitch
          id="cloud115_health_enabled"
          label="定时检查 Cookie"
          wide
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
.c115-qr-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
/* 需要压过全局 .form-select 的 width:100% */
.c115-qr-row .form-select.c115-app {
  flex: 1 1 auto;
  width: auto;
  min-width: 0;
  height: 36px;
  color-scheme: dark;
}
.c115-qr-row .btn,
.c115-sync-row .btn {
  flex: 0 0 auto;
}
.c115-sync-row {
  display: flex;
}
:root[data-theme='light'] .c115-qr-row .form-select.c115-app {
  color-scheme: light;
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
