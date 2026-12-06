<script setup lang="ts">
// features/config/components/panels/HdhivePanel.vue —— HDHive
// 主体两块：上面是账号卡片（每个账号上次签到的结果、能不能立即签到）；
// 下面是自动签到：一个 24 小时表盘，把随机窗口画成一段弧、Cron 画成一个点，旁边是开关和时间设置。
// 旧版蓝本：static/admin_config/src/pages/hdhive.js render() + renderAccountModal()
// 手动签到的结果由后端写进 KV（hdhive:checkin:last:<用户名>），不在 .env 里：
//   这里只更新显示（store.applyHdhiveCheckinResults），不制造「未保存」。
// 「全部签到」在后端是后台任务（POST 回 202），这里每 2 秒查一次进度（GET /admin/api/hdhive/checkin/job）；
//   单账号签到仍然同步返回。另一轮签到（手动或定时）没结束时后端回 409。
// 自动签到服务只在启动时读取开关（core/services/hdhive_checkin.py HDHiveCheckinService.start），
// 开启和关闭都要重启服务。调度方式、时间窗口和 Cron 保存时由后端校验（services/admin_config/env_codec.py），
// 无效就保存失败；运行时才发现无效（例如手改了 .env）时，每 10 分钟报错重试，改对后不用重启。
// TG Bot 解锁资源用账号列表里第一个有用户名和密码的账号（tg_bot/features/hdhive/auth.py）。
// 原生媒体后端可用时自动签到下面多一块「订阅搜索」：原生订阅怎么搜 HDHive（搜索方式、解锁预算），
// 和官方接口的授权应用、账号授权（OAuth）。不叫「资源搜索」：那是集成总线里管全局搜索来源的面板（P2c）。
// 它和上面的签到账号是两回事（设计 6.6、第 10 节风险 6），分区标题和说明写清楚。

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ApiError } from '@/api/errors'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import Modal from '@/components/Modal.vue'
import type { HdhiveCheckinItem, HdhiveCheckinJob } from '../../api'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTune from '../FieldTune.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import NativeRe0OAuthCard from '../native/NativeRe0OAuthCard.vue'
import NativeRe0SearchCard from '../native/NativeRe0SearchCard.vue'
import { useNativeGate } from '../native/useNativeGate'
import { useConfigStore } from '../../store'
import { formatSeconds } from '../../probe'
import { ICON } from '../../icons'
import { cronError } from '../../validators'

interface HdhiveAccount {
  username: string
  remark?: string
  password?: string
  has_password?: boolean
  last_checkin?: {
    kind?: string
    ok?: boolean
    message?: string
    ts?: string
    description?: string
    points?: number | null
  }
}

const HIVE_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 22 8 22 16 12 22 2 16 2 8 12 2"/><line x1="12" y1="2" x2="12" y2="22"/><line x1="2" y1="8" x2="22" y2="16"/><line x1="22" y1="8" x2="2" y2="16"/></svg>`
const PLAY_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="5 3 19 12 5 21 5 3"/></svg>`
const PLUS_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`

const SCHEDULE_OPTIONS = [
  { value: 'random', label: '随机窗口', desc: '每天在时间窗口内随机签到一次。' },
  { value: 'cron', label: 'Cron', desc: '按 Cron 表达式在固定时间签到。' },
]
const DISCOVERY_TTL_PRESETS = [
  { value: 86400, label: '1 天' },
  { value: 604800, label: '7 天' },
  { value: 2592000, label: '30 天' },
]
const CRON_PRESETS = [
  { value: '5 9 * * *', label: '每天 09:05' },
  { value: '30 8 * * *', label: '每天 08:30' },
  { value: '0 21 * * *', label: '每天 21:00' },
]

const store = useConfigStore()
const toast = useToast()
const confirm = useConfirm()
const route = useRoute()
const native = useNativeGate()

const advanced = computed(() => String(route.query.advanced ?? '') === '1')

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

const accounts = computed<HdhiveAccount[]>(() => {
  const v = store.current.hdhive_accounts
  return Array.isArray(v) ? (v as HdhiveAccount[]) : []
})

const originalAccounts = computed<HdhiveAccount[]>(() => {
  const v = store.original.hdhive_accounts
  return Array.isArray(v) ? (v as HdhiveAccount[]) : []
})

function isPersisted(username: string): boolean {
  return originalAccounts.value.some((a) => String(a?.username ?? '') === username)
}

// 已保存且有密码的第一个账号：TG Bot 解锁资源时用它、扣它的积分。
const unlockAccount = computed(
  () => originalAccounts.value.find((a) => a?.username && a.has_password)?.username ?? '',
)

