<script setup lang="ts">
// features/config/components/panels/Cd2Panel.vue —— CloudDrive2（cd2）投递配置
// cd2 投递配置已从 NSFW 设置弹窗迁移到统一配置中心（.env + pydantic Settings，
// field_registry 的 crawler_cd2 段）。本面板统一管理 cd2 的连接参数、保存路径与鉴权。
// 「测试连接」走 crawler api（/admin/crawler/api/settings/test-cd2）；按当前模式传对应地址探测。
//
// 设计：连接区做成焦点卡片，模式用带滑动指示块的 segmented control；
// 用 surface 分层聚拢信息、消灭深色留白；accent 橙金只用在激活/焦点态，其余沉稳。
// 总开关提到 header 主开关位；鉴权/云盘用折叠分区保持信息架构。

import { computed, onBeforeUnmount, ref } from 'vue'
import { useConfigStore } from '../../store'
import { useCrawlerApi } from '@/features/crawler/api'
import { useToast } from '@/composables/useToast'
import { storeToRefs } from 'pinia'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import PanelHeader from '../PanelHeader.vue'

const CD2_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/></svg>`

// FieldInput 左侧前缀图标（内层 path，外层 svg 由 FieldInput 统一渲染）。
const LINK_ICON = '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
const SERVER_ICON = '<rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/>'
const FOLDER_ICON = '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>'
const USER_ICON = '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>'
const CLOUD_ICON = '<path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/>'
const ID_ICON = '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M15 8h2M15 12h2M7 16h10"/>'

// 模式：CloudAPI(HTTP) / gRPC 两档，用带滑动指示块的 segmented control。
const MODES = [
  { value: 'cloudapi', label: 'CloudAPI', hint: 'HTTP' },
  { value: 'grpc', label: 'gRPC', hint: 'gRPC' },
] as const

const store = useConfigStore()
const crawlerApi = useCrawlerApi()
const toast = useToast()
const { services } = storeToRefs(store)

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

// 总开关：从 body 复选框提到 header 主开关位。
const enabled = computed<boolean>(() => truthy(store.current.crawler_cd2_enabled))
function toggleEnabled(): void {
  store.setField('crawler_cd2_enabled', !enabled.value)
}

const autoMkdir = computed<boolean>(() => truthy(store.current.crawler_cd2_auto_mkdir))
function toggleAutoMkdir(): void {
  store.setField('crawler_cd2_auto_mkdir', !autoMkdir.value)
}

// 折叠分区「已填 N 项」徽标：统计各分区里已有值的字段，折叠态也能一眼看出配没配。
function filledCount(ids: readonly string[]): number {
  return ids.reduce((n, id) => (String(store.current[id] ?? '').trim() ? n + 1 : n), 0)
}
const AUTH_FIELDS = ['crawler_cd2_username', 'crawler_cd2_password', 'crawler_cd2_token', 'crawler_cd2_webhook_secret'] as const
const CLOUD_FIELDS = ['crawler_cd2_cloud_name', 'crawler_cd2_cloud_account_id'] as const
const authFilled = computed<number>(() => filledCount(AUTH_FIELDS))
const cloudFilled = computed<number>(() => filledCount(CLOUD_FIELDS))
// 投递已开启但鉴权区一项没填：给中性「待配置」徽标，引导用户展开填写（区别于绿色「已填 N 项」）。
const authNeedsConfig = computed<boolean>(() => enabled.value && authFilled.value === 0)

// 保存路径非绝对路径的温和提示（不拦截，与明文 http 警告条同一「引导」语言）。
const isRelativeSavePath = computed<boolean>(() => {
  const raw = String(store.current.crawler_cd2_save_path ?? '').trim()
  return raw.length > 0 && !raw.startsWith('/')
})

// 连接模式驱动字段显隐：CloudAPI 只显 base_url，gRPC 只显 grpc_addr。
const mode = computed<string>(() => String(store.current.crawler_cd2_mode ?? 'cloudapi').trim() || 'cloudapi')
const activeModeIndex = computed<number>(() => (mode.value === 'grpc' ? 1 : 0))
function setMode(v: string): void {
  store.setField('crawler_cd2_mode', v)
}

// 连接状态点：驱动焦点卡片顶部的实时状态摘要（cd2 有真实 test 端点）。
// err 时状态只摘一句「连接失败」，完整原因走 title 悬浮 + toast，避免长消息把卡头顶乱。
const conn = computed<{ tone: string; text: string; title: string }>(() => {
  const s = services.value.cd2 ?? { status: 'idle' }
  const status = s.status ?? 'idle'
  if (status === 'loading') return { tone: 'loading', text: '检测中…', title: '' }
  if (status === 'ok') {
    const ms = Number(s.latency_ms)
    return { tone: 'ok', text: Number.isFinite(ms) ? `已连接 · ${Math.max(1, Math.round(ms))}ms` : '已连接', title: '' }
  }
  if (status === 'err') return { tone: 'err', text: '连接失败', title: s.message ? String(s.message) : '' }
  return { tone: 'idle', text: '尚未测试连接', title: '' }
})

const testing = computed<boolean>(() => (services.value.cd2?.status ?? 'idle') === 'loading')

// 测试按钮就地结果反馈：成功/失败瞬间给按钮一个短暂形变（比 toast 更「就地」）。
// 'ok' → 变绿勾一下；'err' → 轻微 shake；~1.1s 后自动清除。
const flash = ref<'' | 'ok' | 'err'>('')
// 最近一次成功的往返延迟：给就地反馈的「连接成功」带上 · Nms，让"这次测得多快"就地可见。
const lastLatencyMs = ref<number | null>(null)
const okLabel = computed<string>(() => (lastLatencyMs.value != null ? `连接成功 · ${lastLatencyMs.value}ms` : '连接成功'))
let flashTimer: ReturnType<typeof setTimeout> | null = null
function triggerFlash(tone: 'ok' | 'err'): void {
  flash.value = tone
  if (flashTimer) clearTimeout(flashTimer)
  flashTimer = setTimeout(() => {
    flash.value = ''
    flashTimer = null
  }, 1100)
}
onBeforeUnmount(() => {
  if (flashTimer) clearTimeout(flashTimer)
})

// 非 https 的 CloudAPI 地址：凭据会以明文走网络，给一条轻提示（不拦截，只提醒）。
const isInsecureBaseUrl = computed<boolean>(() => {
  if (mode.value !== 'cloudapi') return false
  const raw = String(store.current.crawler_cd2_base_url ?? '').trim()
  return /^http:\/\//i.test(raw) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(raw)
})

async function onTest(): Promise<void> {
  store.setServiceState('cd2', { status: 'loading' })
  const t0 = performance.now()
  try {
    // 后端 /settings/test-cd2 把整个 body 当 cfg：按当前模式传对应地址，让 gRPC 模式也能正确探测。
    const payload = {
      mode: mode.value,
      base_url: String(store.current.crawler_cd2_base_url ?? '').trim(),
      grpc_addr: String(store.current.crawler_cd2_grpc_addr ?? '').trim(),
    }
    const data = (await crawlerApi.settings.testCd2(payload)) as { ok?: boolean; message?: string }
    const ms = performance.now() - t0
    if (data?.ok) {
      lastLatencyMs.value = Math.max(1, Math.round(ms))
      store.setServiceState('cd2', { status: 'ok', latency_ms: ms, message: data.message || '连接成功' })
      triggerFlash('ok')
      toast.success(data.message || 'CloudDrive2 连接成功')
    } else {
      const msg = data?.message || '连接失败'
      lastLatencyMs.value = null
      store.setServiceState('cd2', { status: 'err', message: msg })
      triggerFlash('err')
      toast.error(`CloudDrive2 不可用：${msg}`)
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    lastLatencyMs.value = null
    store.setServiceState('cd2', { status: 'err', message: msg })
    triggerFlash('err')
    toast.error(`CloudDrive2 不可用：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="cd2" :class="{ 'is-off': !enabled }">
    <PanelHeader
      :icon="CD2_ICON"
      service="cd2"
      title="CloudDrive2"
      subtitle="cd2 投递 · 连接 · 鉴权"
      :show-status-pill="false"
    >
      <template #actions>
        <!-- 总开关主入口：从 body 复选框提到 header。 -->
        <button
          type="button"
          class="cd2-master"
          role="switch"
          :class="{ on: enabled }"
          :aria-checked="enabled"
          @click="toggleEnabled"
        >
          <span class="cd2-master-switch" aria-hidden="true"><span class="cd2-master-knob" /></span>
          <span class="cd2-master-label">{{ enabled ? '投递已启用' : '投递已关闭' }}</span>
        </button>
      </template>
    </PanelHeader>

    <div class="svc-panel-body">
      <!-- ===== 焦点：连接卡片 ===== -->
      <section class="svc-section cd2-conn-section">
        <div class="cd2-conn" :data-tone="conn.tone">
          <!-- 卡头：模式 segmented control + 实时连接状态 -->
          <div class="cd2-conn-head">
            <div
              class="cd2-seg"
              role="radiogroup"
              aria-label="连接模式"
              :style="{ '--seg-idx': activeModeIndex }"
            >
              <span class="cd2-seg-thumb" aria-hidden="true" />
              <button
                v-for="m in MODES"
                :key="m.value"
                type="button"
                role="radio"
                class="cd2-seg-item"
                :class="{ active: m.value === mode }"
                :aria-checked="m.value === mode"
                @click="setMode(m.value)"
              >
                <span class="cd2-seg-label">{{ m.label }}</span>
                <span class="cd2-seg-hint">{{ m.hint }}</span>
              </button>
            </div>
            <span class="cd2-conn-status" :data-tone="conn.tone" :title="conn.title">
              <span class="cd2-conn-dot" />
              {{ conn.text }}
            </span>
          </div>

          <!-- 卡身：服务地址（随模式切换）| 保存路径，左右两列齐平。 -->
          <div class="cd2-conn-body">
            <!-- 模式切换用 Transition 做 fade + 轻微 y 位移，配合 thumb 滑动更顺滑 -->
            <Transition name="cd2-swap" mode="out-in">
              <FieldInput
                v-if="mode === 'cloudapi'"
                key="cloudapi"
                id="crawler_cd2_base_url"
                label="服务地址（CloudAPI）"
                type="url"
                placeholder="http://127.0.0.1:19798"
                :icon="LINK_ICON"
              />
              <FieldInput
                v-else
                key="grpc"
                id="crawler_cd2_grpc_addr"
                label="gRPC 地址"
                placeholder="127.0.0.1:19797"
                :icon="SERVER_ICON"
              />
            </Transition>
            <FieldInput
              id="crawler_cd2_save_path"
              label="保存路径"
              placeholder="/path/to/save"
              :icon="FOLDER_ICON"
            />
          </div>

          <p v-if="isRelativeSavePath" class="cd2-path-hint">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>
            保存路径建议用绝对路径（以 <code>/</code> 开头），避免因工作目录不同而落错位置。
          </p>

          <p v-if="isInsecureBaseUrl" class="cd2-insecure-hint">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
            服务地址是明文 http，凭据将不加密传输。仅本机/内网可接受，公网请改用 https。
          </p>

          <!-- 卡脚：自动建目录开关（靠左）+ 测试按钮（靠右），左右分布填满底部。 -->
          <div class="cd2-conn-foot">
            <button
              type="button"
              class="cd2-inline-toggle"
              role="switch"
              :class="{ on: autoMkdir }"
              :aria-checked="autoMkdir"
              @click="toggleAutoMkdir"
            >
              <span class="cd2-inline-switch" aria-hidden="true"><span class="cd2-inline-knob" /></span>
              <span class="cd2-inline-text">
                <span class="cd2-inline-label">自动创建保存目录</span>
                <span class="cd2-inline-desc">目录不存在时自动创建</span>
              </span>
            </button>
            <button
              type="button"
              class="cd2-test-btn"
              :class="{ 'is-ok': flash === 'ok', 'is-err': flash === 'err' }"
              :disabled="testing"
              @click="onTest"
            >
              <svg v-if="flash === 'ok'" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>
              <svg v-else-if="flash === 'err'" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
              <svg v-else-if="testing" class="cd2-spin" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>
              <svg v-else width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>
              {{ testing ? '检测中…' : flash === 'ok' ? okLabel : flash === 'err' ? '连接失败' : '测试连接' }}
            </button>
          </div>
        </div>
      </section>

      <!-- ===== 账号与鉴权 ===== -->
      <details class="svc-section" open>
        <summary>
          <span class="cd2-sum-label">账号与鉴权</span>
          <span v-if="authFilled" class="cd2-sum-badge">已填 {{ authFilled }} 项</span>
          <span v-else-if="authNeedsConfig" class="cd2-sum-badge is-todo">待配置</span>
        </summary>
        <div class="svc-grid-2">
          <FieldInput
            id="crawler_cd2_username"
            label="用户名"
            placeholder="CloudDrive2 用户名"
            :icon="USER_ICON"
          />
          <FieldSecret
            id="crawler_cd2_password"
            label="密码"
            placeholder="CloudDrive2 密码"
            hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
          />
        </div>
        <FieldSecret
          id="crawler_cd2_token"
          label="访问 Token"
          placeholder="CloudDrive2 API Token"
          hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
        />
        <FieldSecret
          id="crawler_cd2_webhook_secret"
          label="Webhook 鉴权 Secret"
          placeholder="用于校验 CD2 回调 X-CD2-Token"
          hint="敏感字段；CD2 回调鉴权使用，留空表示不校验"
        />
      </details>

      <!-- ===== 云盘绑定 ===== -->
      <details class="svc-section">
        <summary>
          <span class="cd2-sum-label">云盘绑定（可选）</span>
          <span v-if="cloudFilled" class="cd2-sum-badge">已填 {{ cloudFilled }} 项</span>
        </summary>
        <div class="svc-grid-2">
          <FieldInput
            id="crawler_cd2_cloud_name"
            label="云盘名称"
            placeholder="115网盘"
            :icon="CLOUD_ICON"
          />
          <FieldInput
            id="crawler_cd2_cloud_account_id"
            label="云盘账号 ID"
            placeholder="cloud account id"
            :icon="ID_ICON"
          />
        </div>
      </details>
    </div>
  </article>
