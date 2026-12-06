<script setup lang="ts">
// features/config/components/panels/ForwardPanel.vue —— Forward / Rex 共享订阅桥
// 主体是一张拓扑图：左边两个客户端（Forward 用 Token，Rex 用登录会话）汇进中间的订阅桥，桥再连到上游 MediaHelp。
// 三个节点都用官方图标（BrandLogo）；桥停用时两个客户端的图标变灰，MediaHelp 回调不受影响所以不变灰。
// 接入地址直接写在客户端节点上；下面是共享的订阅行为和四组低频设置。
// 旧版蓝本：static/admin_config/src/pages/forward.js render()
// 说明句多数被 ForwardPanel.test.ts 逐句锁定：这里只改外观和补缺失的内容，不改原有措辞。
// 总开关 FORWARD_BRIDGE_ENABLED 关闭后，/forward 和 /rex 返回 503（/forward/ping 除外），
// 不影响 MediaHelp 通知回调（forward_bridge/route_dependencies.py ensure_enabled）。
// 原生订阅后端（capabilities.subscription_backend=native，设计 6.6「Forward / Rex」）下，两个客户端在原来的
// 地址用本项目的管理员账号登录（forward_bridge/native_auth.py），不再连 MediaHelp：拓扑图的上游换成原生媒体后端，
// 头部不再给 MediaHelp 的连接状态和测试；上游 MediaHelp 分区照旧收着，写明这时用不到。原生后端没部署、关着
// 或订阅后端还是 MediaHelp 时面板和原来一样。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldTune from '../FieldTune.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import BrandLogo from '@/components/BrandLogo.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import { useNativeGate } from '../native/useNativeGate'
import { useConfigStore } from '../../store'
import { formatSeconds } from '../../probe'
import { ICON } from '../../icons'
import { copyText } from '../../copy'
import { mediahelpFailureState, mediahelpFailureText, mediahelpHeadline } from '../../mediahelpTest'

const store = useConfigStore()
const { services } = storeToRefs(store)
const toast = useToast()
const caps = useMediaCapabilities()
const nativeReady = useNativeGate()
const native = computed(() => nativeReady.value && caps.subscriptionBackend === 'native')

const FORWARD_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 17 20 12 15 7"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/></svg>`

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

function fieldText(id: string): string {
  const value = store.current[id]
  return value == null ? '' : String(value).trim()
}

const clientOrigin = window.location.origin

const CACHE_PRESETS = [
  { value: 300, label: '5 分钟' },
  { value: 600, label: '10 分钟' },
  { value: 1800, label: '30 分钟' },
]
const REX_TTL_PRESETS = [
  { value: 7, label: '7 天' },
  { value: 30, label: '30 天' },
  { value: 90, label: '90 天' },
  { value: 365, label: '1 年' },
]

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
// 后端默认拒绝：没配 Token、也没打开「允许无 Token」时，/forward 一律 401。
const forwardRejectsAll = computed(
  () => !forwardTokenConfigured.value && !truthy(store.current.forward_allow_no_token),
)
const forwardClientAuth = computed(() => {
  if (forwardAllowsAnonymous.value) return '匿名可访问'
  if (forwardRejectsAll.value) return '未设置 Token，拒绝访问'
  return '需 X-Forward-Token'
})

// 非 https 的 MediaHelp 地址：用户名/密码会以明文走网络，给一条轻提示。
const insecureBase = computed<boolean>(() => {
  const raw = fieldText('forward_mediahelp_base')
  return /^http:\/\//i.test(raw) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(raw)
})

// 兼容原 service key；此状态仅代表 MediaHelp 上游探测结果。
const forwardState = computed(() => services.value.forward ?? { status: 'idle' })
// 没成时按后端的 code 说是哪一种（登录失败、连不上、没配置……），不再一律说「连接失败」。
const upstreamStatus = computed(() => mediahelpHeadline(forwardState.value))
const testResult = computed<{ tone: string; text: string } | null>(() => {
  const s = forwardState.value
  if (s.status === 'ok') {
    const ms = Number.isFinite(s.latency_ms)
      ? ` · ${Math.max(1, Math.round(s.latency_ms as number))}ms`
      : ''
    return { tone: 'ok', text: `MediaHelp 连接正常${ms}` }
  }
  if (s.status === 'err' || s.status === 'warn') {
    return { tone: s.status, text: mediahelpFailureText(s) }
  }
  if (s.status === 'loading') return { tone: 'idle', text: '正在测试 MediaHelp 连接…' }
  return null
})

