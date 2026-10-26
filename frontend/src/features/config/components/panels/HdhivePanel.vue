<script setup lang="ts">
// features/config/components/panels/HdhivePanel.vue —— HDHive
// 旧版蓝本：static/admin_config/src/pages/hdhive.js render() + renderAccountModal()
// 手动签到的结果由后端写进 KV（hdhive:checkin:last:<用户名>），不在 .env 里：
//   这里只更新显示（store.applyHdhiveCheckinResults），不制造「未保存」。
// 自动签到服务只在启动时读取开关（core/services/hdhive_checkin.py HDHiveCheckinService.start），
// 开启和关闭都要重启服务；Cron 无效时本轮服务停止，随机窗口无效时每 10 分钟报错重试。
// TG Bot 解锁资源用账号列表里第一个有用户名和密码的账号（tg_bot/features/hdhive/auth.py）。

import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import Modal from '@/components/Modal.vue'
import type { HdhiveCheckinItem } from '../../api'
import FieldInput from '../FieldInput.vue'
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
const windowBar = computed(() => {
  const { a, b, ok } = windowRange.value
  if (a == null || b == null) return { left: '0%', width: '0%', ok: false }
  const lo = Math.min(a, b)
  const hi = Math.max(a, b)
  return { left: `${(lo / 1440) * 100}%`, width: `${((hi - lo) / 1440) * 100}%`, ok }
})

const cronErr = computed(() => cronError(String(store.current.hdhive_checkin_cron ?? '')))

const scheduleMeta = computed(() => {
  if (!checkinOn.value) return '未开启'
  if (scheduleMode.value === 'cron')
    return `Cron · ${String(store.current.hdhive_checkin_cron ?? '') || '5 9 * * *'}`
  return `每天 ${randomWindowStart.value}–${randomWindowEnd.value} 随机一次`
})