</template>

<style scoped>
/* ============ header 总开关 ============ */
.cd2-master {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  height: 30px;
  padding: 0 13px 0 5px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2);
  border: 1px solid var(--border);
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
}
.cd2-master:hover {
  border-color: var(--border-strong);
}
.cd2-master.on {
  border-color: color-mix(in srgb, var(--accent) 42%, var(--border));
  background: var(--accent-soft);
}
.cd2-master-switch {
  flex: 0 0 34px;
  width: 34px;
  height: 20px;
  border-radius: var(--radius-pill, 999px);
  background: var(--border-strong);
  position: relative;
  transition: background var(--motion-fast) var(--easing);
}
.cd2-master.on .cd2-master-switch {
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
}
.cd2-master-knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
  transition: transform var(--motion-base) var(--easing);
}
.cd2-master.on .cd2-master-knob {
  transform: translateX(14px);
}
.cd2-master-label {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
  letter-spacing: 0.01em;
}
.cd2-master.on .cd2-master-label {
  color: var(--accent-text);
}

/* 关闭态降级（克制版，见文件末「关闭态」段）：不整块发灰，分层降透明。 */
.is-off .svc-panel-body,
.is-off .cd2-conn,
.is-off details.svc-section {
  transition: opacity var(--motion-base) var(--easing);
}

