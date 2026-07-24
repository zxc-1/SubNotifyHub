<script setup lang="ts">
// features/config/components/panels/ForwardPanel.vue —— Forward Bridge + MediaHelp
// 旧版蓝本：static/admin_config/src/pages/forward.js render()

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'

const store = useConfigStore()
const { services } = storeToRefs(store)
const toast = useToast()

const FORWARD_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 17 20 12 15 7"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/></svg>`

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

function fieldText(id: string): string {
  const value = store.current[id]
  return value == null ? '' : String(value).trim()
}

// 行为开关：带说明的卡片行，与 Rapid 的开关行视觉一致。
const BEHAVIOR_TOGGLES = [
  { id: 'forward_debug', label: '调试模式', desc: '记录更详细的转发日志，便于排障；生产环境建议关闭。' },
  { id: 'forward_season_filter', label: '启用季度过滤', desc: '仅转发匹配当前订阅季度的内容，减少无关通知。' },
] as const

// 鉴权危险开关：开启即降低访问门槛，用带警示的卡片行单独呈现。
const AUTH_TOGGLES = [
  {
    id: 'forward_allow_no_token',
    label: '允许无 Token 访问',
    desc: '任何知道地址的人都能调用 Bridge，无需鉴权。仅在可信内网使用。',
  },
  {
    id: 'forward_allow_public_notify',
    label: '允许公开通知',
    desc: '未鉴权请求也能触发对外通知，可能被滥用来发送垃圾消息。',
  },
] as const

// 是否有任一鉴权门槛被放开 → header 与鉴权区显式警示。
const authRelaxed = computed<boolean>(
  () => truthy(store.current.forward_allow_no_token) || truthy(store.current.forward_allow_public_notify),
)

// 非 https 的 MediaHelp 地址：用户名/密码会以明文走网络，给一条轻提示。
const insecureBase = computed<boolean>(() => {
  const raw = fieldText('forward_mediahelp_base')
  return /^http:\/\//i.test(raw) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(raw)
})

// header 状态摘要：Forward 有真实测试端点，直接映射 service 状态。
const forwardState = computed(() => services.value.forward ?? { status: 'idle' })
const testResult = computed<{ tone: string; text: string } | null>(() => {
  const s = forwardState.value
  if (s.status === 'ok') {
    const ms = Number.isFinite(s.latency_ms) ? ` · ${Math.max(1, Math.round(s.latency_ms as number))}ms` : ''
    return { tone: 'ok', text: `MediaHelp 连接正常${ms}` }
  }
  if (s.status === 'err') return { tone: 'err', text: `连接失败：${s.message ?? '未知错误'}` }
  if (s.status === 'loading') return { tone: 'idle', text: '正在测试 MediaHelp 连接…' }
  return null
})