const cacheTtl = computed(() => {
  const n = Number(store.current.forward_sub_cache_ttl)
  return Number.isFinite(n) && n > 0 ? n : 600
})

const upstreamHost = computed(() =>
  fieldText('forward_mediahelp_base')
    .replace(/^[a-z]+:\/\//i, '')
    .replace(/\/.*$/, ''),
)
const upstreamTone = computed(() => {
  const st = forwardState.value.status
  return st === 'ok' || st === 'warn' || st === 'err' || st === 'loading' ? st : 'idle'
})

async function copyEndpoint(url: string): Promise<void> {
  if (await copyText(url)) toast.info('已复制到剪贴板')
  else toast.error('复制失败：浏览器拒绝访问剪贴板，请手动选中复制')
}

async function onTest(): Promise<void> {
  const before = { ...store.services.forward }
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
    if (store.restoreIfTestCancelled('forward', before, err)) return
    const state = mediahelpFailureState(err)
    store.setServiceState('forward', state)
    const text = mediahelpFailureText(state)
    // 两种提示都是一整句原因加建议，停留时间一样长
    if (state.status === 'warn') toast.warn(text, { duration: 5000 })
    else toast.error(text)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="forward">
    <CfgHero
      :icon="FORWARD_ICON"
      title="Forward / Rex 订阅桥"
      :subtitle="
        native ? '共享订阅 · 原生媒体后端 · 客户端接入' : '共享订阅 · MediaHelp 上游 · 客户端接入'
      "
      :tone="forwardState.status"
      :pill="false"
      :action-text="native ? '' : '测试 MediaHelp'"
      action-title="仅检查上游订阅接口；缺少上游 Token 时会先登录"
      :action-busy="forwardState.status === 'loading'"
      @action="onTest"
    >
      <template #switch>
        <FieldSwitch
          id="forward_enabled"
          :fallback="true"
          :label="bridgeEnabled ? '订阅桥已启用' : '订阅桥已停用'"
          compact
        />
      </template>
      <template #actions>
        <span
          v-if="!native"
          class="status-pill cfg-hero-pill"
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
    </CfgHero>
    <div class="svc-panel-body">
      <section class="svc-section fwd-body">
        <CfgNote v-if="native" data-role="native-mode">
          订阅现在归原生媒体后端管：Forward 和 Rex 在原来的接入地址用本项目的管理员账号登录（<code
            >POST /api/v1/login/access-token</code
          >），不再连 MediaHelp。先在后台改掉初始密码；改了管理员账号或密码以后，要在 Rex
          重新登录。Forward 照旧要带 <code>X-Forward-Token</code>。
        </CfgNote>
        <CfgNote v-if="!bridgeEnabled" tone="warn">
          订阅桥已停用：<code>/forward</code> 和 <code>/rex</code> 返回 503。
          <code>/forward/ping</code> 和 MediaHelp 通知回调不受影响。
        </CfgNote>

        <div class="cfg-card fwd-topo" :class="{ off: !bridgeEnabled }">
          <div class="fwd-clients">
            <div class="fwd-client" :data-warn="forwardAllowsAnonymous">
              <BrandLogo name="forward" :size="36" :muted="!bridgeEnabled" />
              <div class="fwd-client-name">
                <b>Forward</b>
                <small>{{ forwardClientAuth }}</small>
              </div>
              <div class="fwd-url">
                <code id="forward-endpoint">{{ `${clientOrigin}/forward` }}</code>
                <button
                  type="button"
                  aria-label="复制 Forward 接入地址"
                  @click="copyEndpoint(`${clientOrigin}/forward`)"
                >
                  复制
                </button>
              </div>
            </div>
            <div class="fwd-client">
              <BrandLogo name="rex" :size="36" :muted="!bridgeEnabled" />
              <div class="fwd-client-name">
                <b>Rex</b>
                <small>登录会话</small>
              </div>
              <div class="fwd-url">
                <code id="rex-endpoint">{{ `${clientOrigin}/rex` }}</code>
                <button
                  type="button"
                  aria-label="复制 Rex 接入地址"
                  @click="copyEndpoint(`${clientOrigin}/rex`)"
                >
                  复制
                </button>
              </div>
            </div>
          </div>

          <div class="fwd-wire in" aria-hidden="true">
            <svg viewBox="0 0 60 100" preserveAspectRatio="none">
              <path d="M0 25 C 34 25, 26 50, 60 50" />
              <path d="M0 75 C 34 75, 26 50, 60 50" />
            </svg>
          </div>

          <div class="fwd-hub">
            <span class="fwd-hub-icon" aria-hidden="true" v-html="ICON.repeat" />
            <b>共享订阅桥</b>
            <small :data-on="bridgeEnabled">{{
              bridgeEnabled ? '已启用' : '已停用 · 返回 503'
            }}</small>
            <span class="fwd-hub-facts">
              <i>缓存 {{ formatSeconds(cacheTtl) }}</i>
              <i>{{ truthy(store.current.forward_season_filter) ? '按季订阅' : '按整部剧订阅' }}</i>
            </span>
          </div>

          <div class="fwd-wire out" aria-hidden="true">
            <svg viewBox="0 0 60 100" preserveAspectRatio="none">
              <path d="M0 50 L 60 50" />
            </svg>
          </div>

          <div v-if="native" class="fwd-up" data-tone="ok" data-role="native-upstream">
            <span class="fwd-up-icon" aria-hidden="true" v-html="ICON.server" />
            <b>原生媒体后端</b>
            <small>本机管理订阅 · 管理员账号登录</small>
          </div>
          <div v-else class="fwd-up" :data-tone="upstreamTone">
            <BrandLogo class="fwd-up-mark" name="mediahelp" :size="48" />
            <b>MediaHelp</b>
            <small>{{ upstreamStatus.replace('MediaHelp ', '') }}</small>
            <code>{{ upstreamHost || '未填写地址' }}</code>
          </div>
        </div>
        <p class="fwd-foot">
          地址按当前站点生成；经反向代理访问时，请核对对外地址和这两个入口的转发规则。关闭头部的总开关后
          <code>/forward</code> 和 <code>/rex</code> 返回 503，<code>/forward/ping</code> 和
          MediaHelp 通知回调不受影响。
        </p>
      </section>

      <CfgSection
        class="fwd-shared"
        title="共享订阅行为"
        :desc="
          native
            ? 'Forward 与 Rex 共用订阅缓存和季度设置。'
            : 'Forward 与 Rex 共用上游账号、订阅缓存和季度设置。'
        "
      >
        <FieldSwitch id="forward_debug" label="调试模式">
          开放
          <code>/forward/debug/sub-cache</code>，可查看订阅缓存（tmdb_id、名称、季度）；这个接口只受
          Forward Token 保护。
        </FieldSwitch>
        <FieldSwitch
          id="forward_season_filter"
          label="启用季度过滤"
          desc="开启后可按季追加订阅和取消；关闭时按整部剧订阅。"
        />
        <FieldTune
          id="forward_sub_cache_ttl"
          label="订阅缓存 TTL"
          unit="秒"
          integer
          strict
          :presets="CACHE_PRESETS"
          :format="(n) => (n <= 0 ? '按 600 秒' : formatSeconds(n))"
          hint="订阅、取消和登录后会立即刷新缓存；填 0 不会关闭缓存，按 600 秒处理。"
        />
      </CfgSection>

      <CfgSection
        title="上游 MediaHelp"
        :icon="ICON.server"
        :meta="native ? '原生模式下用不到' : ''"
        collapsible
        desc="测试仅检查上游订阅接口；缺少上游 Token 时会先登录。不验证 Rex 登录会话或 Telegram 消息送达。"
        footnote="还没有上游 Token 时，测试会用这里的账号登录、把 Token 写入配置，并发出一条登录成功通知。"
      >
        <CfgNote v-if="native">
          原生模式下 Forward 和 Rex 不连 MediaHelp，这里的设置用不到；订阅后端切回 MediaHelp
          时才会用。
        </CfgNote>
        <FieldInput
          id="forward_mediahelp_base"
          label="MediaHelp 地址"
          type="url"
          placeholder="http://192.168.1.100:8000"
          wide
        />
        <CfgNote v-if="insecureBase" tone="warn">
          MediaHelp 地址是明文 http，用户名与密码将不加密传输。仅本机/内网可接受，公网请改用 https。
        </CfgNote>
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
        <!-- 测试结果内联：紧贴 MediaHelp 配置，明确「测的就是这一组」。 -->
        <p v-if="testResult" class="fwd-test-result" :data-tone="testResult.tone">
          <span class="fwd-test-dot" />
          <span class="fwd-test-text">{{ testResult.text }}</span>
        </p>
      </CfgSection>

      <CfgSection title="Forward 鉴权" :icon="ICON.shield" collapsible>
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
          desc="默认关闭。仅在未配置 Forward Token 时生效；已配置时仍须提供 X-Forward-Token。"
        />
        <CfgNote v-if="forwardRejectsAll">
          还没有设置 Forward Token：/forward 的请求都会返回 401。设置 Token 后在 Forward App
          里填同一个值；确实要匿名访问时，再打开上面的开关。
        </CfgNote>
        <CfgNote v-if="forwardAllowsAnonymous" tone="warn">
          未配置 Forward Token 时，此开关允许 /forward 接收未鉴权请求。Rex 仍须使用登录会话。
        </CfgNote>
      </CfgSection>

      <CfgSection title="Rex 会话" :icon="ICON.user" collapsible>
        <template #desc>
          在 Rex 自建服务中选择账号密码模式，使用上方配置的 MediaHelp
          用户名及其密码登录；只绑定一个上游账号。登录成功后自动签发 Bearer 会话。
        </template>
        <CfgNote v-if="native">
          原生模式下 Rex 用本项目的管理员账号登录，不用上面的 MediaHelp
          账号；改了管理员账号或密码以后要在 Rex 重新登录。
        </CfgNote>
        <FieldTune
          id="forward_rex_session_ttl_days"
          label="Rex 会话有效期"
          unit="天"
          :min="1"
          :max="365"
          :step="1"
          integer
          strict
          :presets="REX_TTL_PRESETS"
          :format="(n) => `${n} 天`"
          hint="默认 30 天，可设为 1–365 天；保存后用于新登录和下一次自动续期。"
        />
        <FieldSwitch
          id="forward_rex_session_auto_renew"
          :fallback="true"
          label="自动续期"
          desc="有效会话在剩余有效期不超过一半时，随请求续满设定天数；关闭后保留已有到期时间。已经过期的会话仍须重新登录。会话自动续期不会发送登录成功通知。"
        />
        <template #footnote>
          <ul>
            <li>Rex 保存了正确账号密码时，会在请求失败后尝试自动重登。</li>
            <li>修改上游账号、地址或已保存密码后，请在 Rex 重新登录。</li>
            <li>
              此有效期只控制 Rex 会话；Forward / Rex 访问 MediaHelp 时，仍共用上游 Token
              和过期自动重登机制。
            </li>
            <li>
              Rex 的订阅查询与增删均须使用登录会话，不受 Forward 无 Token 或公开回调开关影响。
            </li>
          </ul>
        </template>
      </CfgSection>

      <CfgSection
        title="MediaHelp 通知回调"
        :icon="ICON.bell"
        collapsible
        desc="/notify/mediahelp 使用 MediaHelp Token 校验上游通知，不控制 Forward / Rex 客户端鉴权。"
      >
        <FieldSwitch
          id="forward_allow_public_notify"
          tone="warn"
          wide
          label="允许公开通知回调"
          desc="仅在未配置 MediaHelp Token 时生效；已配置时仍须校验 Token。"
        />
        <CfgNote v-if="truthy(store.current.forward_allow_public_notify)" tone="warn">
          公开回调开关已开启；仅当服务端未配置 MediaHelp Token 时允许未鉴权通知，请核对服务端 Token
          配置。
        </CfgNote>
      </CfgSection>
    </div>
  </article>
</template>

<style scoped>
/* header 警示徽章：鉴权放开时常驻。 */
.fwd-warn-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--state-warning, #f59e0b);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 13%, transparent);
}
.fwd-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 20px;
}
/* 并排的两个开关卡片等高（多一个类名，压过全局 .cfg-form 的 align-items: start） */
.svc-section.fwd-shared :deep(.cfg-form) {
  align-items: stretch;
}