function fmtTs(ts: string | undefined): string {
  const s = String(ts ?? '').trim()
  if (!s) return ''
  const t = Date.parse(s)
  if (!Number.isFinite(t)) return s
  return new Date(t).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

type Tone = 'ok' | 'warn' | 'err' | 'idle'

interface AccStatus {
  tone: Tone
  label: string
  detail: string
  ts: string
}

function accountStatus(a: HdhiveAccount): AccStatus {
  if (!isPersisted(String(a.username ?? ''))) {
    return { tone: 'idle', label: '待保存', detail: '保存后可立即签到', ts: '' }
  }
  const lc = a.last_checkin
  if (lc && typeof lc === 'object' && lc.kind) {
    const ts = fmtTs(lc.ts)
    const points = typeof lc.points === 'number' ? `获得 ${lc.points} 积分` : ''
    if (lc.kind === 'success') return { tone: 'ok', label: '签到成功', detail: points, ts }
    if (lc.kind === 'already') return { tone: 'ok', label: '今日已签到', detail: points, ts }
    if (lc.kind === 'challenge_required') {
      return {
        tone: 'warn',
        label: '需人工验证',
        detail: String(lc.description || lc.message || '请在 HDHive 网页完成人机验证后重试'),
        ts,
      }
    }
    if (lc.kind === 'failed') {
      return {
        tone: 'err',
        label: '签到失败',
        detail: String(lc.description || lc.message || ''),
        ts,
      }
    }
    return { tone: 'idle', label: String(lc.message || '未签到'), detail: '', ts }
  }
  const hasPwd = a.has_password === true || Boolean(String(a.password ?? '').trim())
  return hasPwd
    ? { tone: 'idle', label: '未签到', detail: '', ts: '' }
    : { tone: 'err', label: '缺少密码', detail: '编辑账号补上密码，否则保存时会被跳过', ts: '' }
}

function avatarFor(username: string): string {
  return (username || '?').slice(0, 1).toUpperCase()
}

// 头像底色按用户名固定取一个，几个账号并排时一眼分得开。
const AVATAR_HUES = ['#f97316', '#8b5cf6', '#0ea5e9', '#10b981', '#ec4899', '#eab308']
function avatarHue(username: string): string {
  let h = 0
  for (const ch of String(username)) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return AVATAR_HUES[h % AVATAR_HUES.length]
}

const summary = computed(() => {
  let ok = 0
  let err = 0
  let warn = 0
  for (const a of accounts.value) {
    const s = accountStatus(a)
    if (s.tone === 'ok') ok += 1
    else if (s.tone === 'err') err += 1
    else if (s.tone === 'warn') warn += 1
  }
  return { total: accounts.value.length, ok, err, warn }
})

const checkinOn = computed(() => truthy(store.current.hdhive_checkin_enabled))
const checkinOnSaved = computed(() => truthy(store.original.hdhive_checkin_enabled))

const overviewTone = computed<Tone>(() => {
  if (!summary.value.total) return 'idle'
  if (summary.value.err) return 'err'
  if (summary.value.warn) return 'warn'
  return summary.value.ok ? 'ok' : 'idle'
})
// 胶囊直接说出最需要处理的事；具体分布在概览的「账号」节点里。
const overviewLabel = computed(() => {
  const { total, err, warn } = summary.value
  if (!total) return '暂无账号'
  if (err) return `${total} 个账号 · ${err} 个异常`
  if (warn) return `${total} 个账号 · ${warn} 个需人工验证`
  return `${total} 个账号`
})

// ============ 自动签到调度 ============

const scheduleMode = computed(() =>
  String(store.current.hdhive_checkin_schedule_mode ?? 'random').trim() === 'cron'
    ? 'cron'
    : 'random',
)

const randomWindowStart = computed<string>({
  get: () => String(store.current.hdhive_checkin_random_window_start ?? '08:00'),
  set: (v) => store.setField('hdhive_checkin_random_window_start', v),
})
const randomWindowEnd = computed<string>({
  get: () => String(store.current.hdhive_checkin_random_window_end ?? '22:00'),
  set: (v) => store.setField('hdhive_checkin_random_window_end', v),
})

function toMinutes(v: string): number | null {
  const m = String(v ?? '').match(/^(\d{1,2}):(\d{2})$/)
  if (!m) return null
  const h = Number(m[1])
  const min = Number(m[2])
  if (h > 23 || min > 59) return null
  return h * 60 + min
}

const windowRange = computed(() => {
  const a = toMinutes(randomWindowStart.value)
  const b = toMinutes(randomWindowEnd.value)
  return { a, b, ok: a != null && b != null && a < b }
})

// 和后端一样：每一端都要是 HH:MM（清空也算无效），开始要早于结束；不管调度方式是什么都校验。
const windowError = computed(() => {
  const { a, b } = windowRange.value
  if (a == null || b == null) return '开始和结束时间都要填'
  return a < b ? '' : '开始时间必须早于结束时间，不支持跨午夜'
})
store.registerFieldCheck({
  ids: ['hdhive_checkin_random_window_start', 'hdhive_checkin_random_window_end'],
  label: '时间窗口',
  error: () => windowError.value,
})

function cronErrorOf(value: unknown): string {
  return cronError(String(value ?? ''))
}
const cronErr = computed(() => cronErrorOf(store.current.hdhive_checkin_cron))

const scheduleMeta = computed(() => {
  if (!checkinOn.value) return '未开启'
  if (scheduleMode.value === 'cron')
    return `Cron · ${String(store.current.hdhive_checkin_cron ?? '') || '5 9 * * *'}`
  return `每天 ${randomWindowStart.value}–${randomWindowEnd.value} 随机一次`
})

// ============ 24 小时表盘 ============
// 0 点在正上方，顺时针一圈是 24 小时。
const R = 70
function pointAt(minutes: number, r = R): { x: number; y: number } {
  const a = (minutes / 1440) * Math.PI * 2 - Math.PI / 2
  return { x: 90 + r * Math.cos(a), y: 90 + r * Math.sin(a) }
}
function arcPath(m0: number, m1: number): string {
  const p0 = pointAt(m0)
  const p1 = pointAt(m1)
  const large = m1 - m0 > 720 ? 1 : 0
  return `M ${p0.x.toFixed(2)} ${p0.y.toFixed(2)} A ${R} ${R} 0 ${large} 1 ${p1.x.toFixed(2)} ${p1.y.toFixed(2)}`
}
// 只认「分 时」都是数字的 Cron（例如 5 9 * * *），其余写法不画点。
const cronMinutes = computed<number | null>(() => {
  const m = String(store.current.hdhive_checkin_cron ?? '').trim() || '5 9 * * *'
  const parts = m.split(/\s+/)
  if (parts.length !== 5 || !/^\d+$/.test(parts[0]) || !/^\d+$/.test(parts[1])) return null
  const mm = Number(parts[0])
  const hh = Number(parts[1])
  return hh <= 23 && mm <= 59 ? hh * 60 + mm : null
})
const dial = computed(() => {
  const ticks = [0, 3, 6, 9, 12, 15, 18, 21].map((h) => {
    const o = pointAt(h * 60, R + 15)
    return { h, x: o.x, y: o.y, major: h % 6 === 0 }
  })
  const hourMarks = Array.from({ length: 24 }, (_, h) => {
    const a = pointAt(h * 60, R - 8)
    const b = pointAt(h * 60, R - (h % 6 === 0 ? 14 : 11))
    return { h, a, b }
  })
  if (scheduleMode.value === 'cron') {
    const at = cronMinutes.value
    return {
      ticks,
      hourMarks,
      arc: '',
      dot: at == null ? null : pointAt(at),
      ok: cronErr.value === '',
    }
  }
  const { a, b, ok } = windowRange.value
  if (a == null || b == null || !ok) return { ticks, hourMarks, arc: '', dot: null, ok: false }
  return { ticks, hourMarks, arc: arcPath(a, b), dot: null, ok: true }
})
const nextDot = computed(() => {
  if (!checkinOnSaved.value) return null
  const next = Date.parse(String(store.current.hdhive_checkin_next_run_at ?? ''))
  if (!Number.isFinite(next)) return null
  const d = new Date(next)
  return pointAt(d.getHours() * 60 + d.getMinutes(), R - 21)
})
const dialCenter = computed(() => {
  if (!checkinOn.value) return { big: '未开启', small: '仍可手动签到' }
  if (scheduleMode.value === 'cron') {
    const at = cronMinutes.value
    const text =
      at == null
        ? 'Cron'
        : `${String(Math.floor(at / 60)).padStart(2, '0')}:${String(at % 60).padStart(2, '0')}`
    return { big: text, small: '每天固定时间' }
  }
  return windowRange.value.ok
    ? { big: `${randomWindowStart.value}`, small: `到 ${randomWindowEnd.value} 之间随机` }
    : { big: '无效', small: '开始要早于结束' }
})
const nextText = computed(() => {
  if (!checkinOnSaved.value) return '自动签到未开启'
  const next = String(store.current.hdhive_checkin_next_run_at ?? '').trim()
  if (!next) return '还没有排期：开启后需重启服务，Worker 才会排期'
  const day = String(store.current.hdhive_checkin_planned_for_date ?? '').trim()
  return day ? `下次 ${fmtTs(next)}（计划日期 ${day}）` : `下次 ${fmtTs(next)}`
})

// ============ Account Modal ============
const modalOpen = ref(false)
const modalTitle = ref('新增账号')
const modalUsername = ref('')
const modalPassword = ref('')
const modalRemark = ref('')
const modalHint = ref('')
const editingUsername = ref<string | null>(null)

function closeModal(): void {
  modalOpen.value = false
}

function openAdd(): void {
  editingUsername.value = null
  modalTitle.value = '新增账号'
  modalUsername.value = ''
  modalPassword.value = ''
  modalRemark.value = ''
  modalHint.value = ''
  modalOpen.value = true
}

function openEdit(username: string): void {
  const acc = accounts.value.find((a) => String(a.username ?? '') === username)
  if (!acc) {
    toast.warn('未找到要编辑的账号（可能已被删除）。')
    return
  }
  editingUsername.value = username
  modalTitle.value = '编辑账号'
  modalUsername.value = username
  modalPassword.value = ''
  modalRemark.value = String(acc.remark ?? '')
  modalHint.value = ''
  modalOpen.value = true
}

function saveAccountModal(): void {
  const username = modalUsername.value.trim()
  const password = modalPassword.value.trim()
  const remark = modalRemark.value.trim()

  if (!username) {
    modalHint.value = '用户名不能为空。'
    return
  }

  const list = accounts.value.slice()
  if (editingUsername.value === null) {
    if (!password) {
      modalHint.value = '新增账号必须填写密码。'
      return
    }
    if (list.some((a) => String(a.username ?? '') === username)) {
      modalHint.value = '该用户名已存在，请勿重复添加。'
      return
    }
    list.push({ username, remark, password, has_password: true })
  } else {
    const idx = list.findIndex((a) => String(a.username ?? '') === editingUsername.value)
    if (idx < 0) {
      modalHint.value = '未找到要编辑的账号（可能已被删除）。'
      return
    }
    const cur = { ...list[idx] }
    cur.remark = remark
    if (password) {
      cur.password = password
      cur.has_password = true
    } else {
      delete cur.password
    }
    list[idx] = cur
  }
  store.setField('hdhive_accounts', list)
  modalOpen.value = false
  toast.success('已更新账号列表，点页面底部的「保存」后生效')
}

async function deleteAccount(username: string): Promise<void> {
  const ok = await confirm.confirm({
    title: '删除 HDHive 账号',
    message: `确定删除账号：${username} ？删除后该账号将不再参与签到，且无法恢复。`,
    okText: '删除',
    cancelText: '取消',
    danger: true,
  })
  if (!ok) return
  const list = accounts.value.filter((a) => String(a.username ?? '') !== username)
  store.setField('hdhive_accounts', list)
  toast.success('已删除账号，点页面底部的「保存」后生效')
}

// ============ Checkin ============
const JOB_POLL_MS = 2000
// 查进度连续失败这么多次才提示一次；之后照常每 2 秒重试
const JOB_POLL_WARN_AFTER = 3

const checkinBusy = ref<Set<string>>(new Set())
const checkinAllStarting = ref(false)
// 正在跑的那一轮「全部签到」；跑完就清空
const checkinJob = ref<HdhiveCheckinJob | null>(null)
const checkinAllBusy = computed(() => checkinAllStarting.value || isUnfinished(checkinJob.value))
const checkinAllLabel = computed(() => {
  const job = checkinJob.value
  if (job?.status === 'waiting') return '等定时签到结束…'
  if (job?.status === 'running' && job.total > 0) return `签到中 ${job.done}/${job.total}…`
  return checkinAllBusy.value ? '签到中…' : '全部立即签到'
})

let jobPollTimer: ReturnType<typeof setTimeout> | null = null
// 每次查进度加一；回来时不是最新一次就丢掉，免得旧结果盖掉新状态
let jobPollSeq = 0
let jobPollFailures = 0
let disposed = false

function resultsOf(data: { results?: unknown } | null | undefined): HdhiveCheckinItem[] {
  return Array.isArray(data?.results) ? (data.results as HdhiveCheckinItem[]) : []
}

function isBusyError(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 409
}

// 还没跑完：在签，或者排在定时签到后面等着
function isUnfinished(job: HdhiveCheckinJob | null | undefined): boolean {
  return job?.status === 'running' || job?.status === 'waiting'
}

function stopJobPolling(): void {
  if (jobPollTimer != null) {
    clearTimeout(jobPollTimer)
    jobPollTimer = null
  }
}

function scheduleJobPoll(): void {
  stopJobPolling()
  if (disposed) return
  jobPollTimer = setTimeout(() => {
    jobPollTimer = null
    void pollJob()
  }, JOB_POLL_MS)
}

function announceJob(job: HdhiveCheckinJob): void {
  const results = resultsOf(job)
  const okN = results.filter((r) => r?.ok === true).length
  const failN = results.length - okN
  if (job.status === 'failed') toast.error(`全部签到失败：${job.detail || '原因未知，请查看日志'}`)
  else if (job.status === 'interrupted') toast.warn(`全部签到没跑完：${job.detail || '服务重启过'}`)
  else if (failN) toast.warn(`签到完成：成功 ${okN}，失败 ${failN}`)
  else toast.success(`签到完成：成功 ${okN}`)
}

// 把服务端的任务状态套到面板上。打开面板时已经结束、又不是这里发起的那一轮不用管：
// 结果早已写进各账号的「上次签到」，加载配置时就带回来了。
function applyJob(job: HdhiveCheckinJob | null): void {
  const tracked = store.hdhiveCheckinJobId
  if (tracked && job?.id !== tracked) {
    store.hdhiveCheckinJobId = ''
    checkinJob.value = null
    toast.warn('没拿到这一轮全部签到的结果（服务可能重启过），以每个账号卡片上的「上次签到」为准')
  }
  if (job && isUnfinished(job)) {
    store.hdhiveCheckinJobId = job.id
    checkinJob.value = job
    store.applyHdhiveCheckinResults(resultsOf(job))
    scheduleJobPoll()
    return
  }
  checkinJob.value = null
  if (!job || job.id !== store.hdhiveCheckinJobId) return
  store.hdhiveCheckinJobId = ''
  store.applyHdhiveCheckinResults(resultsOf(job))
  announceJob(job)
}

async function pollJob(): Promise<void> {
  stopJobPolling()
  const seq = ++jobPollSeq
  let job: HdhiveCheckinJob | null
  try {
    job = await store.api.hdhive.checkinJob()
  } catch (err) {
    if (disposed || seq !== jobPollSeq) return
    // 没有在跟的任务时不用重试：打开面板时查一下只是为了接上可能正在跑的那一轮
    if (!store.hdhiveCheckinJobId) return
    jobPollFailures += 1
    if (jobPollFailures === JOB_POLL_WARN_AFTER) {
      const msg = err instanceof Error ? err.message : '网络或服务异常'
      toast.warn(`查签到进度失败：${msg}，会继续重试`)
    }
    scheduleJobPoll()
    return
  }
  if (disposed || seq !== jobPollSeq) return
  jobPollFailures = 0
  applyJob(job)
}

async function runCheckinAll(): Promise<void> {
  if (checkinAllBusy.value || checkinBusy.value.size) return
  checkinAllStarting.value = true
  jobPollFailures = 0
  try {
    // 后端按 .env 里已保存的账号逐个签到
    const job = await store.api.hdhive.startCheckinAll()
    if (!job) {
      toast.warn('签到已触发，但没拿到任务状态（请查看日志）')
      return
    }
    // 先记下任务 ID：这时面板已经关了，下次打开也能接上这一轮
    store.hdhiveCheckinJobId = job.id
    if (disposed) return
    jobPollSeq += 1
    applyJob(job)
  } catch (err) {
    if (isBusyError(err)) {
      toast.warn(err.message)
      if (!disposed) void pollJob()
      return
    }
    const msg = err instanceof Error ? err.message : '网络或服务异常'
    toast.error(`立即签到失败：${msg}`)
  } finally {
    checkinAllStarting.value = false
  }
}

async function runCheckinOne(username: string): Promise<void> {
  if (!username || checkinAllBusy.value || checkinBusy.value.has(username)) return
  checkinBusy.value.add(username)
  try {
    const results = resultsOf(await store.api.hdhive.runCheckin({ username }))
    store.applyHdhiveCheckinResults(results)
    const r0 = results.find((r) => String(r.username ?? '') === username)
    if (r0) {
      const ok = r0.ok === true
      const tip = ok
        ? r0.kind === 'already'
          ? '已签到'
          : '签到成功'
        : r0.kind === 'challenge_required'
          ? '需要人工验证'
          : `失败：${String(r0.description ?? r0.message ?? '未知错误')}`
      if (ok) toast.success(`账号 ${username}：${tip}`)
      else toast.error(`账号 ${username}：${tip}`)
    } else {
      toast.warn('签到已触发，但未拿到结果（请查看日志）')
    }
  } catch (err) {
    if (isBusyError(err)) {
      toast.warn(err.message)
      // 占着的可能是别处发起的「全部签到」，查一下好显示它的进度
      if (!disposed) void pollJob()
      return
    }
    const msg = err instanceof Error ? err.message : '网络或服务异常'
    toast.error(`立即签到失败：${msg}`)
  } finally {
    checkinBusy.value.delete(username)
  }
}

// 打开面板先查一次：可能有一轮正在跑（别的标签页发起的，或者切走前发起的）
onMounted(() => {
  void pollJob()
})

onBeforeUnmount(() => {
  disposed = true
  stopJobPolling()
})
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="hdhive">
    <CfgHero
      :icon="HIVE_ICON"
      title="HDHive"
      subtitle="账号 · 自动签到"
      :tone="overviewTone"
      :label="overviewLabel"
    />
    <div class="svc-panel-body">
      <CfgSection
        title="账号"
        meta="密码不会回显"
        footnote="手动签到的结果只更新这里的显示，不改配置；账号的增删改要点页面底部的「保存」才生效。TG Bot 解锁资源时用第一个已保存、有密码的账号，扣它的积分。"
      >
        <template #actions>
          <button
            type="button"
            class="cfg-hero-btn"
            :disabled="checkinAllBusy || checkinBusy.size > 0 || !accounts.length"
            data-action="hdhive-run-checkin-all"
            @click="runCheckinAll"
          >
            <span class="hd-btn-icon" v-html="PLAY_ICON" />
            {{ checkinAllLabel }}
          </button>
          <button
            type="button"
            class="btn btn-sm btn-primary"
            data-action="hdhive-open-add-account"
            @click="openAdd"
          >
            <span class="hd-btn-icon" v-html="PLUS_ICON" />
            新增账号
          </button>
        </template>
        <div id="hdhiveAccountsGrid" class="hd-grid" aria-label="HDHive 账号列表">
          <div v-if="!accounts.length" class="hd-empty">
            <span class="hd-empty-icon" aria-hidden="true" v-html="ICON.users" />
            <span class="hd-empty-title">还没有 HDHive 账号</span>
            <span class="hd-empty-desc"
              >点右上角「新增账号」，添加后即可参与每日自动签到和手动立即签到。</span
            >
          </div>
          <article
            v-for="acc in accounts"
            v-else
            :key="acc.username"
            class="hdhive-acc"
            :data-username="acc.username"
            :data-tone="accountStatus(acc).tone"
          >
            <header class="hd-acc-head">
              <span
                class="hd-avatar"
                aria-hidden="true"
                :style="{ '--hue': avatarHue(String(acc.username)) }"
                >{{ avatarFor(String(acc.username)) }}</span
              >
              <span class="hd-acc-id">
                <span class="hd-acc-name">{{ acc.username }}</span>
                <span class="hd-acc-remark">{{ acc.remark || '未填备注' }}</span>
              </span>
              <span class="hd-acc-status" :data-tone="accountStatus(acc).tone">{{
                accountStatus(acc).label
              }}</span>
            </header>
            <p class="hd-acc-meta">
              <span v-if="accountStatus(acc).detail" :data-tone="accountStatus(acc).tone">{{
                accountStatus(acc).detail
              }}</span>
              <span v-if="accountStatus(acc).ts" class="hd-acc-ts">{{
                accountStatus(acc).ts
              }}</span>
              <span v-if="!accountStatus(acc).detail && !accountStatus(acc).ts" class="hd-acc-ts">
                还没有签到记录
              </span>
            </p>
            <span
              v-if="acc.username === unlockAccount"
              class="hd-unlock-tag"
              title="Bot 解锁资源时用这个账号登录，扣它的积分"
              >TG 解锁使用</span
            >
            <footer class="hd-acc-actions">
              <button
                v-if="isPersisted(String(acc.username))"
                type="button"
                class="btn btn-sm btn-secondary"
                :disabled="checkinAllBusy || checkinBusy.has(String(acc.username))"
                data-action="hdhive-run-checkin-one"
                :data-username="acc.username"
                @click="runCheckinOne(String(acc.username))"
              >
                {{ checkinBusy.has(String(acc.username)) ? '签到中…' : '立即签到' }}
              </button>
              <button
                v-else
                type="button"
                class="btn btn-sm btn-secondary"
                disabled
                title="请先保存配置"
              >
                保存后可签到
              </button>
              <button
                type="button"
                class="btn btn-sm btn-ghost"
                data-action="hdhive-open-edit-account"
                :data-username="acc.username"
                @click="openEdit(String(acc.username))"
              >
                编辑
              </button>
              <button
                type="button"
                class="btn btn-sm btn-danger-ghost"
                data-action="hdhive-delete-account"
                :data-username="acc.username"
                @click="deleteAccount(String(acc.username))"
              >
                删除
              </button>
            </footer>
          </article>
        </div>
      </CfgSection>

      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">自动签到</span>
          <span class="svc-section-meta">{{ scheduleMeta }}</span>
        </div>
        <div class="cfg-card hd-sched" :class="{ off: !checkinOn }">
          <div class="hd-dial">
            <div class="hd-dial-face">
              <svg viewBox="0 0 180 180" aria-hidden="true">
                <defs>
                  <linearGradient id="hdArc" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0" stop-color="var(--accent-2)" />
                    <stop offset="1" stop-color="var(--accent)" />
                  </linearGradient>
                </defs>
                <circle class="hd-dial-ring" cx="90" cy="90" :r="R" />
                <line
                  v-for="m in dial.hourMarks"
                  :key="m.h"
                  class="hd-dial-mark"
                  :class="{ major: m.h % 6 === 0 }"
                  :x1="m.a.x"
                  :y1="m.a.y"
                  :x2="m.b.x"
                  :y2="m.b.y"
                />
                <path v-if="dial.arc" class="hd-dial-arc" :d="dial.arc" />
                <circle
                  v-if="dial.dot"
                  class="hd-dial-dot"
                  :cx="dial.dot.x"
                  :cy="dial.dot.y"
                  r="7"
                />
                <circle v-if="nextDot" class="hd-dial-next" :cx="nextDot.x" :cy="nextDot.y" r="4" />
                <text
                  v-for="t in dial.ticks"
                  :key="t.h"
                  class="hd-dial-hour"
                  :class="{ major: t.major }"
                  :x="t.x"
                  :y="t.y"
                  text-anchor="middle"
                  dominant-baseline="central"
                >
                  {{ t.h }}
                </text>
              </svg>
              <div class="hd-dial-center">
                <b :class="{ bad: checkinOn && !dial.ok }">{{ dialCenter.big }}</b>
                <small>{{ dialCenter.small }}</small>
              </div>
            </div>
            <ul class="hd-dial-legend" aria-hidden="true">
              <li v-if="scheduleMode === 'random'"><i class="arc" />签到窗口</li>
              <li v-else><i class="dot" />签到时刻</li>
              <li v-if="nextDot"><i class="next" />下次</li>
            </ul>
          </div>

          <div class="hd-sched-form">
            <FieldSwitch
              id="hdhive_checkin_enabled"
              class="hd-sched-switch"
              plain
              label="每日自动签到"
              desc="开启和关闭都要重启服务才生效；关闭后仍可手动签到。"
            />
            <CfgNote v-if="checkinOn !== checkinOnSaved" tone="warn">
              保存后还要重启服务，自动签到才会{{ checkinOn ? '开始排期' : '停止' }}。
            </CfgNote>
            <FieldChoice
              id="hdhive_checkin_schedule_mode"
              label="调度方式"
              :options="SCHEDULE_OPTIONS"
              fallback="random"
            />
            <div v-if="scheduleMode === 'random'" id="hdhiveRandomWindowGroup" class="form-group">
              <label class="form-label" for="hdhive_checkin_random_window_start">时间窗口</label>
              <div class="hd-window-inputs">
                <input
                  id="hdhive_checkin_random_window_start"
                  v-model="randomWindowStart"
                  type="time"
                  class="form-input hd-time"
                  :class="{ 'input-error': !windowRange.ok }"
                  aria-label="随机窗口开始时间"
                />
                <span class="hd-window-sep" aria-hidden="true">至</span>
                <input
                  id="hdhive_checkin_random_window_end"
                  v-model="randomWindowEnd"
                  type="time"
                  class="form-input hd-time"
                  :class="{ 'input-error': !windowRange.ok }"
                  aria-label="随机窗口结束时间"
                />
              </div>
              <p v-if="windowError" class="form-error" role="alert">
                {{ windowError }}，否则保存会失败。
              </p>
              <span v-else class="form-hint">按容器本地时区计算。</span>
            </div>
            <div v-else id="hdhiveCronGroup">
              <FieldInput
                id="hdhive_checkin_cron"
                label="Cron 表达式"
                placeholder="5 9 * * *"
                mono
                :presets="CRON_PRESETS"
                :validate="cronErrorOf"
                hint="分 时 日 月 周，按容器本地时区计算；留空时用 5 9 * * *。表达式无效时保存会失败。"
              />
            </div>
            <p
              class="hd-next"
              :data-on="checkinOnSaved && !!store.current.hdhive_checkin_next_run_at"
            >
              <span v-html="ICON.clock" />{{ nextText }}
            </p>
            <p class="hd-sched-foot">
              修改调度方式、时间窗口或 Cron 后，从下一轮排期开始生效；重启服务可立即生效。
            </p>
          </div>
        </div>
      </section>

      <section v-if="native" class="svc-section hd-native" data-role="re0-native">
        <div class="svc-section-head">
          <span class="svc-section-title">订阅搜索</span>
          <span class="svc-section-meta">原生媒体后端 · 和上面的签到账号是两回事</span>
        </div>
        <NativeRe0SearchCard />
        <NativeRe0OAuthCard />
      </section>

      <CfgSection
        v-if="advanced"
        id="hdhiveAdvancedBox"
        title="高级（排障用）"
        meta="仅在 URL 加 ?advanced=1 时显示"
        desc="普通使用不需要改这里。"
      >
        <FieldSwitch
          id="hdhive_login_discovery_enabled"
          :fallback="true"
          label="自动发现登录动作 ID"
          desc="推荐开启。关闭时使用下面的覆盖值或内置值。"
        />
        <FieldSwitch
          id="hdhive_checkin_discovery_enabled"
          :fallback="true"
          label="自动发现签到动作 ID"
          desc="推荐开启。关闭时使用下面的覆盖值或内置值。"
        />
        <FieldInput
          id="hdhive_login_action_id_override"
          label="登录动作 ID（十六进制）"
          placeholder="留空表示自动发现或使用内置值"
          mono
        />
        <FieldInput
          id="hdhive_checkin_action_id_override"
          label="签到动作 ID（十六进制）"
          placeholder="留空表示自动发现或使用内置值"
          mono
        />
        <FieldTune
          id="hdhive_login_discovery_ttl_sec"
          label="登录动作 ID 缓存时长"
          unit="秒"
          integer
          :presets="DISCOVERY_TTL_PRESETS"
          :format="formatSeconds"
          hint="默认 30 天。"
        />
        <FieldTune
          id="hdhive_checkin_discovery_ttl_sec"
          label="签到动作 ID 缓存时长"
          unit="秒"
          integer
          :presets="DISCOVERY_TTL_PRESETS"
          :format="formatSeconds"
          hint="默认 30 天。"
        />
      </CfgSection>
    </div>

    <Modal
      :open="modalOpen"
      id="hdhiveAccountModal"
      feature="config"
      :title="modalTitle"
      :lock-scroll="false"
      @close="closeModal"
    >
      <div class="hd-modal-body">
        <div class="form-group">
          <label class="form-label" for="hdhiveAccountUsername">用户名</label>
          <input
            id="hdhiveAccountUsername"
            v-model="modalUsername"
            type="text"
            class="form-input"
            placeholder="用户名/邮箱"
            :disabled="editingUsername !== null"
            autocomplete="off"
            autocapitalize="off"
            autocorrect="off"
            spellcheck="false"
          />
        </div>
        <FieldSecret
          id="hdhiveAccountPassword"
          v-model="modalPassword"
          label="密码"
          placeholder="新增必填；编辑时留空=不改密码"
          hint="密码不会回显；编辑时不填密码表示保持原密码不变"
          :allow-copy="false"
          standalone
        />
        <div class="form-group">
          <label class="form-label" for="hdhiveAccountRemark">备注/昵称（可选）</label>
          <input
            id="hdhiveAccountRemark"
            v-model="modalRemark"
            type="text"
            class="form-input"
            placeholder="例如：主号"
            autocomplete="off"
          />
        </div>
        <div v-if="modalHint" id="hdhiveAccountModalHint" class="form-error">
          {{ modalHint }}
        </div>
      </div>

      <template #footer>
        <button class="btn btn-secondary" type="button" @click="closeModal">取消</button>
        <button class="btn btn-primary" type="button" @click="saveAccountModal">保存</button>
      </template>
    </Modal>
  </article>
</template>

<style scoped>
.hd-btn-icon {
  display: inline-flex;
}
.hd-btn-icon :deep(svg) {
  width: 14px;
  height: 14px;
}
/* 账号卡片：头像 + 名字 + 状态徽标，底部一排操作；状态决定头像右下角的圆点 */
.hd-grid {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
}
.hd-empty {
  grid-column: 1 / -1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 28px 20px;
  text-align: center;
  border-radius: 14px;
  border: 1px dashed var(--border-strong);
}
.hd-empty-icon {
  display: inline-grid;
  place-items: center;
  width: 40px;
  height: 40px;
  margin-bottom: 4px;
  border-radius: 12px;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.hd-empty-icon :deep(svg) {
  width: 18px;
  height: 18px;
}
.hd-empty-title {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-strong);
}
.hd-empty-desc {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.hdhive-acc {
  --tone: transparent;
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 16px 16px 14px;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  box-shadow: var(--cfg-card-shadow);
  overflow: hidden;
  transition: border-color var(--motion-fast) var(--easing);
}
.hdhive-acc:hover {
  border-color: var(--border-strong);
}
/* 状态只染卡片顶边一条细线，卡片本身保持中性 */
.hdhive-acc::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 2px;
  background: linear-gradient(90deg, var(--tone), transparent 85%);
}
.hdhive-acc[data-tone='ok'] {
  --tone: var(--state-success);
}
.hdhive-acc[data-tone='warn'] {
  --tone: var(--state-warning);
}
.hdhive-acc[data-tone='err'] {
  --tone: var(--state-error);
}
.hd-acc-head {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.hd-avatar {
  position: relative;
  flex: 0 0 auto;
  width: 40px;
  height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 11px;
  font-size: var(--fs-lg);
  font-weight: 700;
  color: #fff;
  background: linear-gradient(
    150deg,
    color-mix(in srgb, var(--hue, var(--accent)) 72%, #fff),
    var(--hue, var(--accent)) 70%
  );
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.25),
    0 6px 14px -8px var(--hue, var(--accent));
}
.hd-avatar::after {
  content: '';
  position: absolute;
  right: -3px;
  bottom: -3px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid var(--surface-2);
  background: var(--state-idle);
}
.hdhive-acc[data-tone='ok'] .hd-avatar::after {
  background: var(--state-success);
}
.hdhive-acc[data-tone='warn'] .hd-avatar::after {
  background: var(--state-warning);
}
.hdhive-acc[data-tone='err'] .hd-avatar::after {
  background: var(--state-error);
}
.hd-acc-id {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.hd-acc-name {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-strong);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hd-acc-remark {
  font-size: var(--fs-sm);
  color: var(--text-faint);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hd-acc-status {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 22px;
  color: var(--muted);
  background: color-mix(in srgb, var(--text) 8%, transparent);
}
.hd-acc-status[data-tone='ok'] {
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 13%, transparent);
}
.hd-acc-status[data-tone='warn'] {
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 13%, transparent);
}
.hd-acc-status[data-tone='err'] {
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 13%, transparent);
}
.hd-acc-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.hd-acc-meta [data-tone='ok'] {
  color: var(--state-success);
}
.hd-acc-meta [data-tone='err'] {
  color: var(--state-error);
}
.hd-acc-meta [data-tone='warn'] {
  color: var(--state-warning);
}
.hd-acc-ts {
  color: var(--text-faint);
}
.hd-unlock-tag {
  align-self: flex-start;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 20px;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 13%, transparent);
}
.hd-acc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--border);
}
/* 删除平时是灰字，悬停才变红：一排三个账号时不会有三块红色 */
.hd-acc-actions .btn.btn-danger-ghost {
  margin-left: auto;
  color: var(--text-faint);
  border-color: transparent;
}
.hd-acc-actions .btn.btn-danger-ghost:hover:not(:disabled) {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 40%, transparent);
  background: color-mix(in srgb, var(--state-error) 10%, transparent);
}
/* 自动签到：左边表盘，右边设置 */
.hd-sched {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  overflow: hidden;
}
.hd-dial {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 24px;
  border-right: 1px solid var(--border);
  background: radial-gradient(
    240px 240px at 50% 50%,
    color-mix(in srgb, var(--accent) 8%, transparent),
    transparent 70%
  );
}
.hd-dial-face {
  position: relative;
  width: 200px;
  height: 200px;
}
.hd-dial svg {
  width: 200px;
  height: 200px;
  overflow: visible;
}
.hd-dial-ring {
  fill: none;
  stroke: color-mix(in srgb, var(--text) 9%, transparent);
  stroke-width: 12;
}
.hd-dial-mark {
  stroke: color-mix(in srgb, var(--text) 18%, transparent);
  stroke-width: 1;
}
.hd-dial-mark.major {
  stroke: color-mix(in srgb, var(--text) 35%, transparent);
  stroke-width: 1.5;
}
.hd-dial-arc {
  fill: none;
  stroke: url(#hdArc);
  stroke-width: 12;
  stroke-linecap: round;
  filter: drop-shadow(0 0 6px var(--accent-glow));
}
.hd-dial-dot {
  fill: var(--accent);
  stroke: var(--surface-2);
  stroke-width: 3;
  filter: drop-shadow(0 0 8px var(--accent-glow));
}
.hd-dial-next {
  fill: #fff;
  stroke: var(--accent);
  stroke-width: 2;
  filter: drop-shadow(0 0 4px var(--accent-glow));
}
.hd-dial-hour {
  font-size: 8.5px;
  font-weight: 500;
  fill: color-mix(in srgb, var(--text) 32%, transparent);
  font-variant-numeric: tabular-nums;
}
.hd-dial-hour.major {
  font-size: 10px;
  font-weight: 650;
  fill: var(--text-faint);
}
.hd-dial-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  pointer-events: none;
}
.hd-dial-center b {
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text-strong);
  font-variant-numeric: tabular-nums;
}
.hd-dial-center b.bad {
  color: var(--state-error);
}
.hd-dial-center small {
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
/* 表盘下面的图例：弧 = 签到窗口，白点 = 下次 */
.hd-dial-legend {
  display: flex;
  gap: 14px;
  list-style: none;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.hd-dial-legend li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.hd-dial-legend i {
  width: 14px;
  height: 6px;
  border-radius: 3px;
  background: linear-gradient(90deg, var(--accent-2), var(--accent));
}
.hd-dial-legend i.dot,
.hd-dial-legend i.next {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.hd-dial-legend i.dot {
  background: var(--accent);
}
.hd-dial-legend i.next {
  background: #fff;
  box-shadow: inset 0 0 0 2px var(--accent);
}
.hd-sched.off .hd-dial-legend i {
  background: color-mix(in srgb, var(--text) 25%, transparent);
  box-shadow: none;
}
.hd-sched.off .hd-dial-arc,
.hd-sched.off .hd-dial-dot {
  stroke: color-mix(in srgb, var(--text) 25%, transparent);
  fill: none;
  filter: none;
}
.hd-sched.off .hd-dial-dot {
  fill: color-mix(in srgb, var(--text) 25%, transparent);
}
.hd-sched.off .hd-dial-center b {
  color: var(--muted);
}
.hd-sched-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
  padding: 22px 24px;
}
.hd-sched-form :deep(.cfg-switch.hd-sched-switch) {
  padding-bottom: 16px;
  border-bottom: 1px solid var(--border);
}
.hd-window-inputs {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: 360px;
}
/* 需要压过全局 .form-input 的 width:100%。 */
.hd-window-inputs .form-input.hd-time {
  flex: 1 1 0;
  width: auto;
  min-width: 0;
  background: var(--surface-1);
}
.hd-window-sep {
  color: var(--text-faint);
  font-size: var(--fs-sm);
}
.hd-next {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 11px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 4%, transparent);
}
.hd-next :deep(svg) {
  width: 14px;
  height: 14px;
}
.hd-next[data-on='true'] {
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 10%, transparent);
}
.hd-sched-foot {
  margin-top: -6px;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
@media (max-width: 860px) {
  .hd-sched {
    grid-template-columns: minmax(0, 1fr);
  }
  .hd-dial {
    border-right: 0;
    border-bottom: 1px solid var(--border);
  }
}
.hd-modal-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
/* 订阅搜索的两张原生卡片上下排，间距和签到账号卡片（.hd-grid）一样 */
.hd-native > .native-card + .native-card {
  margin-top: 12px;
}
</style>
