<script setup lang="ts">
// features/config/components/panels/ForwardPanel.vue —— Forward / Rex 共享订阅桥
// 旧版蓝本：static/admin_config/src/pages/forward.js render()
// 说明句多数被 ForwardPanel.test.ts 逐句锁定：这里只改外观和补缺失的内容，不改原有措辞。
// 总开关 FORWARD_BRIDGE_ENABLED 关闭后，/forward 和 /rex 返回 503（/forward/ping 除外），
// 不影响 MediaHelp 通知回调（forward_bridge/route_dependencies.py ensure_enabled）。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgCopy from '../CfgCopy.vue'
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

const clientOrigin = window.location.origin

// FORWARD_BRIDGE_ENABLED 后端默认 True：字段缺失时按开启显示。
const bridgeEnabled = computed(() => {
  const v = store.current.forward_enabled
  return v == null || v === '' ? true : truthy(v)
})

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
  <article class="svc-panel cfg-panel" data-panel="forward">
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
        <FieldSwitch
          id="forward_enabled"
          :fallback="true"
          :label="bridgeEnabled ? '订阅桥已启用' : '订阅桥已停用'"
          compact
        />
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
      <CfgSection title="客户端接入" open>
        <CfgNote v-if="!bridgeEnabled" tone="warn">
          订阅桥已停用：<code>/forward</code> 和 <code>/rex</code> 返回 503。
          <code>/forward/ping</code> 和 MediaHelp 通知回调不受影响。
        </CfgNote>
        <p v-else class="cfg-sec-desc">
          关闭头部的总开关后，<code>/forward</code> 和 <code>/rex</code> 返回 503。
          <code>/forward/ping</code> 和 MediaHelp 通知回调不受影响。
        </p>
        <div class="cfg-grid">
          <CfgCopy
            label="Forward 接入地址"
            code-id="forward-endpoint"
            :value="`${clientOrigin}/forward`"
            :badge="forwardAllowsAnonymous ? '匿名可访问' : '需 X-Forward-Token'"
            :badge-tone="forwardAllowsAnonymous ? 'warn' : 'idle'"
          />
          <CfgCopy
            label="Rex 接入地址"
            code-id="rex-endpoint"
            :value="`${clientOrigin}/rex`"
            badge="登录会话"
          />
        </div>
        <p class="form-hint">
          地址按当前站点生成；经反向代理访问时，请核对对外地址和这两个入口的转发规则。
        </p>
      </CfgSection>

      <CfgSection title="共享订阅行为" open>
        <p class="cfg-sec-desc">Forward 与 Rex 共用上游账号、订阅缓存和季度设置。</p>
        <div class="cfg-stack">
          <FieldSwitch id="forward_debug" label="调试模式">
            开放
            <code>/forward/debug/sub-cache</code
            >，可查看订阅缓存（tmdb_id、名称、季度）；这个接口只受 Forward Token 保护。
          </FieldSwitch>
          <FieldSwitch
            id="forward_season_filter"
            label="启用季度过滤"
            desc="开启后可按季追加订阅和取消；关闭时按整部剧订阅。"
          />
        </div>
        <FieldInput
          id="forward_sub_cache_ttl"
          label="订阅缓存 TTL"
          type="number"
          suffix="秒"
          integer
          strict
          hint="订阅、取消和登录后会立即刷新缓存；填 0 不会关闭缓存，按 600 秒处理。"
        />
      </CfgSection>

      <CfgSection title="上游 MediaHelp">
        <p class="cfg-sec-desc">
          测试仅检查上游订阅接口；缺少上游 Token 时会先登录。不验证 Rex 登录会话或 Telegram
          消息送达。
        </p>
        <CfgNote>
          还没有上游 Token 时，测试会用这里的账号登录、把 Token 写入配置，并发出一条登录成功通知。
        </CfgNote>
        <FieldInput
          id="forward_mediahelp_base"
          label="MediaHelp 地址"
          type="url"
          placeholder="http://192.168.1.100:8000"
        />
        <CfgNote v-if="insecureBase" tone="warn">
          MediaHelp 地址是明文 http，用户名与密码将不加密传输。仅本机/内网可接受，公网请改用 https。
        </CfgNote>
        <div class="cfg-grid">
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
      </CfgSection>

      <CfgSection title="Forward 鉴权">
        <FieldSecret
          id="forward_token"
          label="Forward Token"
          placeholder="留空表示不修改"
          hint="仅用于 /forward 的 X-Forward-Token 请求头；Rex 不使用此 Token。"
        />
        <FieldSwitch
          id="forward_allow_no_token"
          tone="warn"
          label="允许 Forward 无 Token 访问"
          desc="仅在未配置 Forward Token 时生效；已配置时仍须提供 X-Forward-Token。"
        />
        <p v-if="forwardAllowsAnonymous" class="fwd-auth-warn">
          未配置 Forward Token 时，此开关允许 /forward 接收未鉴权请求。Rex 仍须使用登录会话。
        </p>
      </CfgSection>

      <CfgSection title="Rex 会话">
        <ul class="fwd-points">
          <li>
            在 Rex 自建服务中选择账号密码模式，使用上方配置的 MediaHelp
            用户名及其密码登录；只绑定一个上游账号。
          </li>
          <li>登录成功后自动签发 Bearer 会话。已经过期的会话仍须重新登录。</li>
          <li>Rex 保存了正确账号密码时，会在请求失败后尝试自动重登。</li>
          <li>修改上游账号、地址或已保存密码后，请在 Rex 重新登录。</li>
        </ul>
        <FieldInput
          id="forward_rex_session_ttl_days"
          label="Rex 会话有效期"
          type="number"
          suffix="天"
          :min="1"
          :max="365"
          :step="1"
          integer
          strict
          hint="默认 30 天，可设为 1–365 天；保存后用于新登录和下一次自动续期。"
        />
        <FieldSwitch
          id="forward_rex_session_auto_renew"
          :fallback="true"
          label="自动续期"
          desc="有效会话在剩余有效期不超过一半时，随请求续满设定天数；关闭后保留已有到期时间。"
        />
        <ul class="fwd-points">
          <li>
            此有效期只控制 Rex 会话；Forward / Rex 访问 MediaHelp 时，仍共用上游 Token
            和过期自动重登机制。
          </li>
          <li>会话自动续期不会发送登录成功通知。</li>
          <li>Rex 的订阅查询与增删均须使用登录会话，不受 Forward 无 Token 或公开回调开关影响。</li>
        </ul>
      </CfgSection>

      <CfgSection title="MediaHelp 通知回调">
        <p class="cfg-sec-desc">
          /notify/mediahelp 使用 MediaHelp Token 校验上游通知，不控制 Forward / Rex 客户端鉴权。
        </p>
        <FieldSwitch
          id="forward_allow_public_notify"
          tone="warn"
          label="允许公开通知回调"
          desc="仅在未配置 MediaHelp Token 时生效；已配置时仍须校验 Token。"
        />
        <p v-if="truthy(store.current.forward_allow_public_notify)" class="fwd-auth-warn">
          公开回调开关已开启；仅当服务端未配置 MediaHelp Token 时允许未鉴权通知，请核对服务端 Token
          配置。
        </p>
      </CfgSection>
    </div>
  </article>
</template>

<style scoped>
.fwd-points {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-left: 18px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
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

/* 鉴权放开警告：黄色注意条。 */
.fwd-auth-warn {
  padding: 10px 12px;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--state-warning, #f59e0b);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-warning, #f59e0b) 30%, transparent);
  border-radius: 10px;
}

/* 测试结果内联条：紧贴 MediaHelp 配置。 */
.fwd-test-result {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  font-size: var(--fs-sm);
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