// 概览：账号 → 自动签到的调度 → 下次签到。
const nodes = computed<FlowNode[]>(() => {
  const { total, ok, err, warn } = summary.value
  const accountsNode: FlowNode = {
    key: 'accounts',
    label: '账号',
    icon: ICON.users,
    value: String(total),
    unit: '个账号',
    tone: total ? (overviewTone.value === 'idle' ? undefined : overviewTone.value) : undefined,
    lines: total
      ? [
          {
            text: `成功 ${ok} · 异常 ${err} · 需人工验证 ${warn}`,
            tone: err ? 'err' : warn ? 'warn' : ok ? 'ok' : undefined,
          },
          {
            text: unlockAccount.value
              ? `TG 解锁用 ${unlockAccount.value}`
              : '没有可用于 TG 解锁的账号',
          },
        ]
      : [{ text: '还没有账号：点下面的「新增账号」' }],
  }
  const changed = checkinOn.value !== checkinOnSaved.value
  const scheduleNode: FlowNode = {
    key: 'schedule',
    label: '自动签到',
    icon: ICON.calendar,
    focus: checkinOn.value,
    text: true,
    value: !checkinOn.value
      ? '未开启'
      : scheduleMode.value === 'cron'
        ? `Cron ${String(store.current.hdhive_checkin_cron ?? '') || '5 9 * * *'}`
        : `${randomWindowStart.value}–${randomWindowEnd.value}`,
    tone: changed ? 'warn' : undefined,
    lines: changed
      ? [{ text: `保存后还要重启服务才会${checkinOn.value ? '开始排期' : '停止'}`, tone: 'warn' }]
      : checkinOn.value
        ? [
            {
              text: scheduleMode.value === 'cron' ? '按 Cron 固定时间签到' : '每天在窗口内随机一次',
              tone: 'accent',
            },
          ]
        : [{ text: '关闭时仍可手动签到' }],
  }
  const next = String(store.current.hdhive_checkin_next_run_at ?? '').trim()
  const day = String(store.current.hdhive_checkin_planned_for_date ?? '').trim()
  const nextNode: FlowNode = !checkinOnSaved.value
    ? {
        key: 'next',
        label: '下次签到',
        icon: ICON.clock,
        text: true,
        value: '—',
        lines: [{ text: '自动签到未开启' }],
      }
    : !next
      ? {
          key: 'next',
          label: '下次签到',
          icon: ICON.clock,
          text: true,
          value: '还没有排期',
          tone: 'warn',
          lines: [{ text: '开启后需重启服务，Worker 才会排期', tone: 'warn' }],
        }
      : {
          key: 'next',
          label: '下次签到',
          icon: ICON.clock,
          text: true,
          value: fmtTs(next),
          tone: 'ok',
          lines: day ? [{ text: `计划日期 ${day}` }] : [],
        }
  return [accountsNode, scheduleNode, nextNode]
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
const checkinAllBusy = ref(false)
const checkinBusy = ref<Set<string>>(new Set())

function resultsOf(data: { results?: unknown } | undefined): HdhiveCheckinItem[] {
  return Array.isArray(data?.results) ? (data.results as HdhiveCheckinItem[]) : []
}

async function runCheckinAll(): Promise<void> {
  if (checkinAllBusy.value) return
  checkinAllBusy.value = true
  try {
    const results = resultsOf(await store.api.hdhive.runCheckin({ scope: 'all' }))
    store.applyHdhiveCheckinResults(results)
    const okN = results.filter((r) => r?.ok === true).length
    const failN = results.length - okN
    if (failN) toast.warn(`已触发签到：成功 ${okN}，失败 ${failN}`)
    else toast.success(`已触发签到：成功 ${okN}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '网络或服务异常'
    toast.error(`立即签到失败：${msg}`)
  } finally {
    checkinAllBusy.value = false
  }
}

async function runCheckinOne(username: string): Promise<void> {
  if (!username || checkinBusy.value.has(username)) return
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
    const msg = err instanceof Error ? err.message : '网络或服务异常'
    toast.error(`立即签到失败：${msg}`)
  } finally {
    checkinBusy.value.delete(username)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="hdhive">
    <CfgHero
      :icon="HIVE_ICON"
      title="HDHive"
      subtitle="账号 · 自动签到"
      :tone="overviewTone"
      :label="overviewLabel"
    >
      <template #actions>
        <button
          type="button"
          class="cfg-hero-btn"
          :disabled="checkinAllBusy || !accounts.length"
          data-action="hdhive-run-checkin-all"
          @click="runCheckinAll"
        >
          <span class="hd-btn-icon" v-html="PLAY_ICON" />
          {{ checkinAllBusy ? '签到中…' : '全部立即签到' }}
        </button>
      </template>
    </CfgHero>
    <div class="svc-panel-body">
      <section class="svc-section cfg-overview">
        <CfgFlow :nodes="nodes" label="账号、自动签到和下次签到时间" />
      </section>

      <CfgSection
        title="账号"
        meta="密码不会回显"
        footnote="手动签到的结果只更新这里的显示，不改配置；账号的增删改要点页面底部的「保存」才生效。"
      >
        <template #actions>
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
              <span class="hd-avatar" aria-hidden="true">{{
                avatarFor(String(acc.username))
              }}</span>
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
                :disabled="checkinBusy.has(String(acc.username))"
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

      <CfgSection
        title="自动签到"
        :meta="scheduleMeta"
        footnote="修改调度方式或时间窗口后，从下一轮排期开始生效。"
      >
        <FieldSwitch
          id="hdhive_checkin_enabled"
          label="每日自动签到"
          desc="开启和关闭都要重启服务才生效；关闭后仍可手动签到。"
        />
        <FieldChoice
          id="hdhive_checkin_schedule_mode"
          label="调度方式"
          :options="SCHEDULE_OPTIONS"
          fallback="random"
        />
        <CfgNote v-if="checkinOn !== checkinOnSaved" tone="warn">
          保存后还要重启服务，自动签到才会{{ checkinOn ? '开始排期' : '停止' }}。
        </CfgNote>
        <CfgTile
          v-if="scheduleMode === 'random'"
          label="时间窗口"
          label-for="hdhive_checkin_random_window_start"
          :readout="windowRange.ok ? `${randomWindowStart}–${randomWindowEnd}` : '无效'"
          :readout-tone="windowRange.ok ? 'accent' : 'err'"
          wide
          hint="每天在这个时间段里随机签到一次，按容器本地时区计算；不支持跨午夜。"
        >
          <div id="hdhiveRandomWindowGroup" class="hd-window">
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
            <div class="hd-bar" aria-hidden="true">
              <span
                class="hd-bar-fill"
                :class="{ bad: !windowBar.ok }"
                :style="{ left: windowBar.left, width: windowBar.width }"
              />
            </div>
            <div class="hd-bar-ticks" aria-hidden="true">
              <span>0:00</span><span>6:00</span><span>12:00</span><span>18:00</span
              ><span>24:00</span>
            </div>
          </div>
          <template v-if="!windowRange.ok" #below>
            <p class="form-error" role="alert">
              开始时间必须早于结束时间。窗口无效时自动签到不会执行（每 10 分钟报错重试）。
            </p>
          </template>
        </CfgTile>
        <div v-else id="hdhiveCronGroup" class="hd-contents">
          <FieldInput
            id="hdhive_checkin_cron"
            label="Cron 表达式"
            placeholder="5 9 * * *"
            mono
            wide
            :presets="CRON_PRESETS"
            :error="cronErr"
            hint="分 时 日 月 周，按容器本地时区计算；留空时用 5 9 * * *。表达式无效时，自动签到会停到下次重启。"
          />
        </div>
      </CfgSection>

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
.hd-contents {
  display: contents;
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
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  transition: border-color var(--motion-fast) var(--easing);
}
.hdhive-acc:hover {
  border-color: var(--border-strong);
}
.hdhive-acc[data-tone='ok'] {
  border-color: color-mix(in srgb, var(--state-success) 28%, var(--border));
}
.hdhive-acc[data-tone='warn'] {
  border-color: color-mix(in srgb, var(--state-warning) 35%, var(--border));
}
.hdhive-acc[data-tone='err'] {
  border-color: color-mix(in srgb, var(--state-error) 35%, var(--border));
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
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 4px 12px -4px var(--accent-glow);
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
.hd-window {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.hd-window-inputs {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: 420px;
}
/* 需要压过全局 .form-input 的 width:100%。 */
.hd-window-inputs .form-input.hd-time {
  flex: 1 1 0;
  width: auto;
  min-width: 0;
}
.hd-window-sep {
  color: var(--text-faint);
  font-size: var(--fs-sm);
}
.hd-bar {
  position: relative;
  height: 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text) 10%, transparent);
  overflow: hidden;
}
.hd-bar-fill {
  position: absolute;
  top: 0;
  bottom: 0;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 10px -1px var(--accent-glow);
  transition:
    left var(--motion-base) var(--easing),
    width var(--motion-base) var(--easing);
}
.hd-bar-fill.bad {
  background: var(--state-error);
}
.hd-bar-ticks {
  display: flex;
  justify-content: space-between;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.hd-modal-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
</style>