async function onTest(): Promise<void> {
  store.setServiceState('forward', { status: 'loading' })
  const t0 = performance.now()
  try {
    await store.api.tests.mediahelp({
      base: fieldText('forward_mediahelp_base'),
      username: fieldText('forward_mediahelp_username'),
      password: fieldText('forward_mediahelp_password'),
    })
    store.setServiceState('forward', { status: 'ok', latency_ms: performance.now() - t0 })
    toast.success('MediaHelp 连接成功')
  } catch (err) {
    const msg = err instanceof Error ? err.message : '连接失败'
    store.setServiceState('forward', { status: 'err', message: msg })
    toast.error(`MediaHelp 连接失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="forward">
    <PanelHeader
      :icon="FORWARD_ICON"
      service="forward"
      title="Forward Bridge"
      subtitle="转发桥 · MediaHelp · 鉴权"
      can-test
      test-text="测试 MediaHelp"
      @test="onTest"
    >
      <template #actions>
        <!-- 鉴权已放开时的常驻警示徽章，让危险状态在顶部一眼可见。 -->
        <span v-if="authRelaxed" class="fwd-warn-pill" title="Bridge 鉴权已放开">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          鉴权已放开
        </span>
      </template>
    </PanelHeader>
    <div class="svc-panel-body">
      <details class="svc-section" open>
        <summary>转发行为</summary>
        <div class="fwd-toggles">
          <button
            v-for="t in BEHAVIOR_TOGGLES"
            :key="t.id"
            type="button"
            class="fwd-toggle"
            role="switch"
            :class="{ on: truthy(store.current[t.id]) }"
            :aria-checked="truthy(store.current[t.id])"
            @click="store.setField(t.id, !truthy(store.current[t.id]))"
          >
            <span class="fwd-toggle-text">
              <span class="fwd-toggle-label">{{ t.label }}</span>
              <span class="fwd-toggle-desc">{{ t.desc }}</span>
            </span>
            <span class="fwd-toggle-switch" aria-hidden="true"><span class="fwd-toggle-knob" /></span>
          </button>
        </div>
        <FieldInput id="forward_sub_cache_ttl" label="订阅缓存 TTL（秒）" type="number" :min="0" />
      </details>

      <details class="svc-section">
        <summary>MediaHelp</summary>
        <FieldInput
          id="forward_mediahelp_base"
          label="MediaHelp 地址"
          type="url"
          placeholder="http://192.168.1.100:8000"
        />
        <p v-if="insecureBase" class="fwd-insecure-hint">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          MediaHelp 地址是明文 http，用户名与密码将不加密传输。仅本机/内网可接受，公网请改用 https。
        </p>
        <div class="svc-grid-2">
          <FieldInput
            id="forward_mediahelp_username"
            label="MediaHelp 用户名"
            placeholder="登录用户名"
          />
          <FieldSecret
            id="forward_mediahelp_password"
            label="MediaHelp 密码"
            placeholder="留空表示不修改"
          />
        </div>
        <!-- 测试结果内联：紧贴 MediaHelp 配置，明确「测的就是这一组」。 -->
        <p v-if="testResult" class="fwd-test-result" :data-tone="testResult.tone">
          <span class="fwd-test-dot" />
          {{ testResult.text }}
        </p>
      </details>

      <details class="svc-section">
        <summary>鉴权</summary>
        <FieldSecret id="forward_token" label="Bridge Token" placeholder="留空表示不修改" />
        <div class="fwd-toggles">
          <button
            v-for="t in AUTH_TOGGLES"
            :key="t.id"
            type="button"
            class="fwd-toggle fwd-toggle-danger"
            role="switch"
            :class="{ on: truthy(store.current[t.id]) }"
            :aria-checked="truthy(store.current[t.id])"
            @click="store.setField(t.id, !truthy(store.current[t.id]))"
          >
            <span class="fwd-toggle-text">
              <span class="fwd-toggle-label">{{ t.label }}</span>
              <span class="fwd-toggle-desc">{{ t.desc }}</span>
            </span>
            <span class="fwd-toggle-switch" aria-hidden="true"><span class="fwd-toggle-knob" /></span>
          </button>
        </div>
        <p v-if="authRelaxed" class="fwd-auth-warn">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          鉴权门槛已放开：当前 Bridge 可被未鉴权请求调用。仅在可信内网使用，公网部署请配置 Bridge Token 并关闭上述开关。
        </p>
      </details>
    </div>
  </article>
</template>

<style scoped>
/* 行为/鉴权开关行：与 Rapid toggle 同款轨道。 */
.fwd-toggles {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 14px;
}
.fwd-toggle {
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid var(--border, #2a2f3a);
  border-radius: 11px;
  background: var(--surface-2, #1a1e27);
  cursor: pointer;
  transition: all var(--motion-fast, 0.15s) var(--easing, ease);
}
.fwd-toggle:hover {
  border-color: var(--border-strong, #3a4150);
}
.fwd-toggle.on {
  border-color: color-mix(in srgb, var(--accent, #7c5cff) 45%, var(--border, #2a2f3a));
}
.fwd-toggle-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1 1 auto;
}
.fwd-toggle-label {
  font-size: var(--fs-base, 0.95rem);
  font-weight: 600;
  color: var(--text, #d0d4dc);
}
.fwd-toggle.on .fwd-toggle-label {
  color: var(--text-strong, #fff);
}
.fwd-toggle-desc {
  font-size: var(--fs-sm, 0.85rem);
  line-height: 1.45;
  color: var(--faint, #9699a6);
}
.fwd-toggle-switch {
  flex: 0 0 40px;
  width: 40px;
  height: 22px;
  border-radius: 999px;
  background: var(--border-strong, #3a4150);
  position: relative;
  transition: background var(--motion-fast, 0.15s) var(--easing, ease);
}
.fwd-toggle.on .fwd-toggle-switch {
  background: var(--accent, #7c5cff);
}
.fwd-toggle-knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3);
  transition: transform var(--motion-fast, 0.15s) var(--easing, ease);
}
.fwd-toggle.on .fwd-toggle-knob {
  transform: translateX(18px);
}

/* 危险开关：开启态用警示色描边/轨道，区别于普通行为开关。 */
.fwd-toggle-danger.on {
  border-color: color-mix(in srgb, var(--state-warning, #f59e0b) 55%, var(--border, #2a2f3a));
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 8%, var(--surface-2, #1a1e27));
}
.fwd-toggle-danger.on .fwd-toggle-switch {
  background: var(--state-warning, #f59e0b);
}

/* header 警示徽章：鉴权放开时常驻。 */
.fwd-warn-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  color: var(--state-warning, #f59e0b);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 14%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-warning, #f59e0b) 35%, transparent);
}

/* 明文 http 提示 + 鉴权放开警告：黄色注意条。 */
.fwd-insecure-hint,
.fwd-auth-warn {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 10px 0 0;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--state-warning, #f59e0b);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-warning, #f59e0b) 30%, transparent);
  border-radius: 10px;
}
.fwd-insecure-hint svg,
.fwd-auth-warn svg {
  flex: 0 0 auto;
  margin-top: 1px;
}

/* 测试结果内联条：紧贴 MediaHelp 配置。 */
.fwd-test-result {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 0;
  padding: 9px 12px;
  font-size: 12px;
  font-weight: 500;
  border-radius: 10px;
  background: var(--surface-2, rgb(127 127 127 / 6%));
  border: 1px solid var(--border, #2a2f3a);
  color: var(--faint, #9699a6);
}
.fwd-test-dot {
  flex: 0 0 7px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle, #64748b);
}
.fwd-test-result[data-tone='ok'] {
  color: var(--state-success, #22c55e);
  border-color: color-mix(in srgb, var(--state-success, #22c55e) 40%, transparent);
  background: color-mix(in srgb, var(--state-success, #22c55e) 8%, transparent);
}
.fwd-test-result[data-tone='ok'] .fwd-test-dot {
  background: var(--state-success, #22c55e);
  box-shadow: 0 0 6px color-mix(in srgb, var(--state-success, #22c55e) 60%, transparent);
}
.fwd-test-result[data-tone='err'] {
  color: var(--state-error, #ef4444);
  border-color: color-mix(in srgb, var(--state-error, #ef4444) 40%, transparent);
  background: color-mix(in srgb, var(--state-error, #ef4444) 8%, transparent);
}
.fwd-test-result[data-tone='err'] .fwd-test-dot {
  background: var(--state-error, #ef4444);
}
</style>