/* ============ 焦点连接卡片 ============ */
.cd2-conn-section {
  padding-top: 20px;
}
.cd2-conn {
  position: relative;
  padding: 18px;
  border-radius: var(--radius-lg);
  background: var(--surface-1);
  border: 1px solid var(--border);
  /* 顶部一道极细高光，制造「玻璃/金属」质感 */
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.06),
    var(--shadow-sm);
  overflow: hidden;
}
/* 左上角一抹辉光，作为整页视觉焦点（克制、不刺眼）。
   氛围色由 --glow 驱动：默认 accent；连接成功/失败时染成状态色，
   让整卡的「氛围」和右上角状态点联动，而不是只有那个小圆点在变。 */
.cd2-conn {
  --glow: var(--accent);
}
.cd2-conn[data-tone='ok'] {
  --glow: var(--state-success);
}
.cd2-conn[data-tone='err'] {
  --glow: var(--state-error);
}
.cd2-conn::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(420px 130px at 0% 0%, color-mix(in srgb, var(--glow) 10%, transparent), transparent 66%);
  pointer-events: none;
  transition: background var(--motion-slow, 0.4s) var(--easing);
}
.cd2-conn > * {
  position: relative;
}

.cd2-conn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 16px;
  flex-wrap: wrap;
}

/* ---- segmented control（带滑动指示块）---- */
.cd2-seg {
  position: relative;
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: 1fr;
  gap: 0;
  padding: 4px;
  min-width: 220px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}
