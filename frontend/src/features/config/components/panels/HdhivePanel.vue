<script setup lang="ts">
// features/config/components/panels/HdhivePanel.vue —— HDHive
// 旧版蓝本：static/admin_config/src/pages/hdhive.js render() + renderAccountModal()

import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import Modal from '@/components/Modal.vue'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import FieldSegment from '../FieldSegment.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'

interface HdhiveAccount {
  username: string
  remark?: string
  password?: string
  has_password?: boolean
  last_checkin?: {
    kind?: string
    message?: string
    ts?: string
    description?: string
  }
}

const HIVE_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 22 8 22 16 12 22 2 16 2 8 12 2"/><line x1="12" y1="2" x2="12" y2="22"/><line x1="2" y1="8" x2="22" y2="16"/><line x1="22" y1="8" x2="2" y2="16"/></svg>`
const PLAY_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="5 3 19 12 5 21 5 3"/></svg>`
const PLUS_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`

const SCHEDULE_OPTIONS = [
  { value: 'random', label: '随机窗口（推荐）' },
  { value: 'cron', label: 'Cron 表达式' },
]

const store = useConfigStore()
const toast = useToast()
const confirm = useConfirm()
const route = useRoute()

const advanced = computed(() => String(route.query.advanced ?? '') === '1')

const accounts = computed<HdhiveAccount[]>(() => {
  const v = store.current.hdhive_accounts
  return Array.isArray(v) ? (v as HdhiveAccount[]) : []
})

const originalAccounts = computed<HdhiveAccount[]>(() => {
  const v = store.original.hdhive_accounts
  return Array.isArray(v) ? (v as HdhiveAccount[]) : []
})

// header 账号摘要：取代永远停在「未测试」、点不动的假 pill（HDHive 无后端测试端点）。
// 统计已就绪（已保存且有状态非失败）与失败数，给一句真实概览。
const accountSummary = computed<{ tone: string; text: string }>(() => {
  const list = accounts.value
  if (!list.length) return { tone: 'idle', text: '暂无账号' }
  let ok = 0
  let err = 0
  for (const a of list) {
    const s = accountStatus(a)
    if (s.cls === 'ok') ok += 1
    else if (s.cls === 'err') err += 1
  }
  if (err) return { tone: 'err', text: `${list.length} 个账号 · ${err} 个异常` }
  return { tone: ok ? 'ok' : 'idle', text: `${list.length} 个账号 · ${ok} 个已就绪` }
})

function isPersisted(username: string): boolean {
  return originalAccounts.value.some((a) => String(a?.username ?? '') === username)
}

const scheduleMode = computed(() => {
  const v = String(store.current.hdhive_checkin_schedule_mode ?? 'random').trim()
  return v === 'cron' ? 'cron' : 'random'
})

const randomWindowStart = computed<string>({
  get: () => String(store.current.hdhive_checkin_random_window_start ?? '08:00'),
  set: (v) => store.setField('hdhive_checkin_random_window_start', v),
})
const randomWindowEnd = computed<string>({
  get: () => String(store.current.hdhive_checkin_random_window_end ?? '22:00'),
  set: (v) => store.setField('hdhive_checkin_random_window_end', v),
})

const nextRunDisplay = computed(() => {
  const next = String(store.current.hdhive_checkin_next_run_at ?? '').trim()
  const day = String(store.current.hdhive_checkin_planned_for_date ?? '').trim()
  if (!next) return '下一次运行：未生成（保存后由 Worker 计算）'
  if (day) return `下一次运行：${next}（计划日期：${day}）`
  return `下一次运行：${next}`
})

const randomWindowOk = computed(() => isValidWindow(randomWindowStart.value, randomWindowEnd.value))

function isValidWindow(start: string, end: string): boolean {
  const m1 = start.match(/^(\d{1,2}):(\d{2})$/)
  const m2 = end.match(/^(\d{1,2}):(\d{2})$/)
  if (!m1 || !m2) return false
  const a = parseInt(m1[1] ?? '0', 10) * 60 + parseInt(m1[2] ?? '0', 10)
  const b = parseInt(m2[1] ?? '0', 10) * 60 + parseInt(m2[2] ?? '0', 10)
  return a < b
}

function fmtTs(ts: string | undefined): string {
  const s = String(ts ?? '').trim()
  if (!s || s === '—') return '—'
  return s.replace('T', ' ').replace(/\.\d+Z$/, 'Z')
}

interface AccStatus {
  cls: string
  label: string
  ts: string
  message: string
}