/* 拓扑：客户端 → 订阅桥 → 上游 */
.fwd-topo {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) 64px minmax(0, 0.8fr) 52px minmax(0, 0.8fr);
  align-items: stretch;
  padding: 22px;
}
.fwd-clients {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 12px;
  min-width: 0;
}
.fwd-client {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: 10px 12px;
  padding: 14px;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-1);
}
.fwd-client[data-warn='true'] {
  border-color: color-mix(in srgb, var(--state-warning) 45%, var(--border));
}
.fwd-client-name {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.fwd-client-name b {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.fwd-client-name small {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.fwd-client[data-warn='true'] .fwd-client-name small {
  color: var(--state-warning);
}
.fwd-url {
  grid-column: 1 / -1;
  display: flex;
  align-items: stretch;
  height: 32px;
  overflow: hidden;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--surface-2);
}
.fwd-url code {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  padding: 0 10px;
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-sm);
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fwd-url button {
  flex: 0 0 auto;
  padding: 0 12px;
  white-space: nowrap;
  border-left: 1px solid var(--border);
  font-size: var(--fs-sm);
  color: var(--muted);
  cursor: pointer;
}
.fwd-url button:hover {
  color: var(--text-strong);
  background: var(--surface-3);
}
/* 连线：虚线流动表示请求方向 */
.fwd-wire {
  position: relative;
}
.fwd-wire svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: visible;
}
.fwd-wire path {
  fill: none;
  stroke: color-mix(in srgb, var(--accent) 65%, transparent);
  stroke-width: 2;
  stroke-dasharray: 5 6;
  vector-effect: non-scaling-stroke;
  animation: fwd-flow 1s linear infinite;
}
@keyframes fwd-flow {
  to {
    stroke-dashoffset: -11;
  }
}
@media (prefers-reduced-motion: reduce) {
  .fwd-wire path {
    animation: none;
  }
}
.fwd-topo.off .fwd-wire path {
  stroke: var(--border-strong);
  animation: none;
}
.fwd-hub,
.fwd-up {
  align-self: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  min-width: 0;
  padding: 20px 12px;
  text-align: center;
  border-radius: 18px;
}
.fwd-hub {
  border: 1px solid color-mix(in srgb, var(--accent) 40%, var(--border));
  background:
    radial-gradient(
      200px 120px at 50% 0%,
      color-mix(in srgb, var(--accent) 16%, transparent),
      transparent 75%
    ),
    var(--surface-1);
  box-shadow: 0 16px 34px -22px var(--accent-glow);
}
.fwd-topo.off .fwd-hub {
  border-color: var(--border);
  background: var(--surface-1);
  box-shadow: none;
}
.fwd-hub-icon {
  display: inline-grid;
  place-items: center;
  width: 48px;
  height: 48px;
  margin-bottom: 6px;
  border-radius: 15px;
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 8px 20px -8px var(--accent-glow);
}
.fwd-topo.off .fwd-hub-icon {
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 9%, transparent);
  box-shadow: none;
}
.fwd-hub-icon :deep(svg) {
  width: 22px;
  height: 22px;
}
.fwd-hub b,
.fwd-up b {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.fwd-hub small {
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--state-warning);
}
.fwd-hub small[data-on='true'] {
  color: var(--state-success);
}
.fwd-hub-facts {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: 4px;
}
.fwd-hub-facts i {
  font-style: normal;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.fwd-up {
  border: 1px solid var(--border);
  background: var(--surface-1);
}
.fwd-up[data-tone='ok'] {
  border-color: color-mix(in srgb, var(--state-success) 40%, var(--border));
}
.fwd-up[data-tone='warn'] {
  border-color: color-mix(in srgb, var(--state-warning) 40%, var(--border));
}
.fwd-up[data-tone='err'] {
  border-color: color-mix(in srgb, var(--state-error) 40%, var(--border));
}
.fwd-up-mark {
  margin-bottom: 6px;
}
.fwd-up-icon {
  display: inline-grid;
  place-items: center;
  width: 48px;
  height: 48px;
  margin-bottom: 6px;
  border-radius: 15px;
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 12%, transparent);
}
.fwd-up-icon :deep(svg) {
  width: 22px;
  height: 22px;
}
.fwd-up small {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.fwd-up[data-tone='ok'] small {
  color: var(--state-success);
}
.fwd-up[data-tone='warn'] small {
  color: var(--state-warning);
}
.fwd-up[data-tone='err'] small {
  color: var(--state-error);
}
.fwd-up code {
  max-width: 100%;
  margin-top: 4px;
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fwd-foot {
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
}
.fwd-foot code {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
  padding: 0 4px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--text) 9%, transparent);
}