.cd2-seg-thumb {
  position: absolute;
  top: 4px;
  bottom: 4px;
  left: 4px;
  width: calc((100% - 8px) / 2);
  border-radius: calc(var(--radius-md) - 4px);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 2px 8px var(--accent-glow);
  transform: translateX(calc(var(--seg-idx, 0) * 100%));
  transition: transform var(--motion-base) var(--easing);
}
.cd2-seg-item {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 6px;
  height: 34px;
  border-radius: calc(var(--radius-md) - 4px);
  cursor: pointer;
  color: var(--muted);
  transition: color var(--motion-base) var(--easing);
}
.cd2-seg-item:hover:not(.active) {
  color: var(--text);
}
.cd2-seg-item.active {
  color: var(--text-on-accent);
}
.cd2-seg-label {
  font-size: var(--fs-md);
  font-weight: 600;
  letter-spacing: 0.01em;
}
.cd2-seg-hint {
  font-size: var(--fs-xs);
  opacity: 0.7;
  letter-spacing: 0.04em;
  font-family: var(--font-mono, ui-monospace, monospace);
}
.cd2-seg-item.active .cd2-seg-hint {
  opacity: 0.85;
}

/* ---- 实时连接状态 ---- */
.cd2-conn-status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--muted);
  white-space: nowrap;
}
.cd2-conn-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle);
  flex-shrink: 0;
  transition: all var(--motion-base) var(--easing);
}
.cd2-conn-status[data-tone='ok'] {
  color: var(--state-success);
}
.cd2-conn-status[data-tone='ok'] .cd2-conn-dot {
  background: var(--state-success);
  box-shadow: 0 0 7px color-mix(in srgb, var(--state-success) 65%, transparent);
}
.cd2-conn-status[data-tone='err'] {
  color: var(--state-error);
}
.cd2-conn-status[data-tone='err'] .cd2-conn-dot {
  background: var(--state-error);
  box-shadow: 0 0 7px color-mix(in srgb, var(--state-error) 55%, transparent);
}
.cd2-conn-status[data-tone='loading'] {
  color: var(--accent-text);
}
.cd2-conn-status[data-tone='loading'] .cd2-conn-dot {
  background: var(--accent);
  animation: cd2-pulse 1.2s ease-in-out infinite;
}
@keyframes cd2-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(1.35); }
}