function accountStatus(a: HdhiveAccount): AccStatus {
  if (!isPersisted(String(a.username ?? ''))) {
    return { cls: 'idle', label: '待保存', ts: '', message: '' }
  }
  const hasPwd = a.has_password === true || Boolean(String(a.password ?? '').trim())
  const lc = a.last_checkin
  if (lc && typeof lc === 'object') {
    const kind = String(lc.kind ?? '')
    const message = String(lc.message ?? '')
    const ts = String(lc.ts ?? '')
    if (kind === 'success') return { cls: 'ok', label: '签到成功', ts, message: '' }
    if (kind === 'already') return { cls: 'ok', label: '今日已签到', ts, message: '' }
    if (kind === 'failed') return { cls: 'err', label: '签到失败', ts, message }
    return { cls: 'idle', label: message || '未运行', ts, message: '' }
  }
  return { cls: hasPwd ? 'ok' : 'idle', label: hasPwd ? '已就绪' : '未保存', ts: '', message: '' }
}

function avatarFor(username: string): string {
  return (username || '?').slice(0, 1).toUpperCase()
}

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
  toast.success('已更新账号列表（别忘了点击右上角「保存更改」）')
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
  toast.success('已删除账号（别忘了保存更改）')
}

// ============ Checkin ============
const checkinAllBusy = ref(false)
const checkinBusy = ref<Set<string>>(new Set())

function applyResults(results: Array<Record<string, unknown>>): void {
  if (!Array.isArray(results) || results.length === 0) return
  const byU = new Map<string, Record<string, unknown>>()
  for (const r of results) {
    const u = String((r as { username?: string }).username ?? '')
    if (u) byU.set(u, r)
  }
  const list = accounts.value.map((a) => {
    const u = String(a.username ?? '')
    if (!byU.has(u)) return { ...a }
    const r = byU.get(u)!
    return {
      ...a,
      last_checkin: {
        kind: String((r as { kind?: string }).kind ?? ''),
        message: String((r as { message?: string }).message ?? ''),
        ts: String((r as { ts?: string }).ts ?? ''),
        description: String((r as { description?: string }).description ?? ''),
      },
    }
  })
  store.setField('hdhive_accounts', list)
}

