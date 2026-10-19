<script setup lang="ts">
// features/config/components/panels/ForwardPanel.vue —— Forward / Rex 共享订阅桥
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
  {
    id: 'forward_debug',
    label: '调试模式',
    desc: '记录共享订阅流程的详细日志，便于排障；生产环境建议关闭。',
  },
  {
    id: 'forward_season_filter',
    label: '启用季度过滤',
    desc: '开启后可按季追加订阅和取消；关闭时按整部剧订阅。',
  },
] as const

const clientOrigin = window.location.origin

// 密钥编辑框留空表示不修改，已保存的脱敏 Token 仍代表已配置。
const forwardTokenConfigured = computed(() =>
  Boolean(fieldText('forward_token') || String(store.original.forward_token ?? '').trim()),
)
const forwardAllowsAnonymous = computed(
  () => !forwardTokenConfigured.value && truthy(store.current.forward_allow_no_token),
)

// 非 https 的 MediaHelp 地址：用户名/密码会以明文走网络，给一条轻提示。
const insecureBase = computed<boolean>(() => {
  const raw = fieldText('forward_mediahelp_base')
  return /^http:\/\//i.test(raw) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(raw)
})

// 兼容原 service key；此状态仅代表 MediaHelp 上游探测结果。
const forwardState = computed(() => services.value.forward ?? { status: 'idle' })
const upstreamStatus = computed(() => {
  if (forwardState.value.status === 'ok') return 'MediaHelp 已连接'
  if (forwardState.value.status === 'err') return 'MediaHelp 连接失败'
  if (forwardState.value.status === 'loading') return 'MediaHelp 检测中…'
  return 'MediaHelp 未测试'
})
const testResult = computed<{ tone: string; text: string } | null>(() => {
  const s = forwardState.value
  if (s.status === 'ok') {
    const ms = Number.isFinite(s.latency_ms)
      ? ` · ${Math.max(1, Math.round(s.latency_ms as number))}ms`
      : ''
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
      title="Forward / Rex 订阅桥"
      subtitle="共享订阅 · MediaHelp 上游 · 客户端接入"
      :show-status-pill="false"
      can-test
      test-text="测试 MediaHelp"
      @test="onTest"
    >
      <template #actions>
        <span
          class="status-pill"
          :class="forwardState.status"
          data-status-pill="forward"
          title="仅表示 MediaHelp 上游连接状态"
          >{{ upstreamStatus }}</span
        >
        <span v-if="forwardAllowsAnonymous" class="fwd-warn-pill" title="仅影响 Forward 客户端入口">
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path
              d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
            />
            <line x1="12" y1="9" x2="12" y2="13" />
            <line x1="12" y1="17" x2="12.01" y2="17" />
          </svg>
          Forward 允许无 Token
        </span>
      </template>
    </PanelHeader>
    <div class="svc-panel-body">
      <details class="svc-section" open>
        <summary>客户端接入</summary>
        <dl class="fwd-endpoints">
          <div>
            <dt>Forward 接入地址</dt>
            <dd>
              <code id="forward-endpoint">{{ clientOrigin }}/forward</code>
            </dd>
          </div>
          <div>
            <dt>Rex 接入地址</dt>
            <dd>
              <code id="rex-endpoint">{{ clientOrigin }}/rex</code>
            </dd>
          </div>
        </dl>
        <p class="form-hint">
          地址按当前站点生成；经反向代理访问时，请核对对外地址和这两个入口的转发规则。
        </p>
      </details>

      <details class="svc-section" open>
        <summary>共享订阅行为</summary>
        <p class="form-hint fwd-section-hint">Forward 与 Rex 共用上游账号、订阅缓存和季度设置。</p>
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
            <span class="fwd-toggle-switch" aria-hidden="true"
              ><span class="fwd-toggle-knob"
            /></span>
          </button>
        </div>
        <FieldInput id="forward_sub_cache_ttl" label="订阅缓存 TTL（秒）" type="number" :min="0" />
      </details>

      <details class="svc-section">
        <summary>上游 MediaHelp</summary>
        <p class="form-hint fwd-section-hint">
          测试仅检查上游订阅接口；缺少上游 Token 时会先登录。不验证 Rex 登录会话或 Telegram
          消息送达。
        </p>
        <FieldInput
          id="forward_mediahelp_base"
          label="MediaHelp 地址"
          type="url"
          placeholder="http://192.168.1.100:8000"
        />
        <p v-if="insecureBase" class="fwd-insecure-hint">
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path
              d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
            />
            <line x1="12" y1="9" x2="12" y2="13" />
            <line x1="12" y1="17" x2="12.01" y2="17" />
          </svg>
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
        <summary>Forward 鉴权</summary>
        <FieldSecret
          id="forward_token"
          label="Forward Token"
          placeholder="留空表示不修改"
          hint="仅用于 /forward 的 X-Forward-Token 请求头；Rex 不使用此 Token。"
        />
        <div class="fwd-toggles">
          <button
            type="button"
            class="fwd-toggle fwd-toggle-danger"
            role="switch"
            :class="{ on: truthy(store.current.forward_allow_no_token) }"
            :aria-checked="truthy(store.current.forward_allow_no_token)"
            @click="
              store.setField(
                'forward_allow_no_token',
                !truthy(store.current.forward_allow_no_token),
              )
            "
          >
            <span class="fwd-toggle-text">
              <span class="fwd-toggle-label">允许 Forward 无 Token 访问</span>
              <span class="fwd-toggle-desc"
                >仅在未配置 Forward Token 时生效；已配置时仍须提供 X-Forward-Token。</span
              >
            </span>
            <span class="fwd-toggle-switch" aria-hidden="true"
              ><span class="fwd-toggle-knob"
            /></span>
          </button>
        </div>
        <p v-if="forwardAllowsAnonymous" class="fwd-auth-warn">
          未配置 Forward Token 时，此开关允许 /forward 接收未鉴权请求。Rex 仍须使用登录会话。
        </p>
      </details>

      <details class="svc-section">
        <summary>Rex 会话</summary>
        <p class="form-hint fwd-section-hint">
          在 Rex 自建服务中选择账号密码模式，使用上方配置的 MediaHelp
          用户名及其密码登录；只绑定一个上游账号。
        </p>
        <FieldInput
          id="forward_rex_session_ttl_days"
          label="Rex 会话有效期（天）"
          type="number"
          :min="1"
          :max="365"
          :step="1"
          hint="默认 30 天，可设为 1–365 天；保存后用于新登录和下一次自动续期。"
        />
        <div class="fwd-toggles">
          <button
            type="button"
            class="fwd-toggle"
            role="switch"
            :class="{ on: truthy(store.current.forward_rex_session_auto_renew) }"
            :aria-checked="truthy(store.current.forward_rex_session_auto_renew)"
            @click="
              store.setField(
                'forward_rex_session_auto_renew',
                !truthy(store.current.forward_rex_session_auto_renew),
              )
            "
          >
            <span class="fwd-toggle-text">
              <span class="fwd-toggle-label">自动续期</span>
              <span class="fwd-toggle-desc"
                >有效会话在剩余有效期不超过一半时，随请求续满设定天数；关闭后保留已有到期时间。</span
              >
            </span>
            <span class="fwd-toggle-switch" aria-hidden="true"
              ><span class="fwd-toggle-knob"
            /></span>
          </button>
        </div>
        <p class="form-hint fwd-section-hint">
          登录成功后自动签发 Bearer 会话。已经过期的会话仍须重新登录；Rex
          保存了正确账号密码时，会在请求失败后尝试自动重登。 修改上游账号、地址或已保存密码后，请在
          Rex 重新登录。
        </p>
        <p class="form-hint fwd-section-hint">
          此有效期只控制 Rex 会话；Forward / Rex 访问 MediaHelp 时，仍共用上游 Token
          和过期自动重登机制。 会话自动续期不会发送登录成功通知。
        </p>
        <p class="form-hint">
          Rex 的订阅查询与增删均须使用登录会话，不受 Forward 无 Token 或公开回调开关影响。
        </p>
      </details>

      <details class="svc-section">
        <summary>MediaHelp 通知回调</summary>
        <p class="form-hint fwd-section-hint">
          /notify/mediahelp 使用 MediaHelp Token 校验上游通知，不控制 Forward / Rex 客户端鉴权。
        </p>
        <div class="fwd-toggles">
          <button
            type="button"
            class="fwd-toggle fwd-toggle-danger"
            role="switch"
            :class="{ on: truthy(store.current.forward_allow_public_notify) }"
            :aria-checked="truthy(store.current.forward_allow_public_notify)"
            @click="
              store.setField(
                'forward_allow_public_notify',
                !truthy(store.current.forward_allow_public_notify),
              )
            "
          >
            <span class="fwd-toggle-text">
              <span class="fwd-toggle-label">允许公开通知回调</span>
              <span class="fwd-toggle-desc"
                >仅在未配置 MediaHelp Token 时生效；已配置时仍须校验 Token。</span
              >
            </span>
            <span class="fwd-toggle-switch" aria-hidden="true"
              ><span class="fwd-toggle-knob"
            /></span>
          </button>
        </div>
        <p v-if="truthy(store.current.forward_allow_public_notify)" class="fwd-auth-warn">
          公开回调开关已开启；仅当服务端未配置 MediaHelp Token 时允许未鉴权通知，请核对服务端 Token
          配置。
        </p>
      </details>
    </div>
  </article>
</template>

<style scoped>
.fwd-endpoints {
  display: grid;
  gap: 12px;
  margin: 0 0 12px;
}
.fwd-endpoints dt {
  margin-bottom: 4px;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.fwd-endpoints dd {
  margin: 0;
  color: var(--text);
  overflow-wrap: anywhere;
}
.fwd-section-hint {
  margin: 0 0 12px;
}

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