.cd2-conn-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

/* ---- 卡脚：自动建目录开关（靠左）+ 测试按钮（靠右） ---- */
.cd2-conn-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  flex-wrap: wrap;
}
.cd2-inline-toggle {
  display: inline-flex;
  align-items: center;
  gap: 11px;
  cursor: pointer;
  text-align: left;
}
.cd2-inline-switch {
  flex: 0 0 38px;
  width: 38px;
  height: 21px;
  border-radius: var(--radius-pill, 999px);
  background: var(--border-strong);
  position: relative;
  transition: background var(--motion-base) var(--easing);
}
.cd2-inline-toggle.on .cd2-inline-switch {
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
}
.cd2-inline-knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
  transition: transform var(--motion-base) var(--easing);
}
.cd2-inline-toggle.on .cd2-inline-knob {
  transform: translateX(17px);
}
.cd2-inline-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.cd2-inline-label {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
}
.cd2-inline-desc {
  font-size: var(--fs-xs);
  color: var(--faint);
}
/* 默认态降权：accent 描边 + soft 底，把「最重的实心渐变」留给 hover 与结果反馈，
   避免常驻高饱和按钮抢走卡内输入区的注意力。 */
.cd2-test-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 36px;
  padding: 0 18px;
  border-radius: var(--radius-md);
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--accent-text);
  background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 38%, var(--border));
  box-shadow: none;
  cursor: pointer;
  white-space: nowrap;
  transition: all var(--motion-fast) var(--easing);
}
.cd2-test-btn:hover:not(:disabled) {
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  border-color: transparent;
  transform: translateY(-1px);
  box-shadow: 0 8px 22px var(--accent-glow);
}
.cd2-test-btn:disabled {
  opacity: 0.6;
  cursor: default;
}
.cd2-spin {
  animation: cd2-spin 0.8s linear infinite;
}
@keyframes cd2-spin {
  to { transform: rotate(360deg); }
}

/* ============ http 明文警告条 ============ */
.cd2-insecure-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 14px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-warning) 30%, transparent);
}
.cd2-insecure-hint svg {
  flex: 0 0 auto;
  margin-top: 2px;
}

/* ============ 焦点卡：跟随 input 焦点增强辉光 ============ */
/* 无焦点时辉光收敛，卡内任意输入框 :focus-within 时辉光增强 —— 让整卡跟着注意力呼吸。 */
.cd2-conn::before {
  opacity: 0.7;
  transition: opacity var(--motion-base) var(--easing), background var(--motion-slow, 0.4s) var(--easing);
}
.cd2-conn:focus-within::before {
  opacity: 1;
}
.cd2-conn:focus-within {
  border-color: color-mix(in srgb, var(--accent) 34%, var(--border));
}