/* 测试结果：紧贴 MediaHelp 配置的一条状态带。
 * 没成时显示后端整句原因加建议，常折成两行：圆点对齐第一行，长地址也能断行。 */
.fwd-test-result {
  grid-column: 1 / -1;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 11px 14px;
  border-radius: 12px;
  border: 1px solid var(--border);
  font-size: var(--fs-sm);
  font-weight: 500;
  line-height: 1.6;
  color: var(--muted);
}
.fwd-test-dot {
  flex: 0 0 7px;
  width: 7px;
  height: 7px;
  margin-top: calc((1.6em - 7px) / 2);
  border-radius: 50%;
  background: var(--state-idle, #64748b);
}
.fwd-test-text {
  min-width: 0;
  overflow-wrap: anywhere;
}
.fwd-test-result[data-tone='ok'] {
  color: var(--state-success, #22c55e);
  border-color: color-mix(in srgb, var(--state-success, #22c55e) 35%, transparent);
  background: color-mix(in srgb, var(--state-success, #22c55e) 7%, transparent);
}
.fwd-test-result[data-tone='ok'] .fwd-test-dot {
  background: var(--state-success, #22c55e);
}
.fwd-test-result[data-tone='warn'] {
  color: var(--state-warning, #f59e0b);
  border-color: color-mix(in srgb, var(--state-warning, #f59e0b) 35%, transparent);
  background: color-mix(in srgb, var(--state-warning, #f59e0b) 7%, transparent);
}
.fwd-test-result[data-tone='warn'] .fwd-test-dot {
  background: var(--state-warning, #f59e0b);
}
.fwd-test-result[data-tone='err'] {
  color: var(--state-error, #ef4444);
  border-color: color-mix(in srgb, var(--state-error, #ef4444) 35%, transparent);
  background: color-mix(in srgb, var(--state-error, #ef4444) 7%, transparent);
}
.fwd-test-result[data-tone='err'] .fwd-test-dot {
  background: var(--state-error, #ef4444);
}

@media (max-width: 980px) {
  .fwd-topo {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
  .fwd-clients {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .fwd-wire {
    height: 28px;
  }
  .fwd-wire svg {
    display: none;
  }
  .fwd-wire::before {
    content: '';
    position: absolute;
    left: 50%;
    top: 4px;
    bottom: 4px;
    border-left: 2px dashed color-mix(in srgb, var(--accent) 60%, transparent);
  }
  .fwd-hub,
  .fwd-up {
    align-self: stretch;
  }
}
@media (max-width: 560px) {
  .fwd-clients {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
