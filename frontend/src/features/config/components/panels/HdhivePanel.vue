<script setup lang="ts">
// features/config/components/panels/HdhivePanel.vue —— HDHive
// 旧版蓝本：static/admin_config/src/pages/hdhive.js render() + renderAccountModal()

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDialogA11y } from '@/composables/useDialogA11y'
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
const modalRef = ref<HTMLElement | null>(null)
useDialogA11y({
  isOpen: () => modalOpen.value,
  container: modalRef,
  onClose: () => {
    modalOpen.value = false
  },
  lockScroll: false,
})

watch(modalOpen, (open) => {
  if (typeof document === 'undefined') return
  document.body.classList.toggle('modal-open', open)
})

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') document.body.classList.remove('modal-open')
})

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
    >
      <template #actions>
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
            暂无账号。可点击右上角「新增账号」。
          </div>
          <article
            v-for="acc in accounts"
            v-else
            :key="acc.username"
            class="hdhive-acc"
            :data-username="acc.username"
          >
            <header class="hdhive-acc-head">
              <span class="hdhive-acc-avatar" aria-hidden="true">{{
                avatarFor(String(acc.username))
              }}</span>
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
        <div v-show="scheduleMode === 'random'" class="form-group" id="hdhiveRandomWindowGroup">
          <label class="form-label">自动签到时间（随机）</label>
          <div class="form-hint">每天在下方时间段内随机执行 1 次签到</div>
          <div
            style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-top: 6px"
          >
            <span class="muted">每天在</span>
            <input
              id="hdhive_checkin_random_window_start"
              v-model="randomWindowStart"
              type="time"
              class="form-input"
              :class="{ 'input-error': !randomWindowOk }"
              style="max-width: 140px"
            />
            <span class="muted">到</span>
            <input
              id="hdhive_checkin_random_window_end"
              v-model="randomWindowEnd"
              type="time"
              class="form-input"
              :class="{ 'input-error': !randomWindowOk }"
              style="max-width: 140px"
            />
            <span class="muted">之间随机安排 1 次</span>
          </div>
          <div id="hdhiveRandomNextRun" class="form-hint" style="margin-top: 6px">
            {{ nextRunDisplay }}
          </div>
        </div>
        <div v-show="scheduleMode === 'cron'" id="hdhiveCronGroup">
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

    <Teleport to="body">
      <div class="legacy-page legacy-page-config">
        <div
          id="hdhiveAccountModal"
          class="modal-overlay"
          :class="{ open: modalOpen }"
          role="dialog"
          aria-modal="true"
          aria-labelledby="hdhiveAccountModalTitle"
          @click.self="closeModal"
        >
          <div ref="modalRef" class="modal modal-md" tabindex="-1">
            <div class="modal-header">
              <h3 id="hdhiveAccountModalTitle">{{ modalTitle }}</h3>
              <button class="modal-close" type="button" aria-label="关闭" @click="closeModal">
                ×
              </button>
            </div>
            <div class="modal-body">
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
            </div>
            <div class="modal-footer">
              <button class="btn btn-secondary" type="button" @click="closeModal">取消</button>
              <button class="btn btn-primary" type="button" @click="saveAccountModal">保存</button>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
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
</style>