/* ============ 已连接状态点：极缓 breathing glow ============ */
/* loading 用快脉冲（上方已定义）；ok 用 3.4s 慢呼吸，让「已连接」有生命感而非死点。 */
.cd2-conn-status[data-tone='ok'] .cd2-conn-dot {
  animation: cd2-breathe 3.4s ease-in-out infinite;
}
@keyframes cd2-breathe {
  0%, 100% {
    box-shadow: 0 0 6px color-mix(in srgb, var(--state-success) 55%, transparent);
  }
  50% {
    box-shadow: 0 0 12px color-mix(in srgb, var(--state-success) 85%, transparent);
  }
}

/* ============ 模式切换过渡（fade + 轻微 y 位移）============ */
.cd2-swap-enter-active,
.cd2-swap-leave-active {
  transition: opacity var(--motion-fast) var(--easing), transform var(--motion-fast) var(--easing);
}
.cd2-swap-enter-from {
  opacity: 0;
  transform: translateY(8px);
}
.cd2-swap-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

/* ============ 测试按钮就地结果反馈 ============ */
.cd2-test-btn.is-ok {
  color: var(--text-on-accent);
  border-color: transparent;
  background: linear-gradient(135deg, var(--state-success), color-mix(in srgb, var(--state-success) 70%, #000));
  box-shadow: 0 4px 16px color-mix(in srgb, var(--state-success) 45%, transparent);
}
.cd2-test-btn.is-err {
  color: var(--text-on-accent);
  border-color: transparent;
  background: linear-gradient(135deg, var(--state-error), color-mix(in srgb, var(--state-error) 70%, #000));
  box-shadow: 0 4px 16px color-mix(in srgb, var(--state-error) 45%, transparent);
  animation: cd2-shake 0.42s var(--easing);
}
@keyframes cd2-shake {
  0%, 100% { transform: translateX(0); }
  20% { transform: translateX(-4px); }
  40% { transform: translateX(4px); }
  60% { transform: translateX(-3px); }
  80% { transform: translateX(3px); }
}

/* ============ 保存路径温和提示（复用明文警告条的结构，用中性/信息色）============ */
.cd2-path-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 14px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--border);
}
.cd2-path-hint svg {
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--faint);
}
.cd2-path-hint code {
  padding: 0 4px;
  border-radius: 4px;
  background: var(--surface-1);
  font-size: 0.92em;
}

/* ============ 折叠分区 summary「已填 N 项」徽标 ============ */
.cd2-sum-badge {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  height: 18px;
  padding: 0 8px;
  border-radius: var(--radius-pill, 999px);
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0;
  text-transform: none;
  color: var(--accent-text);
  background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 32%, var(--border));
}
/* 「待配置」徽标：总开关已启用但鉴权全空时的中性引导（非绿色，避免和「已填」混淆）。 */
.cd2-sum-badge.is-todo {
  color: var(--muted);
  background: var(--surface-2);
  border-color: var(--border-strong);
}
/* 徽标已 margin-left:auto 顶到右侧，箭头（summary::after）不再需要 auto，紧随其后。 */
.legacy-page-config details.svc-section > summary:has(.cd2-sum-badge)::after {
  margin-left: 8px;
}

/* ============ 入场微动画：连接卡 fade-up ============ */
.cd2-conn {
  animation: cd2-rise var(--motion-base) var(--easing) both;
}
@keyframes cd2-rise {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}

/* 关闭态降级更克制：不再整块发灰，仅内容分区降透明，连接卡保留结构清晰度。 */
.is-off .svc-panel-body {
  opacity: 1;
}
.is-off .cd2-conn {
  opacity: 0.78;
}
.is-off details.svc-section {
  opacity: 0.62;
}

/* 尊重减少动效偏好 */
@media (prefers-reduced-motion: reduce) {
  .cd2-conn,
  .cd2-conn-status[data-tone='ok'] .cd2-conn-dot,
  .cd2-test-btn.is-err {
    animation: none;
  }
  .cd2-swap-enter-active,
  .cd2-swap-leave-active {
    transition: opacity var(--motion-fast) var(--easing);
  }
  .cd2-swap-enter-from,
  .cd2-swap-leave-to {
    transform: none;
  }
}

/* ============ 响应式 ============ */
@media (max-width: 720px) {
  .cd2-conn-body {
    grid-template-columns: 1fr;
  }
  .cd2-conn-head {
    flex-direction: column;
    align-items: stretch;
  }
  .cd2-seg {
    min-width: 0;
  }
}
</style>