async function runCheckinAll(): Promise<void> {
  if (checkinAllBusy.value) return
  checkinAllBusy.value = true
  try {
    const data = await store.api.hdhive.runCheckin({ scope: 'all' })
    const results = Array.isArray(data?.results)
      ? (data.results as Array<Record<string, unknown>>)
      : []
    applyResults(results)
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
    const data = await store.api.hdhive.runCheckin({ username })
    const results = Array.isArray(data?.results)
      ? (data.results as Array<Record<string, unknown>>)
      : []
    applyResults(results)
    const r0 = results.find((r) => String((r as { username?: string }).username ?? '') === username)
    if (r0) {
      const ok = r0.ok === true
      const kind = String((r0 as { kind?: string }).kind ?? '')
      const tip = ok
        ? kind === 'already'
          ? '已签到'
          : '签到成功'
        : `失败：${String((r0 as { description?: string }).description ?? r0.message ?? '未知错误')}`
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
  <article class="svc-panel" data-panel="hdhive">
    <PanelHeader
      :icon="HIVE_ICON"
      service="hdhive"
      title="HDHive"
      subtitle="影视聚合 · 账号管理 · 自动签到"
      :show-status-pill="false"
    >
      <template #actions>
        <!-- 真实账号摘要：取代永远停在「未测试」、点不动的假胶囊。 -->
        <span class="hdhive-summary-pill" :data-tone="accountSummary.tone">
          <span class="hdhive-summary-dot" />
          {{ accountSummary.text }}
        </span>
        <button
          type="button"
          class="btn btn-secondary"
          :disabled="checkinAllBusy"
          data-action="hdhive-run-checkin-all"
          @click="runCheckinAll"
        >
          <span v-html="PLAY_ICON" />
          {{ checkinAllBusy ? '签到中…' : '全部立即签到' }}
        </button>
        <button
          type="button"
          class="btn btn-primary"
          data-action="hdhive-open-add-account"
          @click="openAdd"
        >
          <span v-html="PLUS_ICON" />
          新增账号
        </button>
      </template>
    </PanelHeader>
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">账号</span>
          <span class="svc-section-meta">密码不会回显；编辑时留空表示保持原密码</span>
        </div>
        <div id="hdhiveAccountsGrid" class="hdhive-acc-grid" aria-label="HDHive 账号列表">
          <div v-if="!accounts.length" class="hdhive-empty">
            <span class="hdhive-empty-icon" aria-hidden="true">
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><line x1="19" y1="8" x2="19" y2="14"/><line x1="22" y1="11" x2="16" y2="11"/></svg>
            </span>
            <span class="hdhive-empty-title">还没有 HDHive 账号</span>
            <span class="hdhive-empty-desc">添加账号后即可参与每日自动签到与手动立即签到。</span>
            <button type="button" class="btn btn-primary hdhive-empty-add" @click="openAdd">
              <span v-html="PLUS_ICON" />
              新增账号
            </button>
          </div>
          <article
            v-for="acc in accounts"
            v-else
            :key="acc.username"
            class="hdhive-acc"
            :data-username="acc.username"
          >
            <header class="hdhive-acc-head">
              <span
                class="hdhive-acc-avatar"
                :data-state="accountStatus(acc).cls"
                aria-hidden="true"
                >{{ avatarFor(String(acc.username)) }}</span
              >
              <div class="hdhive-acc-id">
                <span class="hdhive-acc-name">{{ acc.username }}</span>
                <span class="hdhive-acc-subtitle">
                  <template v-if="acc.remark">{{ acc.remark }}</template>
                  <span v-else class="hdhive-acc-subtitle-empty">未填备注</span>
                </span>
              </div>
              <span class="status-pill" :class="accountStatus(acc).cls">
                {{ accountStatus(acc).label }}
              </span>
            </header>
            <div class="hdhive-acc-meta">
              <span v-if="accountStatus(acc).message" class="hdhive-acc-meta-msg">
                {{ accountStatus(acc).message }}
              </span>
              <span v-else-if="accountStatus(acc).ts" class="hdhive-acc-meta-ts">
                上次：{{ fmtTs(accountStatus(acc).ts) }}
              </span>
              <span v-else-if="!isPersisted(String(acc.username))" class="hdhive-acc-meta-ts">
                保存后可立即签到
              </span>
            </div>
            <footer class="hdhive-acc-actions">
              <button
                v-if="isPersisted(String(acc.username))"
                type="button"
                class="btn-mini btn-primary"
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
                class="btn-mini btn-primary"
                disabled
                title="请先保存配置"
              >
                保存后可签到
              </button>
              <button
                type="button"
                class="btn-mini"
                data-action="hdhive-open-edit-account"
                :data-username="acc.username"
                @click="openEdit(String(acc.username))"
              >
                编辑
              </button>
              <button
                type="button"
                class="btn-mini btn-danger"
                data-action="hdhive-delete-account"
                :data-username="acc.username"
                @click="deleteAccount(String(acc.username))"
              >
                删除
              </button>
            </footer>
          </article>
        </div>
      </section>

      <details class="svc-section" open>
        <summary>自动签到</summary>
        <div class="form-check-group">
          <FieldCheckbox id="hdhive_checkin_enabled" label="启用每日自动签到（Worker）" />
        </div>
        <FieldSegment
          id="hdhive_checkin_schedule_mode"
          label="签到调度方式"
          :options="SCHEDULE_OPTIONS"
          hint="推荐使用随机窗口；Cron 适合已有固定调度体系的部署"
        />
        <div v-show="scheduleMode === 'random'" id="hdhiveRandomWindowGroup" class="hdhive-sched-box">
          <div class="hdhive-sched-box-head">
            <span class="hdhive-sched-box-title">自动签到时间（随机）</span>
            <span class="hdhive-sched-box-hint">每天在下方时间段内随机执行 1 次签到</span>
          </div>
          <div class="hdhive-window">
            <span class="hdhive-window-label">每天在</span>
            <div class="hdhive-time-field" :class="{ 'input-error': !randomWindowOk }">
              <svg class="hdhive-time-ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
              <input
                id="hdhive_checkin_random_window_start"
                v-model="randomWindowStart"
                type="time"
                class="hdhive-time-input"
                aria-label="随机窗口开始时间"
              />
            </div>
            <span class="hdhive-window-sep" aria-hidden="true">→</span>
            <div class="hdhive-time-field" :class="{ 'input-error': !randomWindowOk }">
              <svg class="hdhive-time-ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
              <input
                id="hdhive_checkin_random_window_end"
                v-model="randomWindowEnd"
                type="time"
                class="hdhive-time-input"
                aria-label="随机窗口结束时间"
              />
            </div>
            <span class="hdhive-window-label">之间随机 1 次</span>
          </div>
          <p v-if="!randomWindowOk" class="hdhive-window-warn">开始时间需早于结束时间。</p>
          <div id="hdhiveRandomNextRun" class="hdhive-next-run">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/></svg>
            {{ nextRunDisplay }}
          </div>
        </div>
        <div v-show="scheduleMode === 'cron'" id="hdhiveCronGroup" class="hdhive-sched-box">
          <FieldInput
            id="hdhive_checkin_cron"
            label="Cron 表达式"
            placeholder="例如：0 9 * * *"
            hint="使用标准 5 段 Cron 表达式（分 时 日 月 周）"
          />
        </div>
      </details>

      <div v-if="advanced" id="hdhiveAdvancedBox">
        <details class="svc-section" open>
          <summary>高级（排障用）</summary>
          <div class="form-hint" style="margin-bottom: 10px">
            仅在 URL 加 <code>?advanced=1</code> 时显示。普通使用不需要改这里。
          </div>
          <div class="form-check-group">
            <FieldCheckbox
              id="hdhive_login_discovery_enabled"
              label="启用登录动作 ID 自动发现（推荐）"
            />
          </div>
          <div class="svc-grid-2">
            <FieldInput
              id="hdhive_login_action_id_override"
              label="登录 ActionId Override（40 位 hex）"
              placeholder="留空=自动发现/内置常量"
            />
            <FieldInput
              id="hdhive_login_discovery_ttl_sec"
              label="登录动作 ID 缓存 TTL（秒）"
              type="number"
              placeholder="默认 2592000（30 天）"
            />
          </div>
          <div class="form-check-group">
            <FieldCheckbox
              id="hdhive_checkin_discovery_enabled"
              label="启用签到动作 ID 自动发现（推荐）"
            />
          </div>
          <div class="svc-grid-2">
            <FieldInput
              id="hdhive_checkin_action_id_override"
              label="签到 ActionId Override（40 位 hex）"
              placeholder="留空=自动发现/内置常量"
            />
            <FieldInput
              id="hdhive_checkin_discovery_ttl_sec"
              label="自动发现缓存 TTL（秒）"
              type="number"
              placeholder="默认 2592000（30 天）"
            />
          </div>
        </details>
      </div>
    </div>

    <Modal
      :open="modalOpen"
      id="hdhiveAccountModal"
      feature="config"
      :title="modalTitle"
      :lock-scroll="false"
      @close="closeModal"
    >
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
      <div v-if="modalHint" class="form-hint" id="hdhiveAccountModalHint">
        {{ modalHint }}
      </div>

      <template #footer>
        <button class="btn btn-secondary" type="button" @click="closeModal">取消</button>
        <button class="btn btn-primary" type="button" @click="saveAccountModal">保存</button>
      </template>
    </Modal>
  </article>
</template>

<style scoped>
/* HDHive 账号表（原 config.css workspace 段 hdhive 部分迁入，去 .legacy-page-config 前缀）。
   .btn-mini 的 focus-visible 横切层保留在 config.css 全局层；账号卡片在 article 主体内（非 Teleport modal），变量继承正常。 */
.btn-mini {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 10px;
  font-size: var(--fs-xs);
  border-radius: 6px;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--text);
  margin-right: 4px;
  position: relative;
  transition: all var(--motion-fast) var(--easing);
}
/* 命中区扩展到 ≥44px 高（避免在表格内压低密度） */
.btn-mini::before {
  content: '';
  position: absolute;
  inset: -8px 0;
  border-radius: inherit;
}
.btn-mini:hover {
  background: var(--surface-1);
  border-color: var(--accent);
}
.btn-mini.btn-primary {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #1a0e07;
  border-color: transparent;
}
.btn-mini.btn-danger {
  color: var(--state-error);
  border-color: rgba(239, 68, 68, 0.32);
}
.btn-mini.btn-danger:hover {
  background: rgba(239, 68, 68, 0.1);
}
/* HDHive 账号卡片网格 */
.hdhive-acc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
}
.hdhive-empty {
  grid-column: 1 / -1;
  padding: 28px 16px;
  text-align: center;
  font-size: var(--fs-base);
  color: var(--faint);
  border: 1px dashed var(--border-strong);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.02);
}
.hdhive-acc {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 14px;
  transition: all var(--motion-fast) var(--easing);
}
.hdhive-acc:hover {
  border-color: var(--border-strong);
  transform: translateY(-1px);
  box-shadow: var(--shadow-sm);
}
.hdhive-acc-head {
  display: grid;
  grid-template-columns: 36px 1fr auto;
  align-items: center;
  gap: 10px;
}
.hdhive-acc-avatar {
  width: 36px;
  height: 36px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #1a0e07;
  font-weight: 700;
  font-size: 15px;
  letter-spacing: 0.02em;
}
.hdhive-acc-id {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.hdhive-acc-name {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-strong);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hdhive-acc-subtitle {
  font-size: var(--fs-sm);
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hdhive-acc-subtitle-empty {
  color: var(--faint);
  font-style: italic;
}
.hdhive-acc-meta {
  min-height: 16px;
  font-size: var(--fs-sm);
  color: var(--faint);
}
.hdhive-acc-meta-msg {
  color: var(--state-error);
}
.hdhive-acc-meta-ts {
  color: var(--muted);
}
.hdhive-acc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  margin: 0;
}
.hdhive-acc-actions .btn-mini {
  margin-right: 0;
}

/* header 账号摘要：取代永远停在「未测试」、点不动的假胶囊。 */
.hdhive-head-summary {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 28px;
  padding: 0 12px;
  border-radius: var(--radius-pill, 999px);
  font-size: var(--fs-sm, 0.85rem);
  font-weight: 500;
  color: var(--muted, #8a8f98);
  background: var(--surface-2, #1a1e27);
  border: 1px solid var(--border, #2a2f3a);
}
.hdhive-head-summary .hdhive-head-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle, #64748b);
}
.hdhive-head-summary[data-tone='ok'] {
  color: var(--state-success, #22c55e);
  border-color: color-mix(in srgb, var(--state-success, #22c55e) 32%, transparent);
}
.hdhive-head-summary[data-tone='ok'] .hdhive-head-dot {
  background: var(--state-success, #22c55e);
  box-shadow: 0 0 6px color-mix(in srgb, var(--state-success, #22c55e) 60%, transparent);
}

/* 空状态：图标 + 标题 + 说明 + 就地 CTA，取代寡淡的一行文字。 */
.hdhive-empty {
  grid-column: 1 / -1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 40px 20px;
  text-align: center;
  border: 1px dashed var(--border-strong, #3a4150);
  border-radius: 16px;
  background: radial-gradient(
    420px 140px at 50% 0%,
    color-mix(in srgb, var(--accent, #7c5cff) 6%, transparent),
    transparent 70%
  );
}
.hdhive-empty-icon {
  display: inline-grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 14px;
  color: var(--accent, #7c5cff);
  background: color-mix(in srgb, var(--accent, #7c5cff) 12%, transparent);
}
.hdhive-empty-title {
  font-size: var(--fs-md, 1rem);
  font-weight: 600;
  color: var(--text-strong, #fff);
}
.hdhive-empty-desc {
  font-size: var(--fs-sm, 0.85rem);
  color: var(--faint, #9699a6);
  max-width: 340px;
  line-height: 1.5;
}
.hdhive-empty-cta {
  margin-top: 4px;
}

/* 账号头像状态环：一眼分辨签到成功/失败/待办。 */
.hdhive-acc-avatar {
  position: relative;
}
.hdhive-acc-avatar[data-tone]::after {
  content: '';
  position: absolute;
  inset: -3px;
  border-radius: 13px;
  border: 2px solid transparent;
  pointer-events: none;
}
.hdhive-acc-avatar[data-tone='ok']::after {
  border-color: var(--state-success, #22c55e);
}
.hdhive-acc-avatar[data-tone='err']::after {
  border-color: var(--state-error, #ef4444);
}

/* 调度分区：选中模式的表单收进浅背景囲み，明确「此设置属于该模式」。 */
.hdhive-sched-panel {
  margin-top: 12px;
  padding: 14px 16px;
  border-radius: 12px;
  background: var(--surface-2, #1a1e27);
  border: 1px solid var(--border, #2a2f3a);
}

/* 随机窗口时间选择器：卡片式，取代裸 inline-style 的 time input 行。 */
.hdhive-window {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 8px;
}
.hdhive-window-sep {
  color: var(--faint, #9699a6);
  font-size: var(--fs-sm, 0.85rem);
}
.hdhive-window-field {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 10px;
  background: var(--surface-1, #232833);
  border: 1px solid var(--border, #2a2f3a);
  transition: border-color var(--motion-fast, 0.15s) var(--easing, ease);
}
.hdhive-window-field:focus-within {
  border-color: var(--accent, #7c5cff);
}
.hdhive-window-field.is-error {
  border-color: var(--state-error, #ef4444);
}
.hdhive-window-field svg {
  color: var(--faint, #9699a6);
  flex-shrink: 0;
}
.hdhive-window-input {
  border: 0;
  background: transparent;
  color: var(--text-strong, #fff);
  font-size: var(--fs-base, 0.95rem);
  font-variant-numeric: tabular-nums;
  padding: 0;
  width: 68px;
}
.hdhive-window-input:focus {
  outline: none;
}
.hdhive-next-run {
  margin-top: 10px;
  font-size: var(--fs-sm, 0.85rem);
  color: var(--muted, #8a8f98);
}
</style>
